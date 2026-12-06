import discord
from commands.base import Cmd
from commands.dashboard import DashboardView

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        (
            "Description:",
            "Post a persistent voice channel dashboard in this channel - a set of buttons that are shortcuts to "
            "the most common commands (name, limit, privacy, kick, trust, invite, region...).\n\n"
            "Run this in a voice channel's own chat, or in any specific text channel you want to use as a shared "
            "control panel - anyone using it manages whichever voice channel they're currently in.",
        ),
    ]
]


async def execute(ctx, params):
    channel = ctx["channel"]
    embed = discord.Embed(
        title="Voice Channel Dashboard",
        description=(
            "Use the buttons below to manage the voice channel you're currently in.\n"
            "Run `{}help` for the full list of commands.".format(ctx["print_prefix"])
        ),
    )
    try:
        await channel.send(embed=embed, view=DashboardView(ctx["settings"].get("button_styles")))
    except discord.errors.Forbidden:
        return False, "I don't have permission to send messages in this channel."
    return True, "NO RESPONSE"


command = Cmd(
    execute=execute,
    help_text=help_text,
    admin_required=True,
)
