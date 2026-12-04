"""Display the custom release version rather than the upstream engine tag."""
import json
from pathlib import Path
upstream_version = "20261026.0"
pokebot_name = "PugN Encounter Tools"
try:
    pokebot_version = json.loads((Path(__file__).resolve().parents[1] / "release.json").read_text(encoding="utf-8"))["version"]
except (OSError, ValueError, KeyError):
    pokebot_version = "custom (release metadata missing)"
