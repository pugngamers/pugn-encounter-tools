#!/usr/bin/env bash
# Read-only stock Linux driver evidence. No network traffic, reload, sudo,
# debugfs/tracefs mount, trace enablement, firmware write or Windows access.
set -euo pipefail
if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]] ||
   ! grep -Eq '(^| )(boot=casper|BOOT_IMAGE=/casper/vmlinuz)( |$)' /proc/cmdline ||
   [[ "$(findmnt -n -o SOURCE,FSTYPE / | xargs)" != "/cow overlay" ]] ||
   [[ ! -f /cdrom/casper/vmlinuz || ! -f /cdrom/casper/initrd ]]; then
    echo "Expected an x86-64 Ubuntu Try Ubuntu live session." >&2
    exit 2
fi
if [[ "$EUID" == 0 ]]; then echo "Run without sudo." >&2; exit 2; fi
shopt -s nullglob
matches=()
for p in /sys/class/ieee80211/phy*; do
    [[ -r "$p/device/vendor" && -r "$p/device/device" ]] || continue
    [[ "$(cat "$p/device/vendor")" == 0x14c3 && "$(cat "$p/device/device")" == 0x0616 ]] || continue
    [[ "$(basename "$(readlink -f "$p/device/driver")")" == mt7921e ]] || continue
    matches+=("$p")
done
echo "KERNEL: $(uname -r)"
echo "MATCHING_STOCK_RADIOS: ${#matches[@]}"
echo 'PHYSICAL_ACTIVATION_AUTHORIZED: false'
if [[ "${#matches[@]}" != 1 ]]; then exit 3; fi
p="${matches[0]}"
echo 'RADIO: 14c3:0616; stock mt7921e'
if [[ -r "$p/device/revision" ]]; then
    echo "PCI_REVISION: $(cat "$p/device/revision")"
fi
if command -v ethtool >/dev/null; then
    for n in "$p"/device/net/*; do
        # Only the reported firmware-version line, not MAC, SSID, IP, bus ID.
        ethtool -i "${n##*/}" 2>/dev/null | awk '/^firmware-version:/ { print "RUNNING_DRIVER_" $0 }' || true
        break
    done
fi
for name in WIFI_MT7922_patch_mcu_1_1_hdr.bin WIFI_RAM_CODE_MT7922_1.bin; do
    found=0
    for suffix in '' .zst .xz; do
        file="/lib/firmware/mediatek/$name$suffix"
        [[ -f "$file" && -r "$file" ]] || continue
        found=1
        case "$suffix" in
            '') reader=(cat -- "$file");;
            .zst) reader=(zstd -qdc -- "$file");;
            .xz) reader=(xz -dc -- "$file");;
        esac
        if ! command -v "${reader[0]}" >/dev/null; then
            echo "ON_DISK_FW: $name$suffix decompressor unavailable"
            continue
        fi
        # Files are the existing distro firmware, not downloaded images.
        if hash="$("${reader[@]}" | sha256sum)"; then
            echo "ON_DISK_FW: $name$suffix sha256=${hash%% *}"
        else
            echo "ON_DISK_FW: $name$suffix unreadable"
        fi
    done
    if [[ "$found" == 0 ]]; then echo "ON_DISK_FW: $name not found in standard distro location"; fi
done
readable=0
for events in /sys/kernel/tracing/available_events /sys/kernel/debug/tracing/available_events; do
    [[ -r "$events" ]] || continue
    readable=1
    echo 'STOCK_TRACE_EVENTS (names only; no trace data):'
    grep -E '^(mt76|mt7921|mt792x)[[:alnum:]_]*:' "$events" || true
    break
done
if [[ "$readable" == 0 ]]; then echo 'STOCK_TRACE_EVENTS: not readable without elevated access'; fi
echo 'ON_DISK_HASHES_DO_NOT_PROVE_LOADED_FIRMWARE: true'
echo 'NO_TRACE_ENABLED_OR_DRIVER_CHANGED: true'
echo 'PHYSICAL_ACTIVATION_AUTHORIZED: false'
