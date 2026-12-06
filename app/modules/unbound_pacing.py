"""Deadline-based GUI pacing; never accumulate an unbounded catch-up backlog."""
import math

class FramePacer:
    def __init__(self, fps=59.727500569606, max_batch=4):
        self.period=1/fps
        self.max_batch=max_batch
        self.deadline=None

    def reset(self,now):
        self.deadline=now

    def due(self,now):
        if self.deadline is None:
            self.reset(now)
        if now<self.deadline:
            return 0
        return min(self.max_batch,1+int((now-self.deadline)/self.period))

    def advance(self,count,now):
        if not count:
            return
        self.deadline+=count*self.period
        # A suspended window or overloaded machine cannot make up seconds of frames.
        if self.deadline<now-self.max_batch*self.period:
            self.deadline=now+self.period

    def delay_ms(self,now):
        return max(1,math.ceil((self.deadline-now)*1000))


class AcceleratedFrameClock:
    """Fixed-multiplier deadline clock for fullscreen only.

    Caller still advances the emulator and every listener exactly once per frame.
    Long stalls drop timing debt rather than skipping any emulated frames.
    """
    def __init__(self):
        self.speed=None
        self.deadline=None

    def reset(self):
        self.speed=None
        self.deadline=None

    def begin(self, speed, now):
        if self.speed!=speed or self.deadline is None:
            self.speed=speed
            self.deadline=now

    def delay(self, now):
        period=1/(59.727500569606*self.speed)
        self.deadline+=period
        if self.deadline<now-4*period:
            self.deadline=now
        return max(0.0,self.deadline-now)
