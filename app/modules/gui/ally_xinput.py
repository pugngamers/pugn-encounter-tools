"""Manual Windows controller inputs: XInput and WinMM generic gamepads.
Generic layout matches AllyBluetoothPad v0.5 GBA HID button/hat mapping.
No Bluetooth pairing or virtual driver installation is performed here.
"""
import ctypes as C
import os
import time

U32 = C.c_uint32
class XINPUT_GAMEPAD(C.Structure):
    _fields_ = [("wButtons", C.c_uint16), ("bLeftTrigger", C.c_ubyte),
                ("bRightTrigger", C.c_ubyte), ("sThumbLX", C.c_int16),
                ("sThumbLY", C.c_int16), ("sThumbRX", C.c_int16), ("sThumbRY", C.c_int16)]

class XINPUT_STATE(C.Structure):
    _fields_ = [("dwPacketNumber", U32), ("Gamepad", XINPUT_GAMEPAD)]

class JOYINFOEX(C.Structure):
    _fields_ = [(n,U32) for n in ('dwSize','dwFlags','dwXpos','dwYpos','dwZpos','dwRpos','dwUpos','dwVpos','dwButtons','dwButtonNumber','dwPOV','dwReserved1','dwReserved2')]

class JOYCAPSW(C.Structure):
    _fields_ = [('wMid',C.c_uint16),('wPid',C.c_uint16),('szPname',C.c_uint16*32)] + [(n,U32) for n in ('wXmin','wXmax','wYmin','wYmax','wZmin','wZmax','wNumButtons','wPeriodMin','wPeriodMax','wRmin','wRmax','wUmin','wUmax','wVmin','wVmax','wCaps','wMaxAxes','wNumAxes','wMaxButtons')] + [('szRegKey',C.c_uint16*32),('szOEMVxD',C.c_uint16*260)]

def decode_xinput(g):
    b = g.wButtons
    wanted = {name for mask,name in ((1,'Up'),(2,'Down'),(4,'Left'),(8,'Right'),(0x1000,'A'),(0x2000,'B'),(0x10,'Start'),(0x20,'Select'),(0x100,'L'),(0x200,'R')) if b & mask}
    if g.sThumbLY > 12000: wanted.add('Up')
    if g.sThumbLY < -12000: wanted.add('Down')
    if g.sThumbLX < -12000: wanted.add('Left')
    if g.sThumbLX > 12000: wanted.add('Right')
    return wanted, bool(b & 0x8000)

HAT = (('Up',),('Up','Right'),('Right',),('Down','Right'),('Down',),('Down','Left'),('Left',),('Up','Left'))
def decode_generic(info, caps):
    b = info.dwButtons
    wanted = {name for number,name in ((1,'A'),(2,'B'),(5,'L'),(6,'R'),(7,'Select'),(8,'Start')) if b & (1 << (number-1))}
    # WinMM translates HID hat to hundredths of a degree (65535 = neutral).
    if caps.wCaps & 0x10 and 0 <= info.dwPOV < 36000:
        wanted.update(HAT[((info.dwPOV+2250)//4500)%8])
    else:
        # Axis fallback. WinMM Y is normally positive down, unlike XInput.
        for value, lo, hi, negative, positive in ((info.dwXpos,caps.wXmin,caps.wXmax,'Left','Right'),(info.dwYpos,caps.wYmin,caps.wYmax,'Up','Down')):
            if hi > lo:
                normalized = 2*(value-lo)/(hi-lo)-1
                if normalized < -.37: wanted.add(negative)
                elif normalized > .37: wanted.add(positive)
    return wanted, bool(b & (1<<3))

class GenericReader:
    def __init__(self):
        self.dll = None
        self.selected = None
        self.next_scan = 0.0
        if os.name == 'nt':
            try:
                dll = C.WinDLL('winmm.dll')
                dll.joyGetNumDevs.argtypes=[]; dll.joyGetNumDevs.restype=U32
                dll.joyGetDevCapsW.argtypes=[C.c_size_t,C.POINTER(JOYCAPSW),U32]; dll.joyGetDevCapsW.restype=U32
                dll.joyGetPosEx.argtypes=[U32,C.POINTER(JOYINFOEX)]; dll.joyGetPosEx.restype=U32
                self.dll=dll
            except (OSError,AttributeError): pass
    def _read(self, index, caps):
        info=JOYINFOEX(); info.dwSize=C.sizeof(info); info.dwFlags=0x283 if caps.wCaps & 0x40 else 0xC3
        if self.dll.joyGetPosEx(index,C.byref(info)) == 0:
            return decode_generic(info,caps)
        return None
    def read(self, now):
        if self.dll is None: return None
        if self.selected is not None:
            index,caps=self.selected
            result=self._read(index,caps)
            if result is not None: return ('generic',index,*result)
            self.selected=None; self.next_scan=now+0.5
            return None
        if now < self.next_scan: return None
        self.next_scan=now+1
        for index in range(min(16,self.dll.joyGetNumDevs())):
            caps=JOYCAPSW()
            if self.dll.joyGetDevCapsW(index,C.byref(caps),C.sizeof(caps)) or caps.wNumButtons<8: continue
            result=self._read(index,caps)
            if result is not None:
                self.selected=(index,caps)
                return ('generic',index,*result)
        return None

class GamepadPoller:
    MODES=('auto','xinput','generic','keyboard')
    def __init__(self):
        self._get_state=None; self._held=set(); self._last_poll=0.0
        self._fullscreen_y_down=None; self._source=None
        self.mode='auto'; self._generic=GenericReader()
        if os.name=='nt':
            for lib in ('xinput1_4.dll','xinput1_3.dll','xinput9_1_0.dll'):
                try:
                    dll=C.WinDLL(lib); fn=dll.XInputGetState
                    fn.argtypes=[U32,C.POINTER(XINPUT_STATE)]; fn.restype=U32
                    self._get_state=fn; self._dll=dll; break
                except (OSError,AttributeError): continue
    def set_mode(self, mode, emulator=None):
        if mode not in self.MODES: raise ValueError('Unknown controller mode')
        self._release_all(emulator); self._source=None; self._fullscreen_y_down=None
        self.mode=mode
    def _read_xinput(self):
        if self._get_state is not None:
            state=XINPUT_STATE()
            for index in range(4):
                if self._get_state(index,C.byref(state))==0:
                    return ('xinput',index,*decode_xinput(state.Gamepad))
        return None
    def update(self, emulator, manual:bool, on_fullscreen=None):
        if emulator is None or not manual or self.mode=='keyboard':
            self._release_all(emulator); self._fullscreen_y_down=None; self._source=None
            return
        now=time.monotonic()
        if now-self._last_poll < 1/90: return
        self._last_poll=now
        result=self._read_xinput() if self.mode in ('auto','xinput') else None
        if result is None and self.mode in ('auto','generic'): result=self._generic.read(now)
        if result is None:
            self._release_all(emulator); self._fullscreen_y_down=None; self._source=None
            return
        backend,index,wanted,y_down=result
        source=(backend,index)
        if self._source!=source:
            self._release_all(emulator); self._fullscreen_y_down=None; self._source=source
        toggle_requested=y_down and self._fullscreen_y_down is False
        self._fullscreen_y_down=y_down
        for key in self._held-wanted: emulator.release_button(key)
        for key in wanted-self._held: emulator.hold_button(key)
        self._held=wanted
        if toggle_requested and on_fullscreen is not None: on_fullscreen()
    def _release_all(self, emulator):
        if emulator is not None:
            for key in self._held: emulator.release_button(key)
        self._held.clear()
