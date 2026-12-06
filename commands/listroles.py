import utils
from functions import echo
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>\n" "<PREFIX><COMMAND> `@USER`"),
        (
            "Description:",
            "List all of the roles (and their IDs) in the server, or all the roles that a particular user has.",
        ),
        ("Examples:", "<PREFIX><COMMAND>\n" "<PREFIX><COMMAND> @pixaal"),
    ]
]


async def execute(ctx, params):
    guild = ctx["guild"]
    username = utils.strip_quotes(" ".join(params))
    if username:
        # Show roles of particular user if param is provided
        user = await utils.get_user_in_guild(username, guild)
        if not user:
            return False, 'There is no user named "{}"'.format(username)
        roles = user.roles
    else:
        # If no param is provided, show all roles in server
        roles = guild.roles

    l = ["```{:^16}".format("ID") + " Creation Date    Name```"] + [
        "`{}`  `{}`  {}".format(r.id, r.created_at.strftime("%Y/%m/%d"), r.name)
        for r in sorted(roles, key=lambda x: x.created_at)
        if r.name != "@everyone"
    ]
    await echo("\n".join(l), ctx["channel"], ctx["message"].author)

    return True, "NO RESPONSE"


command = Cmd(
    execute=execute,
    help_text=help_text,
    admin_required=True,
)
