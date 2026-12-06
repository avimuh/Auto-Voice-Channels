import discord
import traceback
from functions import dm_user
from utils import log
from commands.base import Cmd

help_text = [
    [
        ("Usage:", "<PREFIX><COMMAND>\n" "<PREFIX><COMMAND> `COMMAND`"),
        ("Description:", "Get help using this bot, or more information about a particular command."),
        ("Example:", "<PREFIX><COMMAND> template"),
    ]
]


async def _send(channel, author, **kwargs):
    """Send to `channel`; if forbidden, DM `author` why. Returns whether it was sent."""
    try:
        await channel.send(**kwargs)
    except discord.errors.Forbidden:
        log("Forbidden to echo", channel.guild)
        await dm_user(
            author,
            "I don't have permission to send messages in the "
            "`#{}` channel of **{}**.".format(channel.name, channel.guild.name),
        )
        return False
    return True


async def execute(ctx, params):
    channel = ctx["channel"]
    author = ctx["message"].author
    if not params:
        from commands import commands

        e = discord.Embed(color=discord.Color.from_rgb(205, 220, 57))
        e.title = "Auto Voice Channels"
        e.description = (
            "ℹ More info: https://wiki.dotsbots.com/en/commands\n"
            "Run **{}help `COMMAND`** for more info about a particular command.\n\n"
            "❤ If you like this bot and want to help keep it alive, "
            "[support us on Patreon](https://www.patreon.com/pixaal) :slight_smile:".format(ctx["print_prefix"])
        )
        e.add_field(name="Commands:", value=", ".join("`{}`".format(name) for name in sorted(commands)))
        return (await _send(channel, author, embed=e)), "NO RESPONSE"
    else:
        from commands import commands, split_command

        c, _ = split_command(params)
        if c in commands:
            replacements = {
                "<PREFIX>": ctx["print_prefix"],
                "<COMMAND>": c,
                "<USER>": author.mention,
            }
            help_text = commands[c].help_text
            for part in help_text:
                e = discord.Embed(color=discord.Color.from_rgb(205, 220, 57))
                content = None
                if "incorrect_command_usage" in ctx and part == help_text[0]:
                    content = "Incorrect command usage, here's some info about the `{}` command:".format(c)
                if part == help_text[-1]:
                    e.set_footer(
                        text="More help: wiki.dotsbots.com  \nSupport me: patreon.com/pixaal",
                        icon_url=ctx["guild"].me.display_avatar.with_size(32).url,
                    )
                if part == help_text[0]:
                    e.description = "ℹ More info: https://wiki.dotsbots.com/en/commands/" + c
                for i, p in enumerate(part):
                    t = ("⠀\n" + p[0]) if i != 0 and not p[0].startswith(" ·  ") else p[0]
                    d = (p[1] + "\n⠀") if i == len(part) - 1 and part == help_text[-1] else p[1]
                    if t == "title":
                        e.title = d
                    else:
                        for r, rv in replacements.items():
                            t = t.replace(r, rv)
                            d = d.replace(r, rv)
                        e.add_field(name=t, value=d, inline=False)
                try:
                    sent = await _send(channel, author, content=content, embed=e)
                except Exception:
                    log("Failed to echo", channel.guild)
                    print(traceback.format_exc())
                    return False, "NO RESPONSE"
                if not sent:
                    return False, "NO RESPONSE"
            return True, "NO RESPONSE"
        elif c == "expressions":
            e = discord.Embed(color=discord.Color.from_rgb(205, 220, 57))
            e.title = "Template Expressions"
            e.description = (
                "ℹ More info: https://wiki.dotsbots.com/en/expressions\n\n"
                "Expressions add part of the channel name only when a condition is met, "
                "and take the following form:\n"
                "```"
                "{{CONDITION ?? TRUE // FALSE}}"
                "```"
            )
            return (await _send(channel, author, embed=e)), "NO RESPONSE"
        else:
            return False, (
                "`{}` is not a recognized command. Run '**{}help**' "
                "to get a list of commands".format(c, ctx["print_prefix"])
            )


command = Cmd(
    execute=execute,
    help_text=help_text,
)
