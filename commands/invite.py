import cfg
import functions as func
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        ("Description:", "Get my invite link to invite me to a different server."),
    ]
]


async def execute(ctx, params):
    l = cfg.INVITE_LINK.replace("@@CID@@", str(ctx["client"].user.id))
    return await func.send_link_embed(ctx, "📫 Invite me to another server!", l)


command = Cmd(
    execute=execute,
    help_text=help_text,
)
