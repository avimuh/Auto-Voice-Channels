import discord
import functions as func
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>\n" "<PREFIX><COMMAND> `REGION`"),
        (
            "Description:",
            "Change the voice region of your channel, to help with lag. "
            "Run with no params to see the list of available regions.\n\n"
            "Use `<PREFIX><COMMAND> automatic` to let Discord pick the best region for everyone in the channel.",
        ),
        ("Examples:", "`<PREFIX><COMMAND>`\n" "`<PREFIX><COMMAND> us-east`\n" "`<PREFIX><COMMAND> automatic`"),
    ]
]

_AUTOMATIC_ALIASES = {"automatic", "auto", "none", "reset"}


async def execute(ctx, params):
    guild = ctx["guild"]
    settings = ctx["settings"]
    author = ctx["message"].author
    vc = ctx["voice_channel"]
    choice = " ".join(params).strip().lower()

    regions = await func.get_voice_regions(ctx["client"])

    if not choice:
        listing = "\n".join("`{}` - {}".format(r["id"], r["name"]) for r in regions)
        return True, (
            "**Available voice regions:**\n{}\n\n"
            "Use `{}region <REGION>` to set one, or `{}region automatic` to let Discord pick the best one."
            "".format(listing, ctx["print_prefix"], ctx["print_prefix"])
        )

    if choice in _AUTOMATIC_ALIASES:
        try:
            await vc.edit(rtc_region=None)
        except discord.errors.Forbidden:
            return False, "I don't have permission to edit this channel."
        return True, "Voice region reset to **Automatic**."

    region = next((r for r in regions if r["id"] == choice), None)
    if region is None:
        return False, "`{}` isn't a valid region. Run `{}region` with no params to see the list.".format(
            choice, ctx["print_prefix"]
        )

    try:
        await vc.edit(rtc_region=region["id"])
    except discord.errors.Forbidden:
        return False, "I don't have permission to edit this channel."

    await func.server_log(
        guild,
        '🌍 {} (`{}`) set the voice region of "**{}**" (`{}`) to {}'.format(
            func.user_hash(author), author.id, func.esc_md(vc.name), vc.id, region["name"]
        ),
        2,
        settings,
    )
    return True, "Voice region set to **{}**.".format(region["name"])


command = Cmd(
    execute=execute,
    help_text=help_text,
    voice_required=True,
    creator_only=True,
    trusted_ok=True,
)
