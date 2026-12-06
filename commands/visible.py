import functions as func
from commands import _shared
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        ("Description:", "Undo `<PREFIX>invisible`, letting everyone see the channel again."),
    ]
]


async def execute(ctx, params):
    return await _shared.toggle_secondary(
        ctx,
        "invisible",
        False,
        func.set_invisible,
        "Your channel is already visible to everyone.",
        "Your channel is now visible to everyone again.",
    )


command = Cmd(
    execute=execute,
    help_text=help_text,
    voice_required=True,
    creator_only=True,
    trusted_ok=True,
)
