//go:build windows

package main

import (
    "os"
    "path/filepath"
    "strings"
    "testing"
)

// Only on disposable Windows CI. The Python installer can register a per-user
// base runtime; never run this test on a personal computer.
func TestWindowsProvisionOnDisposableRunner(t *testing.T) {
    if os.Getenv("PBT_WINDOWS_PROVISION") != "1" {
        t.Skip("requires disposable Windows runner with network")
    }
    name := os.Getenv("PBT_SETUP_TEST")
    if name == "" {
        t.Fatal("set PBT_SETUP_TEST")
    }
    p, e := openPayload(name)
    if e != nil {
        t.Fatal(e)
    }
    defer p.file.Close()
    root := t.TempDir()
    t.Setenv("LOCALAPPDATA", filepath.Join(root, "LocalAppData"))
    dest := filepath.Join(root, "app")
    originalPrepare := prepareStage
    defer func() { prepareStage = originalPrepare }()
    // Build a synthetic previous install with dummy data, never actual ROMs or saves.
    prepareStage = func(string, release) error { return nil }
    previous := "2.5.6"
    cmp, e := compareVersion(p.rel.Version, previous)
    if e != nil { t.Fatal(e) }
    if cmp <= 0 { previous = "0.0.0" }
    old := buildTest(t, previous, nil)
    if _, e := install(old, dest, "", noGame); e != nil { t.Fatal(e) }
    save := filepath.Join(dest, "profiles", "TestProfile", "current_save.sav")
    if e := os.WriteFile(save, []byte("SYNTHETIC-SAVE-PRESERVATION"), 0644); e != nil { t.Fatal(e) }
    // Reproduce the real B79 overlay migration: these files were added after
    // the older installer's managed inventory was written.
    if strings.HasPrefix(p.rel.Version, "3.") {
        for _, rel := range []string{"intelligent_engine/mGBA-0.10.2-LICENSE.txt", "intelligent_engine/pugn_frame_bench_0102.exe", "intelligent_hunt.py", "responsive_ui.py"} {
            if e := writeNew(filepath.Join(dest, filepath.FromSlash(rel)), strings.NewReader("OLD-PREVIEW-"+rel), 0644); e != nil { t.Fatal(e) }
        }
    }
    // Exercise real staging, dependency provisioning, swap and recovery backup.
    prepareStage = provision
    backup, e := install(p, dest, "", noGame)
    if e != nil { t.Fatal(e) }
    if backup == "" { t.Fatal("upgrade did not retain backup") }
    content(t, save, "SYNTHETIC-SAVE-PRESERVATION")
    content(t, filepath.Join(backup, "profiles", "TestProfile", "current_save.sav"), "SYNTHETIC-SAVE-PRESERVATION")
    content(t, filepath.Join(dest, "roms", "game.gba"), "ROM")
    if strings.HasPrefix(p.rel.Version, "3.") {
        for _, rel := range []string{"intelligent_engine/mGBA-0.10.2-LICENSE.txt", "intelligent_engine/pugn_frame_bench_0102.exe", "intelligent_hunt.py", "responsive_ui.py"} {
            content(t, filepath.Join(backup, filepath.FromSlash(rel)), "OLD-PREVIEW-"+rel)
            data, e := os.ReadFile(filepath.Join(dest, filepath.FromSlash(rel)))
            if e != nil || len(data)==0 || string(data)=="OLD-PREVIEW-"+rel { t.Fatal("new release replacement missing", rel, e) }
        }
    }
    installed, e := readInstalled(dest)
    if e != nil || installed.Version != p.rel.Version { t.Fatalf("installed version: %v %v", installed, e) }
    oldInstalled, e := readInstalled(backup)
    if e != nil || oldInstalled.Version != previous { t.Fatalf("backup version: %v %v", oldInstalled, e) }
    if _, e := os.Stat(filepath.Join(dest, "PokeBot Turbo.exe")); e != nil { t.Fatal(e) }
    if _, e := os.Stat(filepath.Join(dest, ".last-requirements-check")); e != nil { t.Fatal(e) }
    t.Log("Real installer staged upgrade and dependency verification passed; synthetic save/ROM and previous-version backup preserved. No GUI launched.")
}
