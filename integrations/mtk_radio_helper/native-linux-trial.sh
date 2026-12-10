#!/usr/bin/env bash
# Private, disposable Ubuntu live-session reference test. Not a Windows backend.
# No Windows disk mounting, driver replacement, firmware flash or save editing.
set -euo pipefail
# Ubuntu 24.04.5 live media can omit boot=casper from the kernel command line.
# Require live-media kernel markers AND the copy-on-write root AND Casper media.
if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]] ||
   ! grep -Eq '(^| )(boot=casper|BOOT_IMAGE=/casper/vmlinuz)( |$)' /proc/cmdline ||
   [[ "$(findmnt -n -o SOURCE,FSTYPE / | xargs)" != "/cow overlay" ]] ||
   [[ ! -f /cdrom/casper/vmlinuz || ! -f /cdrom/casper/initrd ]]; then
  echo "Use an x86-64 Ubuntu Try Ubuntu live session, not Windows/WSL or an installed OS." >&2; exit 2
fi
if [[ "$EUID" == 0 ]]; then echo "Run this script as your ordinary live-session user." >&2; exit 2; fi
if [[ $# != 3 ]]; then echo "Usage: bash native-linux-trial.sh /path/prod.keys /path/party1.pk3 /path/party2.pk3"; exit 2; fi
keys="$(realpath -- "$1")"; p1="$(realpath -- "$2")"; p2="$(realpath -- "$3")"
for file in "$keys" "$p1" "$p2"; do [[ -f "$file" && -r "$file" ]] || { echo "Input missing or unreadable"; exit 2; }; done
[[ "$p1" != "$p2" ]] || { echo "Choose two separate ordinary Pokemon copies."; exit 2; }
for cmd in iw ip nmcli curl sha256sum python3 sudo; do command -v "$cmd" >/dev/null || { echo "Missing dependency: $cmd"; exit 2; }; done
phys=()
for p in /sys/class/ieee80211/phy*; do
  [[ -r "$p/device/vendor" && -r "$p/device/device" ]] || continue
  v="$(cat "$p/device/vendor")"; d="$(cat "$p/device/device")"
  [[ "$v" == 0x14c3 && ( "$d" == 0x0616 || "$d" == 0x7922 ) ]] || continue
  [[ "$(basename "$(readlink -f "$p/device/driver")")" == mt7921e ]] || continue
  phys+=("${p##*/}")
done
[[ "${#phys[@]}" == 1 ]] || { echo "Expected exactly one MT7922 PCIe radio using mt7921e"; exit 2; }
phy="${phys[0]}"
echo "Native internal radio selected: $phy (mt7921e). No ESP32 backend."
iw phy "$phy" info | grep -E '^[[:space:]]+\* (AP|monitor|managed)$' || true
work="$(mktemp -d -t pugn-native-trial.XXXXXXXX)"
chmod 700 "$work"
mkdir "$work/runtime" "$work/data" "$work/input"
cp -- "$keys" "$work/input/prod.keys"
cp -- "$p1" "$work/input/party1.pk3"
cp -- "$p2" "$work/input/party2.pk3"
chmod 600 "$work/input/"*
url='https://github.com/Decryptu/pokeldn/releases/download/v0.69.24/pokeldn-linux-x64.tar.gz'
curl --fail --location --proto '=https' --tlsv1.2 --output "$work/runtime.tar.gz" "$url"
printf '%s  %s\n' '370b23a3db9110a1b216650ae3dd1a894e5903419481ba8f149731b77c0d622a' "$work/runtime.tar.gz" | sha256sum -c -
# Python 3.12 tar data filter refuses traversal/unsafe special entries.
python3 - "$work/runtime.tar.gz" "$work/runtime" <<'PY'
import sys,tarfile
with tarfile.open(sys.argv[1],"r:gz") as archive:
    archive.extractall(sys.argv[2],filter="data")
PY
mapfile -t bins < <(find "$work/runtime" -type f -name pokeldn -perm /111)
[[ "${#bins[@]}" == 1 ]] || { echo "Unexpected upstream archive layout"; exit 2; }
bin="${bins[0]}"
# Never inherit the configured USB or plugin backend.
env -u POKELDN_RADIO -u POKELDN_PLUGINS POKELDN_DATA="$work/data" "$bin" --run bin/frlg_trade_join.py --help > "$work/help.txt"
for flag in --phy --decline --keys --comm-id; do grep -q -- "$flag" "$work/help.txt" || { echo "Upstream CLI missing $flag"; exit 2; }; done
echo "Ready for a real FRLG link trial with automatic decline (no completed trade intended)."
echo "Only your own Switch should host a Direct Corner trade nearby."
echo "The Linux radio will temporarily lose normal Wi-Fi; keep alternate connectivity available."
echo "Upstream reports occasional RZ616 deadlocks. If stalled, reboot the live session."
echo "Do not run this on installed Linux, WSL, or a machine you rely on for connectivity."
read -r -p 'Type TRIAL after your own Switch is hosting and you accept the temporary radio interruption: ' confirm
[[ "$confirm" == TRIAL ]] || exit 0
cd "$work"
# Root required by upstream nl80211. Explicit phy and no radio override.
# Do not capture raw traffic, and use only copies of inputs in live RAM.
# On timeout, do not force terminate a hardware operation automatically.
set +e
sudo env -u POKELDN_RADIO -u POKELDN_PLUGINS POKELDN_DATA="$work/data" "$bin" --run bin/frlg_trade_join.py --live --phy "$phy" --keys "$work/input/prod.keys" --comm-id 0100610011000000 --slot 0 --decline -o "$work/received.pk3" "$work/input/party1.pk3" "$work/input/party2.pk3"
rc=$?
set -e
echo "Reference trial exited: $rc"
echo "Report whether network join, RFU handshake, trade room and decline were observed. Do not share keys or raw packet logs."
echo "Reboot out of the disposable live session to return to normal Windows."
exit "$rc"
