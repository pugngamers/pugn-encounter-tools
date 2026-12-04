//go:build windows

package main

import (
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"pokebotrelease/winui"
)

func run() error {
	unlock, e := winui.Lock()
	if e != nil {
		return e
	}
	locked := true
	defer func() {
		if locked {
			unlock()
		}
	}()
	self, e := os.Executable()
	if e != nil {
		return e
	}
	root := filepath.Dir(self)
	var rel struct {
		Version string `json:"version"`
	}
	b, e := os.ReadFile(filepath.Join(root, "release.json"))
	if e != nil {
		return e
	}
	if e = json.Unmarshal(b, &rel); e != nil {
		return e
	}
	p := filepath.Join(os.Getenv("LOCALAPPDATA"), "PokeBotTurbo", "runtime", "venv-"+rel.Version, "Scripts", "python.exe")
	if _, e = os.Stat(p); e != nil {
		return fmt.Errorf("Private Python runtime is missing. Run Setup again to repair it.")
	}
	if e = winui.CheckClosedExcept(os.Getpid()); e != nil {
		return e
	}
	if os.Getenv("PBTURBO_SKIP_UPDATE_ONCE") != "1" {
		dir, e := os.MkdirTemp("", "PokeBotTurbo-update-")
		if e != nil {
			return e
		}
		u := winui.HiddenCommand(p, filepath.Join(root, "update_client.py"), dir)
		u.Dir = root
		u.Env = append(os.Environ(), "PYTHONUTF8=1", "PYTHONNOUSERSITE=1")
		err := u.Run()
		if ee, ok := err.(*exec.ExitError); ok && ee.ExitCode() == 42 {
			setup := filepath.Join(dir, "update.exe")
			if st, e := os.Stat(setup); e == nil && st.Mode().IsRegular() {
				args := []string{"--wait-launcher", fmt.Sprint(os.Getpid())}
				if _, e := os.Stat(filepath.Join(dir, "automatic")); e == nil {
					args = append(args, "--auto")
				}
				unlock()
				locked = false
				c := exec.Command(setup, args...)
				c.Dir = dir
				return c.Start()
			}
		}
		os.RemoveAll(dir)
	}
	c := winui.HiddenCommand(p, filepath.Join(root, "bootstrap_installed.py"))
	c.Dir = root
	c.Env = append(os.Environ(), "PYTHONUTF8=1", "PYTHONNOUSERSITE=1", "POKEBOT_QUIET_START=1", "PBTURBO_SKIP_UPDATE_ONCE=0")
	return c.Start()
}
func main() {
	if e := run(); e != nil {
		winui.Error("PugN Encounter Tools", e)
		os.Exit(1)
	}
}
