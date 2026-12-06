import asyncio
import logging
import traceback
import subprocess
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from time import time
from zoneinfo import ZoneInfo
from collections import Counter

import cfg
from commands import admin_commands
from commands import slash as command_slash
from commands.dashboard import DashboardView
from commands.kick import VotekickView
import commands
import discord
import translate
import utils
import functions as func
from functions import log
from discord.ext.tasks import loop

intents = discord.Intents.default()
intents.members = cfg.CONFIG.get("intent_members", False)  # privileged: Discord verification needed at 100+ guilds
intents.presences = cfg.CONFIG.get("intent_presences", False)  # privileged
intents.message_content = cfg.CONFIG.get("intent_message_content", False)  # privileged; DMs to the bot are exempt
intents.reactions = False  # prompts use buttons, not reactions
intents.typing = False
intents.webhooks = False
intents.invites = False
intents.integrations = False

try:
    import uvloop

    uvloop.install()
except ImportError:  # Pragma no cover
    pass


logging.basicConfig(level=logging.WARNING)
ADMIN_CHANNEL = None
ADMIN = None

DEV_BOT = cfg.CONFIG.get("DEV", False)

if DEV_BOT:
    print("DEV BOT")
    TOKEN = cfg.CONFIG["token_dev"]
else:
    TOKEN = cfg.CONFIG["token"]

IDENTIFY_RESERVE = cfg.CONFIG.get("identify_reserve", 100)  # never spend Discord's last N daily IDENTIFYs
EXIT_FATAL = 78  # start.sh / systemd RestartPreventExitStatus: restarting can't fix it


class IdentifyBlocked(Exception):
    """Raised before IDENTIFY to stop discord.py's reconnect loop; args = (reason, seconds to wait)."""

LAST_COMMIT = "UNKNOWN"
try:
    LAST_COMMIT = subprocess.check_output(["git", "log", "-1"]).decode("ascii").strip().split("\n\n    ", 1)[1]
except:
    print("Warning: Failed to get last commit log")
    pass

utils.update_server_location()


async def sweep_expiries(tick):
    """Forget request locks, abuse counters and recent error messages once they're old enough."""
    print("Starting Sweep Loop")
    ttls = (
        (cfg.CURRENT_REQUESTS, 5),
        (cfg.USER_REQUESTS, 15),
        (cfg.ERROR_MESSAGES, 60 * 5),
        (cfg.DM_ERROR_MESSAGES, 15),
    )
    while True:
        now = time()
        for store, ttl in ttls:
            for k, v in list(store.items()):
                if now - v >= ttl:
                    del store[k]
                    if store is cfg.USER_REQUESTS:
                        cfg.USER_ABUSE_EVENTS.pop(k, None)
        await asyncio.sleep(tick)


async def first_start(client):
    global ADMIN_CHANNEL
    global ADMIN

    await client.wait_until_ready()
    if client.guilds:
        text = "/help"
    else:
        text = "🚧No guilds🚧"
    await client.change_presence(activity=discord.Activity(name=text, type=discord.ActivityType.watching))

    if "admin_channel" in cfg.CONFIG:
        ADMIN_CHANNEL = client.get_channel(cfg.CONFIG["admin_channel"])
        if not client.intents.message_content:
            log("admin_channel won't read typed admin commands without the Message Content intent; DM the bot instead")

    if ADMIN is None:
        ADMIN = await client.fetch_user(cfg.CONFIG["admin_id"])


def active_guilds(client):
    """Guilds that have the bot enabled and at least one primary channel, with their settings."""
    for guild in client.guilds:
        settings = utils.get_serv_settings(guild)
        if settings["enabled"] and settings["auto_channels"]:
            yield guild, settings


@asynccontextmanager
async def timed(client, name):
    """Record how long a loop iteration took, and shout about it if it took too long."""
    loops[name].last_run = datetime.now(timezone.utc)
    start = time()
    yield
    cfg.TIMINGS[name] = time() - start
    if cfg.TIMINGS[name] > 20:
        await func.log_timings(client, name)


@loop(minutes=10)
async def main_loop(client):
    await client.wait_until_ready()
    async with timed(client, "main_loop"):
        for guild, _ in active_guilds(client):
            await check_all_channels(guild)


@loop(seconds=cfg.CONFIG["loop_interval"])
async def creation_loop(client):
    await client.wait_until_ready()
    async with timed(client, "creation_loop"):
        for guild, settings in active_guilds(client):
            for pid in settings["auto_channels"]:
                p = client.get_channel(int(pid))
                if p is not None:
                    for u in [m for m in p.members if not func.user_request_is_locked(m)]:
                        await func.create_secondary(guild, p, u)


@loop(seconds=cfg.CONFIG["loop_interval"] * 2)
async def deletion_loop(client):
    await client.wait_until_ready()
    async with timed(client, "deletion_loop"):
        for guild, settings in active_guilds(client):
            # Delete empty secondaries, in case they didn't get caught somehow (e.g. errors, downtime)
            secondaries = func.get_secondaries(guild, settings)
            for v in guild.voice_channels:
                if v.name != "⌛" and v.id in secondaries and not v.members:  # ⌛: still being created
                    await func.delete_secondary(guild, v)
            await func.remove_broken_channels(guild)


def for_looper(client):
    for guild in client.guilds:
        settings = utils.get_serv_settings(guild)  # Need fresh in case some were deleted
        dead_secondaries = []
        for p in settings["auto_channels"]:
            for sid, sv in settings["auto_channels"][p]["secondaries"].items():
                s = client.get_channel(sid)
                if s is None:
                    dying = sv["dying"] + 1 if "dying" in sv else 1
                    settings["auto_channels"][p]["secondaries"][sid]["dying"] = dying
                    cfg.GUILD_SETTINGS[guild.id] = settings  # Temporarily settings, no need to write to disk.
                    log("{} is dead ({})".format(sid, dying), guild)
                    if dying >= 3:
                        dead_secondaries.append(sid)
                else:
                    if "dying" in sv:
                        settings["auto_channels"][p]["secondaries"][sid]["dying"] = 0
                        cfg.GUILD_SETTINGS[guild.id] = settings  # Temporarily settings, no need to write to disk.

        if dead_secondaries:
            for p, pv in settings["auto_channels"].items():
                tmp = {}
                for s, sv in pv["secondaries"].items():
                    if s not in dead_secondaries:
                        tmp[s] = sv
                settings["auto_channels"][p]["secondaries"] = tmp

            utils.set_serv_settings(guild, settings)

            for s in dead_secondaries:
                if s in cfg.ATTEMPTED_CHANNEL_NAMES:
                    del cfg.ATTEMPTED_CHANNEL_NAMES[s]


@loop(minutes=2)
async def check_dead(client):
    await client.wait_until_ready()
    async with timed(client, "check_dead"):
        for_looper(client)


@loop(minutes=2)
async def update_status(client):
    await client.wait_until_ready()
    update_status.last_run = datetime.now(timezone.utc)
    if client.is_ready():
        guilds = client.guilds
        if guilds:
            nc = utils.num_active_channels(guilds)
            text = "/help | {} channel{}".format(nc, ("s" if nc != 1 else ""))
        else:
            text = "🚧No guilds🚧"

        old_text = ""
        try:
            old_text = client.guilds[0].me.activity.name
        except (IndexError, AttributeError, TypeError):
            pass
        if text != old_text:
            try:
                await client.change_presence(activity=discord.Activity(name=text, type=discord.ActivityType.watching))
                log("Changing status to: {}".format(text.replace(" ", " ")))
            except Exception as e:
                log("Failed to update status: {}".format(type(e).__name__))


loops = {  # loops with client as only arg - passed to admin_commands's `loop` cmd
    "main_loop": main_loop,
    "deletion_loop": deletion_loop,
    "check_dead": check_dead,
    "update_status": update_status,
}
if not cfg.CONFIG.get("disable_creation_loop"):
    loops["creation_loop"] = creation_loop


async def check_all_channels(guild):
    # Update secondary channel names
    settings = utils.get_serv_settings(guild)  # Need fresh in case some were deleted
    templates = {}
    try:
        for p in settings["auto_channels"]:
            secondaries = []
            for sid, sv in settings["auto_channels"][p]["secondaries"].items():
                s = client.get_channel(sid)
                if s is not None:
                    secondaries.append(s)
                    if "template" in settings["auto_channels"][p]:
                        templates[s.id] = settings["auto_channels"][p]["template"]
                    if "name" in sv:
                        templates[s.id] = sv["name"]
                await asyncio.sleep(0)
            await asyncio.sleep(0)

            secondaries = sorted(secondaries, key=lambda x: discord.utils.snowflake_time(x.id))
            for i, s in enumerate(secondaries):
                await func.rename_channel(guild=guild, channel=s, settings=settings, templates=templates, i=i)
            await asyncio.sleep(0)
    except Exception:
        traceback.print_exc()


class MyClient(discord.Client):
    def __init__(self, *args, **kwargs):
        super().__init__(intents=intents, *args, **kwargs)
        self.ready_once = False
        self.identify_streak = 0  # IDENTIFYs since the last READY

    async def setup_hook(self):
        # discord.py 2.x: runs once after login, with a running event loop.
        # This is the correct place to schedule background work — on 1.x it was
        # done at module level, which now raises "no running event loop".
        self.tree = command_slash.build_tree(self)
        self.add_view(DashboardView())  # re-register persistent dashboard buttons after a restart
        # Keep pending waiting-room requests and votekick messages clickable across restarts.
        self.add_dynamic_items(func.JoinRequestButton)
        self.add_view(VotekickView(None))
        try:
            synced = await self.tree.sync()
            print("Synced {} global slash commands".format(len(synced)))
        except Exception:
            traceback.print_exc()

        asyncio.create_task(sweep_expiries(1))
        asyncio.create_task(first_start(self))
        for l in loops.values():
            l.add_exception_type(RuntimeError)
            l.error(loop_error_override)
            l.start(self)

    async def start_chunking(self):
        self.ready_once = True
        if not self.intents.members:
            return  # guild.chunk() raises without the members intent
        for guild in self.guilds:
            await guild.chunk()
            await asyncio.sleep(0.1)

    async def before_identify_hook(self, shard_id, *, initial=False):
        await super().before_identify_hook(shard_id, initial=initial)  # discord.py's 5s spacing
        self.identify_streak += 1
        blocked = await utils.identify_blocker(self.http, self.identify_streak, IDENTIFY_RESERVE)
        if blocked:
            raise IdentifyBlocked(*blocked)

    async def on_connect(self):
        self.identify_streak = 0  # READY received: the IDENTIFY worked

    async def on_ready(self):
        if self.ready_once:
            return

        asyncio.create_task(self.start_chunking())

        print("=" * 24)
        curtime = datetime.now(ZoneInfo(cfg.CONFIG["log_timezone"])).strftime("%Y-%m-%d %H:%M")
        print(curtime)
        print("Logged in as")
        print(self.user.name)
        print(self.user.id)
        print("discordpy version: {}".format(discord.__version__))
        off = [label for name, label in utils.INTENT_NAMES.items() if not getattr(self.intents, name)]
        if off:
            print("Intents off, related features disabled: {}".format(", ".join(off)))
        print("-" * 24)

        guilds = self.guilds
        for g in guilds:
            utils.get_serv_settings(g)
        shards = Counter(g.shard_id for g in guilds)
        print("Shards:", len(shards))
        for s, n in shards.items():
            print("s{}: {} guilds".format(s, n))
        print("=" * 24)

        if "disable_ready_message" in cfg.CONFIG and cfg.CONFIG["disable_ready_message"]:
            log("READY")
        else:
            await func.admin_log("🟥🟧🟨🟩   **Ready**   🟩🟨🟧🟥", self)


heartbeat_timeout = cfg.CONFIG.get("heartbeat_timeout", 60)
client = MyClient(
    heartbeat_timeout=heartbeat_timeout,
    chunk_guilds_at_startup=False,
)


async def reload_modules(m):
    try:
        if m:
            commands.reload_command(m)
        from importlib import reload

        reload(commands)
        reload(utils)
        reload(func)
        reload(translate)
        cfg.CONFIG = utils.get_config()
        return True
    except:
        await func.admin_log(traceback.format_exc(), client)
        return False


# ----- COMMANDS -----
@client.event
async def on_message(message):
    if not client.is_ready():
        return

    if message.author.bot:
        # Don't respond to self or bots
        return

    admin = ADMIN
    admin_channels = []
    if admin is not None:
        admin_channels = [admin.dm_channel]
    if "admin_channel" in cfg.CONFIG and ADMIN_CHANNEL is not None and client.intents.message_content:
        admin_channels.append(ADMIN_CHANNEL)
    if message.channel in admin_channels:
        split = message.content.split(" ")
        cmd = split[0].split("\n")[0].lower()
        params_str = message.content[len(cmd) :].strip()
        params = params_str.split(" ")

        if cmd == "reload":
            m = utils.strip_quotes(params_str)
            success = await reload_modules(m)
            await func.react(message, "✅" if success else "❌")
        else:
            ctx = {
                "client": client,
                "admin": admin,
                "message": message,
                "params": params,
                "params_str": params_str,
                "LAST_COMMIT": LAST_COMMIT,
                "loops": loops,
            }
            await admin_commands.admin_command(cmd, ctx)
        return

    if not message.guild:  # DM
        if "help" in message.content and len(message.content) <= len("@Auto Voice Channels help"):
            await message.channel.send(
                "Sorry I don't respond to commands in DMs, "
                "you need to type the commands in a channel in your server.\n"
                "If you've tried that already, then make sure I have the right permissions "
                "to see and reply to your commands in that channel."
            )
        elif message.content.lower() in ["who am i", "who am i?"]:
            if not client.intents.members:
                await message.channel.send(
                    "I can't check which servers we share: {}.".format(utils.missing_intent_text("members"))
                )
                return
            in_guilds = []
            for g in client.guilds:
                if g.get_member(message.author.id):
                    in_guilds.append("`{}` **{}**".format(g.id, g.name))
            if in_guilds:
                await message.channel.send("We're both in the following guilds:\n{}".format("\n".join(in_guilds)))
            else:
                await message.channel.send("I'm not in any of the same guilds as you.")
        else:
            await admin_channels[-1].send(
                content="📩 DM from **{}** [`{}`] (no longer forwarded).".format(message.author.name, message.author.id)
            )
        return


@client.event
async def on_voice_state_update(member, before, after):
    if not client.is_ready():
        return

    if before.channel == after.channel:
        # Ignore mute/unmute events
        return

    guild = member.guild

    settings = utils.get_serv_settings(guild)
    if not settings["enabled"]:
        return

    if not settings["auto_channels"]:
        # No channels have been set up, do nothing
        return

    secondaries = func.get_secondaries(guild, settings)
    join_channels = func.get_join_channels(guild, settings)

    if after.channel:
        if after.channel.id in settings["auto_channels"]:
            await func.create_secondary(guild, after.channel, member)
        elif after.channel.id in secondaries:
            if after.channel.name != "⌛":
                await func.update_text_channel_role(guild, member, after.channel, "join")
                bitrate = await func.update_bitrate(after.channel, settings)
                await func.server_log(
                    guild,
                    '➡ {} (`{}`) joined "**{}**" (`{}`)'.format(
                        func.user_hash(member), member.id, after.channel.name, after.channel.id
                    )
                    + (" ⤏ {}kbps".format(round(bitrate / 1000)) if bitrate else ""),
                    3,
                    settings,
                )
        elif after.channel.id in join_channels:
            sv = join_channels[after.channel.id]
            msg_channel = guild.get_channel(sv["msgs"])
            vc = guild.get_channel(sv["vc"])
            creator = await utils.get_or_fetch_member(guild, sv["creator"])
            if msg_channel and creator and vc:
                try:
                    await msg_channel.send(
                        content=creator.mention,
                        embed=discord.Embed(
                            title="Join Request",
                            description="{} would like to join your private voice channel **{}**.".format(
                                member.mention, func.esc_md(vc.name)
                            ),
                        ),
                        view=func.JoinRequestView(member, vc, after.channel),
                    )
                    log(
                        "{} ({}) requests to join {}".format(member.display_name, member.id, creator.display_name),
                        guild,
                    )
                except Exception as e:
                    log("Failed to send join-request message ({})".format(type(e).__name__), guild)

    if before.channel:
        if before.channel.id in secondaries:
            members = [m for m in before.channel.members if not m.bot]
            bitrate = None
            if members:
                await func.update_text_channel_role(guild, member, before.channel, "leave")
                bitrate = await func.update_bitrate(before.channel, settings, user_left=member)
            await func.server_log(
                guild,
                '🚪 {} (`{}`) left "**{}**" (`{}`)'.format(
                    func.user_hash(member), member.id, before.channel.name, before.channel.id
                )
                + (" [bitrate: {}kbps]".format(round(bitrate / 1000)) if bitrate else ""),
                3,
                settings,
            )
            if not members:
                await func.delete_secondary(guild, before.channel)


@client.event
async def on_guild_join(guild):
    num_members = utils.num_members(guild)
    important = num_members > 50000
    settings = utils.get_serv_settings(guild)
    settings["left"] = False
    utils.set_serv_settings(guild, settings)
    log("Joined guild {} `{}` with {} members".format(guild.name, guild.id, num_members))
    await func.admin_log(
        ":bell:{} Joined: **{}** (`{}`) - **{}** members".format(
            utils.guild_size_icon(num_members), func.esc_md(guild.name), guild.id, num_members
        ),
        client,
        important=important,
    )


@client.event
async def on_guild_remove(guild):
    num_members = utils.num_members(guild)
    settings = utils.get_serv_settings(guild)
    settings["left"] = datetime.now(ZoneInfo(cfg.CONFIG["log_timezone"])).strftime("%Y-%m-%d %H:%M")
    utils.set_serv_settings(guild, settings)
    log("Left guild {} `{}` with {} members".format(guild.name, guild.id, num_members))
    if "leave_inactive" in cfg.CONFIG and guild.id in cfg.CONFIG["leave_inactive"]:
        pass
    else:
        await func.admin_log(
            ":new_moon: Left: **{}** (`{}`) - **{}** members".format(func.esc_md(guild.name), guild.id, num_members),
            client,
        )


async def loop_error_override(Exception):
    """Called if unhandled exception occurs in any of our defined loops"""

    error_text = traceback.format_exc()
    print(error_text)

    error_text = "<@{}> loop error\n```py\n{}".format(cfg.CONFIG["admin_id"], error_text)
    error_text += "\n```"
    try:
        await func.admin_log(error_text, client)
    except:
        pass  # Such programming wow


async def main():
    try:
        async with client:
            await client.start(TOKEN)
    except IdentifyBlocked as e:
        reason, wait = e.args
        log("{}; not connecting for {:.0f}s".format(reason, wait))
        await asyncio.sleep(wait)
        raise SystemExit(1)  # start.sh/systemd starts a fresh process with a fresh streak


discord.utils.setup_logging(root=False)  # what client.run() did by default
try:
    asyncio.run(main())
except KeyboardInterrupt:
    pass
except (discord.LoginFailure, discord.PrivilegedIntentsRequired, discord.ConnectionClosed):
    # Bad token, missing privileged intent, or a non-resumable close code: a restart only spends IDENTIFYs.
    traceback.print_exc()
    raise SystemExit(EXIT_FATAL)
