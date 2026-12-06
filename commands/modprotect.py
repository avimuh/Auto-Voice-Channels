import utils
import functions as func
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>\n" "<PREFIX><COMMAND> `ROLE ID`"),
        (
            "Description:",
            "Protect a moderator role from `<PREFIX>kick`/`<PREFIX>block`, so channel creators can't kick or "
            "block members with that role. Run with no params to list currently protected roles. Running it "
            "again with the same role removes the protection.\n\n"
            "Restricted to users with the server's **Administrator** permission.\n\n"
            'Use "<PREFIX>listroles <USER>" to get a list of roles (and their IDs) that a user has.',
        ),
        (
            "Examples:",
            " ·  `<PREFIX><COMMAND> 615086491235909643`\n"
            "Toggles protection for the role with ID `615086491235909643`.\n\n"
            " ·  `<PREFIX><COMMAND>`\n"
            "Lists the currently protected roles.",
        ),
    ]
]


async def execute(ctx, params):
    guild = ctx["guild"]
    settings = ctx["settings"]
    author = ctx["message"].author
    param = " ".join(params).strip()

    protected = settings.get("protected_roles", [])

    if not param:
        if not protected:
            return True, "There are currently no protected roles."
        roles = [guild.get_role(rid) for rid in protected]
        roles_str = ", ".join(
            "**{}** (`{}`)".format(r.name, r.id) if r else "⚠ REMOVED ROLE" for r in roles
        )
        return True, "Protected roles: {}".format(roles_str)

    try:
        role = guild.get_role(int(param))
        if role is None:
            raise ValueError
    except ValueError:
        return False, (
            "`{}` is not a valid role ID. "
            "Use `{}listroles` to get a list of roles and their IDs.".format(param, ctx["print_prefix"])
        )

    adding = role.id not in protected
    if adding:
        protected.append(role.id)
        log_msg = "✋ {} (`{}`) protected the **{}** role from kick/block.".format(
            func.user_hash(author), author.id, role.name
        )
        reply = "Done! Members with the **{}** role can no longer be kicked or blocked.".format(role.name)
    else:
        protected.remove(role.id)
        log_msg = "✋ {} (`{}`) removed the **{}** role from kick/block protection.".format(
            func.user_hash(author), author.id, role.name
        )
        reply = "Done! Members with the **{}** role can now be kicked/blocked again.".format(role.name)
    settings["protected_roles"] = protected
    utils.set_serv_settings(guild, settings)
    await func.server_log(guild, log_msg, 2, settings)
    return True, reply


command = Cmd(
    execute=execute,
    help_text=help_text,
    administrator_required=True,
)
