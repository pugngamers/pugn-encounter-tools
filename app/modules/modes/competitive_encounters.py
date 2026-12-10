"""Competitive natural encounters using the original input-driven modes.

One explicitly authorized target; no Direct RNG or new writes to game memory.
A matching encounter is backed up before capture/collection. No repeat after a
match, unexpected battle, blocked Pokémon or failed save verification.
"""
from pathlib import Path
import time
from collections import Counter
from modules.context import context
from modules.modes._interface import BotModeError, BattleAction
from modules.modes.fishing import FishingMode
from modules.modes.static_soft_resets import StaticSoftResetsMode
from modules.modes.static_gift_resets import StaticGiftResetsMode
from modules.encounter import EncounterInfo,EncounterValue,handle_encounter,log_encounter
from modules.battle_state import EncounterType,BattleOutcome
from modules.memory import GameState,get_game_state
from modules.tasks import get_global_script_context
from modules.player import player_avatar_is_standing_still
from modules.modes.intelligent_capture import finish_capture,record
from special_hunt import MODES,decision
from turbo_common import collection_ids

def live_ids():
    from modules.pokemon_party import get_party
    from modules.pokemon_storage import get_pokemon_storage
    mons=list(get_party())+[slot.pokemon for box in get_pokemon_storage().boxes for slot in box.slots]
    if any(not p.is_valid for p in mons):raise ValueError("A live Pokémon record is invalid. Save review required.")
    return Counter(p.data[:8].hex() for p in mons)

def verify_baseline(s,*,new_identity=None):
    disk=(s["profile"].path/"current_save.sav").read_bytes()
    if disk!=s["before"] or context.emulator.read_save_data()!=disk:
        raise ValueError("The battery save changed during the hunt; stop and review.")
    _,old=collection_ids(disk)
    expected=old.copy()
    if new_identity is not None:expected[new_identity]+=1
    if live_ids()!=expected:
        raise ValueError("Live collection differs from the approved baseline. Save manually and review.")

class CompetitiveEncounter:
    def __init__(self):
        super().__init__()
        self.session=getattr(context,"_special_hunt_pending",None)
        context._special_hunt_pending=None
        self.attempts=0

    def active(self):
        s=self.session
        if (s is None or s["mode"]!=self.name() or context.bot_mode!=self.name()
            or context.profile is not s["profile"] or context.emulator is not s["emulator"]):
            raise BotModeError("Open Intelligent Hunt to authorize this encounter mode again.")
        if time.monotonic()>s["deadline"]:
            raise BotModeError("Encounter hunt time limit reached; original save backup retained.")
        return s

    def stop(self,message):
        context.set_manual_mode()
        context.message=message
        return BattleAction.CustomAction

    def run(self):
        self.active()
        verify_baseline(self.session)
        for _ in super().run():
            self.active()
            yield

    def classify(self,encounter):
        s=self.active()
        p=encounter.pokemon
        context.config.reload_file("catch_block")
        blocked=p.species.name in context.config.catch_block.block_list or p.species_name_for_stats in context.config.catch_block.block_list
        self.attempts+=1
        outcome=decision(s["target"],p,blocked)
        if self.attempts>=s["limit"] and outcome=="reject":
            outcome="review"
        return s,outcome

    def preserve(self,encounter,s,outcome):
        p=encounter.pokemon
        context.emulator.create_save_state("Competitive_Encounter")
        encounter.value=EncounterValue.Shiny if p.is_shiny else EncounterValue.CustomFilterMatch
        encounter.catch_filters_result="Competitive encounter" if outcome=="match" else "Preserved for manual review"
        handle_encounter(encounter,disable_auto_catch=True,do_not_switch_to_manual=True)
        if outcome!="match" or not s["auto"]:
            return False
        return True

    def capture_session(self,s,p):
        identity=p.data[:8].hex()
        # The source save and all existing Pokémon must still be intact.
        gift=s["kind"]=="Gift Pokémon"
        verify_baseline(s,new_identity=identity if gift else None)
        if collection_ids(s["before"])[1][identity]:
            raise ValueError("Target identity is already in the baseline; review manually.")
        capture={"identity":identity,"species":p.species.index,"shiny":bool(p.is_shiny),
                 "before":s["before"],"folder":s["folder"],"remaining":1,
                 "deadline_wall":time.monotonic()+600,"expected_mode":self.name(),
                 "acquisition":"natural","verify_saved_pkhex":True,"gift":gift}
        context._intelligent_capture=capture
        record(capture,"TARGET_MATCHED")
        return capture

    def battle(self,encounter,expected):
        try:
            if encounter is None or not expected(encounter.type):
                return self.stop("Unexpected battle; stopped without attacking or resetting.")
            s,outcome=self.classify(encounter)
            if outcome=="reject":
                encounter.value=EncounterValue.Trash
                # The fixed-encounter mode resets rather than attempting to flee.
                if s["kind"]!="Fishing":
                    log_encounter(encounter)
                    return BattleAction.CustomAction
                return BattleAction.RunAway
            if not self.preserve(encounter,s,outcome):
                return self.stop("Encounter preserved. Review it manually; no further resets.")
            self.capture_session(s,encounter.pokemon)
            encounter.battle_action=BattleAction.Catch
            return BattleAction.Catch
        except Exception as exc:
            return self.stop("Competitive encounter stopped: "+str(exc))

    def on_battle_ended(self,outcome):
        if getattr(context,"_intelligent_capture",None) is not None:
            return
        if outcome is BattleOutcome.Lost:
            self.stop("Battle lost; hunt stopped.")
        elif self.name()==MODES["Fishing"]:
            super().on_battle_ended(outcome)

class CompetitiveFishing(CompetitiveEncounter,FishingMode):
    @staticmethod
    def name():return MODES["Fishing"]
    @staticmethod
    def is_selectable():return False
    def on_battle_started(self,encounter):
        return self.battle(encounter,lambda t:t.is_fishing)

class CompetitiveStatic(CompetitiveEncounter,StaticSoftResetsMode):
    @staticmethod
    def name():return MODES["Static / legendary"]
    @staticmethod
    def is_selectable():return False
    def on_battle_started(self,encounter):
        return self.battle(encounter,lambda t:t is EncounterType.Static)

class CompetitiveGifts(CompetitiveEncounter,StaticGiftResetsMode):
    @staticmethod
    def name():return MODES["Gift Pokémon"]
    @staticmethod
    def is_selectable():return False
    def on_battle_started(self,encounter):
        return self.stop("Unexpected battle during gift hunt; review manually.")
    def on_egg_hatched(self,encounter,party_index):
        self.stop("Unexpected egg hatch; review manually.")
        return True

    def review_gift(self,mon):
        """Called by base gift script only after it actually receives a new party member."""
        try:
            s=self.active()
            identity=mon.data[:8].hex()
            verify_baseline(s,new_identity=identity)
            encounter=EncounterInfo.create(mon,EncounterType.Gift)
            s,outcome=self.classify(encounter)
            # A different fossil/choice must never be silently reset.
            if mon.species.index!=s["target"].species:outcome="review"
            if outcome=="reject":
                encounter.value=EncounterValue.Trash
                log_encounter(encounter)
                return
            if not self.preserve(encounter,s,outcome):
                self.stop("Gift preserved in your party. Save normally in-game.")
                return
            self.capture_session(s,mon)
            # Only dismiss remaining dialogue, never choose a new gift/menu.
            for _ in range(900):
                script=get_global_script_context()
                if get_game_state()==GameState.OVERWORLD and player_avatar_is_standing_still() and not (script and script.is_active):
                    break
                if get_game_state()!=GameState.OVERWORLD:raise ValueError("Unexpected gift state; save manually.")
                context.emulator.press_button("B")
                yield
            else:raise ValueError("Gift dialogue did not finish; save manually.")
            yield from finish_capture(None)
        except Exception as exc:
            from modules.modes.intelligent_capture import stop
            if getattr(context,"_intelligent_capture",None) is not None:stop("Gift collection stopped: "+str(exc))
            else:self.stop("Gift collection stopped: "+str(exc))
