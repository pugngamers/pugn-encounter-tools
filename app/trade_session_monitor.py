"""Advisory monitoring of pinned PokeLDN status output, not proof of commit.
Never automatically stop, retry, import or delete a Pokemon from log evidence.
"""
import re
import time
_RX = re.compile(r"\brx_ok=(\d+)\b")

class SessionMonitor:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.phase = "connecting"
        self.since = self.last_line = self.last_rx = clock()
        self.rx = None
        self.commit_possible = False

    def _advance(self, phase, now):
        if self.phase != phase:
            self.phase, self.since = phase, now

    def observe(self, line):
        now = self.clock()
        self.last_line = now
        line = line.lower()
        match = _RX.search(line)
        if match:
            count = int(match.group(1))
            if self.rx is None or count != self.rx:
                self.last_rx = now
            self.rx = count
        if "link closed." in line:
            self._advance("closed", now)
        elif "trade confirmed." in line or "[done] trade" in line:
            self.commit_possible = True
            self._advance("committed", now)
        elif "confirming trade" in line:
            self.commit_possible = True
            self._advance("confirming", now)
        elif "trade cancelled (mutual)" in line:
            self._advance("leaving", now)
        elif "trade cancelled by one side" in line or "declining the trade" in line:
            self._advance("cancelled", now)
        elif "trade menu open" in line or "offered our pokémon" in line:
            if not self.commit_possible and self.phase not in ("cancelled", "leaving", "closed"):
                self._advance("offer", now)
        elif "join handshake complete" in line or "exchanged trainer cards" in line or "host entered the trade room" in line:
            if self.phase == "connecting":
                self._advance("room", now)

    def status(self):
        now = self.clock()
        if self.phase == "closed":
            return "Link closed. Review the console and any received file before another trade."
        if self.commit_possible:
            if self.phase == "committed":
                return "Trade reported complete. Let the console finish saving, then exit the room."
            return "Trade confirmation may be in progress. Do not retry until both sides are checked."
        if self.rx is not None and now - self.last_rx >= 10:
            return "No receive progress for 10 seconds. Check the Switch; if not saving, use Stop wireless session. Do not retry automatically."
        if self.phase == "offer":
            if now - self.since >= 45:
                return "Trade offer still waiting. If no confirmation appears on Switch, cancel there and use Stop wireless session; check both sides before retrying."
            return "Trade menu open. Select the intended Pokemon and confirm on Switch."
        if self.phase in ("cancelled", "leaving"):
            return "Cancellation reported. Exit the trade room on Switch; check both sides before retrying."
        if now - self.last_line >= 30 or now - self.since >= 60:
            return "Session not progressing. Check the host screen; if not saving, use Stop wireless session."
        if self.phase == "room":
            return "Connected. Enter the trade room and sit on Switch."
        return "Connecting to your Switch. Accept the connection on the console."
