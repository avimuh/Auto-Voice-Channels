import utils
import functions as func
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND> `COMMAND` `MESSAGE`\n" "<PREFIX><COMMAND> `COMMAND` none"),
        (
            "Description:",
            "Set a custom message shown to users who are blocked from a command by `<PREFIX>restrict`. "
            "Use `none` to go back to the default message.",
        ),
        (
            "Example:",
            "<PREFIX><COMMAND> name Only VIP members can rename channels - ask a mod!",
        ),
    ]
]


async def execute(ctx, params):
    params = [p for p in params if p]  # Remove any empty params
    guild = ctx["guild"]
    settings = ctx["settings"]
    author = ctx["message"].author

    from commands import commands, split_command

    cmd, params = split_command(params, min_rest=1)
    cmd = cmd.lower()

    if cmd not in commands:
        return False, (
            "`{}` is not a recognized command. Run '**{}help**' "
            "to get a list of commands".format(cmd, ctx["print_prefix"])
        )

    text = " ".join(params).strip()

    if text.lower() == "none":
        settings.get("restriction_replies", {}).pop(cmd, None)
        utils.set_serv_settings(guild, settings)
        await func.server_log(
            guild,
            "💬 {} (`{}`) reset the restriction reply for the `{}` command.".format(
                func.user_hash(author), author.id, cmd
            ),
            2,
            settings,
        )
        return True, "Done! `{}` uses the default restriction message again.".format(cmd)

    settings.setdefault("restriction_replies", {})[cmd] = text
    utils.set_serv_settings(guild, settings)
    await func.server_log(
        guild,
        "💬 {} (`{}`) set a custom restriction reply for the `{}` command.".format(
            func.user_hash(author), author.id, cmd
        ),
        2,
        settings,
    )
    return True, "Done! Users blocked from `{}` will now see:\n{}".format(cmd, text)


command = Cmd(
    execute=execute,
    help_text=help_text,
    params_required=2,
    admin_required=True,
)
