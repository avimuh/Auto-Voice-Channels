from functions import log
from commands import _shared
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        (
            "Description:",
            "Turn me on. If I'm not enabled, I won't create any new voice channels, rename, or delete them.",
        ),
    ]
]


async def execute(ctx, params):
    if ctx["settings"]["enabled"]:
        return False, "Already enabled. Use '{}disable' to turn off.".format(ctx["print_prefix"])
    log("Enabling", ctx["guild"])
    _shared.set_setting(ctx, "enabled", True)
    return True, "Enabling auto voice channels. Turn off with '{}disable'.".format(ctx["print_prefix"])


command = Cmd(
    execute=execute,
    help_text=help_text,
    admin_required=True,
)
