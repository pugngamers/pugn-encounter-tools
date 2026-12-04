package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"os"
	"path/filepath"
	"testing"
)

func fixture(t *testing.T, version string) []byte {
	t.Helper()
	var b bytes.Buffer
	z := zip.NewWriter(&b)
	w, e := z.Create("PokeBot/release.json")
	if e != nil {
		t.Fatal(e)
	}
	w.Write([]byte(`{"name":"PokeBot Turbo","version":"` + version + `"}`))
	if e = z.Close(); e != nil {
		t.Fatal(e)
	}
	p := b.Bytes()
	h := sha256.Sum256(p)
	var f bytes.Buffer
	f.WriteString("MZfixture")
	f.Write(p)
	f.WriteString(magic)
	binary.Write(&f, binary.LittleEndian, uint64(len(p)))
	f.Write(h[:])
	return f.Bytes()
}
func TestStageExact(t *testing.T) {
	d := t.TempDir()
	a, b := filepath.Join(d, "wrapper.exe"), filepath.Join(d, "engine.exe")
	raw := fixture(t, "2.4.6")
	os.WriteFile(a, raw, 0600)
	engine := []byte("MZengine")
	r, e := stage(a, b, engine)
	if e != nil || r.Version != "2.4.6" {
		t.Fatal(r, e)
	}
	actual, _ := os.ReadFile(b)
	want := append(append([]byte{}, engine...), raw[len("MZfixture"):]...)
	if !bytes.Equal(want, actual) {
		t.Fatal("staged engine differs")
	}
}
func TestCorruption(t *testing.T) {
	d := t.TempDir()
	a, b := filepath.Join(d, "wrapper.exe"), filepath.Join(d, "engine.exe")
	raw := fixture(t, "2.4.6")
	raw[len(raw)-1] ^= 1
	os.WriteFile(a, raw, 0600)
	if _, e := stage(a, b, []byte("MZengine")); e == nil {
		t.Fatal("accepted corruption")
	}
	if _, e := os.Stat(b); !os.IsNotExist(e) {
		t.Fatal("left partial engine")
	}
}
func TestInvalidVersion(t *testing.T) {
	d := t.TempDir()
	a, b := filepath.Join(d, "a"), filepath.Join(d, "b")
	os.WriteFile(a, fixture(t, "invalid"), 0600)
	if _, e := stage(a, b, []byte("MZ")); e == nil {
		t.Fatal("accepted invalid metadata")
	}
}
func TestNoOverwrite(t *testing.T) {
	d := t.TempDir()
	a, b := filepath.Join(d, "a"), filepath.Join(d, "b")
	os.WriteFile(a, fixture(t, "2.4.6"), 0600)
	os.WriteFile(b, []byte("keep"), 0600)
	if _, e := stage(a, b, []byte("MZ")); e == nil {
		t.Fatal("overwrote")
	}
	x, _ := os.ReadFile(b)
	if string(x) != "keep" {
		t.Fatal("overwritten")
	}
}
func TestAutomatic(t *testing.T) {
	if !automatic([]string{"--wait-launcher", "100", "--auto"}) || automatic([]string{"--wait-launcher", "100"}) {
		t.Fatal("wrong launch mode")
	}
}
func TestInstalledVersion(t *testing.T) {
	d := t.TempDir()
	p := filepath.Join(d, "Programs", "PokeBotTurbo")
	os.MkdirAll(p, 0700)
	os.WriteFile(filepath.Join(p, "release.json"), []byte(`{"name":"PokeBot Turbo","version":"2.4.6"}`), 0600)
	r, e := installedVersion(d)
	if e != nil || r.Version != "2.4.6" {
		t.Fatal(r, e)
	}
}
func TestActualPackage(t *testing.T) {
	p := os.Getenv("PBT_SPLASH_TEST")
	if p == "" {
		t.Skip("Set PBT_SPLASH_TEST")
	}
	enginePath := os.Getenv("PBT_ENGINE_TEST")
	engine, e := os.ReadFile(enginePath)
	if e != nil {
		t.Fatal(e)
	}
	dest := filepath.Join(t.TempDir(), "engine.exe")
	r, e := stage(p, dest, engine)
	if e != nil || r.Version != "2.4.6" {
		t.Fatal(r, e)
	}
	z, e := zip.OpenReader(dest)
	if e != nil {
		t.Fatal(e)
	}
	defer z.Close()
	if len(z.File) < 500 {
		t.Fatal("missing payload")
	}
}
