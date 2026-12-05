"""Optional target criteria and manual starter/gift watch; no reset or writes."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Targets:
    species:str=""
    min_perfect:int=0
    def __post_init__(self):
        if not 0<=self.min_perfect<=6:raise ValueError("Perfect-IV minimum must be 0–6")
    def matches(self,mon):
        result=[]
        if mon.possible_shiny:result.append("shiny")
        if mon.perfect_ivs:result.append("six perfect IVs")
        if self.species.strip() and mon.name.casefold()==self.species.strip().casefold():result.append("selected species")
        if self.min_perfect and sum(v==31 for v in mon.ivs)>=self.min_perfect:result.append(f"{self.min_perfect}+ perfect IVs")
        return tuple(result)

class GiftWatch:
    """Armed explicitly. Watches newly acquired party entries only."""
    def __init__(self):
        self.active=False
        self.known=set()
        self.pending=None
        self.stable=0
    @staticmethod
    def key(mon):
        return (mon.species,mon.personality,mon.trainer_id)
    def arm(self,party):
        self.known={self.key(m) for m in party if m}
        self.active=True
        self.pending=None
        self.stable=0
    def observe(self,state,targets):
        if not self.active or state["in_battle"]:return None
        new=[m for m in state["party"] if m and self.key(m) not in self.known]
        if not new:
            self.pending=None
            self.stable=0
            return None
        key=tuple(self.key(m) for m in new)
        self.stable=self.stable+1 if self.pending==key else 1
        self.pending=key
        if self.stable<3:return None
        self.known.update(key)
        for mon in new:
            matches=targets.matches(mon)
            if matches:
                self.active=False
                return mon.name+": "+", ".join(matches)
        return None
