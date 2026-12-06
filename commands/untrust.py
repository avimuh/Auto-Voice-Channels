import utils
import functions as func
from commands import _shared
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND> `USER`"),
        ("Description:", "Revoke a previous `<PREFIX>trust`, removing their co-owner access to your channel."),
        ("Example:", "<PREFIX><COMMAND> pixaal"),
    ]
]


async def execute(ctx, params):
    params_str = " ".join(params).strip()

    user = await utils.get_user_in_guild(params_str, ctx["guild"])
    if not user:
        return False, _shared.NO_SUCH_MEMBER.format(params_str)

    return await _shared.set_trust(
        ctx,
        user,
        False,
        "{} isn't trusted in this channel.".format(func.esc_md(user.display_name)),
        "{} is no longer trusted in this channel.".format(func.esc_md(user.display_name)),
    )


command = Cmd(
    execute=execute,
    help_text=help_text,
    params_required=1,
    voice_required=True,
    creator_only=True,
)
