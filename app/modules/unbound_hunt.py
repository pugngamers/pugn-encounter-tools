"""Conservative encounter counter and stop-on-target logic.

This is an assist for manual hunting, not an unattended flee/catch bot.
No game memory writes or simulated controller actions.
"""
from dataclasses import dataclass

@dataclass(frozen=True)
class HuntEvent:
    number:int
    names:tuple
    matches:tuple

class EncounterTracker:
    def __init__(self):
        self.count=0
        self.battles=0
        self._key=None
        self._stable=0
        self._counted=False
        self._outside=True

    def observe(self,snapshot,*,shiny=True,perfect=True):
        if not snapshot["in_battle"]:
            self._key=None
            self._stable=0
            self._counted=False
            self._outside=True
            return None
        if not self._outside or self._counted:
            return None
        if not snapshot["ordinary_wild"] or not snapshot["active_opponents"]:
            self._key=None
            self._stable=0
            return None
        mons=snapshot["active_opponents"]
        expected=2 if snapshot["battler_count"]==4 else 1
        if len(mons)!=expected:
            self._key=None
            self._stable=0
            return None
        key=tuple((m.species,m.personality,m.trainer_id,m.ivs) for m in mons)
        self._stable=self._stable+1 if key==self._key else 1
        self._key=key
        if self._stable<3:
            return None
        self._counted=True
        self.battles+=1
        self.count+=len(mons)
        matches=[]
        for m in mons:
            # Treat the first match conservatively: the UI pauses instead of
            # issuing another key, leaving all battle decisions to the user.
            if shiny and m.possible_shiny:
                matches.append(m.name+" (shiny)")
            if perfect and m.perfect_ivs:
                matches.append(m.name+" (perfect IVs)")
        return HuntEvent(self.count,tuple(m.name for m in mons),tuple(matches))

    def reset(self,*,in_battle=False):
        self.count=self.battles=0
        self._key=None
        self._stable=0
        self._counted=False
        self._outside=not in_battle
