"""Read-only map-aware movement for the exact supported Unbound ROM."""
import struct
from collections import Counter

MAP_HEADER=0x02036DFC
GRID=0x03005040
AVATAR=0x02037078
OBJECTS=0x02036E38
DIRECTIONS={'Right':(1,0),'Down':(0,1),'Left':(-1,0),'Up':(0,-1)}
FACE={1:'Down',2:'Up',3:'Left',4:'Right'}
ENCOUNTER_BEHAVIORS=frozenset((2,3,7,8))

def uint(read,addr,size=4):
    return int.from_bytes(read(addr,size),'little')

def checked(read,addr,size,*,rom=False):
    bounds=((0x08000000,0x0A000000),) if rom else ((0x02000000,0x02040000),(0x03000000,0x03008000),(0x08000000,0x0A000000))
    if size<0 or not any(lo<=addr and addr+size<=hi for lo,hi in bounds):
        raise ValueError('Invalid map pointer or range')
    result=read(addr,size)
    if len(result)!=size:raise ValueError('Short map read')
    return result

class Terrain:
    def __init__(self,read):
        self.layout,self.events=struct.unpack('<II',read(MAP_HEADER,8))
        self.w,self.h,_,_,primary,secondary=struct.unpack('<6I',checked(read,self.layout,24,rom=True))
        if not (1<=self.w<=512 and 1<=self.h<=512):raise ValueError('Unrecognized map dimensions')
        self.stride,self.rows,self.grid=struct.unpack('<III',read(GRID,12))
        if (self.stride,self.rows)!=(self.w+15,self.h+14):raise ValueError('Live map dimensions not recognized')
        if not (0x02000000<=self.grid and self.grid+2*self.stride*self.rows<=0x02040000):raise ValueError('Invalid live grid pointer')
        self.attrs=tuple(struct.unpack_from('<I',checked(read,p,24,rom=True),20)[0] for p in (primary,secondary))
        for p in self.attrs:checked(read,p,4,rom=True)
        self.excluded=set()
        if self.events:
            ev=checked(read,self.events,20,rom=True)
            for count,ptr,stride in ((ev[1],struct.unpack_from('<I',ev,8)[0],8),(ev[2],struct.unpack_from('<I',ev,12)[0],16)):
                if count:
                    raw=checked(read,ptr,count*stride,rom=True)
                    self.excluded.update(struct.unpack_from('<HH',raw,i*stride) for i in range(count))

    def tile(self,read,pos):
        x,y=pos
        if not 0<=x<self.w or not 0<=y<self.h or pos in self.excluded:return None
        word=uint(read,self.grid+2*((y+7)*self.stride+x+7),2)
        tile=word&1023
        if word&0xC00 or tile==1023:return None
        attr=struct.unpack('<I',checked(read,self.attrs[tile>=640]+4*(tile if tile<640 else tile-640),4,rom=True))[0]
        if (attr&255) not in ENCOUNTER_BEHAVIORS or not attr&0x07000000:return None
        return word>>12

    def player(self,read):
        avatar=read(AVATAR,8)
        # Field-move bit 0x20 remains set after an ordinary escape in this ROM.
        # Require on-foot, no bike/surf/fishing/underwater, no preventStep.
        if not avatar[0]&1 or avatar[0]&0x5E or avatar[5]>=16 or avatar[6]:return None
        obj=read(OBJECTS+36*avatar[5],36)
        if not obj[0]&1 or not obj[2]&1:return None
        x,y=struct.unpack_from('<hh',obj,16)
        return (x-7,y-7),FACE.get(obj[24]&15),avatar[2]==0 and avatar[3]==0

    def blocked(self,read):
        raw=read(OBJECTS,36*16)
        blocked=set()
        for i in range(16):
            obj=raw[i*36:(i+1)*36]
            if obj[0]&1 and not obj[2]&1:
                for off in (16,20):
                    x,y=struct.unpack_from('<hh',obj,off)
                    blocked.add((x-7,y-7))
        return blocked

class TerrainPatrol:
    def __init__(self,read,origin,mode,radius=8):
        self.terrain=Terrain(read)
        self.origin=origin
        self.mode=mode
        self.radius=radius
        self.elevation=self.terrain.tile(read,origin)
        if self.elevation is None:raise ValueError('Stand on walkable encounter grass or cave floor.')
        player=self.terrain.player(read)
        if not player or player[0]!=origin or not player[2]:raise ValueError('Stand still on foot before starting.')
        self.visits=Counter({origin:1})
        self.previous=None
        self.pending=None
        self.blocked=set()
        self.age=0
        self.cooldown=0
        self.last=origin

    def step(self,read,pos):
        if uint(read,MAP_HEADER)!=self.terrain.layout or struct.unpack('<III',read(GRID,12))!=(self.terrain.stride,self.terrain.rows,self.terrain.grid):raise ValueError('Map layout changed')
        if abs(pos[0]-self.origin[0])+abs(pos[1]-self.origin[1])>self.radius or self.terrain.tile(read,pos)!=self.elevation:raise ValueError('Left verified hunting terrain')
        player=self.terrain.player(read)
        if not player:
            self.age+=1
            if self.age>180:raise ValueError('Player is no longer walking normally')
            return None
        if self.mode=='Spin' and pos!=self.origin:raise ValueError('Spin moved off the starting tile')
        if pos!=self.last:
            if self.pending!=pos:raise ValueError('Unexpected movement')
            self.previous,self.last=self.last,pos
            self.visits[pos]+=1
            self.pending=None;self.age=0;self.cooldown=12
        if self.cooldown:
            self.cooldown-=1;return None
        if player[0]!=pos or not player[2]:
            self.age+=1
            if self.age>180:raise ValueError('Movement did not settle')
            return None
        if self.mode=='Spin':
            order=('Up','Right','Down','Left')
            if player[1] not in order:raise ValueError('Unknown player facing')
            self.cooldown=12
            return order[(order.index(player[1])+1)%4]
        if self.pending is not None:
            self.age+=1
            if self.pending in self.terrain.blocked(read) or self.terrain.tile(read,self.pending)!=self.elevation:
                self.blocked.add(self.pending);self.pending=None;self.age=0
                return None
            if self.age<48:
                if self.age%12==0:
                    dx,dy=self.pending[0]-pos[0],self.pending[1]-pos[1]
                    return next(k for k,v in DIRECTIONS.items() if v==(dx,dy))
                return None
            self.blocked.add(self.pending);self.pending=None;self.age=0
        blocked=self.terrain.blocked(read)|self.blocked
        choices=[]
        for key,(dx,dy) in DIRECTIONS.items():
            dest=(pos[0]+dx,pos[1]+dy)
            if dest in blocked or abs(dest[0]-self.origin[0])+abs(dest[1]-self.origin[1])>self.radius:continue
            if self.terrain.tile(read,dest)==self.elevation:choices.append((self.visits[dest],dest==self.previous,key,dest))
        if not choices:raise ValueError('No safe adjacent encounter tile; try Spin or another patch')
        _,_,key,self.pending=min(choices)
        self.age=0
        return key
