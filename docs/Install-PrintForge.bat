@echo off
title PrintForge installer
echo Downloading the PrintForge installer...
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://nathanlonghurst.github.io/printforge/install.ps1 | iex"
echo.
pause
