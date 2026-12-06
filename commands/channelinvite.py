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
            "Invite a user into your channel, tagging them and granting them permission to join, view and chat "
            "in it - useful if your channel is private, invisible or has a locked chat.\n\n"
            "This doesn't make them trusted (see `<PREFIX>trust` for that) - it just lets them in.",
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
    if user == author:
        return False, "You're already in your own channel :)"

    try:
        await func.invite_to_channel(guild, vc, user, author)
    except discord.errors.Forbidden:
        return False, _shared.NO_PERMS

    try:
        await vc.send("{} you've been invited to join this channel by {}!".format(user.mention, author.mention))
    except discord.errors.Forbidden:
        pass

    return True, "{} has been invited to your channel.".format(func.esc_md(user.display_name))


command = Cmd(
    execute=execute,
    help_text=help_text,
    params_required=1,
    voice_required=True,
    creator_only=True,
    trusted_ok=True,
)
