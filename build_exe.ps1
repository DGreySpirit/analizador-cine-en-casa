# Compila Analizador Cine en Casa con PyInstaller en modo --onedir (arranque < 1 s, sin descompresión).
# Uso:  .\build_exe.ps1        ->  dist\AnalizadorCine\AnalizadorCine.exe
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# 1) Entorno virtual + dependencias
if (-not (Test-Path ".venv")) { python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt

# 2) ffprobe.exe / ffmpeg.exe en .\bin (si faltan, se copian del PATH)
New-Item -ItemType Directory -Force bin | Out-Null
foreach ($tool in "ffprobe", "ffmpeg") {
    if (-not (Test-Path "bin\$tool.exe")) {
        $src = (Get-Command $tool -ErrorAction SilentlyContinue).Source
        if (-not $src) { throw "No se encontró $tool.exe. Copia ffprobe.exe y ffmpeg.exe en la carpeta 'bin'." }
        Copy-Item $src "bin\$tool.exe"
    }
}

# 3) Ícono y foto embebida (solo si faltan; requiere Pillow, no se empaqueta)
if (-not (Test-Path "assets\cine_icon.ico") -or -not (Test-Path "cine\scorsese_b64.py")) {
    & .\.venv\Scripts\python.exe tools\make_assets.py
}

# 4) Pruebas del motor
& .\.venv\Scripts\python.exe -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) { throw "Las pruebas fallaron; no se compila." }

# 5) API Key de OpenSubtitles: cine\_secrets.py (fuera de git). Si no existe, el .exe pedirá la key en el engranaje.
$secretArgs = @()
if (Test-Path "cine\_secrets.py") { $secretArgs = @("--hidden-import", "cine._secrets") }
else { Write-Host "Aviso: sin cine\_secrets.py el .exe no traerá API Key (ver cine\_secrets.example.py)." -ForegroundColor Yellow }

# 6) PyInstaller --onedir, sin consola, excluyendo librerías pesadas que no se usan
& .\.venv\Scripts\pyinstaller.exe --noconfirm --clean --onedir --windowed @secretArgs `
    --name AnalizadorCine `
    --icon "assets\cine_icon.ico" `
    --add-data "assets\cine_icon.ico;assets" `
    --add-data "assets\chevron.svg;assets" `
    --add-binary "bin\ffprobe.exe;bin" `
    --add-binary "bin\ffmpeg.exe;bin" `
    --exclude-module matplotlib --exclude-module numpy --exclude-module scipy --exclude-module pandas `
    --exclude-module tkinter --exclude-module PIL --exclude-module unittest `
    main.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falló." }

Write-Host ""
Write-Host "Listo: dist\AnalizadorCine\AnalizadorCine.exe  (mueve la carpeta completa)" -ForegroundColor Green
