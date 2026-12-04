package main

import (
	"archive/zip"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

const magic = "PBTURBO-SETUP-01"
const footerSize = 56
const maxPayload = 512 * 1024 * 1024

type release struct {
	Name    string `json:"name"`
	Version string `json:"version"`
}

func validVersion(s string) bool {
	p := strings.Split(s, ".")
	if len(p) != 3 {
		return false
	}
	for _, x := range p {
		if len(x) == 0 || len(x) > 6 {
			return false
		}
		for _, c := range x {
			if c < '0' || c > '9' {
				return false
			}
		}
	}
	return true
}
func readRelease(p string) (release, error) {
	var r release
	b, e := os.ReadFile(p)
	if e != nil {
		return r, e
	}
	e = json.Unmarshal(b, &r)
	if e == nil && (r.Name != "PokeBot Turbo" || !validVersion(r.Version)) {
		e = fmt.Errorf("Invalid release metadata")
	}
	return r, e
}

// Reads and validates the exact appended archive before staging the original installer.
func stage(self, dest string, engine []byte) (release, error) {
	var r release
	f, e := os.Open(self)
	if e != nil {
		return r, e
	}
	defer f.Close()
	info, e := f.Stat()
	if e != nil {
		return r, e
	}
	if info.Size() < footerSize {
		return r, fmt.Errorf("Incomplete installer")
	}
	foot := make([]byte, footerSize)
	if _, e = f.ReadAt(foot, info.Size()-footerSize); e != nil {
		return r, e
	}
	if string(foot[:16]) != magic {
		return r, fmt.Errorf("Unknown installer format")
	}
	n := binary.LittleEndian.Uint64(foot[16:24])
	if n == 0 || n > maxPayload || n > uint64(info.Size()-footerSize-2) {
		return r, fmt.Errorf("Invalid installer payload length")
	}
	start := info.Size() - footerSize - int64(n)
	reader := io.NewSectionReader(f, start, int64(n))
	z, e := zip.NewReader(reader, int64(n))
	if e != nil {
		return r, e
	}
	found := false
	for _, entry := range z.File {
		if entry.Name == "PokeBot/release.json" {
			if found || entry.UncompressedSize64 > 65536 {
				return r, fmt.Errorf("Invalid release metadata")
			}
			found = true
			rr, e := entry.Open()
			if e != nil {
				return r, e
			}
			b, e := io.ReadAll(io.LimitReader(rr, 65537))
			rr.Close()
			if e != nil {
				return r, e
			}
			if e = json.Unmarshal(b, &r); e != nil {
				return r, e
			}
		}
	}
	if !found || r.Name != "PokeBot Turbo" || !validVersion(r.Version) {
		return r, fmt.Errorf("Invalid release metadata")
	}
	o, e := os.OpenFile(dest, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if e != nil {
		return r, e
	}
	good := false
	defer func() {
		o.Close()
		if !good {
			os.Remove(dest)
		}
	}()
	if _, e = o.Write(engine); e != nil {
		return r, e
	}
	h := sha256.New()
	if _, e = io.Copy(io.MultiWriter(o, h), io.NewSectionReader(f, start, int64(n))); e != nil {
		return r, e
	}
	if string(h.Sum(nil)) != string(foot[24:]) {
		return r, fmt.Errorf("Installer payload checksum failed")
	}
	if _, e = o.Write(foot); e != nil {
		return r, e
	}
	if e = o.Sync(); e != nil {
		return r, e
	}
	if e = o.Close(); e != nil {
		return r, e
	}
	good = true
	return r, nil
}
func automatic(args []string) bool {
	for _, a := range args {
		if a == "--auto" {
			return true
		}
	}
	return false
}
func installedVersion(local string) (release, error) {
	return readRelease(filepath.Join(local, "Programs", "PokeBotTurbo", "release.json"))
}
