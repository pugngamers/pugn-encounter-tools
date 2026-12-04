"""PokeBot Gen3 optional plugin: report encounters to one shared dashboard.

This plugin does not change the game, save, RNG, encounter outcome, or bot mode.
Tested against the plugin interface in the user's PokeBot 20261026.0 upload.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from modules.context import context
from modules.plugin_interface import BotPlugin
from modules.runtime import get_base_path
from modules.modes._interface import BotListener
from modules.memory import GameState
from starter_batch_coordinator import BATCH_ENV, claim_winner, read_winner


class _HeartbeatListener(BotListener):
    def __init__(self, owner: "SharedConsoleMonitorPlugin"):
        self.owner = owner
        self._next_time = 0.0
        self._next_winner_check = 0.0

    def handle_frame(self, bot_mode, frame):
        # Run on *every emulated frame* so an already-finished shiny battle
        # cannot advance to the next wild encounter before the bot is stopped.
        self.owner._stop_after_shiny_battle(frame)
        now = time.monotonic()
        # Every active emulator polls for the winner ~4 times a second.
        if now >= self._next_winner_check:
            self._next_winner_check = now + 0.25
            self.owner._check_for_winner()
        if now >= self._next_time:
            self._next_time = now + 3.0
            self.owner._heartbeat()


class SharedConsoleMonitorPlugin(BotPlugin):
    def __init__(self):
        self._path: Path | None = None
        self._profile_name = "?"
        self._session_id = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self._last_mode = ""
        self._hunt_start_monotonic = time.monotonic()
        self._hunt_start_utc = datetime.now(timezone.utc)
        self._shiny_elapsed_text = None
        self._last_error = 0.0
        self._joined_batch = None
        self._already_shiny = False
        self._shutdown_attempted = False
        # The winning bot may auto-catch the shiny. Do NOT interrupt that
        # sequence, because it can include the game's in-battle handling and
        # PokéBot's optional save_after_catching step.
        self._shiny_battle_pending = False
        self._shiny_battle_finished = False
        self._shiny_battle_outcome = None
        self._shiny_hunt_stopped = False

    def on_profile_loaded(self, profile):
        self._hunt_start_monotonic = time.monotonic()
        self._hunt_start_utc = datetime.now(timezone.utc)
        self._profile_name = profile.path.name
        try:
            directory = get_base_path() / "shared_monitor_data" / "events"
            directory.mkdir(parents=True, exist_ok=True)
            self._path = directory / f"{self._session_id}.jsonl"
            self._emit("started", mode=context.bot_mode)
        except (OSError, ValueError) as exc:
            self._warn(exc)

    def get_additional_bot_listeners(self):
        return [_HeartbeatListener(self)]

    def on_logging_encounter(self, encounter):
        pokemon = encounter.pokemon
        try:
            ivs = pokemon.ivs
            self._emit(
                "encounter",
                species=pokemon.species.name,
                pid=f"{pokemon.personality_value & 0xFFFFFFFF:08X}",
                shiny=bool(pokemon.is_shiny),
                nature=pokemon.nature.name,
                ivs=[ivs.hp, ivs.attack, ivs.defence, ivs.special_attack, ivs.special_defence, ivs.speed],
                shiny_value=int(pokemon.shiny_value),
                mode=encounter.bot_mode,
            )
            if pokemon.is_shiny:
                self._shiny_elapsed_text = self._format_hunt_time()
                self._emit("shiny_hunt_elapsed", elapsed=self._shiny_elapsed_text,
                           hunt_started_at=self._hunt_start_utc.isoformat(timespec="seconds"))
                try:
                    # The existing bottom message may contain Nature, Ability, IV sum.
                    # Append instead of replacing that information.
                    current = str(context.message or "")
                    if "Hunt time:" not in current:
                        context.message = (current + " | " if current else "") + "Hunt time: " + self._shiny_elapsed_text
                except Exception:
                    pass
                # Keep the existing batch-wide shiny shutdown at detection.
                self._already_shiny = True
                self._claim_shiny(pokemon)
                # Wild/static shiny encounters have a battle to finish. Gifts,
                # starters, and eggs are handled separately by PokéBot itself.
                encounter_kind = getattr(getattr(encounter, "type", None), "name", "")
                if encounter_kind not in ("Gift", "Hatched"):
                    self._shiny_battle_pending = True
                    self._shiny_battle_finished = False
                    self._shiny_battle_outcome = None
        except Exception as exc:
            # Monitoring should never be able to crash a shiny hunt.
            self._warn(exc)

    def on_battle_ended(self, outcome):
        """Remember the outcome; let PokéBot finish its catch/save generator.

        The upstream BattleListener invokes this hook when the fight ends,
        *before* all post-battle automation necessarily completes. Switching
        to Manual here would abort an automatic save, so we defer the switch.
        """
        if self._shiny_battle_pending and not self._shiny_battle_finished:
            self._shiny_battle_finished = True
            self._shiny_battle_outcome = getattr(outcome, "name", str(outcome))
            try:
                self._emit("shiny_battle_ended", outcome=self._shiny_battle_outcome)
            except (OSError, ValueError) as exc:
                self._warn(exc)
        return None

    def _stop_after_shiny_battle(self, frame):
        """Make Manual sticky after the battle's catch/save controller exits.

        The main loop invokes frame listeners before advancing bot controllers.
        Thus, once the battle/catch controller has returned (only the original
        bot mode's controller remains), switching here prevents a new hunt.
        """
        if not self._shiny_battle_finished or self._shiny_hunt_stopped:
            return
        try:
            if frame.game_state != GameState.OVERWORLD:
                return
            # The bot mode's root coroutine is normally the sole entry here.
            # Additional entries indicate catch/post-battle/save work is still
            # active. Do not cut those operations short.
            if len(context.controller_stack) > 1:
                return
            if context.bot_mode != "Manual":
                context.set_manual_mode()
            self._shiny_hunt_stopped = True
            outcome = self._shiny_battle_outcome or "Unknown"
            context.message = (
                f"SHINY BATTLE COMPLETE ({outcome}). HUNT STOPPED.\n"
                f"Hunt time: {self._shiny_elapsed_text or self._format_hunt_time()}\n"
                "Check the result, save in-game, and back up this profile."
            )
            self._emit("shiny_hunt_stopped", outcome=outcome, mode="Manual")
            print(
                f"[SharedConsoleMonitor] Shiny battle ended ({outcome}); "
                f"{self._profile_name} is now in Manual mode.", flush=True
            )
        except Exception as exc:
            # Fail safe: don't let a monitor exception kill the winning bot.
            self._warn(exc)

    def _format_hunt_time(self):
        seconds = max(0, int(time.monotonic() - self._hunt_start_monotonic))
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    def _claim_shiny(self, pokemon):
        batch = os.environ.get(BATCH_ENV, "")
        if not batch:
            return  # unrelated bot / manually launched bot: no automatic stop
        try:
            data = {
                "session": self._session_id,
                "profile": self._profile_name,
                "pid_process": os.getpid(),
                "pokemon_pid": f"{pokemon.personality_value & 0xFFFFFFFF:08X}",
                "species": pokemon.species.name,
                "nature": pokemon.nature.name,
                "hunt_elapsed": self._shiny_elapsed_text or self._format_hunt_time(),
                "hunt_started_at": self._hunt_start_utc.isoformat(timespec="seconds"),
                "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            if claim_winner(batch, data):
                self._emit("batch_winner", **data)
                print(f"[Starter batch] SHINY WINNER: {self._profile_name}. All non-shiny peers will shut down.")
            else:
                # Another bot won a near-simultaneous race. Preserve this shiny
                # too rather than destroying another rare encounter.
                self._emit("additional_shiny", **data)
                print(f"[Starter batch] Additional shiny in {self._profile_name}; keeping this window too.")
        except (OSError, ValueError) as exc:
            self._warn(exc)

    def _check_for_winner(self):
        batch = os.environ.get(BATCH_ENV, "")
        if not batch or self._shutdown_attempted:
            return
        try:
            if self._joined_batch != batch:
                self._joined_batch = batch
                self._emit("joined", mode=context.bot_mode)
            winner = read_winner(batch)
            if winner is None or winner.get("session") == self._session_id:
                return
            if self._already_shiny:
                return  # never discard a second shiny found at almost the same time
            self._shutdown_attempted = True
            self._emit("closing", reason="other_batch_instance_found_shiny", winner_profile=winner["profile"])
            self._close_this_non_winner(winner["profile"])
        except (OSError, ValueError) as exc:
            self._warn(exc)

    def _close_this_non_winner(self, winning_profile: str):
        """Run from the main-frame listener, outside the middle of an emulated frame.

        Mirror the upstream PokebotGui._close_window() cleanup, but bypass the
        interactive atexit prompt that can hold open a double-clicked process.
        We never use taskkill or terminate other processes by PID.
        """
        print(f"[Starter batch] Closing {self._profile_name}; winner is {winning_profile}.", flush=True)
        try:
            emulator = context.emulator
            if emulator is not None:
                emulator.shutdown()  # writes normal emulator shutdown state
                context.emulator = None
        except Exception as exc:
            # Never force an exit if the emulator failed to preserve its state.
            self._warn(exc)
            self._shutdown_attempted = False
            try:
                context.set_manual_mode()  # stop hunting but leave window for manual recovery
            except Exception as switch_error:
                self._warn(switch_error)
            return
        os._exit(0)  # equivalent to Pokebot's standard GUI close after shutdown

    def _heartbeat(self):
        try:
            self._emit("heartbeat", mode=context.bot_mode, message=str(context.message)[:130])
        except Exception as exc:
            self._warn(exc)

    def _emit(self, kind, **details):
        if self._path is None:
            return
        message = {
            "event": kind,
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "pid_process": os.getpid(),
            "session": self._session_id,
            "profile": self._profile_name,
            "batch": os.environ.get(BATCH_ENV, "") or None,
            **details,
        }
        # Each process writes to its own file, so no cross-process writer contention.
        with self._path.open("a", encoding="utf-8", buffering=1) as f:
            f.write(json.dumps(message, separators=(",", ":"), ensure_ascii=True) + "\n")

    def _warn(self, exc):
        now = time.monotonic()
        if now - self._last_error > 60:
            self._last_error = now
            # Don't depend on the terminal being visible; never raise from this plugin.
            print(f"[SharedConsoleMonitor] Logging disabled/error: {exc}")
