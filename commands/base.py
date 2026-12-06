import dataclasses


@dataclasses.dataclass
class Cmd:
    help_text: list
    execute: object
    params_required: int = 0
    voice_required: bool = False
    creator_only: bool = False
    trusted_ok: bool = False
    admin_required: bool = False
    administrator_required: bool = False
    intents_required: tuple = ()  # discord.Intents attribute names; run() refuses the command if one is off
