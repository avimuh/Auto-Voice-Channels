"""Persistent voice-channel dashboard.

A message with buttons/selects/modals that are shortcuts to the existing
commands, routed through the exact same commands.run() dispatch used by
slash commands (see commands/slash.py) - same permission checks, same
execute(ctx, params) functions, same error handling. Every interaction is
additionally logged to the server's log channel, and any unexpected error
shows a generic "ask an admin" message instead of a traceback.
"""

import discord
from discord import ui

import functions as func
import utils

_FALLBACK_ERROR = "Please wait while our admin investigate."


async def _dispatch(interaction, cmd_name, raw_value=""):
    from commands.slash import _run_dispatch

    await _run_dispatch(
        interaction,
        cmd_name,
        raw_value,
        ephemeral=True,
        error_label="Dashboard command `{}`".format(cmd_name),
        fallback=_FALLBACK_ERROR,
        log_usage=True,
    )


def _current_secondary(guild, member):
    if member.voice is None or member.voice.channel is None:
        return None, None, None
    settings = utils.get_serv_settings(guild)
    vc = member.voice.channel
    p, s = utils.find_secondary(settings, vc.id)
    if s is None:
        return None, None, None
    return settings, vc, settings["auto_channels"][p]["secondaries"][s]


async def _secondary_or_reply(interaction):
    """The caller's secondary settings dict, or None after telling them they aren't in one."""
    _, _, sv = _current_secondary(interaction.guild, interaction.user)
    if sv is None:
        await interaction.response.send_message("You need to be in one of my voice channels to use that.", ephemeral=True)
    return sv


class _PromptModal(ui.Modal, title="Voice Channel"):
    """One text field whose value is fed to `cmd_name`; blank input sends `empty_value`."""

    def __init__(self, cmd_name, label, placeholder, max_length, empty_value=""):
        super().__init__()
        self.cmd_name = cmd_name
        self.empty_value = empty_value
        self.field = ui.TextInput(label=label, placeholder=placeholder, required=False, max_length=max_length)
        self.add_item(self.field)

    async def on_submit(self, interaction):
        await _dispatch(interaction, self.cmd_name, self.field.value.strip() or self.empty_value)


class _UserSelect(ui.UserSelect):
    def __init__(self, cmd_name, placeholder):
        super().__init__(placeholder=placeholder, min_values=1, max_values=1)
        self.cmd_name = cmd_name

    async def callback(self, interaction):
        await _dispatch(interaction, self.cmd_name, self.values[0].mention)


def _single_select_view(item):
    view = ui.View(timeout=180)
    view.add_item(item)
    return view


class _PrivacySelect(ui.Select):
    def __init__(self, chatlocked, invisible):
        chat = ("Open Chat", "unlockchat", "💬", "Everyone will be able to text in your chat") if chatlocked else (
            "Lock Chat", "lockchat", "💬", "Only trusted users will be able to text in your chat"
        )
        view = ("Visible", "visible", "👁️", "Everyone will be able to view your voice channel") if invisible else (
            "Invisible", "invisible", "🙈", "Only trusted users will be able to view your voice channel"
        )
        options = [discord.SelectOption(label=l, value=v, emoji=e, description=d) for l, v, e, d in (chat, view)]
        super().__init__(placeholder="Select a privacy option...", options=options)

    async def callback(self, interaction):
        await _dispatch(interaction, self.values[0])


class _RegionSelect(ui.Select):
    def __init__(self, regions):
        options = [
            discord.SelectOption(label="Automatic", value="automatic", description="Let Discord pick the best region")
        ]
        options += [discord.SelectOption(label=r["name"], value=r["id"]) for r in regions[:24]]
        super().__init__(placeholder="Select a voice region...", options=options)

    async def callback(self, interaction):
        await _dispatch(interaction, "region", self.values[0])


# Keys users pass to /buttoncolor - the part after "avc_dash:" in each button's custom_id.
BUTTON_KEYS = (
    "name", "limit", "privacy", "waitingroom", "kick",
    "block", "unblock", "transfer", "trust", "untrust", "invite", "region",
)


class DashboardView(ui.View):
    """Persistent (survives restarts) - registered once via client.add_view() in setup_hook."""

    # (label, emoji, custom_id, row, cmd_name, prompt, placeholder)
    _USER_TARGET_BUTTONS = [
        ("Kick", "📵", "avc_dash:kick", 0, "kick", "Choose who to kick:", "Choose a member to kick"),
        ("Block", "🚫", "avc_dash:block", 1, "block", "Choose who to kick and block:", "Choose a member to block"),
        ("Unblock", "✅", "avc_dash:unblock", 1, "unblock", "Choose who to unblock:", "Choose a member to unblock"),
        ("Transfer", "👑", "avc_dash:transfer", 1, "transfer", "Choose the new creator:", "Choose the new creator"),
        ("Trust", "🤝", "avc_dash:trust", 1, "trust", "Choose who to trust:", "Choose a member to trust"),
        ("Untrust", "✋", "avc_dash:untrust", 1, "untrust", "Choose who to untrust:", "Choose a member to untrust"),
        (
            "Invite",
            "💌",
            "avc_dash:invite",
            2,
            "channelinvite",
            "Choose who to invite:",
            "Choose a member to invite",
        ),
    ]

    def __init__(self, styles=None):
        super().__init__(timeout=None)
        for label, emoji, custom_id, row, cmd_name, prompt, placeholder in self._USER_TARGET_BUTTONS:
            self.add_item(self._make_user_target_button(label, emoji, custom_id, row, cmd_name, prompt, placeholder))
        for item in self.children:
            style = (styles or {}).get(item.custom_id.split(":", 1)[1])
            if style:
                item.style = discord.ButtonStyle[style]

    @staticmethod
    def _make_user_target_button(label, emoji, custom_id, row, cmd_name, prompt, placeholder):
        async def callback(interaction):
            await interaction.response.send_message(
                content=prompt,
                view=_single_select_view(_UserSelect(cmd_name, placeholder)),
                ephemeral=True,
            )

        button = ui.Button(label=label, emoji=emoji, custom_id=custom_id, row=row)
        button.callback = callback
        return button

    @ui.button(label="Name", emoji="🔤", custom_id="avc_dash:name", row=0)
    async def name_button(self, interaction, button):
        await interaction.response.send_modal(
            _PromptModal("name", "Choose a name for your voice channel", "Leave blank to reset the name", 100, "reset")
        )

    @ui.button(label="Limit", emoji="👪", custom_id="avc_dash:limit", row=0)
    async def limit_button(self, interaction, button):
        await interaction.response.send_modal(
            _PromptModal("limit", "User limit (0-99)", "Leave blank to limit to the current number of users", 2)
        )

    @ui.button(label="Privacy", emoji="🛡️", custom_id="avc_dash:privacy", row=0)
    async def privacy_button(self, interaction, button):
        sv = await _secondary_or_reply(interaction)
        if sv is None:
            return
        await interaction.response.send_message(
            content="Select a privacy option:",
            view=_single_select_view(_PrivacySelect(sv.get("chatlocked", False), sv.get("invisible", False))),
            ephemeral=True,
        )

    @ui.button(label="Waiting R.", emoji="🕓", custom_id="avc_dash:waitingroom", row=0)
    async def waiting_room_button(self, interaction, button):
        sv = await _secondary_or_reply(interaction)
        if sv is None:
            return
        await _dispatch(interaction, "public" if sv.get("priv") else "private")

    @ui.button(label="Region", emoji="🌍", custom_id="avc_dash:region", row=2)
    async def region_button(self, interaction, button):
        await interaction.response.defer(thinking=True, ephemeral=True)
        regions = await func.get_voice_regions(interaction.client)
        await interaction.followup.send(
            content="Select a voice region:", view=_single_select_view(_RegionSelect(regions)), ephemeral=True
        )
