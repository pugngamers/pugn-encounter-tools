"""Natural encounter filters for FRLG fishing, fixed battles and gifts and egg hatching.

No emulator imports: strict filter policy can be tested without a ROM.
"""
from dataclasses import dataclass
from intelligent_hunt import validate_species_preset, ivs

MODES={"Fishing":"Competitive fishing","Static / legendary":"Competitive static","Gift Pokémon":"Competitive gifts","Egg hatching":"Competitive eggs","Togepi egg":"Competitive Togepi"}
GIFT_SPECIES={"Kanto Fossils":("Omanyte","Kabuto","Aerodactyl"),
              "Lapras":("Lapras",),"Hitmonlee":("Hitmonlee",),"Hitmonchan":("Hitmonchan",),
              "Eevee":("Eevee",),"Magikarp":("Magikarp",)}
ROD_TABLES={"Old Rod":"old_rod_encounters","Good Rod":"good_rod_encounters","Super Rod":"super_rod_encounters"}

@dataclass(frozen=True)
class Target:
    species:int
    nature:str
    ability:str
    gender:str
    minimum:tuple
    maximum:tuple
    total:int
    shiny:bool

    @classmethod
    def make(cls, species, fields, shiny):
        p=validate_species_preset(species,fields)
        if type(shiny) is not bool:raise ValueError("Choose a valid shiny requirement.")
        return cls(species.index,p["nature"],p["ability"],p["gender"],ivs(p["minimum"]),
                   ivs(p["maximum"]),int(p["min_total"]),shiny)

def decision(target,pokemon,blocked=False):
    """Never discard a shiny, invalid record, or explicitly blocked target."""
    if not pokemon.is_valid or pokemon.is_egg:return "review"
    v=pokemon.ivs
    stats=(v.hp,v.attack,v.defence,v.special_attack,v.special_defence,v.speed)
    gender=pokemon.gender.title() if pokemon.gender else "Genderless"
    match=(pokemon.species.index==target.species and
           (not target.shiny or pokemon.is_shiny) and
           (target.nature=="Any" or pokemon.nature.name==target.nature) and
           (target.ability=="Any" or pokemon.ability.name==target.ability) and
           (target.gender=="Any" or gender==target.gender) and
           sum(stats)>=target.total and
           all(a<=b<=c for a,b,c in zip(target.minimum,stats,target.maximum)))
    if match:return "review" if blocked else "match"
    return "review" if pokemon.is_shiny else "reject"

def fish_species(table,rod):
    if table is None or not table.fishing_encounter_rate or rod not in ROD_TABLES:return ()
    return tuple(sorted({e.species.name for e in getattr(table,ROD_TABLES[rod]) if e.encounter_rate>0}))

def valid_mode(kind,name):
    return MODES.get(kind)==name


def egg_result(target,pokemon,blocked=False,repeatable=False):
    """Retain all nonmatching daycare/owned eggs; only gift reset can retry."""
    outcome=decision(target,pokemon,blocked)
    if pokemon.species.index!=target.species:
        return "review"
    return "review" if outcome=="reject" and not repeatable else outcome
