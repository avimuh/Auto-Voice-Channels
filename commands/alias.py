import utils
from commands import _shared
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND> `GAME NAME` >> `ALIAS`"),
        (
            "Description:",
            "Change the displayed name for a certain game if, for example it's too long to fit in the channel sidebar.\n\n"
            "**Warning:** Aliases are case sensitive. Be sure to match the name of the game exactly, "
            "or it will not be replaced.\n\n"
            "Use `<PREFIX>aliases` to list all existing aliases, and `<PREFIX>removealias` to delete one.",
        ),
        ("Example:", "<PREFIX><COMMAND> The Elder Scrolls V: Skyrim >> Skyrim"),
    ]
]


async def execute(ctx, params):
    aliases = ctx["settings"]["aliases"]
    before, sep, after = " ".join(params).partition(">>")
    if not sep or not before.strip() or not after.strip():
        return False, (
            "Incorrect syntax for alias command. Should be: `{}alias [Actual game name] >> "
            "[New name]` (without square brackets).".format(ctx["print_prefix"])
        )

    gname = utils.strip_quotes(before)
    aname = utils.strip_quotes(after)
    if gname in aliases:
        oaname = aliases[gname]
        response = "'{}' already has an alias ('{}'), it will be replaced with '{}'.".format(gname, oaname, aname)
    else:
        response = "'{}' will now be shown as '{}'.".format(gname, aname)
    _shared.set_setting(ctx, "aliases", aliases | {gname: aname})
    return True, response


command = Cmd(
    execute=execute,
    help_text=help_text,
    params_required=1,
    admin_required=True,
    intents_required=("presences",),
)
