import utils
import functions as func
from commands import _shared
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND> `@USER`"),
        (
            "Description:",
            "Trust a user in your channel, letting them use most creator commands on it "
            "(kick, waiting room, name, limit, invite...) as if they were a co-owner.\n\n"
            "Trusted users can still never block anyone, trust/untrust anyone, kick you, or "
            "transfer ownership. Use `<PREFIX>untrust` to revoke this.\n\n"
            "Trust also immediately lets them join, view and chat in your channel, "
            "regardless of any privacy settings.",
        ),
        ("Examples:", "```<PREFIX><COMMAND> @pixaal```"),
    ]
]


async def execute(ctx, params):
    name = " ".join(params).strip()
    author = ctx["message"].author

    user = utils.get_user_in_channel(name, ctx["voice_channel"])
    if not user:
        return False, 'Can\'t find any user in your channel with the name "{}".'.format(name)
    if user.id == ctx["creator_id"]:
        return False, "{} is already the creator of this channel.".format(func.esc_md(user.display_name))
    if user == author:
        return False, "You can't trust yourself :frowning:"

    return await _shared.set_trust(
        ctx,
        user,
        True,
        "{} is already trusted in this channel.".format(func.esc_md(user.display_name)),
        (
            "{} is now **trusted** in this channel and can use most creator commands on it."
            "".format(func.esc_md(user.display_name))
        ),
    )


command = Cmd(
    execute=execute,
    help_text=help_text,
    params_required=1,
    voice_required=True,
    creator_only=True,
)
