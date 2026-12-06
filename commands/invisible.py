import functions as func
from commands import _shared
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        (
            "Description:",
            "Hide your channel from everyone except **trusted** users (see `<PREFIX>trust`), so it doesn't show up "
            "in the channel list for anyone else.\n\n"
            "Unlike `<PREFIX>private`, this doesn't set up a waiting room - it just hides the channel.\n\n"
            "Use `<PREFIX>visible` to reveal it again.",
        ),
    ]
]


async def execute(ctx, params):
    return await _shared.toggle_secondary(
        ctx,
        "invisible",
        True,
        func.set_invisible,
        "Your channel is already invisible to everyone but trusted users.",
        "Your channel is now **invisible** to everyone but trusted users.",
    )


command = Cmd(
    execute=execute,
    help_text=help_text,
    voice_required=True,
    creator_only=True,
    trusted_ok=True,
)
