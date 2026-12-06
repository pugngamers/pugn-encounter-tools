@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "$rom = Read-Host 'Enter or drag your local GBA ROM path here'; $rom = $rom.Trim().Trim([char]34); if (-not $rom) { exit 1 }; $state = Read-Host 'Optional native raw save state path (Enter for fresh boot)'; $state = $state.Trim().Trim([char]34); $opts = @('--rom', $rom, '--trace'); if ($state) { $opts += @('--state', $state) }; & '.\pugn_frame_bench.exe' @opts 2>&1 | Tee-Object -FilePath 'trace-result.txt'; exit $LASTEXITCODE"
pause
