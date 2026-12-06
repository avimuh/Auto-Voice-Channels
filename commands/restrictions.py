from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>\n" "<PREFIX><COMMAND> `COMMAND`"),
        ("Description:", "Show any role retrictions set for all or a particular command using `<PREFIX>restrict`."),
        ("Examples:", "`<PREFIX><COMMAND>`\n" "`<PREFIX><COMMAND> name`\n" "`<PREFIX><COMMAND> lock`"),
    ]
]


async def execute(ctx, params):
    guild = ctx["guild"]
    settings = ctx["settings"]

    from commands import commands, split_command

    cmd, _ = split_command(params)

    if not settings.get("restrictions"):
        return True, "There are currently no restrictions for any commands."

    if cmd and cmd not in commands:
        return False, (
            "`{}` is not a recognized command. Run '**{}help**' "
            "to get a list of commands".format(cmd, ctx["print_prefix"])
        )

    restrictions = settings["restrictions"] if not cmd else {cmd: settings["restrictions"][cmd]} if cmd in settings["restrictions"] else {}

    if not restrictions:
        return True, "There are currently no restrictions for the `{}` command.".format(cmd)

    s = "**Restrictions:**"
    for r, rv in restrictions.items():
        roles = ", ".join(
            "{} (`{}`)".format(role.name, role.id) if role else "⚠ REMOVED ROLE" for role in map(guild.get_role, rv)
        )
        s += "\n`{}`: {}".format(r, roles)
    return True, s


command = Cmd(
    execute=execute,
    help_text=help_text,
    admin_required=True,
)
