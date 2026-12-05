"""Conservative early rejection of non-target gifts in disposable FRLG workers."""
def reject_early(index,expected_count,expected_species=None):
    from turbo_worker import ACTIVE,HANDOFF
    from modules.context import context
    if not ACTIVE or HANDOFF or not context.rom.is_frlg:
        return False
    from modules.memory import read_symbol,get_game_state,GameState
    from modules.pokemon_party import PartyPokemon
    from modules.encounter import EncounterInfo,EncounterValue,handle_encounter
    from modules.battle_state import EncounterType
    from hunt_efficiency import stable_non_target
    records=[]
    for i in range(3):
        if context.bot_mode=="Manual" or get_game_state()!=GameState.OVERWORLD:
            return False
        if read_symbol("gPlayerPartyCount",size=1)[0]!=expected_count:
            return False
        raw=read_symbol("gPlayerParty",offset=index*100,size=100)
        if len(raw)!=100:return False
        records.append(PartyPokemon(raw,index))
        if i!=2:yield
    mon=stable_non_target(records,expected_species)
    if mon is None:return False
    encounter=EncounterInfo.create(mon,EncounterType.Gift)
    if encounter.value is not EncounterValue.Trash:return False
    handle_encounter(encounter,disable_auto_catch=True,do_not_log_battle_action=True)
    return True
