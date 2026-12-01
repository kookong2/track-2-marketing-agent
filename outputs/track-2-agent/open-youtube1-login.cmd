@echo off
setlocal

set "TRACK2_CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%TRACK2_CHROME%" set "TRACK2_CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not exist "%TRACK2_CHROME%" set "TRACK2_CHROME=%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"
if not exist "%TRACK2_CHROME%" (
  echo Google Chrome was not found.
  pause
  exit /b 1
)

start "" "%TRACK2_CHROME%" "--user-data-dir=%LOCALAPPDATA%\Track2MarketingAgent\Chrome\youtube1" "https://www.youtube.com/?hl=ko"
