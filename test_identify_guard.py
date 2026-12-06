"""Regression test for the IDENTIFY storm guard.

Discord resets a bot's token after 1000 gateway IDENTIFY calls in 24h, and discord.py's
before_identify_hook re-IDENTIFYs every 5s forever when Discord keeps answering with
INVALID_SESSION (opcode 9). utils.identify_blocker() stops both: it trips after 5
IDENTIFYs in a row got no READY, and it never lets the bot dip below a reserve of the
daily session-start budget Discord reports via get_bot_gateway().

Run directly: python3 test_identify_guard.py
"""
import asyncio

import cfg
import utils


class FakeHTTP:
    def __init__(self, remaining):
        self.remaining = remaining
        self.calls = 0

    async def get_bot_gateway(self):
        self.calls += 1
        limit = {"total": 1000, "remaining": self.remaining, "reset_after": 60000, "max_concurrency": 1}
        return 1, "wss://gateway.discord.gg", limit


async def demo():
    assert await utils.identify_blocker(FakeHTTP(900), 1, 100) is None

    assert await utils.identify_blocker(FakeHTTP(100), 1, 100) is None  # boundary: remaining == reserve is allowed

    reason, wait = await utils.identify_blocker(FakeHTTP(99), 1, 100)
    assert wait == 60.0
    assert "99/1000" in reason

    assert await utils.identify_blocker(FakeHTTP(900), 5, 100) is None

    http = FakeHTTP(900)
    reason, wait = await utils.identify_blocker(http, 6, 100)
    assert wait == 900
    assert http.calls == 0  # the streak check short-circuits the REST call


if __name__ == "__main__":
    asyncio.run(demo())
    print("OK")
