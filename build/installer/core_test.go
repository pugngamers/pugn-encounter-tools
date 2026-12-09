package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func buildTest(t *testing.T, version string, extra map[string]string) *payload {
	t.Helper()
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	files := map[string]string{"release.json": fmt.Sprintf(`{"name":"PokeBot Turbo","version":"%s"}`, version), "pokebot.py": "code " + version, "PokeBot Turbo.exe": "launcher", "modules/gui/ally_xinput.py": "gamepad", "profiles/TestProfile/current_save.sav": "OLD-SEED", "roms/game.gba": "ROM"}
	for k, v := range extra {
		files[k] = v
	}
	for k, v := range files {
		f, e := w.Create("PokeBot/" + k)
		if e != nil {
			t.Fatal(e)
		}
		f.Write([]byte(v))
	}
	if e := w.Close(); e != nil {
		t.Fatal(e)
	}
	sum := sha256.Sum256(b.Bytes())
	var out bytes.Buffer
	out.WriteString("MZTEST")
	out.Write(b.Bytes())
	out.WriteString(footerMagic)
	binary.Write(&out, binary.LittleEndian, uint64(b.Len()))
	out.Write(sum[:])
	f := filepath.Join(t.TempDir(), "setup.exe")
	if e := os.WriteFile(f, out.Bytes(), 0644); e != nil {
		t.Fatal(e)
	}
	p, e := openPayload(f)
	if e != nil {
		t.Fatal(e)
	}
	t.Cleanup(func() { p.file.Close() })
	return p
}
func noGame() error { return nil }
func content(t *testing.T, path, want string) {
	t.Helper()
	b, e := os.ReadFile(path)
	if e != nil || string(b) != want {
		t.Fatalf("%s: got %s %v, want %s", path, b, e, want)
	}
}
func TestInstallAndUpgrade(t *testing.T) {
	dest := filepath.Join(t.TempDir(), "PokeBotTurbo")
	p := buildTest(t, "2.1.0", map[string]string{"obsolete.py": "old"})
	if _, e := install(p, dest, "", noGame); e != nil {
		t.Fatal(e)
	}
	save := filepath.Join(dest, "profiles", "TestProfile", "current_save.sav")
	content(t, save, "OLD-SEED")
	os.WriteFile(save, []byte("NEW-CATCHES"), 0644)
	os.WriteFile(filepath.Join(dest, "my_notes.txt"), []byte("notes"), 0644)
	p2 := buildTest(t, "2.1.1", map[string]string{"profiles/TestProfile/other.sav": "should not import", "new.py": "new"})
	backup, e := install(p2, dest, "", noGame)
	if e != nil {
		t.Fatal(e)
	}
	content(t, save, "NEW-CATCHES")
	content(t, filepath.Join(dest, "my_notes.txt"), "notes")
	content(t, filepath.Join(dest, "pokebot.py"), "code 2.1.1")
	content(t, filepath.Join(backup, "profiles", "TestProfile", "current_save.sav"), "NEW-CATCHES")
	if exists(filepath.Join(dest, "obsolete.py")) || exists(filepath.Join(dest, "profiles", "TestProfile", "other.sav")) {
		t.Fatal("obsolete or seed file was installed")
	}
	if _, e = install(p, dest, "", noGame); e == nil {
		t.Fatal("downgrade permitted")
	}
}
func TestImport(t *testing.T) {
	src := t.TempDir()
	os.MkdirAll(filepath.Join(src, "profiles", "TestProfile"), 0755)
	os.MkdirAll(filepath.Join(src, "roms"), 0755)
	os.WriteFile(filepath.Join(src, "pokebot.py"), []byte("old"), 0644)
	os.WriteFile(filepath.Join(src, "profiles", "TestProfile", "current_save.sav"), []byte("LATEST"), 0644)
	os.WriteFile(filepath.Join(src, "roms", "game.gba"), []byte("USER-ROM"), 0644)
	dest := filepath.Join(t.TempDir(), "PokeBotTurbo")
	if _, e := install(buildTest(t, "2.1.0", nil), dest, src, noGame); e != nil {
		t.Fatal(e)
	}
	content(t, filepath.Join(dest, "profiles", "TestProfile", "current_save.sav"), "LATEST")
	content(t, filepath.Join(src, "pokebot.py"), "old")
	content(t, filepath.Join(dest, "roms", "game.gba"), "USER-ROM")
}
func TestConflictDoesNotOverwrite(t *testing.T) {
	dest := filepath.Join(t.TempDir(), "PokeBotTurbo")
	p := buildTest(t, "2.1.0", nil)
	install(p, dest, "", noGame)
	os.WriteFile(filepath.Join(dest, "custom.py"), []byte("my custom"), 0644)
	p2 := buildTest(t, "2.1.1", map[string]string{"custom.py": "release"})
	if _, e := install(p2, dest, "", noGame); e == nil {
		t.Fatal("conflict permitted")
	}
	content(t, filepath.Join(dest, "custom.py"), "my custom")
	content(t, filepath.Join(dest, "pokebot.py"), "code 2.1.0")
}
func TestUpgradeUntrackedPreviewComponents(t *testing.T) {
	dest := filepath.Join(t.TempDir(), "PokeBotTurbo")
	if _, e := install(buildTest(t, "2.5.91", nil), dest, "", noGame); e != nil {
		t.Fatal(e)
	}
	files := []string{
		"intelligent_engine/mGBA-0.10.2-LICENSE.txt",
		"intelligent_engine/mGBA-0.10.5-LICENSE.txt",
		"intelligent_engine/pugn_frame_bench.exe",
		"intelligent_engine/pugn_frame_bench_0102.exe",
		"intelligent_engine/engine-manifest.json",
		"responsive_ui.py",
		"intelligent_hunt.py",
		"modules/gui/intelligent_hunt.py",
		"modules/modes/intelligent_capture.py",
	}
	next := map[string]string{}
	for _, rel := range files {
		p := filepath.Join(dest, filepath.FromSlash(rel))
		if e := writeNew(p, strings.NewReader("old overlay "+rel), 0644); e != nil {
			t.Fatal(e)
		}
		next[rel] = "new release "+rel
	}
	save := filepath.Join(dest, "profiles", "TestProfile", "current_save.sav")
	if e := os.WriteFile(save, []byte("REAL-SAVE-SENTINEL"), 0644); e != nil {
		t.Fatal(e)
	}
	notes := filepath.Join(dest, "intelligent_engine", "my-notes.txt")
	if e := os.WriteFile(notes, []byte("user notes"), 0644); e != nil {
		t.Fatal(e)
	}
	backup, e := install(buildTest(t, "3.0.0", next), dest, "", noGame)
	if e != nil || backup == "" {
		t.Fatal("preview migration failed", e)
	}
	for _, rel := range files {
		content(t, filepath.Join(dest, filepath.FromSlash(rel)), next[rel])
		content(t, filepath.Join(backup, filepath.FromSlash(rel)), "old overlay "+rel)
	}
	content(t, save, "REAL-SAVE-SENTINEL")
	content(t, filepath.Join(backup, "profiles", "TestProfile", "current_save.sav"), "REAL-SAVE-SENTINEL")
	content(t, notes, "user notes")
	// Another unknown file in the same directory must not be overwritten.
	_, e = install(buildTest(t, "3.0.0", map[string]string{"intelligent_engine/my-notes.txt":"release conflict"}), dest, "", noGame)
	if e == nil || !strings.Contains(e.Error(), "Existing custom file conflicts") {
		t.Fatal("unknown native-directory collision not blocked", e)
	}
	content(t, notes, "user notes")
	content(t, save, "REAL-SAVE-SENTINEL")
}

func TestGuardStopsBeforeSwap(t *testing.T) {
	dest := filepath.Join(t.TempDir(), "PokeBotTurbo")
	install(buildTest(t, "2.1.0", nil), dest, "", noGame)
	n := 0
	guard := func() error {
		n++
		if n == 2 {
			return fmt.Errorf("game opened")
		}
		return nil
	}
	if _, e := install(buildTest(t, "2.1.1", nil), dest, "", guard); e == nil {
		t.Fatal("guard ignored")
	}
	content(t, filepath.Join(dest, "pokebot.py"), "code 2.1.0")
}
func TestRejectUnrecognizedFolder(t *testing.T) {
	dest := t.TempDir()
	os.WriteFile(filepath.Join(dest, "mine.txt"), []byte("private"), 0644)
	if _, e := install(buildTest(t, "2.1.0", nil), dest, "", noGame); e == nil {
		t.Fatal("arbitrary dir overwritten")
	}
	content(t, filepath.Join(dest, "mine.txt"), "private")
}
func TestPaths(t *testing.T) {
	for _, p := range []string{"../evil", "a/../../b", "a\\b", "C:/foo", "a/NUL.txt", "a/x.", "a/ x ", "a:stream"} {
		if validRelative(p) {
			t.Errorf("accepted %s", p)
		}
	}
	if !validRelative("profiles/TestProfile/63 ★ - Abra.pk3") {
		t.Fatal("unicode path rejected")
	}
	if _, e := relativeName("Other/file"); e == nil {
		t.Fatal("wrong root allowed")
	}
}
func TestCorruptPayload(t *testing.T) {
	p := buildTest(t, "2.1.0", nil)
	data, _ := os.ReadFile(p.file.Name())
	data[len(data)-footerSize-20] ^= 0xff
	f := filepath.Join(t.TempDir(), "bad.exe")
	os.WriteFile(f, data, 0644)
	if _, e := openPayload(f); e == nil || !strings.Contains(e.Error(), "checksum") {
		t.Fatal("corruption not rejected", e)
	}
}
func TestVersionNumeric(t *testing.T) {
	if v, _ := compareVersion("2.1.10", "2.1.9"); v != 1 {
		t.Fatal(v)
	}
}

// Optional integration test against the actual assembled self-extracting EXE.
func TestRealPayload(t *testing.T) {
	name := os.Getenv("PBT_SETUP_TEST")
	if name == "" {
		t.Skip("set PBT_SETUP_TEST to test a built installer")
	}
	p, e := openPayload(name)
	if e != nil {
		t.Fatal(e)
	}
	defer p.file.Close()
	dest := filepath.Join(t.TempDir(), "PokeBotTurbo")
	if _, e = install(p, dest, "", noGame); e != nil {
		t.Fatal(e)
	}
	for _, n := range []string{"pokebot.py", "PokeBot Turbo.exe", "modules/gui/ally_xinput.py", "modules/gui/emulator_screen.py"} {
		if !exists(filepath.Join(dest, filepath.FromSlash(n))) {
			t.Fatal("missing", n)
		}
	}
	if strings.HasPrefix(p.rel.Version, "3.") {
		for _, n := range []string{"pugn_frame_bench.exe", "pugn_frame_bench_0102.exe", "mGBA-0.10.5-LICENSE.txt", "mGBA-0.10.2-LICENSE.txt", "engine-manifest.json"} {
			if !exists(filepath.Join(dest, "intelligent_engine", n)) {
				t.Fatal("missing native release component", n)
			}
		}
	}
	if entries, e := os.ReadDir(filepath.Join(dest, "profiles")); e != nil || len(entries) != 0 {
		t.Fatal("public installer seeded profiles", e)
	}
	if entries, e := os.ReadDir(filepath.Join(dest, "roms")); e != nil || len(entries) != 0 {
		t.Fatal("public installer seeded ROMs", e)
	}
	save := filepath.Join(dest, "profiles", "TestProfile", "current_save.sav")
	if e = os.MkdirAll(filepath.Dir(save), 0755); e != nil {
		t.Fatal(e)
	}
	original := []byte("synthetic saved game")
	test := append(append([]byte{}, original...), []byte("NEWER-SAVE-SENTINEL")...)
	if e = os.WriteFile(save, test, 0644); e != nil {
		t.Fatal(e)
	}
	backup, e := install(p, dest, "", noGame)
	if e != nil {
		t.Fatal(e)
	}
	for _, f := range []string{save, filepath.Join(backup, "profiles", "TestProfile", "current_save.sav")} {
		got, e := os.ReadFile(f)
		if e != nil || !bytes.Equal(got, test) {
			t.Fatal("newer data not preserved", f, e)
		}
	}
}

func TestFailedProvisionLeavesOriginal(t *testing.T) {
	dest := filepath.Join(t.TempDir(), "PokeBotTurbo")
	if _, e := install(buildTest(t, "2.4.9", nil), dest, "", noGame); e != nil {
		t.Fatal(e)
	}
	prev := prepareStage
	defer func() { prepareStage = prev }()
	prepareStage = func(string, release) error { return fmt.Errorf("network unavailable") }
	if _, e := install(buildTest(t, "2.5.0", nil), dest, "", noGame); e == nil {
		t.Fatal("failed runtime provisioning permitted")
	}
	content(t, filepath.Join(dest, "pokebot.py"), "code 2.4.9")
}

// Optional migration check against the exact earlier private installer; it is
// never included in the source package or uploaded to CI.
func TestUpgradeLegacyPayload(t *testing.T) {
	oldPath := os.Getenv("PBT_LEGACY_TEST")
	newPath := os.Getenv("PBT_SETUP_TEST")
	if oldPath == "" || newPath == "" {
		t.Skip("private legacy payload not provided")
	}
	old, e := openPayload(oldPath)
	if e != nil {
		t.Fatal(e)
	}
	defer old.file.Close()
	newP, e := openPayload(newPath)
	if e != nil {
		t.Fatal(e)
	}
	defer newP.file.Close()
	dest := filepath.Join(t.TempDir(), "PokeBotTurbo")
	if _, e = install(old, dest, "", noGame); e != nil {
		t.Fatal(e)
	}
	files := map[string][32]byte{}
	for _, dir := range []string{"profiles", "roms", "celio"} {
		e = filepath.WalkDir(filepath.Join(dest, dir), func(p string, d os.DirEntry, err error) error {
			if err != nil {
				return err
			}
			if d.IsDir() {
				return nil
			}
			b, e := os.ReadFile(p)
			if e != nil {
				return e
			}
			r, e := filepath.Rel(dest, p)
			if e != nil {
				return e
			}
			files[r] = sha256.Sum256(b)
			return nil
		})
		if e != nil {
			t.Fatal(e)
		}
	}
	backup, e := install(newP, dest, "", noGame)
	if e != nil {
		t.Fatal(e)
	}
	for r, h := range files {
		for _, root := range []string{dest, backup} {
			b, e := os.ReadFile(filepath.Join(root, r))
			if e != nil || sha256.Sum256(b) != h {
				t.Fatal("existing data was not preserved", r, e)
			}
		}
	}
	t.Logf("verified %d existing data/optional trade files in both installed copy and backup", len(files))
}
