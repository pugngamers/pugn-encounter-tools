//go:build windows

package main

import (
	"os"
	"path/filepath"
	"pokebotrelease/winui"
	"strings"
	"testing"
)

// Only on a disposable Windows runner. Never overwrite an existing user's entry.
func TestWindowsUninstallRegistryOnDisposableRunner(t *testing.T) {
	if os.Getenv("PBT_WINDOWS_PROVISION") != "1" {
		t.Skip("requires disposable Windows runner")
	}
	out, e := winui.PS(`if(Test-Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PokeBotTurbo'){Write-Output 'exists'}`)
	if e != nil || out != "" {
		t.Fatalf("registry not safe to test: %v %s", e, out)
	}
	local := t.TempDir()
	dest := filepath.Join(local, "Programs", "PokeBotTurbo")
	put(t, filepath.Join(dest, "Uninstall.exe"), "test helper")
	t.Cleanup(func() {
		if e := unregisterUninstall(dest); e != nil {
			t.Error(e)
		}
	})
	for _, v := range []string{"2.5.1", "2.5.2"} {
		if e = registerUninstall(local, dest, v); e != nil {
			t.Fatal(e)
		}
		out, e = winui.PS(`$p=Get-ItemProperty -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PokeBotTurbo'; Write-Output $p.DisplayVersion; Write-Output $p.UninstallString`)
		if e != nil || !strings.Contains(out, v) || !strings.Contains(out, `" --uninstall`) {
			t.Fatalf("incorrect entry: %s %v", out, e)
		}
	}
	if e = unregisterUninstall(dest); e != nil {
		t.Fatal(e)
	}
	out, e = winui.PS(`if(Test-Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PokeBotTurbo'){Write-Output 'exists'}`)
	if e != nil || out != "" {
		t.Fatal("entry not removed", out, e)
	}
}
