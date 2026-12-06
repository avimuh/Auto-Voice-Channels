import functions as func
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        ("Description:", "Support the developers of this bot on Patreon (https://www.patreon.com/pixaal)"),
    ]
]


async def execute(ctx, params):
    return await func.send_link_embed(ctx, "💗 Support us on Patreon", "https://www.patreon.com/pixaal")


command = Cmd(
    execute=execute,
    help_text=help_text,
)
