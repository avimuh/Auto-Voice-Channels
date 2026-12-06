import discord
import utils
import functions as func
from commands import _shared
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND> `USER`"),
        (
            "Description:",
            "Remove a previous `<PREFIX>block`, letting that user join and chat in your channel again.",
        ),
        ("Example:", "<PREFIX><COMMAND> pixaal"),
    ]
]


async def execute(ctx, params):
    params_str = " ".join(params).strip()
    guild = ctx["guild"]
    author = ctx["message"].author
    vc = ctx["voice_channel"]

    user = await utils.get_user_in_guild(params_str, guild)
    if not user:
        return False, _shared.NO_SUCH_MEMBER.format(params_str)

    try:
        await func.unblock_from_channel(guild, vc, user, author)
    except discord.errors.Forbidden:
        return False, _shared.NO_PERMS

    return True, "{} can now join and chat in the channel again.".format(func.esc_md(user.display_name))


command = Cmd(
    execute=execute,
    help_text=help_text,
    params_required=1,
    voice_required=True,
    creator_only=True,
)
