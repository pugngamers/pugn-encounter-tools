"""Offline publisher tool. Run only on a trusted maintainer computer. GPL-3.0."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import sys
import zipfile
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "app"))
from release_signatures import decode_manifest, signed_message, verify_manifest
import update_client as updater


def public_hex(key):
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def generate(path):
    path = path.resolve()
    if ROOT == path or ROOT in path.parents:
        raise ValueError("Keep the private key outside the source repository.")
    if path.exists():
        raise FileExistsError("Refusing to overwrite existing key.")
    password = getpass.getpass("New key passphrase (at least 16 characters): ")
    if len(password) < 16 or password != getpass.getpass("Repeat passphrase: "):
        raise ValueError("Passphrases must match and contain at least 16 characters.")
    key = Ed25519PrivateKey.generate()
    encrypted = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.BestAvailableEncryption(password.encode("utf-8")))
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
        out.write(encrypted)
    print("Encrypted private key saved locally. Back it up offline; never share it.")
    print("PUBLIC KEY (safe to share): " + public_hex(key))


def sign(folder, path, repo):
    folder = folder.resolve()
    repo = updater.repo_slug(repo)
    output = folder / "latest.json"
    if output.exists():
        raise FileExistsError("Refusing to overwrite a signed release.")
    source = folder / "latest.unsigned.json"
    if source.stat().st_size > updater.MAX_MANIFEST:
        raise ValueError("Staging manifest too large.")
    m = decode_manifest(source.read_bytes())
    message = signed_message(m, repo)
    parsed = updater.parse_manifest(json.dumps(m))
    name = f'PokeBot_Turbo_{parsed["version"]}_Setup.exe'
    expected_url = f'https://github.com/{repo}/releases/download/v{parsed["version"]}/{name}'
    if m["installer_url"] != expected_url:
        raise ValueError("Staging manifest repository or installer filename mismatch.")
    setup = folder / name
    if setup.stat().st_size != parsed["size"]:
        raise ValueError("Installer size mismatch.")
    with setup.open("rb") as inp:
        if hashlib.file_digest(inp, "sha256").hexdigest() != parsed["sha256"]:
            raise ValueError("Installer SHA-256 mismatch.")
    updater.validate_payload(setup, parsed["version"])
    with zipfile.ZipFile(setup) as z:
        meta = decode_manifest(z.read("PokeBot/release.json"))
    if meta.get("github_repository") != repo:
        raise ValueError("Embedded repository mismatch.")
    print(f"Release: {repo} v{parsed['version']}\nInstaller SHA-256: {parsed['sha256']}")
    if input("Type SIGN to approve this tested build: ") != "SIGN":
        raise ValueError("Signing cancelled.")
    key = serialization.load_pem_private_key(path.read_bytes(),
            password=getpass.getpass("Private key passphrase: ").encode("utf-8"))
    if not isinstance(key, Ed25519PrivateKey) or public_hex(key) != meta.get("update_public_key"):
        raise ValueError("Installer does not contain the matching publisher public key.")
    m["signature"] = key.sign(message).hex()
    raw = (json.dumps(m, indent=2, ensure_ascii=True) + "\n").encode("utf-8")
    if len(raw)>updater.MAX_MANIFEST:
        raise ValueError("Signed manifest too large.")
    verify_manifest(raw, repo, public_hex(key))
    with output.open("xb") as out:
        out.write(raw)
    print("Signed latest.json created. Publish only with the identical checked installer.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate")
    gen.add_argument("private_key", type=Path)
    sg = sub.add_parser("sign")
    sg.add_argument("folder", type=Path)
    sg.add_argument("private_key", type=Path)
    sg.add_argument("--repo", default="pugngamers/pugn-encounter-tools")
    args = parser.parse_args()
    if args.command == "generate":
        generate(args.private_key)
    else:
        sign(args.folder, args.private_key, args.repo)
