@echo off
cd /d "%~dp0"
pugn_compute_bench.exe > result.txt 2>&1
type result.txt
pause
