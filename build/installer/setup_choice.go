package main

import "fmt"

// Stable result tokens are independent of user-facing labels. The UI never
// chooses a migration path from translated text or from a cancelled picker.
type setupOption struct {
	ID          string `json:"id"`
	Label       string `json:"label"`
	Description string `json:"description"`
}

type setupPrompt struct {
	Heading string        `json:"heading"`
	Detail  string        `json:"detail"`
	Options []setupOption `json:"options"`
}

func installationPrompt(version, dest, installedVersion, backup string) setupPrompt {
	p := setupPrompt{Heading: "Welcome to PokéBot Turbo Setup", Detail: fmt.Sprintf("Version %s\nInstall location: %s\n\nChoose how you would like to get started.", version, dest)}
	if installedVersion != "" {
		p.Heading = "Install PokéBot Turbo update"
		p.Detail = fmt.Sprintf("Installed version: %s    Setup version: %s\nInstall location: %s", installedVersion, version, dest)
		p.Options = []setupOption{{"upgrade", "Install", "Update or repair automatically. Keep your existing profiles, ROMs, saves and settings. Setup creates a backup, prepares dependencies and reopens PokeBot."}}
	} else {
		p.Options = []setupOption{
			{"fresh", "New clean installation", "Recommended for new users. Start with no imported profiles or ROMs. Add your own ROM and create a profile after setup."},
			{"import", "Import existing installation", "Choose an older PokéBot folder to copy profiles, ROMs and supported user data. The original folder stays unchanged."},
		}
		if backup != "" {
			p.Options = append(p.Options, setupOption{"backup", "Import previous backup", "Copy profiles, ROMs and supported user data from the latest recognized backup. The backup stays unchanged."})
		}
	}
	p.Detail += "\n\nFirst launch automatically downloads and verifies missing compatibility support files from GitHub. Internet access is required. ROMs and saves remain local."
	return p
}
func (p setupPrompt) allows(id string) bool {
	if id == "cancel" {
		return true
	}
	for _, opt := range p.Options {
		if opt.ID == id {
			return true
		}
	}
	return false
}

// A verified launcher handoff follows either the user's Install click or an
// existing opt-in automatic update preference. It never authorizes importing,
// downgrading or updating an unrecognized installation.
func approvedUpgrade(auto, handoff bool) bool { return auto || handoff }

// Success is shown in the splash. Only actionable warnings need acknowledgment.
func showSetupCompletion(shortcutErr, registrationErr error) bool {
	return shortcutErr != nil || registrationErr != nil
}
