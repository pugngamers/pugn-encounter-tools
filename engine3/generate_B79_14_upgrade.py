"""Build standalone B79.14 upgrade from verified B79.13 template."""
from pathlib import Path
import runpy

root = Path(__file__).resolve().parents[1]
old = root / "engine3" / "Apply-B79.13.py"
entries = runpy.run_path(str(old))["FILES"]
for entry in entries:
    previous = entry["new"]
    current = (root / "app" / entry["path"]).read_text(encoding="utf-8")
    if current != previous and previous not in entry["old"]:
        entry["old"].append(previous)
    entry["new"] = current
    compile(current, entry["path"], "exec")
lines = old.read_text(encoding="utf-8").splitlines(keepends=True)
assert sum(line.startswith("FILES=") for line in lines) == 1
for i, line in enumerate(lines):
    if line.startswith("FILES="):
        lines[i] = "FILES=" + repr(entries) + "\n"
    else:
        lines[i] = line.replace("B79.13", "B79.14").replace("524288", "4294000000")
        if lines[i].startswith("LAUNCHERS=") and '"Start-B79.13.cmd"' not in lines[i]:
            lines[i] = lines[i].rstrip("\n").rstrip(")") + ',"Start-B79.13.cmd")\n'
source = "".join(lines)
compile(source, "Apply-B79.14.py", "exec")
(root / "engine3" / "Apply-B79.14.py").write_text(source, encoding="utf-8")
