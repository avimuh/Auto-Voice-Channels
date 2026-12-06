from functions import log
from commands import _shared
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        (
            "Description:",
            "Turn me off in this server. You can still use all my commands, "
            "but I won't create any new voice channels for anyone.",
        ),
    ]
]


async def execute(ctx, params):
    if not ctx["settings"]["enabled"]:
        return False, "Already disabled. Use '{}enable' to turn on.".format(ctx["print_prefix"])
    log("Disabling", ctx["guild"])
    _shared.set_setting(ctx, "enabled", False)
    return True, "Disabling auto voice channels. Turn on again with '{}enable'.".format(ctx["print_prefix"])


command = Cmd(
    execute=execute,
    help_text=help_text,
    admin_required=True,
)
