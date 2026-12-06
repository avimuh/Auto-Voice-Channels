from commands import _shared
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        (
            "Description:",
            "Toggle whether I automatically post the voice channel dashboard (see `<PREFIX>interface`) in every "
            "new voice channel's own chat as soon as it's created.\n\n"
            "**OFF** by default.",
        ),
    ]
]


async def execute(ctx, params):
    if _shared.toggle_setting(ctx, "auto_interface"):
        return True, "OK, from now on I'll automatically post the dashboard in every new voice channel's chat."
    return True, "Automatic dashboard posting is now **OFF** :)"


command = Cmd(
    execute=execute,
    help_text=help_text,
    admin_required=True,
)
