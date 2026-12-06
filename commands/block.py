import discord
import utils
import functions as func
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "```<PREFIX><COMMAND> @USER```" "```<PREFIX><COMMAND> @USER\nREASON```"),
        (
            "Description:",
            "Kick a user from your channel and block them from joining or chatting in it again, until you "
            "`<PREFIX>unblock` them.\n\n"
            "Use `<PREFIX>kick` instead if you just want to disconnect them without blocking a rejoin.\n\n"
            "The person who initially created the channel cannot be blocked.",
        ),
        (
            "Examples:",
            "```<PREFIX><COMMAND> @pixaal```"
            "```<PREFIX><COMMAND> pixaal#1234\nSound board abuse```",
        ),
    ]
]


async def execute(ctx, params):
    params_str = " ".join(params).strip()
    guild = ctx["guild"]
    author = ctx["message"].author
    vc = ctx["voice_channel"]
    name, sep, reason = params_str.partition("\n")
    reason = reason if sep else None

    user = utils.get_user_in_channel(name, vc)
    if not user:
        return False, 'Can\'t find any user in your channel with the name "{}".'.format(name)
    if user.id == ctx["creator_id"]:
        return False, "You cannot block the creator of this channel."
    if user == author:
        return False, "Please don't block yourself :frowning:"
    protected = set(ctx["settings"].get("protected_roles", []))
    if protected and any(r.id in protected for r in user.roles):
        return False, "{} is a protected moderator and cannot be blocked.".format(func.esc_md(user.display_name))

    try:
        blocked = await func.block_from_channel(guild, vc, user, author)
    except discord.errors.Forbidden:
        return False, "I don't have permission to disconnect that user from voice."

    return True, (
        "{} was **kicked and blocked** from the channel{}.{}".format(
            func.esc_md(user.display_name),
            "" if blocked else ", but I couldn't restrict them from rejoining (missing **Manage Roles**)",
            " Reason: **{}**".format(func.esc_md(reason)) if reason else "",
        )
    )


command = Cmd(
    execute=execute,
    help_text=help_text,
    params_required=1,
    voice_required=True,
    creator_only=True,
)
