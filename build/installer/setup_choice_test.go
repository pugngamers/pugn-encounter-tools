package main

import (
	"os"
	"errors"
	"path/filepath"
	"strings"
	"testing"
)

func TestFreshChoiceDefault(t *testing.T) {
	p := installationPrompt("2.5.3", "dest", "", "")
	if len(p.Options) != 2 || p.Options[0].ID != "fresh" || p.Options[1].ID != "import" || !p.allows("cancel") || p.allows("upgrade") || p.allows("backup") || p.allows("yes") {
		t.Fatalf("unexpected prompt %+v", p)
	}
}
func TestBackupChoiceExplicit(t *testing.T) {
	p := installationPrompt("2.5.3", "dest", "", "backup")
	if len(p.Options) != 3 || p.Options[0].ID != "fresh" || !p.allows("backup") {
		t.Fatalf("unexpected backup prompt %+v", p)
	}
}
func TestUpgradeChoiceSafe(t *testing.T) {
	p := installationPrompt("2.5.3", "dest", "2.5.2", "backup")
	if len(p.Options) != 1 || p.Options[0].ID != "upgrade" || p.allows("fresh") || p.allows("import") || p.allows("backup") || !p.allows("cancel") {
		t.Fatalf("unsafe upgrade prompt %+v", p)
	}
}
func TestImportValidation(t *testing.T) {
	d := t.TempDir()
	if validateImportSource(d) == nil {
		t.Fatal("empty source accepted")
	}
	for _, n := range []string{"profiles", "roms"} {
		if e := os.Mkdir(filepath.Join(d, n), 0755); e != nil {
			t.Fatal(e)
		}
	}
	if validateImportSource(d) == nil {
		t.Fatal("missing pokebot.py accepted")
	}
	if e := os.WriteFile(filepath.Join(d, "pokebot.py"), []byte("test"), 0644); e != nil {
		t.Fatal(e)
	}
	if e := validateImportSource(d); e != nil {
		t.Fatal(e)
	}
}

func TestSetupDisclosesAutomaticSupportPreparation(t *testing.T) {
	for _, installed := range []string{"", "2.5.8"} {
		p := installationPrompt("2.5.9", "dest", installed, "")
		if !strings.Contains(p.Detail, "automatically downloads") || !strings.Contains(p.Detail, "GitHub") || !strings.Contains(p.Detail, "Internet access is required") {
			t.Fatalf("missing network disclosure: %s", p.Detail)
		}
	}
}

func TestOneClickUpgradePolicy(t *testing.T) {
	for _, tc := range []struct{ auto, handoff, expected bool }{
		{false, false, false}, {true, false, true}, {false, true, true}, {true, true, true},
	} {
		if approvedUpgrade(tc.auto, tc.handoff) != tc.expected { t.Fatalf("wrong approval policy: %+v", tc) }
	}
	p := installationPrompt("3.1.0", "dest", "3.0.0", "backup")
	if len(p.Options) != 1 || p.Options[0].Label != "Install" || p.Options[0].ID != "upgrade" { t.Fatalf("wrong install prompt: %+v", p) }
	if showSetupCompletion(nil, nil) { t.Fatal("success should not require another click") }
	warning := errors.New("fixture warning")
	if !showSetupCompletion(warning,nil) || !showSetupCompletion(nil,warning) { t.Fatal("warnings must remain visible") }
}
