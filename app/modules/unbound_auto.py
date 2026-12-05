"""Bounded two-tile ordinary-wild hunting for the exact Unbound build."""
import struct
from modules.unbound_terrain import TerrainPatrol
from modules.unbound_targets import Targets

MAIN=0x030030F0
SCRIPT_LOCK=0x03000F9C
SAVE_PTR=0x03005008
IN_BATTLE=0x03003529
BATTLE_MAIN=0x03004F84
CONTROLLER=0x03004FE0
CURSOR=0x02023FF8
BUFFER=0x02022BC4
FLAGS=0x02022B4C
OUTCOME=0x02023E8A
FIELD_CALLBACK=0x080565B5
ACTION_MAIN=0x08014041
ACTION_CONTROLLER=0x0802E439
TEXT_CONTROLLER=0x08030611
INTRO_MAIN=0x080136E5
ESCAPE_MAIN=0x08015911
FAILED_RUN_MAIN=0x080155C9


def u(read,addr,n=4):
    return int.from_bytes(read(addr,n),'little')


def location(read):
    ptr=u(read,SAVE_PTR)
    if not 0x02000000<=ptr<=0x0203fff0:
        raise ValueError('Invalid save block pointer')
    x,y,group,number=struct.unpack('<hhBB',read(ptr,6))
    return (group,number,x,y)


def field_ready(read):
    return u(read,MAIN+4)==FIELD_CALLBACK and not u(read,SCRIPT_LOCK,1) and not (u(read,IN_BATTLE,1)&2)


class AutoHunt:
    """One input decision per frame; no writes, warps, save states or item use."""
    def __init__(self):
        self.active=False
        self.status='Stopped'
        self.endpoints=()
        self.goal=0
        self.wait=0
        self.age=0
        self.phase='field'
        self.battle_verified=False
        self.escapes=0
        self._identity=None
        self._stable=0
        self.mode="Two tiles"
        self.patrol=None
        self.origin=None
        self.targets=Targets()
        self.max_attempts=1
        self.run_attempts=0
        self._run_identity=None
        self.retries=0

    def stop(self,reason):
        self.active=False
        self.status=reason
        return None

    def start(self,read,direction='Left',*,mode='Two tiles',targets=None,max_attempts=1):
        if type(max_attempts) is not int or not 1<=max_attempts<=5:
            raise ValueError('Escape attempts must be 1–5.')
        if not field_ready(read):
            raise ValueError('Start on two adjacent walkable grass tiles, outside menus and battles.')
        g,m,x,y=location(read)
        dx,dy={'Right':(1,0),'Left':(-1,0),'Up':(0,-1),'Down':(0,1)}[direction]
        if mode not in ("Two tiles","Smart grass","Spin","Manual trigger"):raise ValueError("Unknown hunting mode")
        self.mode=mode
        self.origin=(g,m,x,y)
        self.patrol=TerrainPatrol(read,(x,y),mode) if mode in ("Smart grass","Spin") else None
        self.targets=targets if targets is not None else Targets()
        self.max_attempts=max_attempts
        self.run_attempts=0
        self._run_identity=None
        self.retries=0
        self.endpoints=((g,m,x,y),(g,m,x+dx,y+dy))
        self.goal=1
        self.wait=self.age=0
        self.phase='field'
        self.battle_verified=False
        self.escapes=0
        self._identity=None
        self._stable=0
        self.active=True
        self.status='Hunting'

    def step(self,read,state):
        if not self.active:return None
        try:return self._step(read,state)
        except (ValueError,IndexError,RuntimeError,struct.error) as exc:
            return self.stop('Read failed: '+str(exc))

    def _step(self,read,state):
        pos=location(read)
        if self.origin is None or pos[:2]!=self.origin[:2]:
            return self.stop("Map changed")
        if self.mode=="Two tiles" and pos not in self.endpoints:
            return self.stop("Left selected two-tile area")
        self.age+=1
        if state['in_battle']:
            if self.phase=='field':
                self.phase='battle';self.age=0;self.wait=0;self.battle_verified=False
                self._identity=None;self._stable=0
                self.run_attempts=0;self._run_identity=None
            flags=u(read,FLAGS)
            outcome=u(read,OUTCOME,1)
            if self.age>1800:
                return self.stop('Battle timeout: manual control')
            mons=state['active_opponents']
            if not self.battle_verified:
                if mons and flags!=4:
                    return self.stop('Special, trainer or double battle: manual control')
                if len(mons)==1 and state['ordinary_wild'] and flags==4 and outcome==0:
                    self.battle_verified=True
                else:
                    return None
            if flags!=4 or outcome not in (0,4):
                return self.stop('Unexpected battle type or outcome')
            if len(mons)==1 and outcome==0:
                mon=mons[0]
                key=(mon.species,mon.personality,mon.trainer_id,mon.ivs)
                self._stable=self._stable+1 if key==self._identity else 1
                self._identity=key
                matches=self.targets.matches(mon)
                if matches:
                    return self.stop("Target found — "+getattr(mon,"name","Pokémon")+": "+", ".join(matches))
                if self._run_identity is not None and key!=self._run_identity:
                    return self.stop('Opponent changed during escape — manual control')
            else:
                self._identity=None;self._stable=0
            if outcome==0 and self.phase=='retry':
                party=state.get('party',[])
                lead=party[0] if party else None
                if not lead or lead.max_hp<=0 or lead.hp*2<=lead.max_hp:
                    return self.stop('Escape retry stopped — lead at or below 50% HP')
            if self.wait:
                self.wait-=1;return None
            main=u(read,BATTLE_MAIN); controller=u(read,CONTROLLER); cmd=u(read,BUFFER,1)
            if outcome==4:
                if self.phase not in ('run','escape'):
                    return self.stop('Unexpected escape outcome')
                self.phase='escape'
                if main==ESCAPE_MAIN and controller==TEXT_CONTROLLER and cmd==0x10:
                    self.wait=20;return 'A'
                return None
            action_ready=main==ACTION_MAIN and controller==ACTION_CONTROLLER and cmd==0x12
            failed_text=main==FAILED_RUN_MAIN and controller==TEXT_CONTROLLER and cmd==0x10
            if self.phase=='run':
                if not (failed_text or action_ready):
                    return None
                if self.run_attempts>=self.max_attempts:
                    return self.stop(f'Could not escape after {self.run_attempts} attempt(s) — use a faster lead or Smoke Ball')
                if len(mons)!=1 or self._stable<3 or self._identity!=self._run_identity:
                    return None
                party=state.get('party',[])
                lead=party[0] if party else None
                if not lead or lead.max_hp<=0 or lead.hp*2<=lead.max_hp:
                    return self.stop('Escape retry stopped — lead at or below 50% HP')
                self.phase='retry'
                if failed_text:
                    # Only acknowledge the exact observed failed-run message.
                    # No blind confirmation of attack, item or other menus.
                    self.wait=20
                    return 'A'
            if self.phase=='escape':
                return None
            if self.phase=='battle' and main==INTRO_MAIN and controller==TEXT_CONTROLLER and cmd==0x10:
                self.wait=20;return 'A'
            if action_ready:
                if len(mons)!=1 or self._stable<3:return None
                if self.phase=='retry' and self._identity!=self._run_identity:
                    return self.stop('Opponent changed during escape — manual control')
                if self.targets.matches(mons[0]):
                    return self.stop('Target found — battle preserved')
                cursor=u(read,CURSOR,1)
                if cursor not in (0,1,2,3):return self.stop('Unknown action cursor')
                self.wait=8
                if cursor==3:
                    if self.run_attempts>=self.max_attempts:
                        return self.stop('Escape attempt limit reached')
                    if self.run_attempts:
                        self.retries+=1
                    self.run_attempts+=1
                    self._run_identity=self._identity
                    self.phase='run';return 'A'
                return 'Right' if cursor%2==0 else 'Down'
            return None
        if self.phase!='field':
            if self.phase!='escape':
                return self.stop('Unexpected return to field')
            self.phase='field';self.age=0;self.wait=20;self.escapes+=1
        if self.mode=="Manual trigger":
            return None
        if not field_ready(read):
            if self.age>180:return self.stop('Field unavailable or script active')
            return None
        if self.wait:
            self.wait-=1;return None
        if self.patrol is not None:
            self.age=0
            return self.patrol.step(read,location(read)[2:])
        pos=location(read)
        if pos==self.endpoints[self.goal]:
            self.goal=1-self.goal;self.age=0;self.wait=16;return None
        if self.age>180:return self.stop('Movement blocked')
        dst=self.endpoints[self.goal]
        dx,dy=dst[2]-pos[2],dst[3]-pos[3]
        self.wait=1
        return {(1,0):'Right',(-1,0):'Left',(0,1):'Down',(0,-1):'Up'}.get((dx,dy))
