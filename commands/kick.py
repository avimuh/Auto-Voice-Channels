import asyncio
import cfg
import discord
import utils
import functions as func
from commands.base import Cmd
from time import time

help_text = [
    [
        ("Usage:", "```<PREFIX><COMMAND> @USER```" "```<PREFIX><COMMAND> @USER\nREASON```"),
        (
            "Description:",
            "If you're the creator of this channel, or have the **Move Members** permission (e.g. a moderator or "
            "admin), this disconnects a user from your channel immediately - they can rejoin right away.\n\n"
            "Otherwise, this initiates a **votekick** instead: **more than half** of the remaining users must vote yes "
            "in order for the member to be kicked.\n\n"
            "Use `<PREFIX>block` instead if you also want to prevent the user from rejoining or chatting in the "
            "channel.\n\n"
            "The person who initially created the channel cannot be kicked (unless they leave voluntarily and later "
            'return, in which case the "creator" of the channel is reassigned to the person who was at the top of the '
            "channel when they left.)",
        ),
        (
            "Examples:",
            "```<PREFIX><COMMAND> @pixaal```"
            "```<PREFIX><COMMAND> pixaal#1234\nBeing mean :(```"
            "```<PREFIX><COMMAND> pixaal\nSound board abuse```",
        ),
    ]
]


VOTE_SECONDS = 120


def votekick_embed(vk):
    return discord.Embed(
        title="‼ Votekick ‼",
        description=(
            "{initiator} has initiated a votekick against {offender}.{reason}\n\n"
            "{participants}: press **Vote to kick** below (press it again to withdraw your vote), "
            "or ignore this message to vote **No**.\n\n"
            "You have **2 minutes** to vote. A majority vote ({req}/{tot}) is required.\n"
            "{initiator} your vote is automatically counted. Votes by users not in your channel will be ignored."
        ).format(
            initiator=vk["initiator"].mention,
            offender=vk["offender"].mention,
            reason=(" Reason: **{}**".format(vk["reason"]) if vk["reason"] else ""),
            participants=" ".join(m.mention for m in vk["participants"]),
            req=vk["required_votes"],
            tot=len(vk["participants"]) + 1,
        ),
    ).add_field(name="Votes", value="{}/{}".format(len(vk["in_favor"]), vk["required_votes"]))


class VotekickView(discord.ui.View):
    """One toggle button. The view owns the whole vote: counting, the kick, and the hard 2-minute deadline."""

    def __init__(self, vk):
        # timeout=None: discord.py's timeout is idle-based and refreshes on every press; _expire() is the deadline.
        super().__init__(timeout=None)
        self.vk = vk

    async def _finish(self, text, interaction=None):
        self.stop()
        cfg.VOTEKICKS.pop(self.vk["message"].id, None)
        try:
            if interaction is not None:
                await interaction.response.edit_message(content=text, embed=None, view=None)
            else:
                await self.vk["message"].edit(content=text, embed=None, view=None)
        except discord.HTTPException:
            pass

    async def _expire(self):
        await asyncio.sleep(VOTE_SECONDS)
        if not self.is_finished():
            await self._finish(
                "‼ **Votekick** timed out: Insufficient votes received ({0}/{1}), required: {2}/{1}.".format(
                    len(self.vk["in_favor"]), len(self.vk["participants"]) + 1, self.vk["required_votes"]
                )
            )

    @discord.ui.button(
        label="Vote to kick", emoji="✅", style=discord.ButtonStyle.danger, custom_id="avc_vk:vote"
    )
    async def vote(self, interaction, button):
        # self.vk is None on the instance registered for persistence: this press is on a vote whose
        # state died with the last restart, and its 2-minute window is long gone either way.
        vk = self.vk if self.vk is not None else cfg.VOTEKICKS.get(interaction.message.id)
        if vk is None:
            await interaction.response.edit_message(
                content="‼ **Votekick** expired - I restarted while the vote was running.",
                embed=None,
                view=None,
            )
            return
        user = interaction.user
        if user not in vk["participants"]:
            await interaction.response.send_message(
                "Only the other members of the voice channel can vote "
                "(the initiator's vote is counted automatically).",
                ephemeral=True,
            )
            return
        if user in vk["in_favor"]:
            vk["in_favor"].remove(user)
            await interaction.response.edit_message(embed=votekick_embed(vk))
            return
        vk["in_favor"].append(user)
        func.log("{} voted to kick {}".format(user.display_name, vk["offender"].display_name), interaction.guild)
        if len(vk["in_favor"]) < vk["required_votes"]:
            await interaction.response.edit_message(embed=votekick_embed(vk))
            return
        try:
            await func.kick_from_channel(interaction.guild, vk["voice_channel"], vk["offender"], vk["initiator"])
        except Exception as e:
            await self._finish(
                "‼ **Votekick** failed - A `{}` error was encountered.".format(type(e).__name__), interaction
            )
            return
        await self._finish(
            "‼ **Votekick** ‼\n{} was **kicked** from {}'s channel.{}".format(
                vk["offender"].mention,
                vk["initiator"].mention,
                ("\nReason: **{}**".format(vk["reason"]) if vk["reason"] else ""),
            ),
            interaction,
        )


async def execute(ctx, params):
    params_str = " ".join(params).strip()
    guild = ctx["guild"]
    settings = ctx["settings"]
    author = ctx["message"].author
    vc = ctx["voice_channel"]
    name, sep, reason = params_str.partition("\n")
    reason = reason if sep else None

    user = utils.get_user_in_channel(name, vc)

    if not user:
        return False, 'Can\'t find any user in your channel with the name "{}".'.format(name)
    creator_id = utils.get_creator_id(settings, vc)
    if user.id == creator_id:
        return False, "You cannot kick the creator of this channel."
    if user == author:
        return False, "Please don't kick yourself :frowning:"
    protected = set(settings.get("protected_roles", []))
    if protected and any(r.id in protected for r in user.roles):
        return False, "{} is a protected moderator and cannot be kicked.".format(func.esc_md(user.display_name))

    can_move_members = vc.permissions_for(author).move_members
    is_trusted = utils.is_trusted(settings, vc, author.id)
    participants = [m for m in vc.members if m not in [author, user] and not m.bot]
    if author.id == creator_id or can_move_members or is_trusted or not participants:
        # Channel owner / server admin - or nobody else present to vote: kick immediately, no vote needed.
        try:
            await func.kick_from_channel(guild, vc, user, author)
        except discord.errors.Forbidden:
            return False, "I don't have permission to disconnect that user from voice."
        return True, (
            "{} was **kicked** from the channel.{}".format(
                func.esc_md(user.display_name),
                " Reason: **{}**".format(func.esc_md(reason)) if reason else "",
            )
        )

    required_votes = (len(participants) + 1) // 2 + 1
    vk = {
        "initiator": author,
        "participants": participants,
        "required_votes": required_votes,
        "offender": user,
        "reason": reason,
        "in_favor": [author],
        "voice_channel": vc,
        "message": None,
        "end_time": time() + VOTE_SECONDS,
    }
    view = VotekickView(vk)
    try:
        vk["message"] = await ctx["message"].channel.send(
            content=" ".join(m.mention for m in participants), embed=votekick_embed(vk), view=view
        )
    except discord.errors.Forbidden:
        return False, "I don't have permission to reply to your kick command."
    cfg.VOTEKICKS[vk["message"].id] = vk
    view.expiry = asyncio.create_task(view._expire())  # held on the view so the task isn't garbage-collected
    await func.server_log(
        guild,
        '👢 {} (`{}`) initiated a votekick against **{}** (`{}`) in "**{}**". Reason: *{}*.'.format(
            func.user_hash(author), author.id, func.user_hash(user), user.id, vc.name, reason
        ),
        1,
        settings,
    )
    return True, "NO RESPONSE"


command = Cmd(
    execute=execute,
    help_text=help_text,
    params_required=1,
    voice_required=True,
)
