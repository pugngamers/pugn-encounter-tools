"""Opt-in capture of a verified wild target. No direct game memory edits."""
from pathlib import Path
import json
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
from turbo_common import verify_collection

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

def stop(message):
    context._intelligent_capture=None
    context.set_manual_mode()
    context.message=message

def tick():
    s=getattr(context,"_intelligent_capture",None)
    if s is None:return
    if context.bot_mode!=MODE:
        context._intelligent_capture=None
    elif context.frame>s["deadline"]:
        stop("Capture time limit reached. Verified encounter backup preserved.")

class IntelligentCaptureMode(BotMode):
    @staticmethod
    def name():return MODE
    @staticmethod
    def is_selectable():return False

    def __init__(self):
        super().__init__()
        self.session=getattr(context,"_intelligent_capture",None)
        self.outcome=None

    def on_battle_started(self,encounter):
        s=self.session
        if s is None or encounter is None or encounter.type is not EncounterType.Land:
            stop("Unexpected battle type. Continue manually.")
            return BattleAction.CustomAction
        p=encounter.pokemon
        if not p.is_valid or not p.is_shiny or p.is_egg or p.data[:8].hex()!=s["identity"] or p.species.index!=s["species"]:
            stop("Live encounter identity mismatch. Continue manually.")
            return BattleAction.CustomAction
        context.config.reload_file("catch_block")
        if p.species.name in context.config.catch_block.block_list or p.species_name_for_stats in context.config.catch_block.block_list:
            stop("Target is on catch block list. Continue manually.")
            return BattleAction.CustomAction
        handle_encounter(encounter,disable_auto_catch=True,do_not_switch_to_manual=True)
        encounter.battle_action=BattleAction.Catch
        return BattleAction.Catch

    def on_battle_ended(self,outcome):
        self.outcome=outcome

    def run(self):
        s=self.session
        if s is None:
            stop("No verified capture session.")
            return
        while self.outcome is None:yield
        if self.outcome is not BattleOutcome.Caught:
            stop("Capture failed; verified encounter backup retained.")
            return
        while True:
            script=get_global_script_context()
            if get_game_state()==GameState.OVERWORLD and player_avatar_is_standing_still() and not (script is not None and script.is_active):break
            yield
        context.message="Caught target; saving normally in-game and verifying collection."
        yield from save_the_game()
        try:
            for _ in range(180):
                yield
                after=context.emulator.read_save_data()
                disk=(context.profile.path/"current_save.sav").read_bytes()
                if after!=disk:continue
                try:verify_collection(s["before"],after,s["identity"])
                except ValueError:continue
                break
            else:raise ValueError("Saved collection verification failed.")
            out=Path(s["folder"])
            (out/"caught.sav").write_bytes(after)
            context.emulator.create_save_state("Intelligent_Caught")
            (out/"capture.json").write_text(json.dumps({"status":"VERIFIED_CAUGHT_AND_SAVED","identity":s["identity"],"species":s["species"]}),encoding="utf-8")
        except Exception as e:
            stop("Caught target but save verification stopped: "+str(e))
            return
        again=s.get("again")
        stop("Verified target caught and saved. Collection integrity passed.")
        if again is not None and context.gui is not None:
            profile=context.profile;emulator=context.emulator
            def resume():
                if context.profile is profile and context.emulator is emulator and context.bot_mode=='Manual':again()
            context.gui.window.after(100,resume)
