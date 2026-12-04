package main

import (
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

func put(t *testing.T, p, s string) {
	t.Helper()
	if e := os.MkdirAll(filepath.Dir(p), 0755); e != nil {
		t.Fatal(e)
	}
	if e := os.WriteFile(p, []byte(s), 0600); e != nil {
		t.Fatal(e)
	}
}
func uninstallFixture(t *testing.T) (local, dest, state, cloud string) {
	local = t.TempDir()
	dest = filepath.Join(local, "Programs", "PokeBotTurbo")
	state = filepath.Join(local, "PokeBotTurbo")
	cloud = filepath.Join(t.TempDir(), "Cloud Saves", "current.json")
	if _, e := install(buildTest(t, "2.5.1", nil), dest, "", noGame); e != nil {
		t.Fatal(e)
	}
	put(t, filepath.Join(dest, "profiles", "TestProfile", "current_save.sav"), "MY-SAVE")
	put(t, filepath.Join(dest, "celio", "custom.exe"), "CELIO")
	put(t, filepath.Join(state, "updates.json"), "settings")
	put(t, filepath.Join(state, "runtime", "venv-2.5.1", "Scripts", "python.exe"), "venv")
	put(t, filepath.Join(state, "runtime", "Python31410", "python.exe"), "base")
	put(t, filepath.Join(state, "maintenance", "Uninstall.exe"), "helper")
	put(t, cloud, "CLOUD")
	put(t, dest+".backup-older/personal.txt", "old backup")
	return
}
func TestUninstallArchivesAndResets(t *testing.T) {
	local, dest, state, cloud := uninstallFixture(t)
	recovery, e := archiveInstallation(local, noGame)
	if e != nil {
		t.Fatal(e)
	}
	if exists(dest) || exists(filepath.Join(state, "updates.json")) || exists(filepath.Join(state, "runtime", "venv-2.5.1")) {
		t.Fatal("active app, config or venv survived")
	}
	for p, w := range map[string]string{filepath.Join(recovery, "PokeBotTurbo", "profiles", "TestProfile", "current_save.sav"): "MY-SAVE", filepath.Join(recovery, "PokeBotTurbo", "celio", "custom.exe"): "CELIO", filepath.Join(recovery, "settings", "updates.json"): "settings", filepath.Join(recovery, "runtime", "venv-2.5.1", "Scripts", "python.exe"): "venv", filepath.Join(state, "runtime", "Python31410", "python.exe"): "base", filepath.Join(state, "maintenance", "Uninstall.exe"): "helper", cloud: "CLOUD", dest + ".backup-older/personal.txt": "old backup"} {
		content(t, p, w)
	}
	if _, e = install(buildTest(t, "2.5.2", nil), dest, "", noGame); e != nil {
		t.Fatal(e)
	}
	content(t, filepath.Join(dest, "profiles", "TestProfile", "current_save.sav"), "OLD-SEED")
	content(t, filepath.Join(recovery, "PokeBotTurbo", "profiles", "TestProfile", "current_save.sav"), "MY-SAVE")
}
func TestUninstallGuard(t *testing.T) {
	local, dest, state, cloud := uninstallFixture(t)
	_, e := archiveInstallation(local, func() error { return fmt.Errorf("game running") })
	if e == nil {
		t.Fatal("guard ignored")
	}
	content(t, filepath.Join(dest, "profiles", "TestProfile", "current_save.sav"), "MY-SAVE")
	content(t, filepath.Join(state, "updates.json"), "settings")
	content(t, cloud, "CLOUD")
}
func TestUninstallRollback(t *testing.T) {
	local, dest, state, cloud := uninstallFixture(t)
	n := 0
	_, e := archiveWithRename(local, noGame, func(a, b string) error {
		n++
		if n == 3 {
			return fmt.Errorf("locked file")
		}
		return os.Rename(a, b)
	})
	if e == nil {
		t.Fatal("failure ignored")
	}
	content(t, filepath.Join(dest, "profiles", "TestProfile", "current_save.sav"), "MY-SAVE")
	content(t, filepath.Join(state, "updates.json"), "settings")
	content(t, cloud, "CLOUD")
}
func TestUninstallRejectsUnknownInstall(t *testing.T) {
	local := t.TempDir()
	p := filepath.Join(local, "Programs", "PokeBotTurbo", "mine.txt")
	put(t, p, "mine")
	if _, e := archiveInstallation(local, noGame); e == nil {
		t.Fatal("unrecognized install accepted")
	}
	content(t, p, "mine")
}
func TestActualUninstallReinstall(t *testing.T) {
	name := os.Getenv("PBT_SETUP_TEST")
	if name == "" {
		t.Skip("requires actual installer")
	}
	p, e := openPayload(name)
	if e != nil {
		t.Fatal(e)
	}
	defer p.file.Close()
	local := t.TempDir()
	dest := filepath.Join(local, "Programs", "PokeBotTurbo")
	state := filepath.Join(local, "PokeBotTurbo")
	if _, e = install(p, dest, "", noGame); e != nil {
		t.Fatal(e)
	}
	if !exists(filepath.Join(dest, "Uninstall.exe")) {
		t.Fatal("missing uninstall helper")
	}
	put(t, filepath.Join(dest, "profiles", "MyProfile", "game.sav"), "MY SAVE")
	put(t, filepath.Join(state, "updates.json"), "my settings")
	recovery, e := archiveInstallation(local, noGame)
	if e != nil {
		t.Fatal(e)
	}
	if _, e = install(p, dest, "", noGame); e != nil {
		t.Fatal(e)
	}
	for _, dir := range []string{"profiles", "roms"} {
		entries, e := os.ReadDir(filepath.Join(dest, dir))
		if e != nil || len(entries) != 0 {
			t.Fatalf("fresh folder not empty %s: %v", dir, e)
		}
	}
	content(t, filepath.Join(recovery, "PokeBotTurbo", "profiles", "MyProfile", "game.sav"), "MY SAVE")
	if exists(filepath.Join(state, "updates.json")) {
		t.Fatal("old settings remained active")
	}
}
