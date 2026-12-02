<# 
  ClipPilot AI - Windows Installation Script
  Automated setup for the local AI video clipping platform
#>

Write-Host "=== ClipPilot AI - Windows Setup ===" -ForegroundColor Cyan
Write-Host ""

# Check if required tools are installed
Write-Host "Checking prerequisites..." -ForegroundColor Yellow

# Check Python
$pythonVersion = (Get-Command python -ErrorAction SilentlyContinue).Version
Write-Host "Python found" -ForegroundColor Green

# Check FFmpeg
$ffmpegPath = Get-ChildItem -Path "C:\ffmpeg\bin" -ErrorAction SilentlyContinue
if (-not $ffmpegPath) {
    $ffmpegPath = (Get-Command ffmpeg -ErrorAction SilentlyContinue)
}
if (-not $ffmpegPath) {
    Write-Host "WARNING: FFmpeg not found in PATH" -ForegroundColor Yellow
    Write-Host "Please install FFmpeg: https://ffmpeg.org/download.html" -ForegroundColor Cyan
} else {
    Write-Host "FFmpeg found: $($ffmpegPath)" -ForegroundColor Green
}

# Check Node.js
$nodeVersion = (Get-Command node -ErrorAction SilentlyContinue).Version
Write-Host "Node.js found: $($nodeVersion)" -ForegroundColor Green

# Check if we're in the right directory
$expectedDir = "D:\ClipPilot AI"
if (-not (Test-Path "$expectedDir\backend\main.py")) {
    Write-Host "ERROR: Please run this script from D:\ClipPilot AI directory" -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

Write-Host "Directory confirmed: $expectedDir" -ForegroundColor Cyan

# Backend setup
Write-Host "" -ForegroundColor Cyan
Write-Host "=== Backend Setup ===" -ForegroundColor Cyan

# Navigate to backend
$backendDir = "$expectedDir\backend"
Set-Location $backendDir

# Create virtual environment if it doesn't exist
if -not (Test-Path "venv") {
    Write-Host "Creating Python virtual environment..." -ForegroundColor Yellow
    python -m venv venv
}

# Activate virtual environment
Write-Host "Activating virtual environment..." -ForegroundColor Yellow
& .\venv\Scripts\activate.ps1

# Install dependencies
Write-Host "Installing Python dependencies..." -ForegroundColor Yellow
pip install --upgrade pip
pip install -r requirements.txt

# Initialize database
Write-Host "Initializing database..." -ForegroundColor Yellow
cd app
python -c "from database import init_db; init_db()"
cd ..

Write-Host "Backend setup complete!" -ForegroundColor Green

# Frontend setup
Write-Host "" -ForegroundColor Cyan
Write-Host "=== Frontend Setup ===" -ForegroundColor Cyan

# Navigate to frontend
$frontendDir = "$expectedDir\frontend"
Set-Location $frontendDir

# Install npm dependencies if needed
if -not (Test-Path "node_modules") {
    Write-Host "Installing npm dependencies..." -ForegroundColor Yellow
    npm install
}

Write-Host "Frontend setup complete!" -ForegroundColor Green

Write-Host "" -ForegroundColor Cyan
Write-Host "=== Installation Complete ===" -ForegroundColor Cyan
Write-Host ""
Write-Host "To start ClipPilot AI:" -ForegroundColor Yellow
Write-Host "  1. Start backend: cd ` D:\ClipPilot AI\backend ` && .\venv\Scripts\activate.ps1 && uvicorn main:app --port 8000" -ForegroundColor White
Write-Host "  2. Start frontend: cd ` D:\ClipPilot AI\frontend ` && npm run dev" -ForegroundColor White
Write-Host "  3. Open browser at: http://localhost:5173" -ForegroundColor White
Write-Host ""
Write-Host "Make sure FFmpeg is installed and in your system PATH." -ForegroundColor Yellow