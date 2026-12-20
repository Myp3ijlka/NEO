@echo off
cd /d "%~dp0"
py -3 experiment.py pilot %*
pause
