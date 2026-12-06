import functions as func
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        ("Description:", "Link to my GitHub (https://github.com/gregzaal/Auto-Voice-Channels)"),
    ]
]


async def execute(ctx, params):
    return await func.send_link_embed(ctx, "💻 GitHub", "https://github.com/gregzaal/Auto-Voice-Channels")


command = Cmd(
    execute=execute,
    help_text=help_text,
)
