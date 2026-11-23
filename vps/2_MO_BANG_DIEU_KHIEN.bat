@echo off
chcp 65001 >nul
title Bang dieu khien AI Auto Video Publisher (VPS)
if not exist "%~dp0windows\vps.txt" (
  echo Chua cai dat VPS. Hay chay 1_CAI_DAT_LEN_VPS.bat truoc.
  pause
  exit /b
)
set /p VPS_IP=<"%~dp0windows\vps.txt"
for /f "skip=1 usebackq delims=" %%u in ("%~dp0windows\vps.txt") do if not defined VPS_USER set VPS_USER=%%u
ssh -t -i "%USERPROFILE%\.ssh\story_publisher_ed25519" -o StrictHostKeyChecking=accept-new %VPS_USER%@%VPS_IP% ap
pause
