import asyncio
import discord
import json
import operator
import os
import re
import traceback
from datetime import datetime
from random import choice, seed
from time import time
from urllib.request import urlopen
from zoneinfo import ZoneInfo

import cfg


def format_timings():
    return "\n".join(
        "`{0}`: {1:.2f}".format(k, v) for k, v in sorted(cfg.TIMINGS.items(), key=lambda kv: kv[1], reverse=True)
    )


def log(msg, guild=None):
    text = datetime.now(ZoneInfo(cfg.CONFIG["log_timezone"])).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    if guild:
        text += " [{}]{}".format(guild.name, "<{}>".format(guild.shard_id) if guild.shard_id != 0 else "")
    text += "\n    "
    text += str(msg)
    print(text)


INTENT_NAMES = {"members": "Server Members", "presences": "Presence", "message_content": "Message Content"}


def missing_intent_text(intent):
    """Why a feature is off, for user-facing replies; `intent` is a discord.Intents attribute name."""
    return "it needs Discord's **{}** intent, which this bot doesn't have".format(INTENT_NAMES[intent])


# Channel-name parts that read member activities (functions.py name rendering + eval_expression).
_PRESENCE_TEMPLATE_RE = re.compile(
    r"@@(game_name|num_playing|num_players|party_\w+|stream_name)@@|\{\{\s*(GAME|PLAYERS|MAX|RICH|LIVE_EXTERNAL)\b"
)


def presence_template_note(template, intents):
    """Warning to append to a reply when a channel name uses activity parts the bot can't see, else ""."""
    if intents.presences or not _PRESENCE_TEMPLATE_RE.search(template):
        return ""
    return "\n\n⚠ Game/activity parts of this name (like `@@game_name@@`) won't detect anything: {}.".format(
        missing_intent_text("presences")
    )


def read_json(fp):
    with open(fp, "r") as f:
        data = json.load(f)
    return data


def write_json(fp, data, indent=1):
    cfg.WRITES_IN_PROGRESS.append(fp)
    d = os.path.dirname(fp)
    if d:
        os.makedirs(d, exist_ok=True)
    try:
        s = json.dumps(data, indent=indent, separators=(",", ":"), sort_keys=True)
    except Exception:
        traceback.print_exc()
    else:
        with open(fp, "w") as f:
            f.write(s)
    cfg.WRITES_IN_PROGRESS.remove(fp)


def get_config():
    cf = os.path.join(cfg.SCRIPT_DIR, "config.json")
    if not os.path.exists(cf):
        print(
            "Config file doesn't exist!\n"
            "You need to create a 'config.json' file next to this script and fill in some details like your token.\n"
            "Read the instructions on GitHub: https://github.com/gregzaal/Auto-Voice-Channels"
        )
        import sys

        sys.exit(0)
    return read_json(cf)


def update_server_location():
    try:
        print("Getting server location...")
        with urlopen("http://ip-api.com/json/", timeout=10) as r:
            j = json.load(r)
        cfg.SERVER_LOCATION = "{}, {}, {}".format(j["city"], j["region"], j["country"])
        print(cfg.SERVER_LOCATION)
    except Exception:
        print("Failed to update server location")
        print(traceback.format_exc())


async def identify_blocker(http, streak, reserve):
    """Why the next gateway IDENTIFY must not be sent, as (reason, seconds to wait), or None.

    Discord resets the bot token after 1000 IDENTIFYs in 24h, and discord.py re-IDENTIFYs every
    5s forever while Discord answers with INVALID_SESSION.
    """
    if streak > 5:
        return "{} IDENTIFYs in a row got no READY".format(streak - 1), 15 * 60
    _, _, limit = await http.get_bot_gateway()
    log("IDENTIFY: {remaining}/{total} session starts left".format(**limit))
    if limit["remaining"] < reserve:
        return "Only {remaining}/{total} session starts left".format(**limit), limit["reset_after"] / 1000
    return None


def get_serv_settings(guild, force_refetch=False):
    if guild.id in cfg.GUILD_SETTINGS and not force_refetch:
        return cfg.GUILD_SETTINGS[guild.id]

    fp = os.path.join(cfg.SCRIPT_DIR, "guilds", str(guild.id) + ".json")
    if os.path.exists(fp):
        data = read_json(fp)
    else:
        data = read_json(os.path.join(cfg.SCRIPT_DIR, "default_settings.json"))
        write_json(fp, data)

    # JSON object keys are always strings, but channel ids are ints everywhere else.
    data["auto_channels"] = {
        int(p): {**v, "secondaries": {int(s): sv for s, sv in v["secondaries"].items()}}
        for p, v in data["auto_channels"].items()
    }

    cfg.GUILD_SETTINGS[guild.id] = data
    return data


def set_serv_settings(guild, settings):

    settings["guild_name"] = guild.name
    cfg.GUILD_SETTINGS[guild.id] = settings
    fp = os.path.join(cfg.SCRIPT_DIR, "guilds", str(guild.id) + ".json")
    return write_json(fp, settings)


def find_secondary(settings, chid):
    """Locate the primary/secondary channel ids owning a secondary voice channel."""
    for p, pv in settings["auto_channels"].items():
        for sid in pv["secondaries"]:
            if sid == chid:
                return p, sid
    return None, None


def get_creator_id(settings, channel):
    p, s = find_secondary(settings, channel.id)
    if s is None:
        return None
    return settings["auto_channels"][p]["secondaries"][s]["creator"]


def is_trusted(settings, channel, user_id):
    p, s = find_secondary(settings, channel.id)
    if s is None:
        return False
    return user_id in settings["auto_channels"][p]["secondaries"][s].get("trusted", [])


def _find_member(name, members):
    name = name.strip()
    for m in members:
        # '!' marks legacy nickname mentions; compare without it.
        if m.mention.replace("!", "") == name.replace("!", ""):
            return m
    for m in members:
        if m.name.lower() + "#" + m.discriminator == name.lower():
            return m
    for m in members:
        if m.display_name.lower() == name.lower():
            return m
    return False


def get_user_in_channel(name, channel):
    return _find_member(name, channel.members)


def num_members(guild):
    """Non-bot members if the member cache is complete, else Discord's total (bots included)."""
    if guild.chunked:
        return sum(1 for m in guild.members if not m.bot)
    return guild.member_count or 0


async def get_or_fetch_member(guild, user_id):
    """The member from cache, else from the API (works without the members intent); None if not in the guild."""
    member = guild.get_member(user_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(user_id)
    except discord.HTTPException:  # NotFound: not in this guild
        return None


_MENTION_RE = re.compile(r"<@!?(\d+)>$")


async def get_user_in_guild(name, guild):
    """Like get_user_in_channel, but searches the whole guild - needed for /unblock
    since a blocked user isn't a member of the channel they're blocked from.
    Falls back to Discord lookups, so it works without the members intent."""
    name = name.strip()
    if mention := _MENTION_RE.match(name):
        return await get_or_fetch_member(guild, int(mention[1])) or False
    found = _find_member(name, guild.members)
    query = name.split("#")[0]
    if found or not query:
        return found
    try:
        return _find_member(name, await guild.query_members(query=query, limit=5))
    except asyncio.TimeoutError:
        return False


def num_active_channels(guilds):
    return sum(len(pv["secondaries"]) for g in guilds for pv in get_serv_settings(g)["auto_channels"].values())


def guild_is_active(g):
    curtime = time()
    settings = get_serv_settings(g)
    if "last_activity" in settings:
        age = curtime - settings["last_activity"]
        if age / 604800 <= 6:  # 6 Weeks
            return True
    return False


def num_active_guilds(guilds):
    return sum(1 for g in guilds if guild_is_active(g))


_SIZE_ICONS = ((100000, "💥🔥💗✨"), (10000, "🔥💗"), (1500, "✨"), (500, "💜"))


def guild_size_icon(n):
    return next((icon for threshold, icon in _SIZE_ICONS if n >= threshold), "")


def strip_quotes(s):
    return s.strip("\"' ") if s else s


def match_case(target, source):
    if source.isupper():
        return target.upper()
    if source.islower():
        return target.lower()
    if source.istitle():
        return target.title()
    if len(source) > 1:
        if source[0].isupper() and source[1].isupper():
            return target.upper()
        if source[0].islower() and source[1].islower():
            return target.lower()
        if source[0].isupper() and source[1].islower():
            return target.title()
    return target


def capitalize(s):
    # s.title() does bad stuff with apostrophes, need to use our own method.
    return " ".join(x.capitalize() for x in s.split())


def random_case(s):
    seed_s = datetime.now().strftime("%Y%m%d%H") + s
    seed_i = 0
    for c in seed_s:
        seed_i += ord(c)

    ops = [str.upper, str.lower]
    new_s = ""
    for i, c in enumerate(s):
        seed(seed_i + i)
        new_s += choice(ops)(c)
    return new_s


def first_n_words(s, n=1):
    return " ".join(s.split(" ")[:n])


def acronym(s):
    words = s.split(" ")
    return "".join(w[0] for w in words if w)


def remove_short_words(s):
    words = s.split(" ")
    short_words = "a an and at by from in is of on or the to".split(" ")
    new_words = [w for w in words if w.lower() not in short_words]
    return " ".join(new_words)


def full_strip(s):
    return " ".join(s.split())


def nice_cname(text):
    text = text.replace("/", " ⁄ ")
    text = text.replace(" ", " ")  # Fake space character
    return text


def get_display_name(settings, user):
    return settings.get("custom_nicks", {}).get(str(user.id), user.display_name)


def eval_expression(text, creator, party, game_name):
    act = creator.activity
    variables = {
        "ROLE": [r.id for r in creator.roles],
        "LIVE": (
            (creator.voice and hasattr(creator.voice, "self_stream") and creator.voice.self_stream)
            or (act and act.type == discord.ActivityType.streaming)
        ),
        "LIVE_DISCORD": creator.voice and hasattr(creator.voice, "self_stream") and creator.voice.self_stream,
        "LIVE_EXTERNAL": act and act.type == discord.ActivityType.streaming,
        "GAME": game_name,
    }
    try:
        variables["PLAYERS"] = int(party["num_playing"]) if party else 0
    except ValueError:
        variables["PLAYERS"] = 0
    try:
        variables["MAX"] = int(party["size"]) if party else 0
    except (ValueError, IndexError):
        variables["MAX"] = 0

    variables["RICH"] = party["rich"] if party else False

    ops = [  # 2D list - can't use dict as it needs to be ordered
        ["<=", operator.le],
        [">=", operator.ge],
        ["<", operator.lt],
        [">", operator.gt],
        ["!=", operator.ne],
        ["=", operator.eq],
        [":", operator.contains],
    ]

    if "??" not in text:
        return text

    c, t = text.split("??", 1)

    if "//" in t:
        t, f = t.split("//", 1)
    else:
        f = ""

    ch = c.strip()
    cv = None
    op = None
    fn = None
    for o in ops:
        if o[0] in c:
            op = o[0]
            fn = o[1]
            ch, cv = c.split(op, 1)
            ch = ch.strip()
            cv = cv.strip()
            break

    if ch in variables:
        ch = variables[ch]
        if op:
            try:
                cv = int(cv)
            except ValueError:
                pass

            try:
                c = fn(ch, cv)
            except TypeError:
                pass
        else:
            c = bool(ch)

    return t if c and isinstance(c, bool) else f


def debug_unicode(s):
    text = "".join(c if 32 <= ord(c) <= 126 else "`{}` ".format(ord(c)) for c in s)
    return "" if text == s else "(" + text + ")"


def chunks(l, n):
    """Yield successive n-sized chunks from l."""
    for i in range(0, len(l), n):
        yield l[i : i + n]


async def hastebin(s):
    from aiohttp import ClientSession

    url = "https://hastebin.com"
    async with ClientSession() as session:
        async with session.post(url + "/documents", data=s.encode("utf-8")) as post:
            return url + "/" + (await post.json())["key"]
