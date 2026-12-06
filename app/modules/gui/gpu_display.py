"""Windows WGL child viewport: GPU scales the native 240x160 GBA texture.

No extra packages, no emulation on a render thread, no game memory access.
The UI owns the GL context and all native window operations.
"""
import ctypes as C
from ctypes import wintypes as W
import sys
import time

WIDTH, HEIGHT = 240, 160
TEXTURE_SIZE = 256
MODES = ("auto", "gpu", "cpu")


def viewport(width, height):
    width, height = max(1, int(width)), max(1, int(height))
    if width * HEIGHT <= height * WIDTH:
        w, h = width, max(1, width * HEIGHT // WIDTH)
    else:
        w, h = max(1, height * WIDTH // HEIGHT), height
    return (width-w)//2, (height-h)//2, w, h


def hardware_renderer(vendor, renderer, flags=0):
    name=(vendor+" "+renderer).lower()
    if not renderer or any(word in name for word in ("gdi generic", "llvmpipe", "softpipe", "software rasterizer", "swiftshader", "basic render driver")):
        return False
    # PFD_GENERIC_FORMAT without PFD_GENERIC_ACCELERATED is software.
    return not (flags & 0x40 and not flags & 0x1000)


class NativeWGL:
    """One child HWND and one texture per visible session; Windows only."""
    _registered = None
    def __init__(self, widget, *, allow_software=False):
        if sys.platform != "win32":
            raise RuntimeError("Native GPU viewport is Windows-only")
        self.widget=widget
        self.hwnd=self.dc=self.rc=None
        self.texture=0
        self.visible=False
        self.size=None
        self.last_pixels=None
        self.vendor=self.renderer=""
        self.swap_unlimited=False
        self.u=C.WinDLL("user32", use_last_error=True)
        self.g=C.WinDLL("gdi32", use_last_error=True)
        self.gl=C.WinDLL("opengl32", use_last_error=True)
        self.k=C.WinDLL("kernel32", use_last_error=True)
        try:
            self._bind()
            parent=int(widget.winfo_id())
            if not self.u.IsWindow(parent):
                raise RuntimeError("Invalid Tk viewport handle")
            instance=self.k.GetModuleHandleW(None)
            name=self._register(instance)
            self.hwnd=self.u.CreateWindowExW(0x4,name,"",0x40000000|0x04000000|0x02000000,
                     0,0,1,1,parent,None,instance,None)
            if not self.hwnd:
                raise RuntimeError("Unable to create GPU child viewport")
            self.dc=self.u.GetDC(self.hwnd)
            if not self.dc:
                raise RuntimeError("Unable to acquire GPU device context")
            pfd=PixelFormat()
            pfd.nSize=C.sizeof(pfd);pfd.nVersion=1
            pfd.dwFlags=0x4|0x20|0x1  # draw to window, OpenGL, double buffer
            pfd.iPixelType=0;pfd.cColorBits=32;pfd.cAlphaBits=8
            fmt=self.g.ChoosePixelFormat(self.dc,C.byref(pfd))
            actual=PixelFormat()
            if not fmt or not self.g.DescribePixelFormat(self.dc,fmt,C.sizeof(actual),C.byref(actual)):
                raise RuntimeError("No OpenGL pixel format")
            if not self.g.SetPixelFormat(self.dc,fmt,C.byref(actual)):
                raise RuntimeError("Unable to set OpenGL pixel format")
            self.rc=self.gl.wglCreateContext(self.dc)
            if not self.rc or not self.gl.wglMakeCurrent(self.dc,self.rc):
                raise RuntimeError("Unable to create OpenGL context")
            self.vendor=self._string(0x1f00)
            self.renderer=self._string(0x1f01)
            if not allow_software and not hardware_renderer(self.vendor,self.renderer,actual.dwFlags):
                raise RuntimeError("Software OpenGL renderer: "+self.renderer)
            address=self.gl.wglGetProcAddress(b"wglSwapIntervalEXT")
            if address not in (None,0,1,2,3,C.c_void_p(-1).value):
                swap=C.WINFUNCTYPE(C.c_int,C.c_int)(address)
                self.swap_unlimited=bool(swap(0))
            texture=C.c_uint()
            self.gl.glGenTextures(1,C.byref(texture))
            self.texture=texture.value
            if not self.texture:
                raise RuntimeError("Unable to allocate GPU texture")
            self.gl.glBindTexture(0x0de1,self.texture)
            self.gl.glTexParameteri(0x0de1,0x2800,0x2600)
            self.gl.glTexParameteri(0x0de1,0x2801,0x2600)
            self.gl.glTexParameteri(0x0de1,0x2802,0x812f)
            self.gl.glTexParameteri(0x0de1,0x2803,0x812f)
            self.gl.glPixelStorei(0x0cf5,1)
            self.gl.glTexImage2D(0x0de1,0,0x1908,TEXTURE_SIZE,TEXTURE_SIZE,0,0x1908,0x1401,None)
            self.gl.glDisable(0x0b71)
            self.gl.glDisable(0x0be2)
            self.gl.glEnable(0x0de1)
            self.gl.glClearColor(0,0,0,1)
            self._check()
            self.gl.wglMakeCurrent(None,None)
        except Exception:
            self.close()
            raise

    def _bind(self):
        P=C.c_void_p; I=C.c_int; U=C.c_uint; F=C.c_float; B=W.BOOL
        def bind(lib,name,result,*args):
            f=getattr(lib,name); f.restype=result; f.argtypes=list(args)
        bind(self.k,"GetModuleHandleW",P,W.LPCWSTR)
        bind(self.u,"DefWindowProcW",C.c_ssize_t,P,U,C.c_size_t,C.c_ssize_t)
        bind(self.u,"RegisterClassW",W.ATOM,C.POINTER(WindowClass))
        bind(self.u,"CreateWindowExW",P,W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,I,I,I,I,P,P,P,P)
        bind(self.u,"IsWindow",B,P)
        bind(self.u,"GetDC",P,P)
        bind(self.u,"ReleaseDC",I,P,P)
        bind(self.u,"DestroyWindow",B,P)
        bind(self.u,"GetClientRect",B,P,C.POINTER(W.RECT))
        bind(self.u,"SetWindowPos",B,P,P,I,I,I,I,U)
        bind(self.u,"ShowWindow",B,P,I)
        bind(self.g,"ChoosePixelFormat",I,P,C.POINTER(PixelFormat))
        bind(self.g,"DescribePixelFormat",I,P,I,U,C.POINTER(PixelFormat))
        bind(self.g,"SetPixelFormat",B,P,I,C.POINTER(PixelFormat))
        bind(self.g,"SwapBuffers",B,P)
        bind(self.gl,"wglCreateContext",P,P)
        bind(self.gl,"wglMakeCurrent",B,P,P)
        bind(self.gl,"wglDeleteContext",B,P)
        bind(self.gl,"wglGetProcAddress",P,C.c_char_p)
        bind(self.gl,"glGetString",C.c_char_p,U)
        bind(self.gl,"glGetError",U)
        bind(self.gl,"glGenTextures",None,I,C.POINTER(U))
        bind(self.gl,"glDeleteTextures",None,I,C.POINTER(U))
        bind(self.gl,"glBindTexture",None,U,U)
        bind(self.gl,"glTexParameteri",None,U,U,I)
        bind(self.gl,"glPixelStorei",None,U,I)
        bind(self.gl,"glTexImage2D",None,U,I,I,I,I,I,U,U,P)
        bind(self.gl,"glTexSubImage2D",None,U,I,I,I,I,I,U,U,P)
        bind(self.gl,"glEnable",None,U)
        bind(self.gl,"glDisable",None,U)
        bind(self.gl,"glClearColor",None,F,F,F,F)
        bind(self.gl,"glClear",None,U)
        bind(self.gl,"glViewport",None,I,I,I,I)
        bind(self.gl,"glBegin",None,U)
        bind(self.gl,"glEnd",None)
        bind(self.gl,"glTexCoord2f",None,F,F)
        bind(self.gl,"glVertex2f",None,F,F)

    def _register(self, instance):
        if NativeWGL._registered is not None:
            return NativeWGL._registered[0]
        name="PugN_GPU_Viewport_v1"
        default=self.u.DefWindowProcW
        @WindowProc
        def proc(hwnd,msg,wparam,lparam):
            if msg==0x84: return -1  # HTTRANSPARENT: mouse goes to Tk parent
            if msg==0x21: return 3   # MA_NOACTIVATE: keep keyboard focus on Tk
            if msg==0x14: return 1   # no background erase/flicker
            return default(hwnd,msg,wparam,lparam)
        wc=WindowClass()
        wc.style=0x20|0x0008  # CS_OWNDC | CS_DBLCLKS
        wc.lpfnWndProc=proc;wc.hInstance=instance;wc.lpszClassName=name
        if not self.u.RegisterClassW(C.byref(wc)):
            raise RuntimeError("Unable to register GPU viewport class")
        NativeWGL._registered=(name,proc)
        return name

    def _string(self, key):
        return (self.gl.glGetString(key) or b"").decode("ascii","replace")

    def _check(self):
        error=self.gl.glGetError()
        if error:
            raise RuntimeError(f"OpenGL error 0x{error:04x}")

    def present(self, image):
        if image.size!=(WIDTH,HEIGHT):
            raise ValueError("Expected native GBA frame")
        if not self.hwnd or not self.u.IsWindow(self.hwnd):
            raise RuntimeError("GPU viewport was destroyed")
        rect=W.RECT()
        if not self.u.GetClientRect(int(self.widget.winfo_id()),C.byref(rect)):
            raise RuntimeError("Unable to size GPU viewport")
        width,height=rect.right-rect.left,rect.bottom-rect.top
        if width<=1 or height<=1:
            return False
        if self.size!=(width,height):
            if not self.u.SetWindowPos(self.hwnd,None,0,0,width,height,0x4|0x10):
                raise RuntimeError("Unable to resize GPU viewport")
            self.size=(width,height)
        if not self.gl.wglMakeCurrent(self.dc,self.rc):
            raise RuntimeError("GPU context lost")
        try:
            pixels=image.convert("RGBA").tobytes() if image.mode!="RGBA" else image.tobytes()
            if pixels!=self.last_pixels:
                self.gl.glBindTexture(0x0de1,self.texture)
                data=C.create_string_buffer(pixels)
                self.gl.glTexSubImage2D(0x0de1,0,0,0,WIDTH,HEIGHT,0x1908,0x1401,C.cast(data,C.c_void_p))
                self.last_pixels=pixels
            self.gl.glClear(0x4000)
            self.gl.glViewport(*viewport(width,height))
            u,v=WIDTH/TEXTURE_SIZE,HEIGHT/TEXTURE_SIZE
            self.gl.glBegin(0x0007)
            for s,t,x,y in ((0,v,-1,-1),(u,v,1,-1),(u,0,1,1),(0,0,-1,1)):
                self.gl.glTexCoord2f(s,t);self.gl.glVertex2f(x,y)
            self.gl.glEnd()
            self._check()
            if not self.g.SwapBuffers(self.dc):
                raise RuntimeError("GPU buffer swap failed")
        finally:
            self.gl.wglMakeCurrent(None,None)
        if not self.visible:
            self.u.ShowWindow(self.hwnd,4)  # SW_SHOWNOACTIVATE
            self.visible=True
        return True

    def hide(self):
        if self.hwnd and self.visible:
            self.u.ShowWindow(self.hwnd,0)
            self.visible=False

    def close(self):
        if self.rc:
            if self.gl.wglMakeCurrent(self.dc,self.rc):
                if self.texture:
                    tex=C.c_uint(self.texture)
                    self.gl.glDeleteTextures(1,C.byref(tex))
                self.gl.wglMakeCurrent(None,None)
            self.gl.wglDeleteContext(self.rc)
            self.rc=None
        if self.dc and self.hwnd:
            self.u.ReleaseDC(self.hwnd,self.dc)
            self.dc=None
        if self.hwnd:
            self.u.DestroyWindow(self.hwnd)
            self.hwnd=None
        self.visible=False


# Win32 structures are defined only on Windows; import is harmless elsewhere.
if sys.platform=="win32":
    WindowProc=C.WINFUNCTYPE(C.c_ssize_t,C.c_void_p,C.c_uint,C.c_size_t,C.c_ssize_t)
    class WindowClass(C.Structure):
        _fields_=[("style",W.UINT),("lpfnWndProc",WindowProc),
                  ("cbClsExtra",C.c_int),("cbWndExtra",C.c_int),
                  ("hInstance",C.c_void_p),("hIcon",C.c_void_p),("hCursor",C.c_void_p),
                  ("hbrBackground",C.c_void_p),("lpszMenuName",W.LPCWSTR),("lpszClassName",W.LPCWSTR)]
    class PixelFormat(C.Structure):
        _fields_=[("nSize",W.WORD),("nVersion",W.WORD),("dwFlags",W.DWORD)]+[
            (n,C.c_ubyte) for n in ("iPixelType","cColorBits","cRedBits","cRedShift","cGreenBits",
            "cGreenShift","cBlueBits","cBlueShift","cAlphaBits","cAlphaShift","cAccumBits",
            "cAccumRedBits","cAccumGreenBits","cAccumBlueBits","cAccumAlphaBits","cDepthBits",
            "cStencilBits","cAuxBuffers","iLayerType","bReserved")]+[
            ("dwLayerMask",W.DWORD),("dwVisibleMask",W.DWORD),("dwDamageMask",W.DWORD)]


class GPUDisplay:
    """Lazy hardware selection and bounded recovery; always permit CPU fallback."""
    def __init__(self,widget,mode="auto",factory=NativeWGL,clock=time.monotonic):
        self.widget=widget;self.factory=factory;self.clock=clock
        self.mode=mode;self.backend=None;self.error=""
        self.attempted=False;self.retry_at=None;self.last_call=None
        self.retries=0;self.last_draw_seconds=0.0
        self.success=False

    @property
    def active(self):
        return self.backend is not None and self.success

    @property
    def label(self):
        if self.active:
            return "GPU: "+self.backend.renderer
        return "CPU renderer" + (" (GPU fallback)" if self.error else "")

    def set_mode(self,mode):
        if mode not in MODES:raise ValueError("Invalid renderer mode")
        self.close()
        self.mode=mode;self.error="";self.attempted=False
        self.retry_at=None;self.retries=0;self.last_call=None

    def present(self,image):
        now=self.clock()
        # A real pause can re-arm a failed driver; no periodic retries on CPU.
        if self.last_call is not None and now-self.last_call>=15 and self.error:
            self.attempted=False;self.retries=0;self.retry_at=None
        self.last_call=now
        if self.mode=="cpu":return False
        if self.backend is None:
            if self.attempted and (self.retry_at is None or now<self.retry_at):
                return False
            self.attempted=True;self.retry_at=None
            try:
                self.backend=self.factory(self.widget)
            except Exception as exc:
                self.error=str(exc)
                return False
        try:
            self.success=self.backend.present(image)
            self.last_draw_seconds=max(0,self.clock()-now)
            if self.success:self.error=""
            return self.success
        except Exception as exc:
            self.error=str(exc)
            self.close()
            # One bounded recreation after a context/presentation failure.
            if self.retries<1:
                self.retries+=1;self.retry_at=self.clock()+10
            return False

    def hide(self):
        if self.backend is not None:
            try:self.backend.hide()
            except Exception:self.close()
        self.success=False

    def close(self):
        backend,self.backend=self.backend,None
        self.success=False
        if backend is not None:
            try:backend.close()
            except Exception:pass

    def interval(self,speed,skip):
        # GPU scales the image, but driver swap/compositor can still stall.
        rate=60 if speed==1 else 30 if skip else 60
        return max(1/rate,min(.5,4*self.last_draw_seconds)) if speed!=1 else 1/60
