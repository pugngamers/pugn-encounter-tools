@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "$rom = Read-Host 'Enter or drag your local GBA ROM path here'; $rom = $rom.Trim().Trim([char]34); if (-not $rom) { exit 1 }; & '.\pugn_frame_bench.exe' --rom $rom 2>&1 | Tee-Object -FilePath 'frame-result.txt'; exit $LASTEXITCODE"
pause
