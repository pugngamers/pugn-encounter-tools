"""Experimental, fail-closed ownership coordinator for a future MT7922 helper.

This module does not bind drivers, start a privileged process or perform RF I/O.
The injected helper contract is deliberately separate from PokeLDN and from the
production ESP32 path. No live helper is registered in this build.
"""
from dataclasses import dataclass
from enum import Enum
from threading import Lock
from typing import Protocol
import time

class State(str,Enum):
    IDLE="idle"
    PREFLIGHT="preflight"
    ACQUIRING="acquiring"
    ACTIVE="active"
    RELEASING="releasing"
    RECOVERY_REQUIRED="recovery_required"

@dataclass(frozen=True)
class Inventory:
    original_ally_x: bool
    matching_devices: int
    signed_oem_driver: bool
    backup_verified: bool
    competing_service_stopped: bool
    competing_radio_absent: bool
    recovery_available: bool

@dataclass(frozen=True)
class Lease:
    token: str
    pid: int
    deadline: float

@dataclass(frozen=True)
class Recovery:
    firmware_stopped: bool
    original_driver_bound: bool
    windows_wifi_connected: bool

class Helper(Protocol):
    def inventory(self) -> Inventory: ...
    def acquire(self, deadline: float) -> Lease: ...
    def hello(self, lease: Lease, deadline: float): ...
    def release(self, lease: Lease | None, deadline: float) -> Recovery: ...

class RadioManagerError(RuntimeError): pass

class RadioManager:
    """One lease per coordinator. A future privileged helper must enforce
    system-wide exclusion, deadlines, process identity and crash recovery
    independently; this process-local lock is not a hardware ownership lock.
    """
    def __init__(self, helper: Helper | None = None, clock=time.monotonic):
        self._helper=helper
        self._clock=clock
        self._lock=Lock()
        self.state=State.IDLE
        self.last_recovery=None

    def run_handshake(self, seconds=20):
        if not 1<=seconds<=30:raise ValueError("Lease duration must be 1-30 seconds")
        if not self._lock.acquire(blocking=False):
            raise RadioManagerError("Another radio session is active")
        try:
            if self.state is State.RECOVERY_REQUIRED:
                raise RadioManagerError("Manual recovery required; automatic retry refused")
            if self._helper is None:
                raise RadioManagerError("No approved physical radio helper installed")
            return self._run(seconds)
        finally:
            self._lock.release()

    def _run(self, seconds):
        helper=self._helper
        self.state=State.PREFLIGHT
        try:
            info=helper.inventory()
            if not (info.original_ally_x and info.matching_devices==1 and
                    info.signed_oem_driver and info.backup_verified and
                    info.competing_service_stopped and info.competing_radio_absent and
                    info.recovery_available):
                raise RadioManagerError("Radio ownership preflight refused")
        except BaseException:
            self.state=State.IDLE
            raise
        self.last_recovery=None
        lease=None
        self.state=State.ACQUIRING
        deadline=self._clock()+seconds
        try:
            lease=helper.acquire(deadline)
            if not lease.token or lease.pid<=0 or not self._clock()<lease.deadline<=deadline:
                raise RadioManagerError("Invalid or expired radio lease")
            self.state=State.ACTIVE
            result=helper.hello(lease,lease.deadline)
            if self._clock()>=lease.deadline:
                raise RadioManagerError("Radio handshake exceeded lease deadline")
            if (result.version,result.channel,result.width_mhz)!=(3,6,20):
                raise RadioManagerError("Unexpected radio configuration")
        finally:
            # Acquisition can fail after changing hardware but before returning
            # a token. The helper must recover that partial transaction too.
            self.state=State.RELEASING
            try:
                self.last_recovery=helper.release(lease,self._clock()+60)
                if not (self.last_recovery.firmware_stopped and
                        self.last_recovery.original_driver_bound and
                        self.last_recovery.windows_wifi_connected):
                    raise RadioManagerError("Radio recovery not confirmed")
            except BaseException:
                self.state=State.RECOVERY_REQUIRED
                raise
            else:
                self.state=State.IDLE
        return result
