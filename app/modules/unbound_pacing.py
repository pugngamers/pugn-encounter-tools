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
