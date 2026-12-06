@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "$rom = (Read-Host 'Enter or drag your local GBA ROM path here').Trim().Trim([char]34); if (-not $rom) { exit 1 }; $state = (Read-Host 'Optional native raw save state path (Enter for fresh boot)').Trim().Trim([char]34); $tmp = [IO.Path]::GetTempFileName(); try { $opts = @('--rom', $rom, '--capture-replay', $tmp); if ($state) { $opts += @('--state', $state) }; & '.\pugn_frame_bench.exe' @opts 2>&1 | Tee-Object -FilePath 'replay-result.txt'; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; & '.\pugn_compute_bench.exe' '--replay' $tmp 2>&1 | Tee-Object -FilePath 'replay-result.txt' -Append; exit $LASTEXITCODE } finally { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }"
pause
