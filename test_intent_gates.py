"""Regression test for intent-gated features.

Discord now requires verification before a bot can use privileged intents (Server
Members, Presence, Message Content), so this bot runs with them off in most deployments.
Commands that need a disabled intent should refuse with a clear message instead of
crashing or silently doing nothing, and member lookups should fall back to Discord's
intent-free REST API (fetch_member/query_members) instead of relying on a member cache
that will be empty or partial.

Run directly: python3 test_intent_gates.py
"""
import asyncio

import cfg  # noqa: F401 - import before utils, see cfg.py:2 circular import
import discord
import utils
import commands


class FakeResponse:
    status = 404
    reason = "Not Found"


class FakeMember:
    def __init__(self, id, name, bot=False):
        self.id = id
        self.name = name
        self.display_name = name
        self.discriminator = "0"
        self.bot = bot
        self.mention = "<@{}>".format(id)


class FakeGuild:
    def __init__(self, cached, remote, member_count=None, chunked=False):
        self.members = cached
        self.member_count = member_count
        self.chunked = chunked
        self.fetched = []
        self.queries = []
        self._remote = remote

    def get_member(self, uid):
        for m in self.members:
            if m.id == uid:
                return m
        return None

    async def fetch_member(self, uid):
        self.fetched.append(uid)
        for m in self._remote:
            if m.id == uid:
                return m
        raise discord.NotFound(FakeResponse(), "Unknown Member")

    async def query_members(self, query, limit):
        self.queries.append(query)
        return [m for m in self._remote if m.name.lower().startswith(query.lower())]


class FakeClient:
    def __init__(self, intents):
        self.intents = intents


async def demo():
    ok, msg = await commands.run(
        "asip", {"client": FakeClient(discord.Intents.none()), "print_prefix": "/"}, []
    )
    assert ok is False
    assert "`/asip`" in msg and "**Presence**" in msg

    alice = FakeMember(1, "alice")

    g = FakeGuild([], [alice])
    assert await utils.get_user_in_guild("<@1>", g) is alice
    assert g.fetched == [1]

    assert await utils.get_user_in_guild("<@!2>", FakeGuild([], [alice])) is False

    g = FakeGuild([], [alice])
    assert await utils.get_user_in_guild("alice", g) is alice
    assert g.queries == ["alice"]

    bob = FakeMember(3, "bob")
    g = FakeGuild([bob], [])
    assert await utils.get_user_in_guild("bob", g) is bob
    assert g.queries == []

    g = FakeGuild([], [alice])
    assert await utils.get_user_in_guild("#1234", g) is False
    assert g.queries == []

    assert "**Presence**" in utils.presence_template_note("## [@@game_name@@]", discord.Intents.none())
    assert "**Presence**" in utils.presence_template_note("{{GAME:Left 4 Dead ?? x}}", discord.Intents.none())
    assert utils.presence_template_note("@@creator@@'s room", discord.Intents.none()) == ""
    assert utils.presence_template_note("## [@@game_name@@]", discord.Intents.all()) == ""

    assert utils.num_members(FakeGuild([FakeMember(9, "b", bot=True)], [], member_count=1234)) == 1234
    assert (
        utils.num_members(FakeGuild([alice, FakeMember(9, "b", bot=True)], [], member_count=2, chunked=True)) == 1
    )


if __name__ == "__main__":
    asyncio.run(demo())
    print("OK")
