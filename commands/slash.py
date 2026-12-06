"""Slash-command bridge.

Discord is deprecating message-content-based prefix commands for verified bots
(reading arbitrary guild message content requires the privileged Message
Content intent, which Discord restricts once a bot is in 100+ servers).
Slash commands (application commands) don't need that intent at all.

Rather than rewrite all ~40 command files, this module dynamically builds one
`app_commands.Command` per entry in `commands.commands` (see commands/__init__.py)
whose typed options are reassembled into the space-separated params fed to the
exact same `commands.run()` dispatch the old prefix system used — same
permission checks, same `execute(ctx, params)` functions, same error handling.
Only the transport (interaction vs. message) differs.

See: https://discord.com/developers/docs/interactions/application-commands
    https://discordpy.readthedocs.io/en/stable/interactions/api.html
"""

import traceback
from functools import partial
from typing import Optional

import discord
from discord import app_commands

import functions as func
import utils
from utils import log

_RESPONSE_CHUNK_SIZE = 1900  # keep well under Discord's 2000-char message limit


class _InteractionMessageProxy:
    """Minimal discord.Message-like shim.

    Every existing `execute(ctx, params)` function reads `ctx["message"].author`
    (and occasionally `.guild`/`.channel`/`.created_at`). This proxy lets all of
    them run unmodified whether `ctx` was built from a real Message or an
    Interaction.
    """

    __slots__ = ("author", "guild", "channel", "created_at")

    def __init__(self, interaction):
        self.author = interaction.user
        self.guild = interaction.guild
        self.channel = interaction.channel
        self.created_at = interaction.created_at


async def _build_ctx(interaction, cmd_name, raw_value):
    guild = interaction.guild
    channel = interaction.channel
    settings = utils.get_serv_settings(guild)

    if channel.id not in func.get_voice_context_channel_ids(guild, settings):
        settings["last_channel"] = channel.id
        utils.set_serv_settings(guild, settings)

    ctx = {
        "client": interaction.client,
        "guild": guild,
        "prefix": "/",
        "print_prefix": "/",
        "prefix_p": "/",
        "command": cmd_name,
        "settings": settings,
        "message": _InteractionMessageProxy(interaction),
        "channel": channel,
        "clean_paramstr": raw_value,
    }
    perms = channel.permissions_for(interaction.user)
    ctx["admin"] = perms.manage_channels and perms.manage_roles
    return ctx


async def _send_result(interaction, success, response):
    if response == "NO RESPONSE":
        # The command already sent its own message (embed, edited reply, etc.)
        # and wants total silence. Drop the "thinking..." placeholder.
        try:
            await interaction.delete_original_response()
        except discord.HTTPException:
            pass
        return

    if not response:
        # None or "": no text to show, but still ack like the old ✅/❌ reaction did.
        await interaction.edit_original_response(content="✅" if success else "❌")
        return

    chunks = [response[i : i + _RESPONSE_CHUNK_SIZE] for i in range(0, len(response), _RESPONSE_CHUNK_SIZE)]
    await interaction.edit_original_response(content=chunks[0])
    for extra in chunks[1:]:
        await interaction.followup.send(extra)


async def _run_dispatch(interaction, cmd_name, raw_value, *, ephemeral, error_label, fallback, log_usage=False):
    from commands import run as run_command  # local import: commands/__init__.py imports this package

    if log_usage and interaction.guild is not None:
        try:
            settings = utils.get_serv_settings(interaction.guild)
            await func.server_log(
                interaction.guild,
                "🖱️ {} (`{}`) used **{}** via the interface.".format(
                    func.user_hash(interaction.user), interaction.user.id, cmd_name
                ),
                2,
                settings,
            )
        except Exception:
            pass

    await interaction.response.defer(thinking=True, ephemeral=ephemeral)
    try:
        if interaction.guild is None:
            await interaction.followup.send("This command only works in a server.", ephemeral=True)
            return

        raw_value = (raw_value or "").strip()
        params = raw_value.split(" ") if raw_value else []
        ctx = await _build_ctx(interaction, cmd_name, raw_value)

        success, response = await run_command(cmd_name, ctx, params)
        await _send_result(interaction, success, response)
    except Exception:
        error_text = "{} failed in guild `{}`:\n{}".format(error_label, interaction.guild_id, traceback.format_exc())
        log(error_text)
        try:
            await func.admin_log(error_text, interaction.client)
        except Exception:
            pass
        try:
            await interaction.followup.send(fallback, ephemeral=True)
        except discord.HTTPException:
            pass


async def _dispatch(interaction, cmd_name, raw_value):
    await _run_dispatch(
        interaction,
        cmd_name,
        raw_value,
        ephemeral=False,
        error_label="Slash command `/{}`".format(cmd_name),
        fallback="Something went wrong running that command.",
    )


def _describe(cmd_obj, name):
    for row in cmd_obj.help_text[0]:
        if row[0] == "Description:":
            first_line = row[1].split("\n")[0].strip()
            if first_line:
                return first_line.replace("<PREFIX>", "/").replace("<COMMAND>", name)[:100]
    return "See /help {}".format(name)


# Commands that target a specific channel/guild member. These get a native
# Discord user-picker option instead of requiring free-text name/mention entry -
# the resulting mention string still flows through the exact same
# get_user_in_channel()/get_user_in_guild() matching the command files already
# use, so no command logic needs to change. Value is whether the command also
# takes a free-text reason.
_USER_TARGET_COMMANDS = {
    "kick": True,
    "block": True,
    "transfer": False,
    "unblock": False,
}


# Commands that never read their params at all - no free-text "value" option is
# generated for these, instead of a pointless always-empty text box.
_NO_VALUE_COMMANDS = {
    "aliases",
    "allyourbase",
    "asip",
    "autointerface",
    "channelinfo",
    "create",
    "disable",
    "enable",
    "interface",
    "invisible",
    "invite",
    "lockchat",
    "patreon",
    "ping",
    "private",
    "public",
    "servercheck",
    "source",
    "textchannels",
    "toggleposition",
    "uniquenames",
    "unlimit",
    "unlock",  # alias of unlimit (commands/__init__.py), which ignores its params too
    "unlockchat",
    "visible",
}


# Single-field commands: the one free-text option is shown in Discord under the
# field name its Usage line uses, with a description of that field. Python keeps
# the parameter as `value` (app_commands.rename only changes the Discord-facing
# name), so _make_command's callbacks stay static. Every registry name that is
# not in _NO_VALUE_COMMANDS / _USER_TARGET_COMMANDS / _MULTI_FIELD_COMMANDS
# needs an entry - a missing one raises KeyError in build_tree() at startup.
_VALUE_FIELDS = {
    "bitrate": ("kbps", "Bitrate in kbps for channels you join (8 up to the server's max), or reset"),
    "channelinvite": ("user", "Server member to invite: @mention, user ID or name"),
    "defaultlimit": ("limit", "Default user limit for new channels; 0 removes the limit"),
    "general": ("new_word", 'Word to use instead of "General" when no single game is detected'),
    "help": ("command", "Command to get help for (e.g. template, voice kick), or expressions"),
    "inheritpermissions": ("source", "primary, category, or the ID of a voice channel to copy permissions from"),
    "limit": ("limit", "Max users, 0-99; leave empty to lock at the current member count"),
    "lock": ("limit", "Max users, 0-99; leave empty to lock at the current member count"),
    "listroles": ("user", "Member to list roles for (@mention, ID or name); empty lists every server role"),
    "modprotect": ("role_id", "ID of the role to protect or unprotect; empty lists the protected roles"),
    "name": ("new_name", "New name for your channel (template variables allowed), or reset"),
    "nick": ("nickname", "Nickname to show for you in channel names, or reset"),
    "region": ("region", "Voice region ID (e.g. us-east) or automatic; empty lists the regions"),
    "removealias": ("game_name", "Exact game name (or its alias) to remove"),
    "restrictions": ("command", "Command to show restrictions for; empty shows all of them"),
    "showtextchannelsto": ("role", "Role ID or @mention allowed to see the text channels, or none"),
    "template": ("template", "Channel name template, e.g. ## [@@game_name@@]; see /help template"),
    "textchannelname": ("new_name", "Name for the text channel made for each voice channel"),
    "trust": ("user", "Member in your channel to trust: @mention, ID or name"),
    "untrust": ("user", "Member to untrust: @mention, ID or name"),
}


def _finish(name, cmd_obj, callback):
    description = _describe(cmd_obj, name)
    callback.__name__ = name.replace("-", "_")
    callback = app_commands.guild_only()(callback)
    command = app_commands.Command(name=name, description=description, callback=callback)
    if cmd_obj.admin_required:
        command.default_permissions = discord.Permissions(manage_channels=True, manage_roles=True)
    return command


def _make_user_target_command(name, cmd_obj, with_reason):
    if with_reason:

        async def callback(interaction: discord.Interaction, user: discord.Member, reason: str = ""):
            value = user.mention if not reason else "{}\n{}".format(user.mention, reason)
            await _dispatch(interaction, name, value)

        callback = app_commands.describe(user="The user to target", reason="Optional reason")(callback)
    else:

        async def callback(interaction: discord.Interaction, user: discord.Member):
            await _dispatch(interaction, name, user.mention)

        callback = app_commands.describe(user="The user to target")(callback)

    return _finish(name, cmd_obj, callback)


# Commands nested under the `/voice` subcommand group instead of registered as
# top-level slash commands - grouped to visually distinguish this bot's voice
# management commands from other bots' commands. Kept well under Discord's
# 25-subcommand-per-group cap.
_VOICE_GROUP_COMMANDS = {
    "allyourbase",
    "bitrate",
    "channelinvite",
    "interface",
    "invisible",
    "lock",
    "private",
    "public",
    "region",
    "transfer",
    "trust",
    "block",
    "unblock",
    "limit",
    "unlimit",
    "untrust",
    "kick",
    "visible",
    "name",
    "lockchat",
    "unlock",
    "unlockchat",
}


def _make_buttoncolor_command(name, cmd_obj):
    # Local imports: this runs from build_tree() after the commands package is
    # fully loaded (same convention as build_tree's own import).
    from commands.buttoncolor import COLORS
    from commands.dashboard import BUTTON_KEYS

    async def callback(interaction: discord.Interaction, button: str, color: str):
        await _dispatch(interaction, name, "{} {}".format(button, color))

    callback = app_commands.describe(button="Dashboard button to recolor", color="New color, or reset")(callback)
    callback = app_commands.choices(
        button=[app_commands.Choice(name=k, value=k) for k in BUTTON_KEYS],
        color=[app_commands.Choice(name=c, value=c) for c in list(COLORS) + ["reset"]],
    )(callback)
    return _finish(name, cmd_obj, callback)


def _make_command_and_text(name, cmd_obj, field, command_help, field_help):
    async def callback(interaction: discord.Interaction, command: str, value: str):
        await _dispatch(interaction, name, "{} {}".format(command, value))

    callback = app_commands.rename(value=field)(callback)
    callback = app_commands.describe(command=command_help, value=field_help)(callback)
    return _finish(name, cmd_obj, callback)


def _make_rename_command(name, cmd_obj):
    async def callback(interaction: discord.Interaction, channel: discord.VoiceChannel, new_name: str):
        await _dispatch(interaction, name, "{} {}".format(channel.id, new_name))

    callback = app_commands.describe(
        channel="One of my voice channels",
        new_name="New name (template variables allowed), or reset",
    )(callback)
    return _finish(name, cmd_obj, callback)


def _make_alias_command(name, cmd_obj):
    async def callback(interaction: discord.Interaction, game: str, alias: str):
        await _dispatch(interaction, name, "{} >> {}".format(game, alias))

    callback = app_commands.describe(
        game="Exact game name as Discord reports it (case sensitive)",
        alias="Shorter name to show in channel names instead",
    )(callback)
    return _finish(name, cmd_obj, callback)


def _make_logging_command(name, cmd_obj):
    async def callback(
        interaction: discord.Interaction,
        channel: Optional[discord.TextChannel] = None,
        level: Optional[app_commands.Range[int, 1, 3]] = None,
        disable: bool = False,
    ):
        if disable:
            value = "off"
        else:
            value = "here" if channel is None else str(channel.id)
            if level is not None:
                value += " {}".format(level)
        await _dispatch(interaction, name, value)

    callback = app_commands.describe(
        channel="Text channel to log to; empty uses this channel",
        level="Log level 1-3 (higher = more detail)",
        disable="Turn logging off (ignores channel and level)",
    )(callback)
    return _finish(name, cmd_obj, callback)


# Commands whose input is genuinely several fields: one typed Discord option per
# field, assembled back into the space-separated string execute() already parses.
_MULTI_FIELD_COMMANDS = {
    "alias": _make_alias_command,
    "buttoncolor": _make_buttoncolor_command,
    "logging": _make_logging_command,
    "rename": _make_rename_command,
    "restrict": partial(
        _make_command_and_text,
        field="roles",
        command_help="Command to restrict, e.g. name or voice kick (see /restrictions)",
        field_help="Role IDs separated by spaces (any one of them allows use), or none to remove",
    ),
    "restrictreply": partial(
        _make_command_and_text,
        field="message",
        command_help="Command whose restriction message to change",
        field_help="Message shown to users blocked from the command, or none for the default",
    ),
}


def _make_command(name, cmd_obj):
    if name in _MULTI_FIELD_COMMANDS:
        return _MULTI_FIELD_COMMANDS[name](name, cmd_obj)
    if name in _USER_TARGET_COMMANDS:
        return _make_user_target_command(name, cmd_obj, _USER_TARGET_COMMANDS[name])
    if name in _NO_VALUE_COMMANDS:

        async def callback(interaction: discord.Interaction):
            await _dispatch(interaction, name, "")

        return _finish(name, cmd_obj, callback)

    if cmd_obj.params_required > 0:

        async def callback(interaction: discord.Interaction, value: str):
            await _dispatch(interaction, name, value)

    else:

        async def callback(interaction: discord.Interaction, value: str = ""):
            await _dispatch(interaction, name, value)

    field, field_description = _VALUE_FIELDS[name]
    callback = app_commands.rename(value=field)(callback)
    callback = app_commands.describe(value=field_description)(callback)
    return _finish(name, cmd_obj, callback)


def build_tree(client):
    """Build a command tree with every registered prefix command as a global slash command.

    Commands in `_VOICE_GROUP_COMMANDS` are nested under a `/voice` subcommand
    group instead; everything else stays a top-level `/command`.
    """
    from commands import commands as command_registry

    tree = app_commands.CommandTree(client)
    voice_group = app_commands.Group(name="voice", description="Voice channel management commands.")

    for name, cmd_obj in command_registry.items():
        command = _make_command(name, cmd_obj)
        if name in _VOICE_GROUP_COMMANDS:
            voice_group.add_command(command, override=True)
        else:
            tree.add_command(command, override=True)

    tree.add_command(voice_group, override=True)
    return tree
