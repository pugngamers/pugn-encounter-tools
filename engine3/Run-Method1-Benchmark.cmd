@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "& '.\pugn_rng_probe.exe' --method1 2>&1 | Tee-Object -FilePath 'method1-result.txt'; $rc = $LASTEXITCODE; ('METHOD1_EXIT code=' + $rc) | Tee-Object -FilePath 'method1-result.txt' -Append; exit $rc"
pause
