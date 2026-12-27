@echo off
setlocal
echo Optional CareerPilot search engine. Requires Docker Desktop.
echo This downloads the official SearXNG image if needed, and runs it only on 127.0.0.1:8081.
echo Public search terms are sent to search providers. No Gmail data or API keys are shared.
choice /C YN /M "Continue"
if errorlevel 2 exit /b
docker info >nul 2>&1
if errorlevel 1 goto unavailable
set "CFG=%LOCALAPPDATA%\CareerPilot\searxng"
if not exist "%CFG%" mkdir "%CFG%"
if not exist "%CFG%\settings.yml" (
  powershell.exe -NoProfile -NonInteractive -Command "$secret=[guid]::NewGuid().ToString('N')+[guid]::NewGuid().ToString('N'); @('use_default_settings: true','server:',('  secret_key: '+$secret),'  limiter: false','search:','  formats: [html, json]') | Set-Content -Encoding ASCII -LiteralPath (Join-Path $env:CFG 'settings.yml')"
  if errorlevel 1 goto unavailable
)
docker container inspect careerpilot-search >nul 2>&1
if errorlevel 1 (
  docker run -d --name careerpilot-search -p 127.0.0.1:8081:8080 -v "%CFG%:/etc/searxng" docker.io/searxng/searxng:latest
) else (
  docker start careerpilot-search
)
if errorlevel 1 goto unavailable
echo Wait a few seconds, then select Settings - Local SearXNG in CareerPilot.
echo To stop it, use Docker Desktop or run docker stop careerpilot-search.
pause
exit /b
:unavailable
echo Could not start. Check Docker Desktop, connectivity and port 8081.
pause
exit /b 1
