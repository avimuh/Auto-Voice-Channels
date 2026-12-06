"""Bodies shared by several command modules. Only what is genuinely duplicated - each helper lists its callers."""

import discord

import utils
import functions as func

NO_PERMS = "I don't have permission to update channel permissions."
NO_ALIASES = "You haven't set any aliases yet."
NOT_A_NUMBER = "`{}` is not a number."
NO_SUCH_MEMBER = 'Can\'t find any member of this server with the name "{}".'


def set_setting(ctx, key, value):
    """Write one guild setting and persist it. Returns the value that was written."""
    ctx["settings"][key] = value
    utils.set_serv_settings(ctx["guild"], ctx["settings"])
    return value


def toggle_setting(ctx, key):
    """Flip a boolean guild setting (absent counts as off) and persist it. Returns the new value."""
    return set_setting(ctx, key, not ctx["settings"].get(key, False))


def parse_number(params, cast=int):
    """Return (number, raw) for a command's numeric argument; number is None when raw doesn't parse."""
    raw = utils.strip_quotes(" ".join(params))
    try:
        return cast(raw), raw
    except ValueError:
        return None, raw


async def toggle_secondary(ctx, key, value, apply, already_msg, success_msg):
    """Set one flag on the caller's own channel - visible, invisible, lockchat, unlockchat.

    `apply` is the func.set_* coroutine that pushes the change to Discord, called as
    apply(guild, vc, value, author). `already_msg` is returned when the flag is already `value`.
    """
    guild = ctx["guild"]
    settings = ctx["settings"]
    vc = ctx["voice_channel"]

    p, s = utils.find_secondary(settings, vc.id)
    sv = settings["auto_channels"][p]["secondaries"][s]
    if bool(sv.get(key)) == value:
        return False, already_msg

    try:
        await apply(guild, vc, value, ctx["message"].author)
    except discord.errors.Forbidden:
        return False, NO_PERMS

    sv[key] = value
    utils.set_serv_settings(guild, settings)
    return True, success_msg


async def set_trust(ctx, user, trust, already_msg, success_msg):
    """Add/remove `user` from the trusted list of the caller's own channel - trust, untrust."""
    guild = ctx["guild"]
    settings = ctx["settings"]
    vc = ctx["voice_channel"]

    p, s = utils.find_secondary(settings, vc.id)
    trusted = settings["auto_channels"][p]["secondaries"][s].setdefault("trusted", [])
    if (user.id in trusted) == trust:
        return False, already_msg

    try:
        await (func.trust_user if trust else func.untrust_user)(guild, vc, user, ctx["message"].author)
    except discord.errors.Forbidden:
        return False, NO_PERMS

    if trust:
        trusted.append(user.id)
    else:
        trusted.remove(user.id)
    utils.set_serv_settings(guild, settings)
    return True, success_msg
