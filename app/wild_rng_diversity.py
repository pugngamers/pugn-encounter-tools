"""Conservative natural frame-timing diversification for cloned wild-hunt workers.

No RNG writes, no save editing. Delay frames let in-game RNG activity diverge;
this is not a guarantee that passive frames change the RNG in every location.
"""
import os
import random
from typing import Generator

_ENABLED = bool(os.environ.get('POKEBOT_WILD_BATCH_CHILD') == '1')
_RANDOM = random.SystemRandom()


def startup_delay() -> Generator:
    if _ENABLED:
        # Different emulated-frame counts, not wall-clock sleep.
        for _ in range(_RANDOM.randint(15, 400)):
            yield


def between_encounter_delay() -> Generator:
    if _ENABLED:
        for _ in range(_RANDOM.randint(5, 160)):
            yield


