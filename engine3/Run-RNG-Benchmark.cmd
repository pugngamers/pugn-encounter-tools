@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "& '.\pugn_rng_probe.exe' 2>&1 | Tee-Object -FilePath 'rng-result.txt'; $rc = $LASTEXITCODE; ('RNG_EXIT code=' + $rc) | Tee-Object -FilePath 'rng-result.txt' -Append; exit $rc"
pause
