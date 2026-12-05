"""Natural frame-timing diversification for cloned wild workers."""
import os
import random
from typing import Generator
from hunt_efficiency import Diversity

_ENABLED = os.environ.get('POKEBOT_WILD_BATCH_CHILD') == '1'
_RANDOM = random.SystemRandom()
_feedback=Diversity()

def observe_pid(pid):
    if _ENABLED:_feedback.record(pid)

def update_batch_feedback(ratio):
    if _ENABLED:_feedback.external=max(0.0,min(1.0,float(ratio)))

def startup_delay() -> Generator:
    if _ENABLED:
        for _ in range(_RANDOM.randint(15,400)):yield

def between_encounter_delay() -> Generator:
    if _ENABLED:
        for _ in range(_RANDOM.randint(0,_feedback.delay_ceiling())):yield
