"""Opt-in capture of a verified wild target. No direct game memory edits."""
from pathlib import Path
import json
import time
from modules.context import context
from modules.modes._interface import BotMode, BattleAction
from modules.battle_state import BattleOutcome, EncounterType
from modules.battle_strategies.catch import CatchStrategy
from modules.battle_strategies import TurnAction
from modules.encounter import handle_encounter
from modules.memory import get_game_state, GameState
from modules.modes.util.higher_level_actions import save_the_game
from modules.player import player_avatar_is_standing_still
from modules.tasks import get_global_script_context
from turbo_common import verify_collection, atomic_json, collection_ids

MODE="Verified intelligent capture"

class BallOnlyStrategy(CatchStrategy):
    def decide_turn(self,battle_state):
        ball=self._get_best_poke_ball(battle_state)
        if ball is None:
            context.message="No usable balls. Verified encounter preserved; finish manually."
            return TurnAction.switch_to_manual()
        return TurnAction.use_item(ball)

    def decide_turn_in_double_battle(self,battle_state,battler_index):
        return TurnAction.switch_to_manual()

def record(s,phase,detail=""):
    if s is None:return
    s["phase"]=phase
    message=f"INTELLIGENT_CAPTURE {phase} {detail}"
    print(message,flush=True)
    try:
        folder=Path(s["folder"])
        with (folder/"capture.log").open("a",encoding="utf-8") as f:f.write(message+"\n")
        atomic_json(folder/"capture.json",{"status":phase,"detail":detail,"identity":s["identity"],"species":s["species"],"acquisition":s.get("acquisition","natural"),"remaining":s.get("remaining",1)})
    except OSError as e:print("Capture diagnostic write failed:",e,flush=True)

def interrupt_queue(s,reason):
    if s is not None and s.get("queue_interrupt") is not None:
        try:s["queue_interrupt"](reason)
        except (OSError,ValueError) as e:print("Queue journal needs review:",e,flush=True)

def stop(message,phase="STOPPED"):
    s=getattr(context,"_intelligent_capture",None)
    record(s,phase,message)
    interrupt_queue(s,message)
    context._intelligent_capture=None
    context.set_manual_mode()
    context.message=message

def capture_active():
    s=getattr(context,"_intelligent_capture",None)
    return s is not None and context.bot_mode==s.get("expected_mode",MODE)

def tick():
    s=getattr(context,"_intelligent_capture",None)
    if s is None:return
    if not capture_active():
        record(s,"INTERRUPTED",context.message)
        interrupt_queue(s,context.message)
        context._intelligent_capture=None
    elif time.monotonic()>s["deadline_wall"]:
        stop("Capture time limit reached. Verified encounter backup preserved.")

def live_count(identity):
    from modules.pokemon_party import get_party
    from modules.pokemon_storage import get_pokemon_storage
    party=list(get_party())
    boxed=[slot.pokemon for box in get_pokemon_storage().boxes for slot in box.slots]
    return sum(p.is_valid and p.data[:8].hex()==identity for p in party+boxed)

def finish_capture(outcome):
    """Run directly in the listener's catch controller, after the field is restored."""
    s=getattr(context,"_intelligent_capture",None)
    if s is None:return
    try:
        if outcome is None and s.get("gift"):
            record(s,"GIFT_RECEIVED")
        elif outcome is not None:
            record(s,"BATTLE_FINISHED",outcome.name)
        if not (outcome is BattleOutcome.Caught or (outcome is None and s.get("gift"))):
            stop("Capture failed; verified encounter backup retained.")
            return
        record(s,"WAITING_FOR_FIELD")
        for _ in range(1800):
            script=get_global_script_context()
            if get_game_state()==GameState.OVERWORLD and player_avatar_is_standing_still() and not (script is not None and script.is_active):break
            yield
        else:raise ValueError("Overworld did not become safe for saving.")
        _,old=collection_ids(s["before"])
        count=live_count(s["identity"])
        if count<=old[s["identity"]]:raise ValueError(f"Caught identity absent from live collection: live={count}, baseline={old[s['identity']]}")
        record(s,"LIVE_COLLECTION_VERIFIED",f"count={count}")
        context.message="Caught target; saving normally in-game."
        record(s,"SAVING")
        if s.get("verify_saved_pkhex"):
            from trade_save_guard import ensure_no_trade
            ensure_no_trade()
            from modules.modes.competitive_encounters import live_ids
            expected=old.copy();expected[s["identity"]]+=1
            if live_ids()!=expected:raise ValueError("Unexpected collection change; save manually after review.")
            if context.emulator.read_save_data()!=s["before"] or (context.profile.path/"current_save.sav").read_bytes()!=s["before"]:
                raise ValueError("Baseline battery save changed; review before saving.")
        context.emulator.clear_autosave_inputs()
        steps=save_the_game()
        try:
            for _ in range(3600):
                try:next(steps)
                except StopIteration:break
                yield
            else:raise ValueError("In-game save menu did not finish.")
        finally:
            steps.close()
            context.emulator.clear_autosave_inputs()
        record(s,"VERIFYING_FLASH")
        reason="Flash not committed yet"
        for _ in range(900):
            yield
            try:
                after=context.emulator.read_save_data()
                disk=(context.profile.path/"current_save.sav").read_bytes()
                if after!=disk:
                    reason="Native flash and on-disk battery bytes differ"
                    continue
                verify_collection(s["before"],disk,s["identity"])
                break
            except (OSError,ValueError) as e:reason=str(e)
        else:raise ValueError("Saved collection verification failed: "+reason)
        out=Path(s["folder"])
        (out/"caught.sav").write_bytes(disk)
        context.emulator.create_save_state("Intelligent_Caught")
        if s.get("verify_saved_pkhex"):
            from verified_pk3 import saved_exports
            from wireless_trade import check_record
            from modules.runtime import get_base_path
            matches=saved_exports(disk,s["identity"])
            if len(matches)!=1:raise ValueError("Saved target ambiguous; saved backup retained.")
            path=out/"caught.pk3";path.write_bytes(matches[0])
            check_record(Path(get_base_path())/"intelligent_engine"/"PugN.PKHeXCheck.exe",path)
            record(s,"PKHEX_VERIFIED")
        record(s,"VERIFIED_CAUGHT_AND_SAVED")
        again=s.get("again")
        queue_error=None
        if s.get("queue_finish") is not None:
            try:s["queue_finish"]()
            except (OSError,ValueError) as e:
                queue_error=str(e);again=None
                print("Verified save kept; queue stopped:",e,flush=True)
        profile=context.profile;emulator=context.emulator
        context._intelligent_capture=None
        context.set_manual_mode()
        context.message="Verified target caught and saved. Collection integrity passed."+(" Queue stopped: "+queue_error if queue_error else "")
        if again is not None:
            from modules.main import work_queue
            def resume():
                if context.profile is profile and context.emulator is emulator and context.bot_mode=="Manual":
                    record(s,"REPEAT_STARTING")
                    try:again()
                    except Exception as e:
                        record(s,"REPEAT_FAILED",str(e))
                        context.message="Repeat failed: "+str(e)
                    else:
                        # Keep the durable capture status in capture.json.
                        record(s,"VERIFIED_CAUGHT_AND_SAVED","Repeat dialog returned.")
                else:
                    record(s,"VERIFIED_CAUGHT_AND_SAVED","Repeat cancelled: active profile or mode changed.")
            work_queue.put_nowait(resume)
    except Exception as e:
        stop("Post-capture stopped: "+str(e),"POST_CAPTURE_FAILED")

class IntelligentCaptureMode(BotMode):
    @staticmethod
    def name():return MODE
    @staticmethod
    def is_selectable():return False

    def __init__(self):
        super().__init__()
        self.session=getattr(context,"_intelligent_capture",None)
        record(self.session,"MODE_STARTED")

    def on_battle_started(self,encounter):
        s=self.session
        if s is None or encounter is None or encounter.type is not EncounterType.Land:
            stop("Unexpected battle type. Continue manually.")
            return BattleAction.CustomAction
        p=encounter.pokemon
        if not p.is_valid or bool(p.is_shiny)!=s.get("shiny",True) or p.is_egg or p.data[:8].hex()!=s["identity"] or p.species.index!=s["species"]:
            stop("Live encounter identity mismatch. Continue manually.")
            return BattleAction.CustomAction
        context.config.reload_file("catch_block")
        if p.species.name in context.config.catch_block.block_list or p.species_name_for_stats in context.config.catch_block.block_list:
            stop("Target is on catch block list. Continue manually.")
            return BattleAction.CustomAction
        handle_encounter(encounter,disable_auto_catch=True,do_not_switch_to_manual=True)
        record(s,"IDENTITY_VERIFIED","Starting ball-only capture")
        encounter.battle_action=BattleAction.Catch
        return BattleAction.Catch

    def on_battle_ended(self,outcome):
        record(self.session,"BATTLE_OUTCOME",outcome.name)

    def run(self):
        # The battle listener owns the complete catch -> save sequence.
        # Keep the base mode alive without depending on an outcome callback.
        while context.bot_mode==MODE:
            yield
