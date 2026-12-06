import utils
import functions as func
from commands.base import Cmd
from commands.dashboard import BUTTON_KEYS

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND> `BUTTON` `COLOR`"),
        (
            "Description:",
            "Change the color of one button on the voice channel dashboard (`<PREFIX>interface`). "
            "Buttons: name, limit, privacy, waitingroom, kick, block, unblock, transfer, trust, untrust, "
            "invite, region. Colors: blurple, grey, green, red, or reset. Re-post the dashboard to see "
            "the change.\n\n"
            "To limit a colored button to a role, `<PREFIX>restrict` the command it runs: `invite` runs "
            "`channelinvite`, `waitingroom` runs `private`/`public`, `privacy` runs "
            "`lockchat`/`unlockchat`/`visible`/`invisible`; every other button runs the command with the same name.",
        ),
        ("Example:", "<PREFIX><COMMAND> kick red"),
    ]
]

COLORS = {"blurple": "primary", "grey": "secondary", "green": "success", "red": "danger"}


async def execute(ctx, params):
    params = [p for p in params if p]  # Remove any empty params
    guild = ctx["guild"]
    settings = ctx["settings"]
    author = ctx["message"].author

    key = params[0].lower()
    if key not in BUTTON_KEYS:
        return False, "Unknown button `{}`. Choose one of: {}.".format(key, ", ".join(BUTTON_KEYS))

    color = params[1].lower()

    if color != "reset" and color not in COLORS:
        return False, "Unknown color `{}`. Choose blurple, grey, green, red or reset.".format(color)

    if color == "reset":
        settings.get("button_styles", {}).pop(key, None)
        log_msg = "🎨 {} (`{}`) reset the color of the **{}** dashboard button.".format(
            func.user_hash(author), author.id, key
        )
        reply = (
            "Done! The **{}** button is back to the default color. "
            "Re-post the dashboard with `{}interface` to see it.".format(key, ctx["print_prefix"])
        )
    else:
        settings.setdefault("button_styles", {})[key] = COLORS[color]
        log_msg = "🎨 {} (`{}`) set the **{}** dashboard button to {}.".format(
            func.user_hash(author), author.id, key, color
        )
        reply = (
            "Done! The **{}** button is now {}. Re-post the dashboard with `{}interface` to see it.".format(
                key, color, ctx["print_prefix"]
            )
        )

    utils.set_serv_settings(guild, settings)
    await func.server_log(guild, log_msg, 2, settings)
    return True, reply


command = Cmd(
    execute=execute,
    help_text=help_text,
    params_required=2,
    admin_required=True,
)
