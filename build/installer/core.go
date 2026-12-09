package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
)

const footerMagic = "PBTURBO-SETUP-01" // 16 bytes
const footerSize = 16 + 8 + 32
const installedMarker = ".pokebot-installed.json"
const releaseMarker = "release.json"

type release struct {
	Version string `json:"version"`
	Name    string `json:"name"`
}
type installed struct {
	Version string   `json:"version"`
	Managed []string `json:"managed"`
}
type payload struct {
	file    *os.File
	zip     *zip.Reader
	rel     release
	managed []string
}

func openPayload(exe string) (*payload, error) {
	f, err := os.Open(exe)
	if err != nil {
		return nil, err
	}
	fail := func(e error) (*payload, error) { f.Close(); return nil, e }
	st, err := f.Stat()
	if err != nil {
		return fail(err)
	}
	if st.Size() < footerSize {
		return fail(errors.New("Installer is incomplete."))
	}
	footer := make([]byte, footerSize)
	if _, err = f.ReadAt(footer, st.Size()-footerSize); err != nil {
		return fail(err)
	}
	if string(footer[:16]) != footerMagic {
		return fail(errors.New("Installer payload footer is missing."))
	}
	n := binary.LittleEndian.Uint64(footer[16:24])
	if n == 0 || n > uint64(st.Size()-footerSize) {
		return fail(errors.New("Invalid installer payload length."))
	}
	section := io.NewSectionReader(f, st.Size()-footerSize-int64(n), int64(n))
	h := sha256.New()
	if _, err = io.Copy(h, section); err != nil {
		return fail(err)
	}
	if !bytes.Equal(h.Sum(nil), footer[24:]) {
		return fail(errors.New("Installer payload checksum failed. Download a fresh copy."))
	}
	z, err := zip.NewReader(section, int64(n))
	if err != nil {
		return fail(err)
	}
	p := &payload{file: f, zip: z}
	seen := map[string]bool{}
	for _, e := range z.File {
		name, err := relativeName(e.Name)
		if err != nil {
			return fail(err)
		}
		if name == "" {
			continue
		}
		key := strings.ToLower(name)
		if seen[key] {
			return fail(fmt.Errorf("Duplicate archive path: %s", name))
		}
		seen[key] = true
		if e.Mode()&os.ModeSymlink != 0 || (!e.FileInfo().IsDir() && !e.Mode().IsRegular()) {
			return fail(fmt.Errorf("Unsupported archive entry: %s", name))
		}
		if !e.FileInfo().IsDir() && !isData(name) {
			p.managed = append(p.managed, name)
		}
		if name == releaseMarker {
			r, err := e.Open()
			if err != nil {
				return fail(err)
			}
			err = json.NewDecoder(io.LimitReader(r, 65536)).Decode(&p.rel)
			r.Close()
			if err != nil {
				return fail(err)
			}
		}
	}
	if _, err := versionParts(p.rel.Version); err != nil {
		return fail(err)
	}
	if p.rel.Name != "PokeBot Turbo" || !seen["pokebot.py"] || !seen["pokebot turbo.exe"] || !seen["modules/gui/ally_xinput.py"] {
		return fail(errors.New("Payload is not a complete PokeBot Turbo release."))
	}
	sort.Strings(p.managed)
	return p, nil
}

func relativeName(n string) (string, error) {
	n = strings.TrimSuffix(n, "/")
	if n == "PokeBot" {
		return "", nil
	}
	if !strings.HasPrefix(n, "PokeBot/") {
		return "", fmt.Errorf("Unexpected archive root: %s", n)
	}
	n = strings.TrimPrefix(n, "PokeBot/")
	if !validRelative(n) {
		return "", fmt.Errorf("Unsafe archive path: %s", n)
	}
	return n, nil
}
func validRelative(n string) bool {
	if !fs.ValidPath(n) || n == "." || path.IsAbs(n) || strings.ContainsAny(n, "\\:<>\"|?*\x00") {
		return false
	}
	for _, c := range strings.Split(n, "/") {
		if strings.HasSuffix(c, ".") || strings.HasSuffix(c, " ") {
			return false
		}
		for _, r := range c {
			if r < 32 {
				return false
			}
		}
		b := strings.ToUpper(strings.SplitN(c, ".", 2)[0])
		if b == "CON" || b == "PRN" || b == "AUX" || b == "NUL" || b == "CONIN$" || b == "CONOUT$" {
			return false
		}
		if len(b) == 4 && (strings.HasPrefix(b, "COM") || strings.HasPrefix(b, "LPT")) && b[3] >= '1' && b[3] <= '9' {
			return false
		}
	}
	return true
}
func isData(n string) bool {
	first := strings.ToLower(strings.SplitN(n, "/", 2)[0])
	switch first {
	case "profiles", "roms", "shared_monitor_data", "shiny_merge_backups", "shiny_transfer_backups", "winner_backups", "hunt_backups", "backups", "config", "configs", "saves", "exports", ".last-requirements-check", ".last-update-check":
		return true
	}
	return false
}
func versionParts(s string) ([]int, error) {
	p := strings.Split(s, ".")
	if len(p) != 3 {
		return nil, fmt.Errorf("Invalid release version: %s", s)
	}
	v := make([]int, 3)
	for i, x := range p {
		n, e := strconv.Atoi(x)
		if e != nil || n < 0 || n > 999999 {
			return nil, fmt.Errorf("Invalid release version: %s", s)
		}
		v[i] = n
	}
	return v, nil
}
func compareVersion(a, b string) (int, error) {
	x, e := versionParts(a)
	if e != nil {
		return 0, e
	}
	y, e := versionParts(b)
	if e != nil {
		return 0, e
	}
	for i := range x {
		if x[i] < y[i] {
			return -1, nil
		}
		if x[i] > y[i] {
			return 1, nil
		}
	}
	return 0, nil
}
func readInstalled(root string) (installed, error) {
	var old installed
	b, err := os.ReadFile(filepath.Join(root, installedMarker))
	if err != nil {
		return old, err
	}
	if err = json.Unmarshal(b, &old); err != nil {
		return old, err
	}
	if _, err = versionParts(old.Version); err != nil {
		return old, err
	}
	for _, n := range old.Managed {
		if !validRelative(n) || isData(n) {
			return old, fmt.Errorf("Invalid managed path in existing installation: %s", n)
		}
	}
	return old, nil
}
func exists(p string) bool { _, e := os.Lstat(p); return e == nil }
func regularRoot(p string) error {
	st, e := os.Lstat(p)
	if e != nil {
		return e
	}
	if !st.IsDir() || st.Mode()&os.ModeSymlink != 0 {
		return fmt.Errorf("Not a regular directory: %s", p)
	}
	return nil
}
func writeNew(p string, r io.Reader, mode fs.FileMode) error {
	if err := os.MkdirAll(filepath.Dir(p), 0755); err != nil {
		return err
	}
	f, err := os.OpenFile(p, os.O_WRONLY|os.O_CREATE|os.O_EXCL, mode)
	if err != nil {
		return err
	}
	_, err = io.Copy(f, r)
	if err == nil {
		err = f.Sync()
	}
	ce := f.Close()
	if err == nil {
		err = ce
	}
	return err
}
func unpack(z *zip.Reader, stage string, seedData bool) error {
	for _, e := range z.File {
		n, err := relativeName(e.Name)
		if err != nil {
			return err
		}
		if n == "" || (!seedData && isData(n)) || n == installedMarker {
			continue
		}
		dest := filepath.Join(stage, filepath.FromSlash(n))
		if e.FileInfo().IsDir() {
			if err = os.MkdirAll(dest, 0755); err != nil {
				return err
			}
			continue
		}
		r, err := e.Open()
		if err != nil {
			return err
		}
		err = writeNew(dest, r, 0644)
		r.Close()
		if err != nil {
			return fmt.Errorf("Extract %s: %w", n, err)
		}
		_ = os.Chtimes(dest, e.Modified, e.Modified)
	}
	return nil
}
// The isolated B69–B79.11 preview/overlay scripts predate installer ownership
// tracking. Recognize only their exact application paths, and only if a new
// release supplies a regular replacement. The entire old tree is retained as
// the transactional upgrade backup. Never infer ownership from a directory,
// extension, or a user-supplied manifest.
func previewManagedPath(rel string) bool {
	switch strings.ToLower(rel) {
	case "intelligent_hunt.py",
		"modules/gui/intelligent_hunt.py",
		"modules/modes/intelligent_capture.py",
		"responsive_ui.py",
		"modules/gui/load_state_window.py",
		"modules/gui/multi_select_window.py",
		"modules/gui/debug_edit_item_bag.py",
		"modules/gui/debug_edit_pokedex.py",
		"turbo_common.py",
		"pokebot.py",
		"cloud_save.py",
		"modules/gui/emulator_screen.py",
		"modules/gui/emulator_controls.py",
		"modules/gui/__init__.py",
		"modules/gui/select_profile_screen.py",
		"modules/gui/create_profile_screen.py",
		"intelligent_engine/pugn_frame_bench.exe",
		"intelligent_engine/pugn_frame_bench_0102.exe",
		"intelligent_engine/mgba-0.10.5-license.txt",
		"intelligent_engine/mgba-0.10.2-license.txt",
		"intelligent_engine/engine-manifest.json":
		return true
	}
	return false
}

func copyExisting(src, dst string, managed map[string]bool, importOnly bool) error {
	if err := regularRoot(src); err != nil {
		return err
	}
	return filepath.WalkDir(src, func(p string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if p == src {
			return nil
		}
		rel, err := filepath.Rel(src, p)
		if err != nil {
			return err
		}
		rel = filepath.ToSlash(rel)
		if !validRelative(rel) {
			return fmt.Errorf("Unsafe existing path: %s", rel)
		}
		optionalCelio := strings.EqualFold(rel, "celio") || strings.HasPrefix(strings.ToLower(rel), "celio/")
		if rel == installedMarker || (!isData(rel) && !optionalCelio && (importOnly || managed[strings.ToLower(rel)])) {
			if d.IsDir() {
				return filepath.SkipDir
			}
			return nil
		}
		// Preserve all user data exactly, but never follow links/junctions or copy live special files.
		info, err := d.Info()
		if err != nil {
			return err
		}
		if info.Mode()&os.ModeSymlink != 0 || (!info.IsDir() && !info.Mode().IsRegular()) {
			return fmt.Errorf("Unsupported file in old installation: %s", p)
		}
		dest := filepath.Join(dst, filepath.FromSlash(rel))
		if info.IsDir() {
			return os.MkdirAll(dest, 0755)
		}
		// An old development overlay can contain known application components
		// absent from the old installer's managed manifest. Use the verified new
		// payload for those exact paths, while retaining the original in backup.
		// All other collisions, including user data, still fail closed.
		if exists(dest) {
			if !importOnly && previewManagedPath(rel) && !isData(rel) {
				replacement, e := os.Lstat(dest)
				if e == nil && replacement.Mode().IsRegular() {
					return nil
				}
			}
			return fmt.Errorf("Existing custom file conflicts with release: %s. Your original remains untouched.", rel)
		}
		f, err := os.Open(p)
		if err != nil {
			return err
		}
		err = writeNew(dest, f, 0644)
		f.Close()
		if err != nil {
			return err
		}
		return os.Chtimes(dest, info.ModTime(), info.ModTime())
	})
}

func validateImportSource(source string) error {
	if err := regularRoot(source); err != nil {
		return err
	}
	for _, n := range []string{"profiles", "roms"} {
		if err := regularRoot(filepath.Join(source, n)); err != nil {
			return fmt.Errorf("Select the PokeBot folder containing profiles and roms: %w", err)
		}
	}
	if !exists(filepath.Join(source, "pokebot.py")) {
		return errors.New("Selected import folder does not contain pokebot.py.")
	}
	return nil
}

// The old tree is never deleted. Rename only after the complete new tree is staged.
var prepareStage = func(stage string, rel release) error { return nil }

func install(p *payload, dest, importSource string, guard func() error) (backup string, err error) {
	if err = guard(); err != nil {
		return "", err
	}
	upgrade := exists(dest)
	var old installed
	if upgrade {
		if err = regularRoot(dest); err != nil {
			return "", err
		}
		old, err = readInstalled(dest)
		if err != nil {
			return "", fmt.Errorf("Existing destination is not a recognized installation: %w", err)
		}
		cmp, e := compareVersion(p.rel.Version, old.Version)
		if e != nil {
			return "", e
		}
		if cmp < 0 {
			return "", errors.New("Downgrade blocked; use a separate backup to restore an older version.")
		}
		if importSource != "" {
			return "", errors.New("Cannot import a different profile tree while updating.")
		}
	}
	if !upgrade && importSource != "" {
		if err = validateImportSource(importSource); err != nil {
			return "", err
		}
	}

	parent := filepath.Dir(dest)
	if err = os.MkdirAll(parent, 0755); err != nil {
		return "", err
	}
	stage, err := os.MkdirTemp(parent, "PokeBotTurbo.stage-")
	if err != nil {
		return "", err
	}
	defer func() {
		if stage != "" {
			_ = os.RemoveAll(stage)
		}
	}()
	if err = unpack(p.zip, stage, !upgrade && importSource == ""); err != nil {
		return "", err
	}
	if upgrade || importSource != "" {
		src := importSource
		managed := map[string]bool{}
		if upgrade {
			src = dest
			for _, n := range old.Managed {
				managed[strings.ToLower(n)] = true
			}
		}
		if err = copyExisting(src, stage, managed, !upgrade); err != nil {
			return "", err
		}
	}
	for _, n := range []string{"profiles", "roms", "shared_monitor_data"} {
		if err = os.MkdirAll(filepath.Join(stage, n), 0755); err != nil {
			return "", err
		}
	}
	if err = prepareStage(stage, p.rel); err != nil {
		return "", err
	}
	// Never trust a stale dependency marker supplied by the seed archive. The installed launcher validates dependencies.
	b, err := json.MarshalIndent(installed{Version: p.rel.Version, Managed: p.managed}, "", "  ")
	if err != nil {
		return "", err
	}
	if err = writeNew(filepath.Join(stage, installedMarker), bytes.NewReader(b), 0644); err != nil {
		return "", err
	}
	if err = guard(); err != nil {
		return "", err
	}
	if upgrade {
		backup = dest + ".backup-" + time.Now().Format("20060102-150405.000")
		if exists(backup) {
			return "", errors.New("Backup path already exists.")
		}
		if err = os.Rename(dest, backup); err != nil {
			return "", fmt.Errorf("Could not back up existing installation (is it open?): %w", err)
		}
	}
	if err = os.Rename(stage, dest); err != nil {
		if backup != "" {
			if re := os.Rename(backup, dest); re != nil {
				return backup, fmt.Errorf("Install failed (%v); rollback also failed (%v). Your intact previous installation is at %s", err, re, backup)
			}
			backup = ""
		}
		return backup, err
	}
	stage = ""
	return backup, nil
}
