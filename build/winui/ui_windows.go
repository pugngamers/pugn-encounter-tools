//go:build windows

package winui

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"runtime"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

var user32 = syscall.NewLazyDLL("user32.dll")
var kernel32 = syscall.NewLazyDLL("kernel32.dll")
var messageBox = user32.NewProc("MessageBoxW")
var createMutex = kernel32.NewProc("CreateMutexW")
var waitForSingleObject = kernel32.NewProc("WaitForSingleObject")
var releaseMutex = kernel32.NewProc("ReleaseMutex")

const MBYesNo = 4
const MBYesNoCancel = 3
const MBIconInfo = 0x40
const MBIconError = 0x10
const MBIconWarning = 0x30
const MBDefault2 = 0x100
const IDYes = 6
const IDNo = 7
const IDCancel = 2

func Message(title, body string, flags uintptr) uintptr {
	t, _ := syscall.UTF16PtrFromString(title)
	b, _ := syscall.UTF16PtrFromString(body)
	r, _, _ := messageBox.Call(0, uintptr(unsafe.Pointer(b)), uintptr(unsafe.Pointer(t)), flags|0x10000|0x40000)
	return r
}
func Error(title string, err error) { Message(title, err.Error(), MBIconError) }

// Named mutex coordinates this setup with installed native launcher. No elevated rights required.
func Lock() (func(), error) {
	runtime.LockOSThread()
	n, _ := syscall.UTF16PtrFromString(`Local\PokeBotTurbo.InstallOrLaunch.v1`)
	h, _, e := createMutex.Call(0, 0, uintptr(unsafe.Pointer(n)))
	if h == 0 {
		runtime.UnlockOSThread()
		return nil, e
	}
	r, _, _ := waitForSingleObject.Call(h, 0)
	if r != 0 && r != 0x80 {
		syscall.CloseHandle(syscall.Handle(h))
		runtime.UnlockOSThread()
		return nil, fmt.Errorf("Another PokeBot setup or launcher is already running.")
	}
	return func() { releaseMutex.Call(h); syscall.CloseHandle(syscall.Handle(h)); runtime.UnlockOSThread() }, nil
}
func HiddenCommand(name string, args ...string) *exec.Cmd {
	c := exec.Command(name, args...)
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	return c
}
func PS(script string, extra ...string) (string, error) {
	return psTimeout(2*time.Minute, script, extra...)
}
func psTimeout(timeout time.Duration, script string, extra ...string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	c := exec.CommandContext(ctx, "powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-Command", script)
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	c.Env = append(os.Environ(), extra...)
	out, e := c.CombinedOutput()
	if e != nil {
		return "", fmt.Errorf("Windows helper failed: %v\n%s", e, strings.TrimSpace(string(out)))
	}
	return strings.TrimSpace(string(out)), nil
}
func CheckClosed() error { return CheckClosedExcept(0) }
func CheckClosedExcept(pid int) error {
	// Refuse to install while known game or bot processes are present. Match command lines only for Python/WSH.
	// This intentionally includes a separately opened mGBA so live save files are never copied during a trade.
	timeout := 2 * time.Minute
	if pid != 0 {
		timeout = 5 * time.Second
	}
	out, e := psTimeout(timeout, `$ErrorActionPreference='Stop'; $p=Get-CimInstance Win32_Process | Where-Object { ($_.ProcessId -ne [int]$env:PBTURBO_IGNORE_PID) -and ( ($_.Name -match '^(mGBA.*|PokeBot Turbo|pokebot)\.exe$') -or (($_.Name -match '^(python.*|pyw?|wscript|cscript)\.exe$') -and $_.CommandLine -match '(?i)(pokebot\.py|turbo_supervisor\.py|quiet_start\.py|bootstrap_installed\.py|starter_batch_launcher\.py|wild_batch_launcher\.py|static_batch_launcher\.py|START_POKEBOT\.vbs|recover_hunt_backup\.py|promote_shiny_winner\.py|shiny.*merge.*\.py)') ) }; if($p){$p|ForEach-Object { Write-Output ($_.Name+' (PID '+$_.ProcessId+')') }}`, fmt.Sprintf("PBTURBO_IGNORE_PID=%d", pid))
	if e != nil {
		return fmt.Errorf("Could not verify that all game processes are closed. Setup has stopped for safety. %w", e)
	}
	if out != "" {
		return fmt.Errorf("Close all PokéBot windows, background hunts, and mGBA before installing or updating.\n\nStill running:\n%s", out)
	}
	return nil
}
func ChooseFolder() (string, error) {
	return PS(`$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Windows.Forms; $d=New-Object System.Windows.Forms.FolderBrowserDialog; $d.Description='Select your CURRENT PokeBot folder (contains pokebot.py, profiles, and roms)'; $d.ShowNewFolderButton=$false; if($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK){[Console]::OutputEncoding=[Text.Encoding]::UTF8; Write-Output $d.SelectedPath}`)
}
func Shortcuts(root string) error {
	_, e := PS(`$ErrorActionPreference='Stop'; $root=$env:PBTURBO_INSTALL_ROOT; $w=New-Object -ComObject WScript.Shell; $desk=[Environment]::GetFolderPath('Desktop'); $programs=[Environment]::GetFolderPath('Programs'); foreach($dir in @($desk,$programs)){ if(-not [string]::IsNullOrWhiteSpace($dir)){ $s=$w.CreateShortcut((Join-Path $dir 'PokeBot Turbo.lnk')); $s.TargetPath=(Join-Path $root 'PokeBot Turbo.exe'); $s.WorkingDirectory=$root; $s.Description='PokeBot Turbo - background shiny hunter'; $s.Save() } };`, "PBTURBO_INSTALL_ROOT="+root)
	return e
}
