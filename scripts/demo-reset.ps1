# Reset the OpsDesk demo and check it is ready: reseed with history, wait for the
# background jobs, then confirm every moment the demo script relies on.
# Usage (from the repository folder):  .\scripts\demo-reset.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
docker compose exec -T api python -m app.demo reset
exit $LASTEXITCODE
