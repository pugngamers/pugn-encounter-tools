package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// Archive instead of deleting: legacy installs mix personal saves and program files.
// The dedicated base Python is intentionally left in place: it may be registered
// with Windows or reused by other programs. Versioned venvs are moved out of use.
func archiveInstallation(local string, guard func() error) (string, error) {
	return archiveWithRename(local, guard, os.Rename)
}

type archiveMove struct{ from, to string }

func archiveWithRename(local string, guard func() error, rename func(string, string) error) (string, error) {
	if !filepath.IsAbs(local) {
		return "", fmt.Errorf("Invalid LOCALAPPDATA")
	}
	if err := regularRoot(local); err != nil {
		return "", err
	}
	programs := filepath.Join(local, "Programs")
	dest := filepath.Join(programs, "PokeBotTurbo")
	state := filepath.Join(local, "PokeBotTurbo")
	runtime := filepath.Join(state, "runtime")
	if err := regularRoot(programs); err != nil {
		return "", err
	}
	if err := regularRoot(dest); err != nil {
		return "", err
	}
	if _, err := readInstalled(dest); err != nil {
		return "", fmt.Errorf("Not a recognized installation: %w", err)
	}
	if err := regularRoot(state); err != nil {
		return "", err
	}
	if exists(runtime) {
		if err := regularRoot(runtime); err != nil {
			return "", err
		}
	}
	recoveryRoot := filepath.Join(local, "PokeBotTurbo Recovery")
	if !exists(recoveryRoot) {
		if err := os.Mkdir(recoveryRoot, 0700); err != nil {
			return "", err
		}
	}
	if err := regularRoot(recoveryRoot); err != nil {
		return "", err
	}
	recovery, err := os.MkdirTemp(recoveryRoot, "Uninstalled-")
	if err != nil {
		return "", err
	}
	for _, p := range []string{"settings", "runtime"} {
		if err := os.Mkdir(filepath.Join(recovery, p), 0700); err != nil {
			return recovery, err
		}
	}
	moves := []archiveMove{{dest, filepath.Join(recovery, "PokeBotTurbo")}}
	entries, err := os.ReadDir(state)
	if err != nil {
		return recovery, err
	}
	for _, e := range entries {
		if strings.EqualFold(e.Name(), "maintenance") || strings.EqualFold(e.Name(), "runtime") {
			continue
		}
		moves = append(moves, archiveMove{filepath.Join(state, e.Name()), filepath.Join(recovery, "settings", e.Name())})
	}
	if exists(runtime) {
		entries, err = os.ReadDir(runtime)
		if err != nil {
			return recovery, err
		}
		for _, e := range entries {
			if strings.EqualFold(e.Name(), "Python31410") {
				continue
			}
			moves = append(moves, archiveMove{filepath.Join(runtime, e.Name()), filepath.Join(recovery, "runtime", e.Name())})
		}
	}
	if err = guard(); err != nil {
		return recovery, err
	}
	completed := []archiveMove{}
	for _, m := range moves {
		if err = rename(m.from, m.to); err != nil {
			failures := []string{}
			for i := len(completed) - 1; i >= 0; i-- {
				v := completed[i]
				if e := rename(v.to, v.from); e != nil {
					failures = append(failures, fmt.Sprintf("%s: %v", v.to, e))
				}
			}
			if len(failures) > 0 {
				return recovery, fmt.Errorf("Uninstall interrupted: %v. Some files remain safe in recovery: %s. Rollback errors: %s", err, recovery, strings.Join(failures, "; "))
			}
			return recovery, fmt.Errorf("Uninstall stopped and changes rolled back: %w", err)
		}
		completed = append(completed, m)
	}
	return recovery, nil
}
