import discord
import utils
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        ("Description:", "Make your private channel public again, so anyone can join."),
    ]
]


async def execute(ctx, params):
    guild = ctx["guild"]
    settings = ctx["settings"]
    vc = ctx["voice_channel"]

    p, s = utils.find_secondary(settings, vc.id)
    sv = settings["auto_channels"][p]["secondaries"][s]
    if not sv.get("priv"):
        return False, (
            "Your channel is already public. "
            "Use `{}private` to make it private instead.".format(ctx["print_prefix"])
        )
    try:
        await vc.set_permissions(guild.default_role, view_channel=True, connect=True)
    except discord.errors.Forbidden:
        return False, (
            "I don't have permission to do that."
            "Please make sure I have the *Manage Roles* permission in this server and category."
        )
    settings["auto_channels"][p]["secondaries"][s]["priv"] = False
    jcid = settings["auto_channels"][p]["secondaries"][s].pop("jc", 0)
    utils.set_serv_settings(guild, settings)
    try:
        jc = guild.get_channel(jcid)
        if jc:
            await jc.delete()
    except discord.errors.Forbidden:
        return False, "You channel is now public, but I'm not allowed to delete your **⇩ Join** channel."
    return True, "Your channel is now public!"


command = Cmd(
    execute=execute,
    help_text=help_text,
    voice_required=True,
    creator_only=True,
    trusted_ok=True,
)
