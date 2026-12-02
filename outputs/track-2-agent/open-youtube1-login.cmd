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

set "TRACK2_PROFILE=youtube1"
if /i "%~1"=="youtube2" set "TRACK2_PROFILE=youtube2"
if /i "%~1"=="youtube3" set "TRACK2_PROFILE=youtube3"
start "" "%TRACK2_CHROME%" "--user-data-dir=%LOCALAPPDATA%\Track2MarketingAgent\Chrome\%TRACK2_PROFILE%" "https://www.youtube.com/?hl=ko"
