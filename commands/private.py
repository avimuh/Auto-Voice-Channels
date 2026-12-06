import discord
import utils
import functions as func
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>"),
        (
            "Description:",
            "Make your voice channel private, preventing anyone from joining you or seeing what's happening inside "
            "(including the channel's chat). Members with the **Manage Channels** permission can still see it.\n\n"
            'Creates a "⇩ Join (username)" channel above yours so people can request to join you. '
            "When someone joins that channel, I'll send a message in your voice channel's own chat asking you to "
            "approve/deny/block their request.",
        ),
    ]
]


async def execute(ctx, params):
    guild = ctx["guild"]
    settings = ctx["settings"]
    author = ctx["message"].author
    vc = ctx["voice_channel"]

    p, s = utils.find_secondary(settings, vc.id)
    sv = settings["auto_channels"][p]["secondaries"][s]
    if sv.get("priv"):
        return False, (
            "Your channel is already private. "
            "Use `{}public` to make it public again.".format(ctx["print_prefix"])
        )
    overwrites = dict(vc.overwrites)
    ow = overwrites.get(author, discord.PermissionOverwrite())
    ow.update(view_channel=True, connect=True)
    overwrites[author] = ow
    ow = overwrites.get(guild.default_role, discord.PermissionOverwrite())
    ow.update(view_channel=False, connect=False)
    overwrites[guild.default_role] = ow
    for role in guild.roles:
        if role.permissions.manage_channels:
            ow = overwrites.get(role, discord.PermissionOverwrite())
            ow.update(view_channel=True)
            overwrites[role] = ow
    try:
        await vc.edit(overwrites=overwrites)
    except discord.errors.Forbidden:
        return False, (
            "I don't have permission to do that."
            "Please make sure I have the *Manage Roles* permission in this server and category."
        )
    settings["auto_channels"][p]["secondaries"][s]["priv"] = True
    settings["auto_channels"][p]["secondaries"][s]["msgs"] = vc.id

    # The join channel inherits the now-private overwrites, but everyone may connect - that's how they request.
    overwrites[guild.default_role].update(connect=True)
    try:
        jc = await guild.create_voice_channel(
            "⇩ Join {}".format(author.display_name), category=vc.category, overwrites=overwrites
        )
    except discord.errors.HTTPException as e:  # includes Forbidden
        utils.set_serv_settings(guild, settings)
        return False, (
            'Your channel is now private, but I couldn\'t create the "⇩ Join" channel for you ({}), '
            "so there's now no way for anyone to request to join you. "
            "Use `{}public` to make it public again.".format(e.text or type(e).__name__, ctx["print_prefix"])
        )
    settings["auto_channels"][p]["secondaries"][s]["jc"] = jc.id
    utils.set_serv_settings(guild, settings)
    try:
        async with func.position_lock(guild):
            await jc.move(category=vc.category, before=vc)
            func.patch_local_position(jc, before=vc)
    except discord.errors.HTTPException:
        pass  # Harmless, and it sometimes throws Forbidden for no reason. The channel still works where it landed.
    return True, (
        "Your channel is now private!\n"
        'A "**⇩ Join {}**" channel now sits above your one. '
        "When someone enters this channel to request to join you, "
        "I'll send a message in your voice channel's chat asking you to approve or deny their request.\n"
        "Use `{}public` to make it public again."
        "".format(func.esc_md(author.display_name), ctx["print_prefix"])
    )


command = Cmd(
    execute=execute,
    help_text=help_text,
    voice_required=True,
    creator_only=True,
    trusted_ok=True,
)
