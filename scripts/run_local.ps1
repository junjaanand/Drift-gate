$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$EnvFile = Join-Path $Root ".env"
if (-not (Test-Path $EnvFile)) {
    Write-Error "Missing $EnvFile. Copy .env.example to .env and configure your local Postgres DATABASE_URL first."
}

Get-Content $EnvFile | ForEach-Object {
    if ($_ -match "^\s*([^#][^=]+)=(.*)$") {
        $name = $matches[1].Trim()
        $val = $matches[2].Trim()
        [Environment]::SetEnvironmentVariable($name, $val, "Process")
    }
}

$BackendDir = Join-Path $Root "backend"
$WebDir = Join-Path $Root "web"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
$env:PYTHONPATH = "$BackendDir;$Root"

Write-Host "Running Alembic migrations..."
Push-Location $BackendDir
& $PythonExe -m alembic upgrade head
Pop-Location

Write-Host "Starting DriftGate services (API :8000, PayFlow :8001, Consumer :8002, Workers, Web :5173)..."
$procs = @()
$procs += Start-Process -PassThru -NoNewWindow -WorkingDirectory $BackendDir -FilePath $PythonExe -ArgumentList "-m uvicorn driftgate.api.app:app --host 127.0.0.1 --port 8000"
$procs += Start-Process -PassThru -NoNewWindow -WorkingDirectory $Root -FilePath $PythonExe -ArgumentList "-m uvicorn vendor_sim.app:app --host 127.0.0.1 --port 8001"
$procs += Start-Process -PassThru -NoNewWindow -WorkingDirectory $Root -FilePath $PythonExe -ArgumentList "-m uvicorn consumer_demo.app:app --host 127.0.0.1 --port 8002"
$procs += Start-Process -PassThru -NoNewWindow -WorkingDirectory $BackendDir -FilePath $PythonExe -ArgumentList "-m driftgate.workers.pipeline"
$procs += Start-Process -PassThru -NoNewWindow -WorkingDirectory $BackendDir -FilePath $PythonExe -ArgumentList "-m driftgate.workers.heal"
$procs += Start-Process -PassThru -NoNewWindow -WorkingDirectory $BackendDir -FilePath $PythonExe -ArgumentList "-m driftgate.workers.reaper"
$procs += Start-Process -PassThru -NoNewWindow -WorkingDirectory $BackendDir -FilePath $PythonExe -ArgumentList "-m driftgate.workers.outbox"

Write-Host "Open http://localhost:5173 in your browser. Press Ctrl+C to stop."
try {
    Push-Location $WebDir
    npm run dev -- --port 5173
} finally {
    Pop-Location
    foreach ($p in $procs) {
        if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
    }
}
