"""Offline maintainer signing utility for the separate MT7922 runtime.
Never generates or stores a key in CI or within the runtime package.
This is NOT a driver installer, signer, or launch authorization.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

DOMAIN=b"PugN MT7922 bench runtime v1\0"
REVISION="b8173a9ac5766c9a1c46d295ccb93404c7dcbef2"
META={"pugn-runtime.json","pugn-runtime.sig"}

def inventory(root):
    root=Path(root).absolute()
    for p in (root,*root.parents):
        if p.is_symlink() or getattr(p.lstat(),"st_file_attributes",0)&0x400:
            raise ValueError("Reparse point in runtime path")
    result={}
    names=set()
    for folder,dirs,files in os.walk(root,followlinks=False):
        for name in dirs+files:
            p=Path(folder)/name
            st=p.lstat()
            if p.is_symlink() or getattr(st,"st_file_attributes",0)&0x400:
                raise ValueError("Reparse point in runtime")
            rel=p.relative_to(root).as_posix()
            if any(not re.fullmatch(r"[a-zA-Z0-9_. -]+",part) or part in (".","..") or part.endswith(("."," ")) for part in rel.split("/")):
                raise ValueError("Invalid runtime path")
            if rel.lower() in names:raise ValueError("Duplicate runtime path")
            names.add(rel.lower())
            if name in dirs:continue
            if not stat.S_ISREG(st.st_mode):raise ValueError("Nonregular runtime file")
            if rel in META:raise ValueError("Use a fresh unsigned staging directory")
            if len(result)>=4096:raise ValueError("Too many files")
            with p.open("rb") as stream:
                digest=hashlib.sha256()
                for chunk in iter(lambda:stream.read(1024*1024),b""):digest.update(chunk)
            result[rel]=digest.hexdigest()
    if not result:raise ValueError("Empty runtime")
    return result

def sign(root, key_file, public_out, password=None):
    root=Path(root).resolve()
    key_file=Path(key_file).resolve()
    public_out=Path(public_out).resolve()
    if root in key_file.parents or root in public_out.parents or key_file==public_out:
        raise ValueError("Keys must stay outside the runtime")
    private=serialization.load_pem_private_key(key_file.read_bytes(),password=password)
    if not isinstance(private,rsa.RSAPrivateKey) or private.key_size<3072:
        raise ValueError("RSA key must be at least 3072 bits")
    manifest={"schema":1,"product":"PugN MT7922 bench runtime","revision":REVISION,"files":inventory(root)}
    raw=json.dumps(manifest,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")
    if len(raw)>1024*1024:raise ValueError("Manifest exceeds verifier limit")
    sig=private.sign(DOMAIN+raw,padding.PSS(mgf=padding.MGF1(hashes.SHA256()),salt_length=32),hashes.SHA256())
    with public_out.open("xb") as stream:
        stream.write(private.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo))
    with (root/"pugn-runtime.json").open("xb") as stream:stream.write(raw)
    with (root/"pugn-runtime.sig").open("xb") as stream:stream.write(sig)
    return len(manifest["files"])

if __name__=="__main__":
    import getpass
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("runtime",type=Path)
    p.add_argument("--key",required=True,type=Path)
    p.add_argument("--public-out",required=True,type=Path)
    p.add_argument("--encrypted-key",action="store_true")
    a=p.parse_args()
    print("Signed files:",sign(a.runtime,a.key,a.public_out,getpass.getpass("Key passphrase: ").encode() if a.encrypted_key else None))
