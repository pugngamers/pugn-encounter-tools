from typing import Generator

from modules.player import get_player_avatar
from modules.battle_state import BattleOutcome
from ._interface import BotMode
from ._asserts import assert_player_has_poke_balls, assert_boxes_or_party_can_fit_pokemon
from .util import apply_white_flute_if_available, spin
from wild_rng_diversity import startup_delay, between_encounter_delay


class SpinMode(BotMode):
    @staticmethod
    def name() -> str:
        return "Spin"

    @staticmethod
    def is_selectable() -> bool:
        return get_player_avatar().map_location.has_encounters

    def __init__(self):
        self._wild_diversity_completed_battles = 0

    def on_battle_ended(self, outcome: "BattleOutcome") -> None:
        self._wild_diversity_completed_battles += 1
        if outcome is not BattleOutcome.Lost:
            assert_player_has_poke_balls()
            assert_boxes_or_party_can_fit_pokemon()

    def run(self) -> Generator:
        assert_player_has_poke_balls()
        assert_boxes_or_party_can_fit_pokemon()
        yield from apply_white_flute_if_available()
        yield from startup_delay()
        handled = self._wild_diversity_completed_battles
        while True:
            yield from spin(stop_condition=lambda: self._wild_diversity_completed_battles > handled)
            handled = self._wild_diversity_completed_battles
            yield from between_encounter_delay()
