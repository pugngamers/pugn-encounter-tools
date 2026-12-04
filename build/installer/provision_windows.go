//go:build windows

package main

import (
	"crypto/sha256"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"pokebotrelease/winui"
	"time"
)

const pyURL = "https://www.python.org/ftp/python/3.14.10/python-3.14.10-amd64.exe"
const pySHA = "92480239264744fe0386a1bd8275786fefa126e3129e56a68e22b52c73329965"

func runtimePython(version string) string {
	return filepath.Join(os.Getenv("LOCALAPPDATA"), "PokeBotTurbo", "runtime", "venv-"+version, "Scripts", "python.exe")
}
func commandLog(log *os.File, name string, args ...string) error {
	c := winui.HiddenCommand(name, args...)
	c.Stdout = log
	c.Stderr = log
	c.Env = append(os.Environ(), "PYTHONUTF8=1", "PYTHONNOUSERSITE=1")
	if e := c.Run(); e != nil {
		return fmt.Errorf("Dependency setup failed (%s): %w. Details: %s", filepath.Base(name), e, log.Name())
	}
	return nil
}
func provision(stage string, rel release) error {
	setupStatus("Checking Python runtime…")
	root := filepath.Join(os.Getenv("LOCALAPPDATA"), "PokeBotTurbo", "runtime")
	if e := os.MkdirAll(root, 0755); e != nil {
		return e
	}
	log, e := os.OpenFile(filepath.Join(root, "install-"+rel.Version+".log"), os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0600)
	if e != nil {
		return e
	}
	defer log.Close()
	base := filepath.Join(root, "Python31410")
	python := filepath.Join(base, "python.exe")
	probe := func(path string) bool {
		c := winui.HiddenCommand(path, "-c", "import sys,struct,tkinter,ssl;assert sys.version_info[:3]==(3,14,10) and struct.calcsize('P')==8")
		return c.Run() == nil
	}
	if !probe(python) {
		for _, candidate := range []string{filepath.Join(os.Getenv("LOCALAPPDATA"), "Programs", "Python", "Python314", "python.exe"), filepath.Join(os.Getenv("ProgramFiles"), "Python314", "python.exe")} {
			if filepath.IsAbs(candidate) && probe(candidate) {
				python = candidate
				break
			}
		}
	}
	if !probe(python) {
		python = filepath.Join(base, "python.exe")
		setupStatus("Downloading and installing Python…")
		dir, e := os.MkdirTemp("", "PBTurbo-Python-")
		if e != nil {
			return e
		}
		defer os.RemoveAll(dir)
		p := filepath.Join(dir, "python.exe")
		client := &http.Client{Timeout: 5 * time.Minute, CheckRedirect: func(r *http.Request, via []*http.Request) error {
			if r.URL.Scheme != "https" || r.URL.Hostname() != "www.python.org" || len(via) > 5 {
				return fmt.Errorf("Unexpected Python download redirect")
			}
			return nil
		}}
		r, e := client.Get(pyURL)
		if e != nil {
			return e
		}
		defer r.Body.Close()
		if r.StatusCode != 200 {
			return fmt.Errorf("Python download: %s", r.Status)
		}
		f, e := os.Create(p)
		if e != nil {
			return e
		}
		h := sha256.New()
		n, e := io.Copy(io.MultiWriter(f, h), io.LimitReader(r.Body, 64*1024*1024+1))
		f.Close()
		if e != nil || n > 64*1024*1024 || fmt.Sprintf("%x", h.Sum(nil)) != pySHA {
			return fmt.Errorf("Python download verification failed")
		}
		if e = commandLog(log, p, "/quiet", "InstallAllUsers=0", "TargetDir="+base, "Include_launcher=0", "Include_tcltk=1", "Include_pip=1", "Include_test=0", "Include_doc=0", "AssociateFiles=0", "Shortcuts=0", "PrependPath=0"); e != nil {
			return e
		}
		if !probe(python) {
			return fmt.Errorf("Dedicated Python installation could not be verified. See %s", log.Name())
		}
	}
	setupStatus("Preparing private Python environment…")
	venv := filepath.Dir(filepath.Dir(runtimePython(rel.Version)))
	vp := runtimePython(rel.Version)
	if !probe(vp) {
		if e = commandLog(log, python, "-m", "venv", venv); e != nil {
			return e
		}
	}
	// Do not use global Python, global pip packages, or an existing user PATH.
	setupStatus("Installing and verifying Python packages and emulator…")
	c := winui.HiddenCommand(vp, filepath.Join(stage, "provision_runtime.py"))
	c.Dir = stage
	c.Env = append(os.Environ(), "PYTHONUTF8=1", "PYTHONNOUSERSITE=1")
	c.Stdout = log
	c.Stderr = log
	if e = c.Run(); e != nil {
		return fmt.Errorf("Python packages or emulator setup failed: %w. Your old installation was not replaced. See %s", e, log.Name())
	}
	return nil
}
