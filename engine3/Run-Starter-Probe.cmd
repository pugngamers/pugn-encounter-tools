@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "$rom = (Read-Host 'Enter or drag clean FireRed English v1.0 or v1.1 ROM path').Trim().Trim([char]34); $state = (Read-Host 'Enter or drag raw mGBA state at starter Yes confirmation').Trim().Trim([char]34); if (-not $rom -or -not $state) { exit 1 }; & '.\pugn_frame_bench.exe' '--rom' $rom '--state' $state '--starter-probe' 2>&1 | Tee-Object -FilePath 'starter-result.txt'; $rc = $LASTEXITCODE; ('STARTER_EXIT code=' + $rc) | Tee-Object -FilePath 'starter-result.txt' -Append; exit $rc"
pause
