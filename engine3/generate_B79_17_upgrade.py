"""Build standalone B79.17 upgrade from verified B79.13 template."""
from pathlib import Path
import runpy, subprocess

root = Path(__file__).resolve().parents[1]
old = root / "engine3" / "Apply-B79.13.py"
entries = runpy.run_path(str(old))["FILES"]
for entry in entries:
    previous = entry["new"]
    current = (root / "app" / entry["path"]).read_text(encoding="utf-8")
    if current != previous and previous not in entry["old"]:
        entry["old"].append(previous)
    rc5 = subprocess.check_output(["git","show","1467236f4f1ebfc76e36fc9341f5df2aecbf7474:app/"+entry["path"]],cwd=root).decode("utf-8").replace("\r\n","\n")
    if rc5 != current and rc5 not in entry["old"]:
        entry["old"].append(rc5)
    rc6 = subprocess.check_output(["git","show","73a1dae900cdcac77e897983fc3b3a3165f16812:app/"+entry["path"]],cwd=root).decode("utf-8").replace("\r\n","\n")
    if rc6 != current and rc6 not in entry["old"]:
        entry["old"].append(rc6)
    rc7 = subprocess.check_output(["git","show","2f83deb34a7824db286a02a9894ebb5fe60e0b1f:app/"+entry["path"]],cwd=root).decode("utf-8").replace("\r\n","\n")
    if rc7 != current and rc7 not in entry["old"]:
        entry["old"].append(rc7)
    entry["new"] = current
    compile(current, entry["path"], "exec")
lines = old.read_text(encoding="utf-8").splitlines(keepends=True)
assert sum(line.startswith("FILES=") for line in lines) == 1
for i, line in enumerate(lines):
    if line.startswith("FILES="):
        lines[i] = "FILES=" + repr(entries) + "\n"
    else:
        lines[i] = line.replace("B79.13", "B79.17").replace("524288", "4294000000")
        if lines[i].startswith("LAUNCHERS=") and '"Start-B79.13.cmd"' not in lines[i]:
            lines[i] = lines[i].rstrip("\n").rstrip(")") + ',"Start-B79.13.cmd")\n'
    if lines[i].startswith("LAUNCHERS="):
        lines[i] = lines[i].rstrip("\n").rstrip(")") + ',"Start-B79.14.cmd")\n'
    if lines[i].startswith("LAUNCHERS="):
        lines[i] = lines[i].rstrip("\n").rstrip(")") + ',"Start-B79.15.cmd")\n'
    if lines[i].startswith("LAUNCHERS="):
        lines[i] = lines[i].rstrip("\n").rstrip(")") + ',"Start-B79.16.cmd")\n'
source = "".join(lines)
compile(source, "Apply-B79.17.py", "exec")
(root / "engine3" / "Apply-B79.17.py").write_text(source, encoding="utf-8")
