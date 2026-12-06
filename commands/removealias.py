from commands import _shared
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND> `GAME NAME`"),
        (
            "Description:",
            "Delete the alias for a particular game. You can specify either the original name, or the alias. \n\n"
            "If multiple games have the same alias, they will all be removed.",
        ),
        ("Examples:", "<PREFIX><COMMAND> The Elder Scrolls V: Skyrim" "<PREFIX><COMMAND> Skyrim"),
    ]
]


async def execute(ctx, params):
    alias = " ".join(params).strip()
    aliases = ctx["settings"]["aliases"]

    if not aliases:
        return True, _shared.NO_ALIASES

    keys = [k for k, v in aliases.items() if alias in (k, v)]
    if not keys:
        return False, (
            "There is no alias for the game `{}` - please be exact, this operation is case-sensitive. "
            "Use `{}aliases` to get a list of the aliases in this server.".format(alias, ctx["print_prefix"])
        )

    for k in keys:
        aliases.pop(k)
    _shared.set_setting(ctx, "aliases", aliases)
    return True, ("Removed {} alias{}".format(len(keys), "es" if len(keys) != 1 else ""))


command = Cmd(
    execute=execute,
    help_text=help_text,
    params_required=1,
    admin_required=True,
    intents_required=("presences",),
)
