@echo off
chcp 65001 >nul
title Dua tool len VPS
if not exist "%USERPROFILE%\.ssh" mkdir "%USERPROFILE%\.ssh"
if not exist "%USERPROFILE%\.ssh\story_publisher_ed25519" (
  echo Dang tao khoa SSH cho may nay...
  ssh-keygen -t ed25519 -q -N "" -C publisher -f "%USERPROFILE%\.ssh\story_publisher_ed25519"
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\deploy.ps1"
