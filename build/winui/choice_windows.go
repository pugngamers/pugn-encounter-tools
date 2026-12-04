//go:build windows && amd64

package winui

import (
	"encoding/binary"
	"encoding/json"
	"fmt"
	"runtime"
	"syscall"
	"time"
	"unsafe"
)

// The Windows SDK packs TASKDIALOGCONFIG and TASKDIALOG_BUTTON to one byte.
// Use explicit byte offsets to avoid Go's pointer-alignment padding.
// Native command links display a label followed by explanatory text.
func SetupChoice(promptJSON string) (string, error) {
	var p struct {
		Heading, Detail string
		Options         []struct{ ID, Label, Description string }
	}
	if err := json.Unmarshal([]byte(promptJSON), &p); err != nil {
		return "", err
	}
	if len(p.Options) == 0 || len(p.Options) > 4 {
		return "", fmt.Errorf("Invalid setup choices")
	}
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	dll := syscall.NewLazyDLL("comctl32.dll")
	proc := dll.NewProc("TaskDialogIndirect")
	if err := proc.Find(); err != nil {
		return "", fmt.Errorf("Native setup choices unavailable: %w", err)
	}
	var stringsKeep [][]uint16
	pointer := func(s string) uint64 {
		a, e := syscall.UTF16FromString(s)
		if e != nil {
			panic(e)
		}
		stringsKeep = append(stringsKeep, a)
		return uint64(uintptr(unsafe.Pointer(&a[0])))
	}
	buttons := make([]byte, 12*len(p.Options))
	for i, o := range p.Options {
		binary.LittleEndian.PutUint32(buttons[i*12:], uint32(100+i))
		binary.LittleEndian.PutUint64(buttons[i*12+4:], pointer(o.Label+"\n"+o.Description))
	}
	cfg := make([]byte, 160)
	u32 := func(offset int, v uint32) { binary.LittleEndian.PutUint32(cfg[offset:], v) }
	u64 := func(offset int, v uint64) { binary.LittleEndian.PutUint64(cfg[offset:], v) }
	u32(0, uint32(len(cfg)))
	u32(20, 0x8|0x10|0x800)
	u32(24, 0x8) // cancellation, command links, timer; common Cancel
	u64(28, pointer("PokéBot Turbo Setup"))
	u64(36, 65533) // TD_INFORMATION_ICON
	u64(44, pointer(p.Heading))
	u64(52, pointer(p.Detail))
	u32(60, uint32(len(p.Options)))
	u64(64, uint64(uintptr(unsafe.Pointer(&buttons[0]))))
	u32(72, 100)
	callback := syscall.NewCallback(func(h uintptr, notification uint32, w, l, data uintptr) uintptr {
		if notification == 0 { // TDN_CREATED; visible even when splash has focus
			user32.NewProc("SetWindowPos").Call(h, ^uintptr(0), 0, 0, 0, 0, 0x1|0x2|0x40)
			user32.NewProc("SetForegroundWindow").Call(h)
		}
		if notification == 4 && w >= 300000 { // five minutes without a selection
			user32.NewProc("PostMessageW").Call(h, 0x400+102, 2, 0) // TDM_CLICK_BUTTON, IDCANCEL
		}
		return 0
	})
	u64(140, uint64(callback)) // pfCallback
	var selected int32
	hr, _, _ := proc.Call(uintptr(unsafe.Pointer(&cfg[0])), uintptr(unsafe.Pointer(&selected)), 0, 0)
	runtime.KeepAlive(stringsKeep)
	runtime.KeepAlive(buttons)
	runtime.KeepAlive(cfg)
	if int32(hr) < 0 {
		return "", fmt.Errorf("Native setup dialog failed (0x%08x). No installation was changed.", uint32(hr))
	}
	if selected == 2 {
		return "cancel", nil
	}
	i := int(selected) - 100
	if i < 0 || i >= len(p.Options) {
		return "", fmt.Errorf("Unexpected setup selection %d", selected)
	}
	return p.Options[i].ID, nil
}

func InstallationFolder() (string, error) {
	return psTimeout(5*time.Minute, `$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Windows.Forms; $d=New-Object System.Windows.Forms.FolderBrowserDialog; $d.Description='Choose your old PokéBot folder (contains pokebot.py, profiles, and roms). Cancel returns to setup choices.'; $d.ShowNewFolderButton=$false; $f=New-Object System.Windows.Forms.Form; $f.TopMost=$true; $f.ShowInTaskbar=$false; $f.Opacity=0; $f.Show(); try { if($d.ShowDialog($f) -eq [System.Windows.Forms.DialogResult]::OK){[Console]::OutputEncoding=[Text.Encoding]::UTF8; Write-Output $d.SelectedPath} } finally {$d.Dispose(); $f.Dispose()}`)
}
