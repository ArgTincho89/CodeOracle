$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$BackendVenv = Join-Path $BackendDir ".venv"

$PythonCommand = "python"
if (-not (Get-Command $PythonCommand -ErrorAction SilentlyContinue)) {
    $PythonCommand = "py"
}

if (-not (Test-Path $BackendVenv)) {
    Write-Host "Creating Python virtual environment for backend..."
    & $PythonCommand -m venv $BackendVenv
}

$PythonExe = Join-Path $BackendVenv "Scripts\python.exe"
& $PythonExe -m pip install --upgrade pip
& $PythonExe -m pip install -r (Join-Path $BackendDir "requirements.txt")

if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Host "Installing frontend dependencies..."
    Push-Location $FrontendDir
    npm install
    Pop-Location
}

Write-Host "Starting backend on http://localhost:8000"
$BackendProcess = Start-Process -FilePath $PythonExe -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000" -WorkingDirectory $BackendDir -PassThru -NoNewWindow

Write-Host "Starting frontend on http://localhost:5173"
$NpmCommand = Get-Command npm -ErrorAction Stop
$FrontendProcess = Start-Process -FilePath $NpmCommand.Source -ArgumentList "run", "dev", "--", "--host", "0.0.0.0", "--port", "5173" -WorkingDirectory $FrontendDir -PassThru -NoNewWindow

Write-Host "CodeOracle is starting."
Write-Host "Backend PID: $($BackendProcess.Id)"
Write-Host "Frontend PID: $($FrontendProcess.Id)"
Write-Host "Open http://localhost:5173"
