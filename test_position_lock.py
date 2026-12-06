"""Regression test for the voice-channel placement race condition.

discord.py's GuildChannel.move() reads a client-side snapshot of guild.channels, computes
positions for every channel in the category, and bulk-writes them; the local cache isn't
updated until the gateway echoes the change back. Two concurrent move() calls in the same
category (e.g. a new secondary channel being created while another user privatizes theirs)
can each compute from a stale snapshot and corrupt each other's ordering - concretely, a new
channel landing between a private channel and its own "waiting room" channel.

functions.position_lock() + functions.patch_local_position() close that window: the lock
serializes move() calls per guild, and the patch updates the local cache synchronously
(instead of waiting for the gateway) so the next locked call sees accurate positions.

Run directly: python3 test_position_lock.py
"""
import asyncio
import random

from discord.abc import GuildChannel

import functions as func


class FakeGuild:
    def __init__(self, id):
        self.id = id
        self.channels = []


class FakeChannel(GuildChannel):
    _sorting_bucket = 2  # voice

    def __init__(self, id, guild, category_id, position):
        self.id, self.guild, self.category_id, self.position = id, guild, category_id, position


class GuildGateway:
    """Models Discord's documented in-order-per-guild gateway delivery."""

    def __init__(self):
        self.queue = asyncio.Queue()
        self.task = asyncio.ensure_future(self._deliver())

    async def _deliver(self):
        while True:
            await (await self.queue.get())()


class FakeHTTP:
    def __init__(self, guild, gateway, ack_delay, echo_delay):
        self.guild, self.gateway, self.ack_delay, self.echo_delay = guild, gateway, ack_delay, echo_delay

    async def bulk_channel_update(self, guild_id, payload, reason=None):
        await asyncio.sleep(self.ack_delay)  # server commits synchronously within the HTTP round-trip

        async def echo():
            await asyncio.sleep(self.echo_delay)
            by_id = {c.id: c for c in self.guild.channels}
            for row in payload:
                by_id[row["id"]].position = row["position"]

        await self.gateway.queue.put(echo)  # enqueued (and delivered) in ack order


class FakeState:
    def __init__(self, http):
        self.http = http


async def _one_trial(seed, use_fix):
    random.seed(seed)
    guild = FakeGuild(10_000 + seed)
    gateway = GuildGateway()
    primary = FakeChannel(1, guild, 100, 0)
    private_channel = FakeChannel(2, guild, 100, 1)
    guild.channels = [primary, private_channel]

    def jittered_state():
        return FakeState(FakeHTTP(guild, gateway, random.uniform(0.001, 0.008), random.uniform(0.001, 0.008)))

    for ch in (primary, private_channel):
        ch._state = jittered_state()

    async def move(channel, **kwargs):
        ctx = func.position_lock(guild) if use_fix else asyncio.Lock()
        async with ctx:
            await channel.move(**{k: v for k, v in kwargs.items() if k != "patch"})
            if use_fix:
                func.patch_local_position(channel, **kwargs["patch"])

    async def privatize():
        # Mirrors commands/private.py: create a "⇩ Join" waiting-room channel, place it above the
        # now-private channel.
        waiting_room = FakeChannel(3, guild, 100, None)
        waiting_room._state = jittered_state()
        guild.channels.append(waiting_room)
        waiting_room.position = len(guild.channels) - 1
        await move(waiting_room, before=private_channel, patch={"before": private_channel})

    async def create_new_secondary():
        # Mirrors functions.create_secondary: a different user joins the primary moments later.
        await asyncio.sleep(random.uniform(0, 0.003))
        new_secondary = FakeChannel(4, guild, 100, None)
        new_secondary._state = jittered_state()
        guild.channels.append(new_secondary)
        new_secondary.position = len(guild.channels) - 1
        await move(new_secondary, category=None, after=primary, patch={"after": primary})

    await asyncio.gather(privatize(), create_new_secondary())
    await asyncio.sleep(0.04)
    gateway.task.cancel()
    order = [c.id for c in sorted(guild.channels, key=lambda c: (c.position, c.id))]
    # Invariant: the private channel (2) and its own waiting room (3) must stay adjacent - no
    # other channel (in particular the newly created one, 4) may land between them.
    return abs(order.index(2) - order.index(3)) == 1


async def demo():
    trials = 80
    corrupted_without_fix = 0
    for s in range(trials):
        if not await _one_trial(s, use_fix=False):
            corrupted_without_fix += 1
    corrupted_with_fix = 0
    for s in range(trials):
        if not await _one_trial(s + 1_000_000, use_fix=True):
            corrupted_with_fix += 1

    print(f"without position_lock/patch_local_position: {corrupted_without_fix}/{trials} corrupted")
    print(f"with position_lock/patch_local_position:    {corrupted_with_fix}/{trials} corrupted")

    # The bug is timing-dependent - demand it show up often enough to prove the harness models the
    # real race, and demand the real fix eliminates it outright.
    assert corrupted_without_fix > trials // 10, "harness no longer reproduces the race - re-check timings"
    assert corrupted_with_fix == 0, "position_lock/patch_local_position no longer prevents the race"


if __name__ == "__main__":
    asyncio.run(demo())
    print("OK")
