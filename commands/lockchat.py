import functions as func
from commands import _shared
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        (
            "Description:",
            "Restrict your channel's own text chat so only **trusted** users (see `<PREFIX>trust`) can send "
            "messages in it, instead of everyone currently in the channel.\n\n"
            "Use `<PREFIX>unlockchat` to open it back up to everyone.",
        ),
    ]
]


async def execute(ctx, params):
    return await _shared.toggle_secondary(
        ctx,
        "chatlocked",
        True,
        func.set_chat_locked,
        "Your channel's chat is already locked to trusted users only.",
        "Your channel's chat is now locked to **trusted** users only.",
    )


command = Cmd(
    execute=execute,
    help_text=help_text,
    voice_required=True,
    creator_only=True,
    trusted_ok=True,
)
