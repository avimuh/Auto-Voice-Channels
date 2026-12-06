import functions as func
from commands import _shared
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        ("Description:", "Undo `<PREFIX>lockchat`, letting everyone in the channel chat again."),
    ]
]


async def execute(ctx, params):
    return await _shared.toggle_secondary(
        ctx,
        "chatlocked",
        False,
        func.set_chat_locked,
        "Your channel's chat is already open to everyone.",
        "Your channel's chat is now open to everyone again.",
    )


command = Cmd(
    execute=execute,
    help_text=help_text,
    voice_required=True,
    creator_only=True,
    trusted_ok=True,
)
