//go:build windows

package main

import (
	"fmt"
	"os"
	"path/filepath"
	"pokebotrelease/winui"
	"strings"
)

const uninstallTitle = "PokéBot Turbo Uninstall"

func maintenancePath(local string) string {
	return filepath.Join(local, "PokeBotTurbo", "maintenance", "Uninstall.exe")
}
func registerUninstall(local, dest, version string) error {
	helper := maintenancePath(local)
	if err := regularRoot(local); err != nil {
		return err
	}
	state := filepath.Join(local, "PokeBotTurbo")
	if exists(state) {
		if err := regularRoot(state); err != nil {
			return err
		}
	}
	if err := os.MkdirAll(filepath.Dir(helper), 0755); err != nil {
		return err
	}
	// Separate from the active install so Windows does not lock the folder being archived.
	if err := regularRoot(filepath.Dir(helper)); err != nil {
		return err
	}
	if err := regularRoot(filepath.Dir(filepath.Dir(helper))); err != nil {
		return err
	}
	b, err := os.ReadFile(filepath.Join(dest, "Uninstall.exe"))
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(helper), "uninstall-*.exe")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	_, err = tmp.Write(b)
	ce := tmp.Close()
	if err != nil {
		return err
	}
	if ce != nil {
		return ce
	}
	if err = os.Rename(tmp.Name(), helper); err != nil {
		return err
	}
	_, err = winui.PS(`$ErrorActionPreference='Stop'; $k='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PokeBotTurbo'; $null=New-Item -Path $k -Force; $q=[string][char]34; $v=@{DisplayName='PokéBot Turbo'; DisplayVersion=$env:PBT_VERSION; Publisher='PokéBot Turbo community project'; InstallLocation=$env:PBT_ROOT; DisplayIcon=($q+(Join-Path $env:PBT_ROOT 'PokeBot Turbo.exe')+$q+',0'); UninstallString=($q+$env:PBT_UNINSTALL+$q+' --uninstall'); URLInfoAbout='https://github.com/pugngamers/pokebot-turbo'}; foreach($n in $v.Keys){$null=New-ItemProperty -LiteralPath $k -Name $n -Value $v[$n] -PropertyType String -Force}; foreach($n in @('NoModify','NoRepair')){$null=New-ItemProperty -LiteralPath $k -Name $n -Value 1 -PropertyType DWord -Force};`, "PBT_ROOT="+dest, "PBT_VERSION="+version, "PBT_UNINSTALL="+helper)
	return err
}
func unregisterUninstall(dest string) error {
	_, err := winui.PS(`$ErrorActionPreference='Stop'; $k='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PokeBotTurbo'; $w=New-Object -ComObject WScript.Shell; foreach($dir in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'))){if($dir){$p=Join-Path $dir 'PokeBot Turbo.lnk'; if(Test-Path -LiteralPath $p){$s=$w.CreateShortcut($p); if($s.TargetPath -eq (Join-Path $env:PBT_ROOT 'PokeBot Turbo.exe')){Remove-Item -LiteralPath $p -Force}}}}; if(Test-Path -LiteralPath $k){Remove-Item -LiteralPath $k -Recurse -Force};`, "PBT_ROOT="+dest)
	return err
}
func runUninstall() error {
	local := os.Getenv("LOCALAPPDATA")
	if !filepath.IsAbs(local) {
		return fmt.Errorf("LOCALAPPDATA is unavailable")
	}
	self, err := os.Executable()
	if err != nil {
		return err
	}
	if !strings.EqualFold(filepath.Clean(self), maintenancePath(local)) {
		return fmt.Errorf("Please uninstall through Windows Settings > Apps > Installed apps.")
	}
	unlock, err := winui.Lock()
	if err != nil {
		return err
	}
	defer unlock()
	dest := filepath.Join(local, "Programs", "PokeBotTurbo")
	if !exists(dest) {
		if winui.Message(uninstallTitle, "The active program is already removed. Clear its Windows uninstall entry and shortcuts?", winui.MBYesNo|winui.MBIconInfo|winui.MBDefault2) != winui.IDYes {
			return nil
		}
		return unregisterUninstall(dest)
	}
	if err = winui.CheckClosed(); err != nil {
		return err
	}
	if winui.Message(uninstallTitle, "Remove PokéBot Turbo from this computer?\n\nYour entire active installation (including profiles, ROMs, settings, and optional trading files) and its private Python environments will be moved into a recovery folder, not permanently deleted. External cloud folders and previous upgrade backups are left alone. The base Python runtime and small uninstall helper are retained.\n\nYou can then reinstall with a blank profile. Close all game and trade sessions before continuing.", winui.MBYesNo|winui.MBIconWarning|winui.MBDefault2) != winui.IDYes {
		return nil
	}
	recovery, err := archiveInstallation(local, winui.CheckClosed)
	if err != nil {
		return err
	}
	if err = unregisterUninstall(dest); err != nil {
		return fmt.Errorf("Application removed; recovery: %s. Windows entry or shortcut cleanup failed. Retry Uninstall in Settings. %w", recovery, err)
	}
	winui.Message(uninstallTitle, "PokéBot Turbo has been uninstalled.\n\nYour old files are preserved at:\n"+recovery+"\n\nTo test a fresh install, rerun Setup, decline restoring any earlier backup, and choose No when asked to import old profiles.", winui.MBIconInfo)
	return nil
}
