# Public Benefits Navigator — local launcher (Windows / PowerShell)
#
#   .\run.ps1
#
# Installs dependencies if needed, then starts the app at http://127.0.0.1:8000
# Set $env:ANTHROPIC_API_KEY first to enable the Claude features (optional).

python -m pip install -q -r requirements.txt
if (-not $env:ANTHROPIC_API_KEY) {
  Write-Host "ANTHROPIC_API_KEY not set — running in offline mode (form works fully)." -ForegroundColor Yellow
}
python -m uvicorn backend.app:app --reload --port 8000
