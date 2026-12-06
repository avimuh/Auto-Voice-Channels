import utils
import functions as func
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        (
            "Description:",
            "A debugging command to get information about the channel you're in, such as the current bitrate, "
            "the games people in the channel are playing, and any custom bitrate settings for each user.",
        ),
    ]
]


async def execute(ctx, params):
    settings = ctx["settings"]
    asip = settings.get("asip", False)
    c = ctx["voice_channel"]

    p, _ = utils.find_secondary(settings, c.id)
    template = settings["auto_channels"][p].get("template", settings["channel_name_template"])

    r = "Current channel name: **{}**\n".format(func.esc_md(c.name))
    r += "Channel name template: **{}**\n\n".format(func.esc_md(template))

    r += "Bitrate: **{0:.2f}** kbps\n".format(c.bitrate / 1000)
    r += "Custom bitrates:"
    any_bitrates = False
    for m in c.members:
        if "custom_bitrates" not in settings:
            break
        if str(m.id) in settings["custom_bitrates"]:
            any_bitrates = True
            r += "\n:white_small_square: {}: **{}**".format(
                func.esc_md(m.display_name), settings["custom_bitrates"][str(m.id)]
            )
    if not any_bitrates:
        r += " **None**"
    r += "\n\n"

    if ctx["client"].intents.presences:
        r += "Game activity:"
        any_activity = False
        for m in c.members:
            if m.activity and m.activity.name and not m.bot:
                act = m.activity
                any_activity = True
                r += "\n:white_small_square: {}: **{}**".format(func.esc_md(m.display_name), func.esc_md(act.name))
                r += "\t"
                if hasattr(act, "state") and act.state:
                    r += " {}".format(func.esc_md(act.state))
                if hasattr(act, "details") and act.details:
                    r += " ({})".format(func.esc_md(act.details))
                if hasattr(act, "party") and act.party:
                    r += " \tParty: "
                    r += "" if "id" not in act.party else "`{}` ".format(act.party["id"])
                    r += "" if "size" not in act.party else ("/".join(str(v) for v in act.party["size"]))
        if not any_activity:
            r += " **None**"

        games = func.get_channel_games(c)
        for g in games:
            party = func.get_party_info(c, g, asip, default="None")
            if party:
                r += "\n\n**{}**\n".format(g)
                r += "Size: **{}**".format(party["size"])
                r += (
                    " *(includes {} user{} with no status)*\n".format(
                        party["sneakies"], "" if party["sneakies"] == 1 else "s"
                    )
                    if party["sneakies"]
                    else "\n"
                )
                r += "State: **{}**\n".format(party["state"])
                r += "Details: **{}**".format(party["details"])

        aliases = {g: settings["aliases"][g] for g in games if g in settings["aliases"]}
        if aliases:
            r += "\n\n"
            r += "Aliases for these games:"
            for g, a in aliases.items():
                r += "\n:white_small_square: {}: **{}**".format(func.esc_md(g), func.esc_md(a))
    else:
        r += "Game activity: unavailable, {}.".format(utils.missing_intent_text("presences"))

    return True, r


command = Cmd(
    execute=execute,
    help_text=help_text,
    voice_required=True,
)
