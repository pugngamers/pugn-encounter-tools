"""Windows local named-pipe HELLO diagnostic; never transmits or takes a device.

Live use requires the PID of a dedicated, already-running radio daemon.
Do not connect to a pipe in use by NekoDrop/AWDL. No driver changes here.
"""
import argparse
import ctypes as c
from ctypes import wintypes as w
from dataclasses import asdict
import json
import os
import time
import uuid
from mtk_radio_link import HEADER, HELLO, parse_hello

RADIO_PIPE=r"\\.\pipe\winawdl-radio"
INVALID=c.c_void_p(-1).value

def api():
    if os.name!="nt":
        raise OSError("Windows named pipes required")
    k=c.WinDLL("kernel32",use_last_error=True)
    def bind(name,ret,*args):
        f=getattr(k,name);f.restype=ret;f.argtypes=args
        return f
    bind("CreateFileW",w.HANDLE,w.LPCWSTR,w.DWORD,w.DWORD,c.c_void_p,w.DWORD,w.DWORD,w.HANDLE)
    bind("GetNamedPipeServerProcessId",w.BOOL,w.HANDLE,c.POINTER(w.ULONG))
    bind("PeekNamedPipe",w.BOOL,w.HANDLE,c.c_void_p,w.DWORD,c.POINTER(w.DWORD),c.POINTER(w.DWORD),c.POINTER(w.DWORD))
    bind("ReadFile",w.BOOL,w.HANDLE,c.c_void_p,w.DWORD,c.POINTER(w.DWORD),c.c_void_p)
    bind("CloseHandle",w.BOOL,w.HANDLE)
    return k

def read_hello(read_exact):
    kind,reserved,length=HEADER.unpack(read_exact(HEADER.size))
    if (kind,reserved,length)!=(HELLO,0,8):
        raise ValueError("Expected v3 HELLO header")
    return parse_hello(read_exact(8))

def probe(pipe,pid,timeout=3.0):
    if not isinstance(pid,int) or pid<=0 or not 0<timeout<=10:
        raise ValueError("Invalid PID or timeout")
    k=api()
    end=time.monotonic()+timeout
    # GENERIC_READ only; no ability to send radio control messages.
    while True:
        h=k.CreateFileW(pipe,0x80000000,0,None,3,0,None)
        if h!=INVALID:
            break
        err=c.get_last_error()
        if err not in (2,231):
            raise c.WinError(err)
        if time.monotonic()>=end:
            raise TimeoutError("Dedicated radio pipe unavailable")
        time.sleep(.02)
    try:
        server=w.ULONG()
        if not k.GetNamedPipeServerProcessId(h,c.byref(server)):
            raise c.WinError(c.get_last_error())
        if server.value!=pid:
            raise RuntimeError("Unexpected pipe owner; closing without reading")
        def read_exact(n):
            out=bytearray()
            while len(out)<n:
                if time.monotonic()>=end:
                    raise TimeoutError("Timed out reading radio HELLO")
                available=w.DWORD()
                if not k.PeekNamedPipe(h,None,0,None,c.byref(available),None):
                    raise c.WinError(c.get_last_error())
                if not available.value:
                    time.sleep(.01);continue
                count=min(n-len(out),available.value)
                buf=c.create_string_buffer(count);got=w.DWORD()
                if not k.ReadFile(h,buf,count,c.byref(got),None):
                    raise c.WinError(c.get_last_error())
                if not got.value:raise EOFError("Radio pipe closed")
                out.extend(buf.raw[:got.value])
            return bytes(out)
        return read_hello(read_exact)
    finally:
        k.CloseHandle(h)

def loopback():
    """Synthetic pipe on this PC, no installed radio or elevated privileges."""
    import struct
    import threading
    k=api()
    k.CreateNamedPipeW.restype=w.HANDLE
    k.CreateNamedPipeW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,w.DWORD,w.DWORD,w.DWORD,w.DWORD,c.c_void_p]
    k.ConnectNamedPipe.argtypes=[w.HANDLE,c.c_void_p];k.ConnectNamedPipe.restype=w.BOOL
    k.WriteFile.argtypes=[w.HANDLE,c.c_void_p,w.DWORD,c.POINTER(w.DWORD),c.c_void_p];k.WriteFile.restype=w.BOOL
    name=r"\\.\pipe\pugn-radio-test-"+uuid.uuid4().hex
    # PIPE_ACCESS_OUTBOUND; nonblocking connect so the worker always exits.
    h=k.CreateNamedPipeW(name,2,1,1,4096,4096,0,None)
    if h==INVALID:raise c.WinError(c.get_last_error())
    result=[];errors=[]
    def client():
        try:result.append(probe(name,os.getpid()))
        except Exception as exc:errors.append(exc)
    thread=threading.Thread(target=client,daemon=True)
    try:
        thread.start()
        deadline=time.monotonic()+3
        while not k.ConnectNamedPipe(h,None):
            err=c.get_last_error()
            if err==535:break # ERROR_PIPE_CONNECTED
            if err!=536 or time.monotonic()>=deadline:raise c.WinError(err)
            time.sleep(.01)
        payload=HEADER.pack(HELLO,0,8)+struct.pack("<IBBBB",3,6,20,1,0)
        buf=c.create_string_buffer(payload);written=w.DWORD()
        if not k.WriteFile(h,buf,len(payload),c.byref(written),None) or written.value!=len(payload):
            raise RuntimeError("Synthetic write failed")
        thread.join(4)
        if errors:raise errors[0]
        if thread.is_alive() or not result:raise TimeoutError("Synthetic client did not complete")
        return result[0]
    finally:k.CloseHandle(h)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--self-test",action="store_true")
    group.add_argument("--dedicated-pid",type=int)
    args=parser.parse_args()
    result=loopback() if args.self_test else probe(RADIO_PIPE,args.dedicated_pid)
    print(json.dumps({"mode":"synthetic-loopback" if args.self_test else "dedicated-read-only",
                      "hello":asdict(result),"radio_tx":False,"driver_changes":False,"ldn_ready":False},indent=2))
if __name__=="__main__":main()
