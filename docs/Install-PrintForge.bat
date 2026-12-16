@echo off
title PrintForge installer
echo Downloading the PrintForge installer...
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://printforge.nathan-longhurst.com/install.ps1 | iex"
echo.
pause
