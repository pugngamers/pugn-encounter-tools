//go:build windows

package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"pokebotrelease/winui"
	"sort"
	"strconv"
	"strings"
	"syscall"
)

const title = "PugN Encounter Tools Setup"

var errSetupCancelled = errors.New("setup cancelled")

func setupStatus(message string) {
	if path := os.Getenv("PBTURBO_SETUP_STATUS"); path != "" {
		_ = os.WriteFile(path, []byte(message), 0600)
	}
}
func askChoice(p setupPrompt) (string, error) {
	setupStatus("Waiting for your installation choice • Check the setup dialog")
	b, e := json.Marshal(p)
	if e != nil {
		return "", e
	}
	a, e := winui.SetupChoice(string(b))
	if e != nil {
		return "", e
	}
	if !p.allows(a) {
		return "", fmt.Errorf("Unexpected setup choice; no installation was changed")
	}
	return a, nil
}

func run() error {
	if len(os.Args) == 2 && os.Args[1] == "--uninstall" {
		return runUninstall()
	}
	auto := false
	handoff := false
	for i := 1; i < len(os.Args); i++ {
		if os.Args[i] == "--auto" {
			auto = true
		} else if os.Args[i] == "--wait-launcher" && i+1 < len(os.Args) {
			i++
			pid, e := strconv.ParseUint(os.Args[i], 10, 32)
			if e != nil || pid == 0 {
				return fmt.Errorf("Invalid launcher handoff")
			}
			handoff = true
			h, e := syscall.OpenProcess(0x00100000, false, uint32(pid))
			if e == nil {
				r, e := syscall.WaitForSingleObject(h, 15000)
				syscall.CloseHandle(h)
				if e != nil || r != 0 {
					return fmt.Errorf("Previous launcher has not exited")
				}
			}
		} else {
			return fmt.Errorf("Unknown Setup argument")
		}
	}
	unlock, err := winui.Lock()
	if err != nil {
		return err
	}
	locked := true
	defer func() {
		if locked {
			unlock()
		}
	}()
	self, err := os.Executable()
	if err != nil {
		return err
	}
	p, err := openPayload(self)
	if err != nil {
		return err
	}
	defer p.file.Close()
	local := os.Getenv("LOCALAPPDATA")
	if local == "" {
		return fmt.Errorf("LOCALAPPDATA is not available.")
	}
	dest := filepath.Join(local, "Programs", "PokeBotTurbo")
	setupStatus("Checking that game windows are closed…")
	if err = winui.CheckClosed(); err != nil {
		return err
	}
	// Fresh installs never automatically import a backup. Existing installs
	// can only be updated/repaired, not erased by an installation-mode choice.
	source := ""
	upgrade := exists(dest)
	if upgrade {
		old, e := readInstalled(dest)
		if e != nil {
			return fmt.Errorf("The destination already exists but is not a recognized installation. No files changed.\n%s\n%v", dest, e)
		}
		cmp, e := compareVersion(p.rel.Version, old.Version)
		if e != nil {
			return e
		}
		if cmp < 0 {
			return fmt.Errorf("Installed version %s is newer than setup %s. Downgrades are blocked.", old.Version, p.rel.Version)
		}
		if !approvedUpgrade(auto, handoff) {
			a, e := askChoice(installationPrompt(p.rel.Version, dest, old.Version, ""))
			if e != nil {
				return e
			}
			if a != "upgrade" {
				return errSetupCancelled
			}
		}
	} else {
		if approvedUpgrade(auto, handoff) {
			return fmt.Errorf("Automatic installation requires an existing installation")
		}
		backups, _ := filepath.Glob(dest + ".backup-*")
		sort.Sort(sort.Reverse(sort.StringSlice(backups)))
		backup := ""
		for _, b := range backups {
			if _, e := readInstalled(b); e == nil && validateImportSource(b) == nil {
				backup = b
				break
			}
		}
		prompt := installationPrompt(p.rel.Version, dest, "", backup)
		for {
			a, e := askChoice(prompt)
			if e != nil {
				return e
			}
			switch a {
			case "cancel":
				return errSetupCancelled
			case "fresh":
				source = ""
			case "backup":
				source = backup
			case "import":
				setupStatus("Waiting for your folder selection…")
				source, e = winui.InstallationFolder()
				if e != nil {
					return e
				}
				if source == "" {
					continue
				}
				source = filepath.Clean(source)
				if strings.EqualFold(source, dest) || validateImportSource(source) != nil {
					winui.Message(title, "Choose the old PokéBot folder containing pokebot.py, profiles and roms. No files have been changed.", winui.MBIconWarning)
					continue
				}
			}
			break
		}
	}
	setupStatus("Preparing application files…")
	prepareStage = provision
	backup, err := install(p, dest, source, winui.CheckClosed)
	if err != nil {
		return err
	}
	setupStatus("Creating shortcuts and Windows uninstall entry…")
	shortcutErr := winui.Shortcuts(dest)
	registrationErr := registerUninstall(local, dest, p.rel.Version)
	msg := fmt.Sprintf("PugN Encounter Tools %s installed successfully.\n\n%s\n\nLaunch using the PokeBot Turbo desktop or Start menu shortcut. Use a newer Setup EXE to update later.\n\nPython, packages and emulator core have been provisioned in a private runtime. Uninstall through Windows Settings > Apps > Installed apps.", p.rel.Version, dest)
	if backup != "" {
		msg += "\n\nPrevious installation backup:\n" + backup
	}
	if source != "" {
		msg += "\n\nOriginal imported folder was left unchanged."
	}
	if shortcutErr != nil {
		msg += "\n\nShortcut creation failed; open PokeBot Turbo.exe in the installed folder.\n" + shortcutErr.Error()
	}
	if registrationErr != nil {
		msg += "\n\nWindows Installed Apps registration failed. Run Setup again to repair it.\n" + registrationErr.Error()
	}
	// The splash communicates successful completion; do not ask users to
	// acknowledge success a second time. Actual setup warnings remain visible.
	if showSetupCompletion(shortcutErr, registrationErr) {
		setupStatus("Installation finished with a warning • Review the setup message")
		winui.Message(title, msg, winui.MBIconWarning)
	} else {
		setupStatus("Installation complete • Opening PokeBot Turbo…")
	}
	unlock()
	locked = false
	cmd := exec.Command(filepath.Join(dest, "PokeBot Turbo.exe"))
	cmd.Dir = dest
	cmd.Env = append(os.Environ(), "PBTURBO_SKIP_UPDATE_ONCE=1")
	return cmd.Start()
}
func main() {
	if err := run(); err != nil {
		if errors.Is(err, errSetupCancelled) {
			os.Exit(20)
		}
		winui.Error(title, err)
		os.Exit(1)
	}
}
