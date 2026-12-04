from pathlib import Path
import struct as s
ico=Path('splash/icon.ico').read_bytes(); count=s.unpack_from('<H',ico,4)[0]; imgs={}; group=bytearray(s.pack('<HHH',0,1,count))
for i in range(count):
 w,h,c,r,planes,bpp,n,off=s.unpack_from('<BBBBHHII',ico,6+i*16); imgs[i+1]={1033:ico[off:off+n]}; group+=s.pack('<BBBBHHIH',w,h,c,r,planes,bpp,n,i+1)
b=bytearray(); rel=[]
def reserve(n):
 b.extend(bytes((-len(b))%4)); off=len(b); b.extend(bytes(n)); return off
def put(off,fmt,*x): s.pack_into('<'+fmt,b,off,*x)
def tree(d):
 off=reserve(16+8*len(d)); put(off+14,'H',len(d))
 for i,(key,val) in enumerate(sorted(d.items())):
  if isinstance(val,dict): target=tree(val)|0x80000000
  else:
   target=reserve(16); addr=reserve(len(val)); b[addr:addr+len(val)]=val; put(target,'IIII',addr,len(val),0,0); rel.append(target)
  put(off+16+8*i,'II',key,target)
 return off
manifest=b'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0"><assemblyIdentity version="2.4.6.0" processorArchitecture="amd64" name="PokeBotTurbo.UpdateSplash" type="win32"/><dependency><dependentAssembly><assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0" processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/></dependentAssembly></dependency><trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges><requestedExecutionLevel level="asInvoker" uiAccess="false"/></requestedPrivileges></security></trustInfo></assembly>'''
tree({3:imgs,14:{1:{1033:bytes(group)}},24:{1:{1033:manifest}}}); raw=60; rp=raw+len(b); symp=rp+10*len(rel)
coff=s.pack('<HHIIIHH',0x8664,1,0,symp,1,0,0)+s.pack('<8sIIIIIIHHI',b'.rsrc',0,0,len(b),raw,rp,0,len(rel),0,0x40000040)+b+b''.join(s.pack('<IIH',r,0,3) for r in rel)+s.pack('<8sIhHBB',b'.rsrc',0,1,0,3,0)+s.pack('<I',4)
Path('splash/icon_windows_amd64.syso').write_bytes(coff)
for component in ('launcher','installer'):
    Path(component,'icon_windows_amd64.syso').write_bytes(coff)
