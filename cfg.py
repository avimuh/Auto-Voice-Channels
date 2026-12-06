import os
from utils import get_config

SCRIPT_DIR = os.path.dirname(os.path.realpath(__file__))
INVITE_LINK = "https://discordapp.com/api/oauth2/authorize?client_id=@@CID@@&permissions=286280784&scope=bot%20applications.commands"

# Store settings so we don't have to read them from drive all the time
GUILD_SETTINGS = {}

# Track writes in progress so we don't exit during a write operation
WRITES_IN_PROGRESS = []

# Dict to keep track of channel ids that are busy to them to prevent duplicate requests and potential errors.
# {"channel_id": "epoch time requested"}
CURRENT_REQUESTS = {}

# discord.py's Guild.move()/edit(position=...) bulk-writes positions for every channel in a
# category, computed from a client-side cache snapshot that isn't patched until the gateway
# echoes the change back. Two concurrent moves in the same category race on that snapshot and
# can corrupt each other's ordering (e.g. a new channel landing between a private channel and
# its own waiting room). Serialize position-mutating calls per guild to close that window.
POSITION_LOCKS = {}

# Same as above but to prevent user spam join abuse
# {"user_id": "epoch time requested"}
USER_REQUESTS = {}
USER_ABUSE_EVENTS = {}
ABUSE_THRESHOLD = 4

VOTEKICKS = {}

# In case we need to store actual channel names when template/game/user name contains illegal characters.
ATTEMPTED_CHANNEL_NAMES = {}

# Dict of message IDs with timestamp to avoid spamming error messages several times in a row
ERROR_MESSAGES = {}
DM_ERROR_MESSAGES = {}
IGNORE_FOR_DELETION = []

SERVER_LOCATION = "Unknown"

TIMINGS = {}

CONFIG = get_config()

CONFIG.setdefault("loop_interval", 7)
