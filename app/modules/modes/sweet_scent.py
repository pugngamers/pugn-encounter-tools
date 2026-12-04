from typing import Generator

from modules.battle_state import BattleOutcome
from modules.menuing import use_field_move
from modules.player import get_player_avatar
from ._asserts import assert_player_has_poke_balls, assert_boxes_or_party_can_fit_pokemon
from ._interface import BotMode
from wild_rng_diversity import startup_delay, between_encounter_delay


class SweetScentMode(BotMode):
    @staticmethod
    def name() -> str:
        return "Sweet Scent"

    @staticmethod
    def is_selectable() -> bool:
        return get_player_avatar().map_location.has_encounters

    def on_battle_ended(self, outcome: "BattleOutcome") -> None:
        if outcome is not BattleOutcome.Lost:
            assert_player_has_poke_balls()
            assert_boxes_or_party_can_fit_pokemon()

    def run(self) -> Generator:
        assert_player_has_poke_balls()
        assert_boxes_or_party_can_fit_pokemon()
        yield from startup_delay()
        while True:
            yield from between_encounter_delay()
            yield from use_field_move("Sweet Scent")
