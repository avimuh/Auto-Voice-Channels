import importlib
import pkgutil
import traceback

import discord
import utils
from functions import admin_log, get_secondaries, log

# Registry keys that point at another module's command.
_ALIASES = {"lock": "limit", "unlock": "unlimit"}

# Modules in this package that aren't commands: the Cmd class, the slash-command
# bridge, the interface's button view and the owner-only console (imported
# directly by auto-voice-channels.py, not part of the registry).
_NOT_COMMANDS = {"base", "slash", "dashboard", "admin_commands"}

_MODULES = {}  # registry name -> module, for reload_command()
for _found in pkgutil.iter_modules(__path__):
    if _found.name.startswith("_") or _found.name in _NOT_COMMANDS:
        continue
    _module = importlib.import_module("." + _found.name, __name__)
    if hasattr(_module, "command"):
        # `help_cmd` is only named that way to avoid shadowing the builtin.
        _MODULES[_found.name.removesuffix("_cmd")] = _module

commands = {name: m.command for name, m in _MODULES.items()}
commands.update({key: _MODULES[target].command for key, target in _ALIASES.items()})


def split_command(params, min_rest=0):
    """Split a token list into (registry command name, remaining params).

    Commands nested under the `/voice` slash-command group (see
    `_VOICE_GROUP_COMMANDS` in commands/slash.py) render in Discord as
    `/voice region`, `/voice kick`, etc., but the registry key is just
    `region`, `kick`... Free-text commands that take a command name as their
    first argument (/restrict, /restrictions, /restrictreply, /help) see that
    typed as two literal tokens ("voice", "region") - recognize the pair as
    one command name instead of failing on the bare "voice" token. Only
    consumed when at least `min_rest` tokens remain afterwards, so an
    incomplete "voice region" (missing its role/message argument) still fails
    with a clear "not a recognized command" instead of an index error.
    """
    if len(params) >= 2 + min_rest and params[0] == "voice" and params[1] in commands:
        return params[1], params[2:]
    return (params[0] if params else "", params[1:])


async def run(c, ctx, params):
    cmd = commands[c]

    missing = [i for i in cmd.intents_required if not getattr(ctx["client"].intents, i)]
    if missing:
        return False, "`{}{}` isn't available on this bot: {}.".format(
            ctx["print_prefix"], c, utils.missing_intent_text(missing[0])
        )

    if cmd.admin_required and not ctx["admin"]:
        return False, (
            "You don't have permission to use that command, only managers of this server (i.e. users with "
            'the "Manage Channels" and "Manage Roles" permissions) can use that command.'
        )

    if cmd.administrator_required and not ctx["message"].author.guild_permissions.administrator:
        return False, (
            "You don't have permission to use that command, only users with the server's "
            '"Administrator" permission can use that command.'
        )

    restrictions = ctx["settings"].get("restrictions", {})
    if not ctx["admin"] and c in restrictions:
        roles = [r.id for r in ctx["message"].author.roles]
        if not any((r in roles) for r in restrictions[c]):
            return False, ctx["settings"].get("restriction_replies", {}).get(
                c, "You don't have permission to use that command."
            )

    if cmd.voice_required:
        v = ctx["message"].author.voice
        if v is not None and v.channel.id in get_secondaries(ctx["guild"], ctx["settings"]):
            ctx["voice_channel"] = v.channel
        else:
            return False, "You need to be in one of my voice channels to use that command."

    if cmd.creator_only:
        vc = ctx["voice_channel"]  # all creator_only commands will also have voice_required
        creator_id = utils.get_creator_id(ctx["settings"], vc)
        ctx["creator_id"] = creator_id
        is_trusted = cmd.trusted_ok and utils.is_trusted(ctx["settings"], vc, ctx["message"].author.id)
        if not creator_id == ctx["message"].author.id and not ctx["admin"] and not is_trusted:
            creator_mention = None
            for m in vc.members:
                if m.id == creator_id:
                    creator_mention = m.mention
                    break
            return False, (
                "Only the person who created this voice channel ({}) is allowed to do that.\n"
                "If you were the creator originally but then left the channel temporarily, "
                "the person at the top of the channel at the time became the new designated creator."
                "".format(creator_mention if creator_mention else "unknown member")
            )

    if len(params) < cmd.params_required:
        ctx["incorrect_command_usage"] = False
        await commands["help"].execute(ctx, [c])
        return False, None

    try:
        r = await cmd.execute(ctx, params)  # Run command
    except discord.errors.Forbidden:
        return False, "I don't have permission to do that :("
    except Exception as e:
        error_text = "Server: `{}`\n`{}` with command `{}`, params_str: `{}`".format(
            ctx["guild"].id, type(e).__name__, c, " ".join(params)
        )
        await admin_log(error_text, ctx["client"])
        log(error_text)
        error_text = traceback.format_exc()
        await admin_log(error_text, ctx["client"])
        log(error_text)
        return False, (
            "A `{}` error occured :(\n"
            "Please ensure I have the correct permissions, check `{}help {}` for the correct command usage, "
            "and then try again. \nIf that still doesn't help, try asking in the support server: "
            "https://discord.gg/qhMrz6u".format(type(e).__name__, ctx["print_prefix"], c)
        )

    if r is None:
        # In case command didn't return success/response
        await admin_log(
            "Server: `{}`\nUnknown Error with command `{}`, params_str: {}".format(
                ctx["guild"].id, c, " ".join(params)
            ),
            ctx["client"],
            important=True,
        )
        return False, (
            "An unknown error occured :(\n"
            "Please ensure I have the correct permissions, check `{}help {}` for the correct command usage, "
            "and then try again. \nIf that still doesn't help, try asking in the support server: "
            "https://discord.gg/qhMrz6u".format(ctx["print_prefix"], c)
        )

    return r


def reload_command(c):
    key = _ALIASES.get(c, c)
    _MODULES[key] = importlib.reload(_MODULES[key])
    commands[key] = _MODULES[key].command
    for alias, target in _ALIASES.items():
        if target == key:
            commands[alias] = _MODULES[key].command
