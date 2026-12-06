import asyncio
import re
import traceback
from collections import Counter
from datetime import datetime, timezone
from functools import partial
from math import ceil
from random import choice, seed
from statistics import mean
from time import time

import cfg
import discord
import translate
import utils
from utils import log

_ROMAN = (
    (1000, "M"),
    (900, "CM"),
    (500, "D"),
    (400, "CD"),
    (100, "C"),
    (90, "XC"),
    (50, "L"),
    (40, "XL"),
    (10, "X"),
    (9, "IX"),
    (5, "V"),
    (4, "IV"),
    (1, "I"),
)


def to_roman(n):
    """Arabic -> roman for the "+#" name-template token. Channel indexes are small, so 0 gives "" and
    n > 3999 just repeats M."""
    out = ""
    for value, numeral in _ROMAN:
        count, n = divmod(n, value)
        out += numeral * count
    return out


# Hoisted out of rename_channel/check_primary_permissions: these never change per call.
_NATO = (
    "Alpha",
    "Bravo",
    "Charlie",
    "Delta",
    "Echo",
    "Foxtrot",
    "Golf",
    "Hotel",
    "India",
    "Juliett",
    "Kilo",
    "Lima",
    "Mike",
    "November",
    "Oscar",
    "Papa",
    "Quebec",
    "Romeo",
    "Sierra",
    "Tango",
    "Uniform",
    "Victor",
    "Whiskey",
    "X Ray",
    "Yankee",
    "Zulu",
)

_RANDOM_WORDS_RE = re.compile(r"\[\[(.*?)\]\]")

_REQUIRED_PERMS = discord.Permissions(
    manage_channels=True, read_messages=True, send_messages=True, move_members=True
)

# Name-template case/style ops, e.g. ""bold+2w:some name"".
_CASE_OPS = {
    "caps": str.upper,
    "upper": str.upper,
    "lower": str.lower,
    "title": utils.capitalize,
    "swap": str.swapcase,
    "rand": utils.random_case,
    "acro": utils.acronym,
    "remshort": utils.remove_short_words,
    "spaces": utils.full_strip,
    "uwu": translate.uwu,
    "scaps": translate.small_caps,
} | {name: partial(translate.mathematical_unicode, mode) for name, mode in translate.STYLES.items()}


def position_lock(guild):
    # ponytail: per-guild lock only, not per-category - a guild's few categories moving
    # concurrently is rare enough that splitting the lock further isn't worth the bookkeeping.
    return cfg.POSITION_LOCKS.setdefault(guild.id, asyncio.Lock())


def patch_local_position(channel, before=None, after=None):
    # ponytail: channel.move()'s bulk position write only lands in the local cache once the gateway
    # echoes it back, which can lag behind the very next move() on this guild even under position_lock
    # (the lock's "await" resolves at the HTTP ack, not the echo). Patch a same-ballpark float position
    # in locally right away so the next snapshot read (still holding the lock) reflects correct relative
    # order immediately; the next move() or the real gateway echo overwrites this with a clean integer.
    channel.position = (before.position - 0.5) if before is not None else (after.position + 0.5)


def lock_channel_request(channel, offset=0):
    cfg.CURRENT_REQUESTS[channel.id] = time() + offset
    # print("Locking", channel.id, cfg.CURRENT_REQUESTS)


def channel_is_requested(channel):
    # print("Checking", channel.id, cfg.CURRENT_REQUESTS)
    # discord.py 2.x: created_at is timezone-AWARE (UTC). Comparing it to the
    # naive datetime.utcnow() skews channel_age by the server's UTC offset, which
    # made channel_is_requested() return True for hours and silently block all
    # deletions. Use an aware-UTC "now" so both sides are correct everywhere.
    channel_age = datetime.now(timezone.utc).timestamp() - channel.created_at.timestamp()
    if channel_age < 5:
        return True
    if channel.id in cfg.CURRENT_REQUESTS:
        if time() - cfg.CURRENT_REQUESTS[channel.id] < 5:
            return True
    return False


def unlock_channel_request(channel):
    cfg.CURRENT_REQUESTS.pop(channel.id, None)
    # print("Unlocking", channel.id, cfg.CURRENT_REQUESTS)


def lock_user_request(user, offset=0):
    cfg.USER_REQUESTS[user.id] = time() + offset


def user_request_is_locked(user):
    return time() - cfg.USER_REQUESTS.get(user.id, 0) < 2


def detect_abuse(user):
    if user.id in cfg.USER_REQUESTS:
        v = cfg.USER_ABUSE_EVENTS.get(user.id, 0) + 1
        cfg.USER_ABUSE_EVENTS[user.id] = v
        return v
    return False


def esc_md(text):
    return discord.utils.escape_markdown(text)


def user_hash(user):
    return esc_md(user.name) + "#" + user.discriminator


async def kick_from_channel(guild, voice_channel, offender, initiator):
    """Disconnect `offender` from `voice_channel`. Does not restrict them from
    rejoining - see block_from_channel/unblock_from_channel for that.

    Shared by the immediate owner/admin kick path and the vote-resolved kick path
    (commands/kick.py:VotekickView). Raises whatever `move_to` raises
    (e.g. discord.errors.Forbidden) if the disconnect fails - callers decide how
    to report that.
    """
    await offender.move_to(None)
    await server_log(
        guild,
        "👢 {} (`{}`) has been **kicked** from {}'s channel.".format(user_hash(offender), offender.id, initiator),
        1,
        utils.get_serv_settings(guild),
    )


async def block_from_channel(guild, voice_channel, offender, initiator):
    """Kick `offender` from `voice_channel` (if currently in it) and deny them
    connect/chat permissions so they can't rejoin or type until unblocked.

    Raises whatever `move_to` raises if the disconnect fails. Returns True if the
    permission restriction also succeeded, False if we lack Manage Roles for it.
    """
    if offender in voice_channel.members:
        await offender.move_to(None)

    blocked = True
    try:
        await voice_channel.set_permissions(offender, connect=False, send_messages=False)
    except discord.errors.Forbidden:
        blocked = False

    await server_log(
        guild,
        "🚫 {} (`{}`) has been **blocked** from {}'s channel.".format(user_hash(offender), offender.id, initiator),
        1,
        utils.get_serv_settings(guild),
    )
    return blocked


async def unblock_from_channel(guild, voice_channel, offender, initiator):
    """Remove a previous block, restoring normal connect/chat permissions for
    `offender` in `voice_channel`. Raises discord.errors.Forbidden if we lack
    Manage Roles to change permissions."""
    await voice_channel.set_permissions(offender, connect=None, send_messages=None)
    await server_log(
        guild,
        "✅ {} (`{}`) has been **unblocked** from {}'s channel.".format(user_hash(offender), offender.id, initiator),
        1,
        utils.get_serv_settings(guild),
    )


async def _grant_channel_access(guild, voice_channel, target, initiator, verb, preposition, emoji):
    """Grant `target` full view/connect/chat access to `voice_channel`. Raises
    discord.errors.Forbidden if we lack Manage Roles."""
    await voice_channel.set_permissions(target, view_channel=True, connect=True, send_messages=True)
    await server_log(
        guild,
        "{} {} (`{}`) has been **{}** {} {}'s channel.".format(
            emoji, user_hash(target), target.id, verb, preposition, initiator
        ),
        2,
        utils.get_serv_settings(guild),
    )


async def trust_user(guild, voice_channel, target, initiator):
    """Grant `target` full access (view/connect/chat) to `voice_channel`, bypassing
    whatever privacy restrictions (waiting room, invisible, locked chat) are active.
    Raises discord.errors.Forbidden if we lack Manage Roles."""
    await _grant_channel_access(guild, voice_channel, target, initiator, "trusted", "in", "🤝")


async def untrust_user(guild, voice_channel, target, initiator):
    """Undo trust_user: clear the explicit overwrite, falling back to whatever
    @everyone currently allows. Raises discord.errors.Forbidden if we lack Manage Roles."""
    await voice_channel.set_permissions(target, view_channel=None, connect=None, send_messages=None)
    await server_log(
        guild,
        "✋ {} (`{}`) has been **untrusted** in {}'s channel.".format(user_hash(target), target.id, initiator),
        2,
        utils.get_serv_settings(guild),
    )


async def invite_to_channel(guild, voice_channel, target, initiator):
    """Grant `target` view/connect/chat access to `voice_channel` (does not make them
    trusted - just lets them in). Raises discord.errors.Forbidden if we lack Manage Roles."""
    await _grant_channel_access(guild, voice_channel, target, initiator, "invited", "to", "💌")


async def set_chat_locked(guild, voice_channel, locked, initiator):
    """Restrict (or restore) @everyone's ability to chat in `voice_channel`'s own text
    chat. Trusted users keep their individual send_messages=True overwrite either way.
    Raises discord.errors.Forbidden if we lack Manage Roles."""
    await voice_channel.set_permissions(guild.default_role, send_messages=False if locked else None)
    await server_log(
        guild,
        "💬 {} (`{}`) {} {}'s channel's chat.".format(
            user_hash(initiator), initiator.id, "locked" if locked else "unlocked", initiator
        ),
        2,
        utils.get_serv_settings(guild),
    )


async def set_invisible(guild, voice_channel, invisible, initiator):
    """Hide (or reveal) `voice_channel` from @everyone. Trusted users keep their
    individual view_channel=True overwrite either way. Raises discord.errors.Forbidden
    if we lack Manage Roles."""
    await voice_channel.set_permissions(guild.default_role, view_channel=False if invisible else None)
    await server_log(
        guild,
        "🙈 {} (`{}`) made {}'s channel {}.".format(
            user_hash(initiator), initiator.id, initiator, "invisible" if invisible else "visible"
        ),
        2,
        utils.get_serv_settings(guild),
    )


_VOICE_REGIONS_CACHE = {"regions": None, "fetched_at": 0}
_VOICE_REGIONS_TTL = 3600  # Discord's region list barely changes; refetching every call is wasteful.


async def get_voice_regions(client):
    """Return the list of {"id", "name"} voice regions usable for VoiceChannel.edit(rtc_region=...),
    excluding deprecated ones. discord.py has no wrapper for GET /voice/regions, so this calls the
    bot's own HTTP client directly (reuses its existing auth/rate-limit handling)."""
    if time() - _VOICE_REGIONS_CACHE["fetched_at"] < _VOICE_REGIONS_TTL and _VOICE_REGIONS_CACHE["regions"]:
        return _VOICE_REGIONS_CACHE["regions"]
    raw = await client.http.request(discord.http.Route("GET", "/voice/regions"))
    regions = [{"id": r["id"], "name": r["name"]} for r in raw if not r.get("deprecated")]
    _VOICE_REGIONS_CACHE["regions"] = regions
    _VOICE_REGIONS_CACHE["fetched_at"] = time()
    return regions


def check_primary_permissions(channel, me):
    return channel.permissions_for(me) >= _REQUIRED_PERMS and (
        not channel.category or channel.category.permissions_for(me) >= _REQUIRED_PERMS
    )


def set_template(guild, chid, template):
    settings = utils.get_serv_settings(guild)
    p, _ = utils.find_secondary(settings, chid)
    settings["auto_channels"][p]["template"] = template
    utils.set_serv_settings(guild, settings)


async def set_default_limit(guild, c, limit):
    chid = c.id
    await c.edit(user_limit=limit)
    settings = utils.get_serv_settings(guild)
    p, sid = utils.find_secondary(settings, chid)
    if sid is not None:
        settings["auto_channels"][p]["limit"] = limit
        utils.set_serv_settings(guild, settings)
        pc = guild.get_channel(int(p))
        if pc.user_limit:
            await pc.edit(user_limit=0)


def toggle_position(guild, chid):
    settings = utils.get_serv_settings(guild)
    p, _ = utils.find_secondary(settings, chid)
    above = not settings["auto_channels"][p].get("above", True)
    settings["auto_channels"][p]["above"] = above
    utils.set_serv_settings(guild, settings)
    return "above" if above else "below"


def get_channel_games(channel):
    settings = utils.get_serv_settings(channel.guild)
    general = [settings.get("general", "General")]
    games = Counter(
        act.name
        for m in sorted(channel.members, key=lambda x: x.display_name.lower())
        if not m.bot
        for act in m.activities
        if act.type == discord.ActivityType.playing and act.name != "Custom Status"
    )
    if not games:
        return general

    most_players = games.most_common(1)[0][1]
    gnames = [g for g, players in games.most_common() if players == most_players]
    if len(gnames) > 2:
        # More than 2 games with the same number of players
        return general
    return gnames


_STD_ALIASES = {
    "League of Legends": "LoL",
    "Counter-Strike: Global Offensive": "CS:GO",
    "Team Fortress 2": "TF2",
    "Grand Theft Auto V": "GTAV",
    "PLAYERUNKNOWN'S BATTLEGROUNDS": "PUBG",
    "MONSTER HUNTER: WORLD": "MH:W",
    "The Elder Scrolls V: Skyrim": "Skyrim",
    "The Elder Scrolls V: Skyrim Special Edition": "Skyrim",
    "The Elder Scrolls Online": "ESO",
    "Tom Clancy's Rainbow Six Siege": "Rainbow Six Siege",
    "FINAL FANTASY XIV": "FFXIV",
    "FINAL FANTASY XIV Online": "FFXIV",
    "Warhammer End Times Vermintide": "Vermintide 1",
    "Warhammer: Vermintide 2": "Vermintide 2",
    "World of Warcraft Classic": "WoW Classic",
    "World of Warcraft": "WoW",
    "Call of Dutyː Modern Warfare": "CoDːMW",
    "Call of Duty®️ː Modern Warfare®️": "CoDːMW",
}


def get_alias(g, settings):
    return settings["aliases"].get(g, _STD_ALIASES.get(g, g))


def get_game_name(channel, games):
    settings = utils.get_serv_settings(channel.guild)
    general = [settings.get("general", "General")]

    if games == general:
        return games[0]

    return ", ".join(dict.fromkeys(get_alias(g, settings) for g in games))


def get_party_info(channel, game, asip, default=""):
    settings = utils.get_serv_settings(channel.guild)
    parties = Counter()
    states = {}
    details = {}
    num_playing = {}
    sizes = {}
    sneakies = 0
    for m in channel.members:
        act = m.activity
        act_name = get_alias(act.name, settings) if act else None
        if act and act_name == game:
            pid = -1
            if hasattr(act, "party") and act.party:
                if "id" in act.party:
                    pid = act.party["id"]
            if pid == -1:
                # No party ID is given, so we make our own based on other info
                pid = act_name
                if hasattr(act, "party") and act.party:
                    if "size" in act.party:
                        pid += "/".join(str(v) for v in act.party["size"])
                if hasattr(act, "state") and act.state:
                    pid += act.state
                if hasattr(act, "details") and act.details:
                    pid += act.details

            if hasattr(act, "state") and act.state:
                states[pid] = act.state
            if hasattr(act, "details") and act.details:
                details[pid] = act.details
            if hasattr(act, "party") and act.party:
                if "size" in act.party:
                    num_playing[pid] = str(act.party["size"][0])
                    try:
                        sizes[pid] = str(act.party["size"][1])
                    except IndexError:
                        sizes[pid] = "0"

            parties[pid] += 1
        elif not act and asip:
            sneakies += 1

    pid, players = parties.most_common(1)[0] if parties else (None, 0)
    info = {
        "state": default,
        "details": default,
        "rich": False,
        "sneakies": "0",
        "num_playing": "0",
        "size": "0",
    }
    if pid is not None:
        info["state"] = states.get(pid, default)
        info["details"] = details.get(pid, default)
        info["rich"] = pid in states or pid in details
        info["sneakies"] = sneakies
        if pid in num_playing:
            info["num_playing"] = num_playing[pid]
        else:
            info["num_playing"] = str(players + sneakies)
        if pid in sizes:
            info["size"] = sizes[pid]
        elif channel.user_limit:
            info["size"] = str(channel.user_limit)
    return info


async def update_bitrate(channel, settings, user_left=None, reset=False):
    if "custom_bitrates" not in settings:
        return False

    custom_bitrates = []
    for m in channel.members:
        if str(m.id) in settings["custom_bitrates"]:
            custom_bitrates.append(settings["custom_bitrates"][str(m.id)])

    if not custom_bitrates:
        if reset or (user_left and str(user_left.id) in settings["custom_bitrates"]):
            p = channel.guild.get_channel(utils.find_secondary(settings, channel.id)[0])
            bitrate = p.bitrate
        else:
            return False
    else:
        bitrate = min(channel.guild.bitrate_limit, mean(custom_bitrates) * 1000)

    if bitrate == channel.bitrate:
        return False

    await channel.edit(bitrate=bitrate)
    return bitrate


async def update_text_channel_role(guild, member, channel, mode):
    if mode == "leave" and len(channel.members) <= 0:
        return  # Last person leaving, channel will be deleted, no need to update roles

    settings = utils.get_serv_settings(guild)
    p, s = utils.find_secondary(settings, channel.id)
    if s is None:
        return
    sv = settings["auto_channels"][p]["secondaries"][s]
    if "tcr" in sv:
        r = guild.get_role(sv["tcr"])
        if r:
            if mode == "join":
                await member.add_roles(r)
            elif mode == "leave":
                try:
                    await member.remove_roles(r)
                except discord.errors.NotFound:
                    pass  # It's possible someone joins too quick and the role doesn't exist yet?

            # Ensure existing members have the role in case they joined too quickly
            members = [m for m in channel.members if m != member]
            for m in members:
                if r not in m.roles:
                    await m.add_roles(r)


async def dm_user(user, msg, embed=None, error=True):
    if user is None:
        log("Failed to DM unknown user.")
        return

    if error:
        # Don't repeat the same complaint at someone; the sweep loop forgets users after 15s.
        if user.id in cfg.DM_ERROR_MESSAGES:
            return
        cfg.DM_ERROR_MESSAGES[user.id] = time()
    try:
        await user.send(content=msg, embed=embed)
    except discord.errors.Forbidden:
        log("Forbidden to DM user {}".format(user.id))


async def send_link_embed(ctx, title, url):
    """Send a title+url as an embed, falling back to plain text if we can't embed. Used by
    simple link commands (source, invite, patreon)."""
    channel = ctx["channel"]
    if channel.permissions_for(ctx["guild"].me).embed_links:
        try:
            await channel.send(embed=discord.Embed(description="**[{}]({})**".format(title, url)))
        except discord.errors.Forbidden:
            log("Forbidden to echo", channel.guild)
            await dm_user(
                ctx["message"].author,
                "I don't have permission to send messages in the "
                "`#{}` channel of **{}**.".format(channel.name, channel.guild.name),
            )
            return False, "NO RESPONSE"
        return True, "NO RESPONSE"
    return True, "{}\n<{}>".format(title, url)


async def echo(msg, channel, user=None):
    max_chars = 1950  # Discord has a character limit of 2000 per message. Use 1950 to be safe.
    msg = str(msg)
    chunks = list(utils.chunks(msg, max_chars))

    for c in chunks:
        try:
            await channel.send(c)
        except discord.errors.Forbidden:
            log("Forbidden to echo", channel.guild)
            if user:
                await dm_user(
                    user,
                    "I don't have permission to send messages in the "
                    "`#{}` channel of **{}**.".format(channel.name, channel.guild.name),
                )
            return False
        except Exception:
            log("Failed to echo", channel.guild)
            print(traceback.format_exc())
            return False
    return True


async def blind_echo(msg, guild):
    settings = utils.get_serv_settings(guild)
    msg_channel = None
    last_message = None
    if "last_channel" in settings:
        msg_channel = guild.get_channel(settings["last_channel"])
        if msg_channel:
            last_message = msg_channel.last_message
    if not msg_channel:
        server_contact = await utils.get_or_fetch_member(guild, settings["server_contact"])
        if server_contact is not None:
            msg_channel = await server_contact.create_dm()
            history = [m async for m in msg_channel.history(limit=1)]
            last_message = history[0] if history else None
    if msg_channel:
        if last_message and last_message.id in cfg.ERROR_MESSAGES:
            # Don't spam multiple error messages in a row
            return
        try:
            m = await msg_channel.send(msg)
        except discord.errors.HTTPException:
            settings["last_channel"] = 0  # Don't try use this channel in future
            utils.set_serv_settings(guild, settings)
            return
        cfg.ERROR_MESSAGES[m.id] = time()


async def admin_log(msg, client, important=False):
    admin = client.get_user(cfg.CONFIG["admin_id"])
    if admin is None:
        # discord.py 2.x: get_user() only hits the cache and returns None on a
        # miss (common at startup with chunk_guilds_at_startup=False). Fall back
        # to an API fetch so the admin is always resolvable.
        admin = await client.fetch_user(cfg.CONFIG["admin_id"])
    mention = admin.mention
    if important and len(msg + "\n" + mention) <= 2000:
        msg = msg + "\n" + mention

    target = client.get_channel(cfg.CONFIG["admin_channel"]) if "admin_channel" in cfg.CONFIG else admin
    await target.send(msg)


async def log_timings(client, highlight):
    text = ""
    if highlight is not None:
        text = "**{0}** took {1:.2f}s".format(highlight, cfg.TIMINGS[highlight])
    log(text.replace("**", ""))
    text += "\n" + utils.format_timings()
    await admin_log(text, client)


async def server_log(guild, msg, msg_level, settings=None):
    if settings is None:
        settings = utils.get_serv_settings(guild)
    if "logging" not in settings or settings["logging"] is False:
        return

    log_level = settings["log_level"]
    if msg_level > log_level:
        return

    try:
        channel = guild.get_channel(settings["logging"])
    except (discord.errors.NotFound, discord.errors.Forbidden, AttributeError):
        # Channel no longer exists, or we can't get it, either way we can't log anything.
        return

    try:
        msg = msg.replace("➕", "＋")  # Make the default plus sign more visible
        await channel.send(msg)
    except discord.errors.Forbidden:
        log("Forbidden to log", guild)
    except Exception:
        log("Failed to log", guild)
        print(traceback.format_exc())

    return


async def react(message, r):
    try:
        await message.add_reaction(r)
    except discord.errors.Forbidden:
        return False
    except discord.errors.NotFound:
        return False
    return True


async def custom_name(guild, c, u, n):
    settings = utils.get_serv_settings(guild)
    p, s = utils.find_secondary(settings, c.id)
    if n.lower() == "reset":
        del settings["auto_channels"][p]["secondaries"][s]["name"]
    else:
        if settings.get("uniquenames"):
            if any(
                t_sv.get("name") == n
                for t_pv in settings["auto_channels"].values()
                for t_s, t_sv in t_pv["secondaries"].items()
                if t_s != c.id
            ):
                return False, "That name is already used by another channel, please pick another."
        settings["auto_channels"][p]["secondaries"][s]["name"] = n
    utils.set_serv_settings(guild, settings)
    await rename_now(guild, p, c)
    await server_log(
        guild,
        ':regional_indicator_n: {} (`{}`) changed the channel (`{}`) name to "{}"'.format(
            user_hash(u), u.id, c.id, esc_md(n)
        ),
        2,
        settings,
    )
    return True, None


async def rename_now(guild, primary_id, channel):
    """Immediately re-render one secondary channel's name.

    The periodic main_loop reconciliation (auto-voice-channels.py:check_rename)
    only runs every 5-10 minutes, so without this, a settings change like a custom
    name override wouldn't visibly take effect until the next tick. Mirrors
    check_rename's per-primary templates/index computation for just one channel.
    """
    settings = utils.get_serv_settings(guild)
    pv = settings["auto_channels"].get(primary_id)
    if pv is None:
        return
    templates = {}
    secondaries = []
    for sid, sv in pv["secondaries"].items():
        sc = guild.get_channel(sid)
        if sc is not None:
            secondaries.append(sc)
            if "template" in pv:
                templates[sc.id] = pv["template"]
            if "name" in sv:
                templates[sc.id] = sv["name"]
    secondaries.sort(key=lambda x: discord.utils.snowflake_time(x.id))
    for i, sc in enumerate(secondaries):
        if sc.id == channel.id:
            await rename_channel(guild=guild, channel=sc, settings=settings, templates=templates, i=i)
            return


async def set_creator(guild, cid, creator):
    settings = utils.get_serv_settings(guild)
    p, s = utils.find_secondary(settings, cid)
    if s is not None:
        sv = settings["auto_channels"][p]["secondaries"][s]
        sv["creator"] = creator.id
        try:
            jc = guild.get_channel(sv["jc"])
            await jc.edit(name="⇩ Join {}".format(creator.display_name))
        except (KeyError, AttributeError):
            pass
    utils.set_serv_settings(guild, settings)
    return True


async def rename_channel(guild, channel, settings, templates=None, i=-1, ignore_lock=False):
    if not settings:
        settings = utils.get_serv_settings(guild)
    if ignore_lock and not channel.members:
        # Sometimes channel.members doesn't update immediately after moving user into it.
        await asyncio.sleep(1)
        channel = guild.get_channel(channel.id)
    templates = templates or {}
    if channel.members and (ignore_lock or not channel_is_requested(channel)):
        if channel.id in templates:
            cname = templates[channel.id]
        else:
            cname = settings["channel_name_template"]

        has_expression = "{{" in cname and "}}" in cname and cname.count("{{") == cname.count("}}")

        cname = cname.replace("@@num_players@@", "@@num_playing@@")  # Common mistake

        if "@@game_name@@" in cname or "@@party_" in cname or "@@num_playing@@" in cname or has_expression:
            games = get_channel_games(channel)
            gname = get_game_name(channel, games)

        if "@@party_" in cname or "@@num_playing@@" in cname or has_expression:
            party = get_party_info(channel, gname, settings.get("asip", False))

        if (
            "@@creator@@" in cname
            or ("general" in settings and "@@creator@@" in settings["general"])
            or "@@num_others@@" in cname
            or "@@stream_name@@" in cname
            or has_expression
        ):
            creator = None
            creator_name = "Unknown"
            creator_id = utils.get_creator_id(settings, channel)
            if creator_id:
                creator = discord.utils.get(channel.members, id=creator_id)
                if creator is not None:
                    creator_name = utils.get_display_name(settings, creator)
                else:  # Creator not in channel anymore, use top member
                    members = [m for m in channel.members if not m.bot]
                    if members:
                        creator = sorted(members, key=lambda x: x.display_name.lower())[0]
                        await set_creator(guild, channel.id, creator)
                        creator_name = utils.get_display_name(settings, creator)
                        creator_id = creator.id
                    else:
                        # Only time we can get here is if a bot is the last one in the channel,
                        # meaning it'll be deleted very soon and we can skip renaming it.
                        return

        i_str = str(i + 1)
        if i == -1:
            i_str = "?"
        cname = cname.replace("##", "#" + i_str)
        cname = cname.replace("+#", to_roman(i + 1))
        for x in range(5):
            cname = cname.replace("${}#".format("0" * x), i_str.zfill(x + 1))

        # [[a/b]] picks per channel, [[a\b]] re-picks every 3 minutes. Left to right; a group with
        # neither separator stops the substitution, as it always has.
        random_set = 0
        while (rm := _RANDOM_WORDS_RE.search(cname)) and ("/" in rm[1] or "\\" in rm[1]):
            sep = "\\" if "\\" in rm[1] else "/"
            seed((int(time() // 180) if sep == "\\" else 0) + channel.id + random_set)
            cname = cname[: rm.start()] + choice(rm[1].split(sep)) + cname[rm.end() :]
            random_set += 1

        if "@@nato@@" in cname:
            if i < len(_NATO):
                nato = _NATO[i]
            else:
                nato = _NATO[i % len(_NATO)] + " " + str(ceil((i + 1) / len(_NATO)))
            cname = cname.replace("@@nato@@", nato)

        if "@@num@@" in cname:
            members = [m for m in channel.members if not m.bot]
            cname = cname.replace("@@num@@", str(len(members)))

        if "@@num_playing@@" in cname:
            cname = cname.replace("@@num_playing@@", party["num_playing"])

        if "@@party_size@@" in cname:
            cname = cname.replace("@@party_size@@", party["size"])

        if "@@party_state@@" in cname:
            cname = cname.replace("@@party_state@@", party["state"])

        if "@@party_details@@" in cname:
            cname = cname.replace("@@party_details@@", party["details"])

        others = -1
        if "@@num_others@@" in cname:
            others = len([m for m in channel.members if (not m.bot and m.id != creator_id)])
            cname = cname.replace("@@num_others@@", str(others))

        while (
            "<<" in cname
            and ">>" in cname
            and ("/" in cname.split("<<", 1)[1].split(">>", 1)[0] or "\\" in cname.split("<<", 1)[1].split(">>", 1)[0])
        ):
            b, m = cname.split("<<", 1)
            m, e = m.split(">>", 1)
            c = None
            if m.count("/") == 1:
                c = "/"
                n = len([m for m in channel.members if not m.bot])
            elif m.count("\\") == 1:
                c = "\\"
                if others == -1:
                    n = len(
                        [m for m in channel.members if (not m.bot and m.id != utils.get_creator_id(settings, channel))]
                    )
                else:
                    n = others
            if c is not None:
                s, p = m.split(c, 1)
                if n == 1:
                    m = s
                else:
                    m = p
            cname = b + m + e

        if "@@bitrate@@" in cname:
            cname = cname.replace("@@bitrate@@", "{}kbps".format(round(channel.bitrate / 1000)))

        while "{{" in cname and "}}" in cname and cname.count("{{") == cname.count("}}"):
            m, e = cname.split("}}", 1)
            sections = m.split("{{")
            b = "{{".join(sections[:-1])
            m = sections[-1]

            m = utils.eval_expression(m, creator, party, gname)
            cname = b + m + e

        if "@@game_name@@" in cname:
            cname = cname.replace("@@game_name@@", gname)

        if "@@creator@@" in cname:
            cname = cname.replace("@@creator@@", creator_name)

        if "@@stream_name@@" in cname:
            stream_name = next((a.name for a in creator.activities if a.type == discord.ActivityType.streaming), "")
            cname = cname.replace("@@stream_name@@", stream_name)

        while '""' in cname and cname.count('""') % 2 == 0 and ":" in cname.split('""', 1)[1].split('""')[0]:
            b, m = cname.split('""', 1)
            m, e = m.split('""', 1)
            m, s = m.split(":", 1)
            s = s.strip()
            modes = m.split("+")
            for mode in modes:
                mode = mode.lower().strip()
                if mode in _CASE_OPS:
                    s = _CASE_OPS[mode](s)
                    continue
                if mode.endswith("w") and len(mode) <= 3:
                    try:
                        n = mode[:-1].strip()
                        n = int(n)
                    except ValueError:
                        pass
                    else:
                        s = utils.first_n_words(s, n)
            cname = b + s + e

        cname = cname.strip()[:100]  # Discord has a character limit of 100 for voice channel names

        if not cname:  # Can't have empty channel name
            cname = "-"

        previously_unsuccessful_name = cfg.ATTEMPTED_CHANNEL_NAMES.get(channel.id, channel.name)

        if cname != previously_unsuccessful_name and cname != channel.name:
            log("{0}  Renaming {1}  to  {2}".format(str(channel.id)[-4:], channel.name, cname), guild)
            try:
                await channel.edit(name=cname)
            except discord.errors.Forbidden:
                log("Cannot rename channel {}: Missing permissions".format(channel.id), guild)
                await blind_echo(
                    ":warning: **Error!** I don't have permission to rename channel `{}`{}".format(
                        channel.id, ' in the "{}" category'.format(channel.category) if channel.category else ""
                    ),
                    guild,
                )
            except discord.errors.HTTPException as e:
                log("Cannot rename channel {}: {}".format(channel.id, e.text), guild)

            if channel.name != cname:
                # Template/game/user name contains illegal characters, store attempted name for future comparison.
                cfg.ATTEMPTED_CHANNEL_NAMES[channel.id] = cname
            else:
                cfg.ATTEMPTED_CHANNEL_NAMES.pop(channel.id, None)

        return channel.name


def get_secondaries(guild, settings=None):
    if not settings:
        settings = utils.get_serv_settings(guild)
    return [s for pv in settings["auto_channels"].values() for s in pv["secondaries"]]


def get_join_channels(guild, settings=None):
    if not settings:
        settings = utils.get_serv_settings(guild)
    jcs = {}
    for p in settings["auto_channels"]:
        for s, sv in settings["auto_channels"][p]["secondaries"].items():
            if "jc" in sv:
                sv["vc"] = s
                jcs[sv["jc"]] = sv
    return jcs


# Waiting-room request buttons: label, emoji and style per action.
_JOIN_REQUEST_BUTTONS = {
    "allow": ("Allow", "✅", discord.ButtonStyle.success),
    "deny": ("Deny", "❌", discord.ButtonStyle.secondary),
    "block": ("Deny & Block", "⛔", discord.ButtonStyle.danger),
}


class JoinRequestButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"avc_jr:(?P<action>allow|deny|block):(?P<requester>\d+):(?P<vc>\d+):(?P<jc>\d+)",
):
    """One button on a waiting-room request sent to a private channel's owner.

    Every piece of state lives in the custom_id, so discord.py can rebuild the button after a restart
    (registered once via add_dynamic_items in MyClient.setup_hook) instead of the request going dead.
    The owner is resolved live rather than captured, so a channel that changed hands is answered by
    whoever owns it now.
    """

    def __init__(self, action, requester_id, vc_id, jc_id):
        label, emoji, style = _JOIN_REQUEST_BUTTONS[action]
        super().__init__(
            discord.ui.Button(
                label=label,
                emoji=emoji,
                style=style,
                custom_id="avc_jr:{}:{}:{}:{}".format(action, requester_id, vc_id, jc_id),
            )
        )
        self.action = action
        self.requester_id = requester_id
        self.vc_id = vc_id
        self.jc_id = jc_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls(match["action"], int(match["requester"]), int(match["vc"]), int(match["jc"]))

    async def _finish(self, interaction, text):
        if self.view is not None:
            self.view.stop()
        await interaction.response.edit_message(content=text, embed=None, view=None)

    async def callback(self, interaction):
        guild = interaction.guild
        vc = guild.get_channel(self.vc_id)
        requester = guild.get_member(self.requester_id)
        if vc is None or requester is None:
            # Channel deleted or the requester left while the request was pending.
            await self._finish(interaction, "That join request is no longer valid.")
            return

        creator_id = utils.get_creator_id(utils.get_serv_settings(guild), vc)
        if interaction.user.id != creator_id:
            await interaction.response.send_message(
                "Only the owner of **{}** can respond to this request.".format(esc_md(vc.name)), ephemeral=True
            )
            return

        if self.action == "allow":
            await self._allow(interaction, vc, requester)
        else:
            await self._deny(interaction, guild, vc, requester)

    async def _allow(self, interaction, vc, requester):
        try:
            await vc.set_permissions(requester, view_channel=True, connect=True)
            await requester.move_to(vc)
        except discord.errors.Forbidden:
            await self._finish(
                interaction,
                ":warning: I don't have permission to move {} to **{}** :(".format(
                    requester.mention, esc_md(vc.name)
                ),
            )
        except discord.errors.HTTPException as e:
            await self._finish(
                interaction,
                ":warning: Unable to move {} to **{}** ({})".format(requester.mention, esc_md(vc.name), e.text),
            )
        else:
            await self._finish(interaction, "{} joined **{}**.".format(requester.mention, esc_md(vc.name)))
            await interaction.message.delete(delay=5)

    async def _deny(self, interaction, guild, vc, requester):
        text = "Sorry {}, your request to join **{}** was denied.".format(requester.mention, esc_md(vc.name))
        try:
            await requester.move_to(None)
        except discord.errors.HTTPException:  # includes Forbidden
            pass
        if self.action == "block":
            jc = guild.get_channel(self.jc_id)
            if jc is None:
                text += "\nCouldn't block them: the waiting room is gone."
            else:
                try:
                    await jc.set_permissions(requester, connect=False)
                except Exception as e:
                    text += "\nFailed to block user ({}).".format(type(e).__name__)
        await self._finish(interaction, text)


class JoinRequestView(discord.ui.View):
    """Allow / Deny / Deny & Block buttons on the waiting-room request sent to a private channel's owner."""

    def __init__(self, requester, vc, jc):
        super().__init__(timeout=None)
        for action in _JOIN_REQUEST_BUTTONS:
            self.add_item(JoinRequestButton(action, requester.id, vc.id, jc.id))


def get_voice_context_channel_ids(guild, settings=None):
    if not settings:
        settings = utils.get_serv_settings(guild)
    return [sv["tc"] for pv in settings["auto_channels"].values() for sv in pv["secondaries"].values() if "tc" in sv]


async def create_primary(guild, cname, author):
    overwrites = {
        guild.me: discord.PermissionOverwrite(read_messages=True, connect=True, manage_channels=True, move_members=True)
    }
    c = await guild.create_voice_channel(cname, overwrites=overwrites)

    settings = utils.get_serv_settings(guild)
    settings["auto_channels"][c.id] = {"secondaries": {}}
    settings["server_contact"] = author.id
    utils.set_serv_settings(guild, settings)

    await server_log(
        guild,
        "🆕 {} (`{}`) created a new primary channel channel (`{}`)".format(user_hash(author), author.id, c.id),
        1,
        settings,
    )

    return c


async def create_secondary(guild, primary, creator, private=False):
    # Create voice channel above/below primary one and return it

    settings = utils.get_serv_settings(guild)

    # Double check creator is still in primary in attempt to solve infinite creation bug.
    if creator not in primary.members:
        log("{} no longer in primary".format(creator.display_name), guild)
        return

    # Check we're allowed to make the channel
    if user_request_is_locked(creator):
        return
    elif not check_primary_permissions(primary, guild.me):
        lock_user_request(creator)
        log(
            "{} ({}) tried creating a channel where I don't have permissions".format(creator.display_name, creator.id),
            guild,
        )
        msg = "{} ❌ You tried creating a channel where I don't have the right permissions.".format(creator.mention)
        server_contact = await utils.get_or_fetch_member(guild, settings["server_contact"])
        msg += "\n\nPlease make sure I have the following permissions"
        if primary.category:
            msg += ' in the "{}" category:\n'.format(primary.category.name)
        else:
            msg += ":\n"
        msg += "- **Manage Channel**\n"
        msg += "- **Read Text Channels & See Voice Channels**\n"
        msg += "- **Send Messages**\n"
        msg += "- **Connect** *(under voice channel permissions)*\n"
        msg += "- **Move members**\n\n"
        if server_contact is not None and server_contact != creator:
            msg += "If you are not an admin/manager of this server, "
            msg += "{} might be able to help you.\n".format(server_contact.mention)
        msg += "If you need any help, you can join my support server: <https://discord.gg/qhMrz6u>.\n\n"
        msg += "This message will repeat every 5 minutes if the problem is not resolved. "
        msg += "To stop this, either fix the issue or leave the voice channel causing the problem."
        await blind_echo(msg, guild)
        try:
            await creator.move_to(None)  # Kick them from voice channel
        except discord.errors.Forbidden:
            # If we can't create channels, we probably also don't have permission to kick people.
            pass
        return
    else:
        abuse_count = detect_abuse(creator)
        if abuse_count >= cfg.ABUSE_THRESHOLD:
            if abuse_count == cfg.ABUSE_THRESHOLD:
                log("{} ({}) is creating channels too quickly".format(creator.display_name, creator.id), guild)
                await dm_user(
                    creator,
                    ":warning: **Please slow down.** :warning:\n"
                    "You are trying to create voice channels in **{}** too quickly "
                    "and have been placed on cooldown for 15 seconds.\n"
                    "It's perfectly okay to stress test me initially, but continued abuse or any deliberate attempt at "
                    "sabotage may eventually result in you being blacklisted and ignored.".format(guild.name),
                )
                await server_log(
                    guild,
                    "⚠ {} (`{}`) tried creating channels too quickly and has entered cooldown".format(
                        user_hash(creator), creator.id
                    ),
                    1,
                    settings,
                )
            return

    lock_user_request(creator, offset=20)  # Add offset in case creating the channel takes more than 3s

    # Copy stuff from primary channel
    user_limit = 0
    if primary.user_limit:
        user_limit = primary.user_limit
    elif "limit" in settings["auto_channels"][primary.id]:
        user_limit = settings["auto_channels"][primary.id]["limit"]
    bitrate = primary.bitrate
    try:
        bitrate = min(guild.bitrate_limit, settings["custom_bitrates"][str(creator.id)] * 1000)
    except KeyError:
        pass

    perms_source = settings["auto_channels"][primary.id].get("inheritperms", "PRIMARY")
    overwrites = primary.overwrites
    if perms_source == "CATEGORY":
        if primary.category:
            overwrites = primary.category.overwrites
    elif isinstance(perms_source, int):
        try:
            overwrites = guild.get_channel(perms_source).overwrites
        except (discord.errors.Forbidden, AttributeError):
            pass
    if private:
        k = guild.default_role
        v = overwrites[k] if k in overwrites else discord.PermissionOverwrite()
        v.update(connect=False)
        overwrites[k] = v
    k = guild.me
    v = overwrites[k] if k in overwrites else discord.PermissionOverwrite()
    v.update(read_messages=True, connect=True, manage_channels=True, move_members=True)
    overwrites[k] = v

    # Let there be sound
    try:
        c = await guild.create_voice_channel(
            "⌛",
            category=primary.category,
            bitrate=bitrate,
            user_limit=user_limit,
            overwrites=overwrites,
            rtc_region=primary.rtc_region,
        )
    except discord.errors.Forbidden:
        await dm_user(
            creator,
            ":warning: Sorry, I was unable to create a channel for you as I don't have permission to do so. "
            "Please let an admin of the server **{}** know about this issue so that "
            "they can fix this.".format(esc_md(guild.name)),
        )
        await creator.move_to(None)  # Kick them from voice channel
        lock_user_request(creator)
        return
    except discord.errors.HTTPException as e:
        if "Maximum number of channels in category reached" in e.text:
            log("Failed to create channel for {}: Max channels reached".format(creator.display_name), guild)
            await dm_user(
                creator,
                ":warning: Sorry, I was unable to create a channel for you as the maximum number of channels in that "
                "category has been reached. Please let an admin of the server **{}** know about this issue so that "
                "they can make another category for voice channels.".format(esc_md(guild.name)),
            )
            await creator.move_to(None)  # Kick them from voice channel
            lock_user_request(creator)
            return
        else:
            raise e
    log("{}  Creating channel for {}".format(str(c.id)[-4:], creator.display_name), guild)
    lock_channel_request(c)
    settings = utils.get_serv_settings(guild)
    sv = {"creator": creator.id}
    if private:
        sv["priv"] = True
    settings["auto_channels"][primary.id]["secondaries"][c.id] = sv
    settings["left"] = False  # Just in case a returning guild's "on_guild_join" call wasn't caught.
    settings["last_activity"] = int(time())
    utils.set_serv_settings(guild, settings)

    # Set channel position: directly above (default) or directly below the primary, never further away. An
    # offset would have to count every older secondary's "⇩ Join" channel as well, and it never did - which put
    # new channels between a private channel and its waiting room.
    #
    # ponytail: move() reads guild.channels, computes positions for the whole category from a client-side
    # snapshot, and bulk-writes them - the local cache isn't patched until the gateway echoes back, so two
    # concurrent moves in the same category can read stale snapshots of each other and reproduce exactly
    # that "sandwiched" bug even when serialized by position_lock (the lock's await resolves at the HTTP
    # ack, not the echo). patch_local_position() closes that gap by updating the cache ourselves.
    above = settings["auto_channels"][primary.id].get("above", True)
    before, after = (primary, None) if above else (None, primary)
    try:
        async with position_lock(guild):
            await c.move(category=primary.category, before=before, after=after)
            patch_local_position(c, before=before, after=after)
    except discord.errors.Forbidden:
        # No idea why it sometimes throws this, seems like a bug.
        # If it can create channels, it certainly has permission to move them.
        log("Warning: Unable to set channel position {}".format(c.id), guild)

    # Move user
    try:
        await creator.move_to(c)
    except discord.errors.HTTPException as e:
        log("Failed to move user {}: {}".format(creator.display_name, e.text), guild)
        lock_user_request(creator)
        return c

    lock_user_request(creator, 5)  # Lock again just to remove the 20s offset used earlier

    # Rename channel
    num_siblings = len([s for s in settings["auto_channels"][primary.id]["secondaries"] if s != c.id])
    template = settings["auto_channels"][primary.id].get("template")
    name = await rename_channel(
        guild=guild,
        channel=c,
        settings=None,
        templates={c.id: template} if template else None,
        i=num_siblings,
        ignore_lock=True,
    )

    # Logging
    log_msg = '✅ {} (`{}`) created "**{}**" (`{}`) using "**{}**" (`{}`)'.format(
        user_hash(creator), creator.id, "None" if not name else esc_md(name), c.id, esc_md(primary.name), primary.id
    )
    if bitrate != primary.bitrate:
        log_msg += " [{}kbps]".format(round(bitrate / 1000))
    await server_log(guild, log_msg, 1, settings)

    # Auto-post the voice channel dashboard, if enabled (see commands/autointerface.py)
    if settings.get("auto_interface"):
        from commands.dashboard import DashboardView

        try:
            await c.send(
                embed=discord.Embed(
                    title="Voice Channel Dashboard",
                    description="Use the buttons below to manage this voice channel.",
                ),
                view=DashboardView(settings.get("button_styles")),
            )
        except discord.errors.Forbidden:
            pass

    # Text Channel
    settings = utils.get_serv_settings(guild)
    if "text_channels" in settings and settings["text_channels"]:
        try:
            r = await guild.create_role(name="🎤🤖vc {}".format(c.id))
        except discord.errors.Forbidden:
            return c
        await creator.add_roles(r)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            guild.me: discord.PermissionOverwrite(read_messages=True),
            r: discord.PermissionOverwrite(read_messages=True),
        }
        if "stct" in settings:
            showto_r = guild.get_role(settings["stct"])
            if showto_r:
                overwrites[showto_r] = discord.PermissionOverwrite(read_messages=True)
        tc = await guild.create_text_channel(
            utils.nice_cname(settings["text_channel_name"]) if "text_channel_name" in settings else "voice context",
            category=primary.category,
            overwrites=overwrites,
            topic=(
                ":eye: This channel is only visible to members of your voice channel, "
                "and admins of this server. It will be deleted when everyone leaves. VC ID: {}".format(c.id)
            ),
        )
        settings = utils.get_serv_settings(guild)
        settings["auto_channels"][primary.id]["secondaries"][c.id]["tc"] = tc.id
        settings["auto_channels"][primary.id]["secondaries"][c.id]["tcr"] = r.id
        utils.set_serv_settings(guild, settings)

    if creator in c.members:
        unlock_channel_request(c)
    else:
        log("{}  Still trying to move {}".format(str(c.id)[-4:], creator.display_name), guild)
        lock_channel_request(c, 20)
        lock_user_request(creator, 20)

    return c


async def log_delete_forbidden(guild, channel):
    """Shared handling for "we can't delete this channel" - warns the server and backs off for 10s."""
    log("Forbidden to delete channel {} in guild {}".format(channel.id, guild.id), guild)
    await blind_echo(
        ":warning: **Error!** I don't have permission to delete channel `{}`{}".format(
            channel.id, ' in the "{}" category'.format(channel.category) if channel.category else ""
        ),
        guild,
    )
    lock_channel_request(channel, 10)


async def delete_secondary(guild, channel):
    if channel_is_requested(channel):
        return
    lock_channel_request(channel)

    log("{}  Deleting {}".format(str(channel.id)[-4:], channel.name), guild)
    cid = channel.id
    try:
        await channel.delete()
    except discord.errors.NotFound:
        pass
    except discord.errors.Forbidden:
        await log_delete_forbidden(guild, channel)
    except Exception:
        log("Failed to delete channel {} in guild {}".format(channel.id, guild.id), guild)
        lock_channel_request(channel, 10)
        print(traceback.format_exc())
    else:
        settings = utils.get_serv_settings(guild)
        p, s = utils.find_secondary(settings, cid)
        if s is not None:
            sv = settings["auto_channels"][p]["secondaries"].pop(s)
            for key, get in (("jc", guild.get_channel), ("tc", guild.get_channel), ("tcr", guild.get_role)):
                if key in sv:
                    obj = get(sv[key])
                    if obj:
                        try:
                            await obj.delete()
                        except discord.errors.NotFound:
                            # Small chance of it disappearing before we can delete it
                            pass
        utils.set_serv_settings(guild, settings)

        cfg.ATTEMPTED_CHANNEL_NAMES.pop(channel.id, None)

        unlock_channel_request(channel)

        await server_log(guild, '❌ "**{}**" (`{}`) was deleted'.format(esc_md(channel.name), channel.id), 2, settings)


async def remove_broken_channels(guild):
    for v in guild.voice_channels:
        if v.name in ["⌛", "⚠"] and not channel_is_requested(v):
            if not v.members:
                lock_channel_request(v)
                try:
                    await v.delete()
                except discord.errors.Forbidden:
                    await log_delete_forbidden(guild, v)
                except discord.errors.NotFound:
                    log("Failed to delete channel {} in guild {} (NotFound)".format(v.id, guild.id), guild)
                    lock_channel_request(v, 10)
                except Exception:
                    log("Failed to delete channel {} in guild {}".format(v.id, guild.id), guild)
                    lock_channel_request(v, 10)
                    print(traceback.format_exc())
                unlock_channel_request(v)

    for c in guild.text_channels:
        front = (
            ":eye: This channel is only visible to members of your voice channel, "
            "and admins of this server. It will be deleted when everyone leaves. VC ID: "
        )
        if c.topic and c.topic.startswith(front):
            try:
                vcid = int(c.topic.split(front)[1])
            except ValueError:
                continue
            vc = guild.get_channel(vcid)
            if not vc and c.id not in cfg.IGNORE_FOR_DELETION:
                try:
                    await c.delete()
                except discord.errors.Forbidden:
                    log("Failed to delete text channel {} in guild {}".format(c.id, guild.id), guild)
                    cfg.IGNORE_FOR_DELETION.append(c.id)
                except discord.errors.NotFound:
                    pass

    for r in guild.roles:
        front = "🎤🤖vc "
        if r.name.startswith(front) and r.id not in cfg.IGNORE_FOR_DELETION:
            try:
                vcid = int(r.name.split(front)[1])
            except ValueError:
                continue
            vc = guild.get_channel(vcid)
            if not vc:
                try:
                    await r.delete()
                except discord.errors.Forbidden:
                    log("Failed to delete role {} in guild {}".format(r.id, guild.id), guild)
                    cfg.IGNORE_FOR_DELETION.append(r.id)
                except discord.errors.NotFound:
                    pass
