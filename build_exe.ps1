# Compila Analizador Cine en Casa con PyInstaller en modo --onedir (arranque rápido, sin descompresión).
# Uso:  .\build_exe.ps1
#   dist\AnalizadorCine\AnalizadorCine.exe                     programa (FFmpeg lite incluido)
#   dist\AnalizadorCine-v<versión>.zip                          para compartir (meta: ≤ 75 MB)
#   dist\AnalizadorCine-codecs-completos.zip                    complemento opcional (FFmpeg completo)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# 1) Entorno virtual + dependencias
if (-not (Test-Path ".venv")) { python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt

# 2) FFmpeg lite en .\bin (se compila con tools\build_ffmpeg_lite.sh en MSYS2 UCRT64)
New-Item -ItemType Directory -Force bin | Out-Null
foreach ($tool in "ffprobe", "ffmpeg") {
    if (-not (Test-Path "bin\$tool.exe")) {
        $src = (Get-Command $tool -ErrorAction SilentlyContinue).Source
        if (-not $src) { throw "Falta bin\$tool.exe. Compílalo con tools\build_ffmpeg_lite.sh (ver README)." }
        Write-Host "Aviso: bin\$tool.exe no existe; se copia el FFmpeg del PATH (el .exe pesará mucho más)." -ForegroundColor Yellow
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
    --exclude-module PySide6.QtNetwork --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick `
    --exclude-module PySide6.QtPdf --exclude-module PySide6.QtOpenGL `
    main.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falló." }

# 7) Poda de Qt: la app solo usa QtCore/QtGui/QtWidgets (+ SVG para el chevron, ICO y JPEG).
#    Se borra lo que arrastran los plugins (Quick, Qml, Pdf, teclado virtual, OpenGL por software…).
$qt = "dist\AnalizadorCine\_internal\PySide6"
$prune = @(
    "opengl32sw.dll", "Qt6Quick.dll", "Qt6Qml.dll", "Qt6QmlMeta.dll", "Qt6QmlModels.dll",
    "Qt6QmlWorkerScript.dll", "Qt6Pdf.dll", "Qt6VirtualKeyboard.dll", "Qt6OpenGL.dll",
    "Qt6Network.dll", "QtNetwork.pyd", "translations",
    "plugins\generic", "plugins\networkinformation", "plugins\platforminputcontexts", "plugins\tls",
    "plugins\styles", "plugins\platforms\qdirect2d.dll", "plugins\platforms\qminimal.dll",
    "plugins\platforms\qoffscreen.dll"
)
foreach ($p in $prune) { if (Test-Path "$qt\$p") { Remove-Item "$qt\$p" -Recurse -Force } }
Get-ChildItem "$qt\plugins\imageformats" -File |
    Where-Object { $_.Name -notin @("qico.dll", "qjpeg.dll", "qsvg.dll") } | Remove-Item -Force

# 8) Zips para compartir
$ver = (& .\.venv\Scripts\python.exe -c "import cine; print(cine.__version__)").Trim()
$appZip = "dist\AnalizadorCine-v$ver.zip"
if (Test-Path $appZip) { Remove-Item $appZip -Force }
Compress-Archive -Path "dist\AnalizadorCine" -DestinationPath $appZip -CompressionLevel Optimal

# Complemento opcional: FFmpeg completo (del PATH, p. ej. winget Gyan.FFmpeg) en una carpeta «codecs»
$fullProbe = (Get-Command ffprobe -ErrorAction SilentlyContinue).Source
$fullMpeg = (Get-Command ffmpeg -ErrorAction SilentlyContinue).Source
if ($fullProbe -and $fullMpeg) {
    $pack = "dist\codecs-pack\AnalizadorCine\codecs"
    if (Test-Path "dist\codecs-pack") { Remove-Item "dist\codecs-pack" -Recurse -Force }
    New-Item -ItemType Directory -Force $pack | Out-Null
    Copy-Item $fullMpeg, $fullProbe $pack
    Set-Content "$pack\LEEME.txt" -Encoding UTF8 -Value @(
        "Paquete de códecs completo para Analizador Cine en Casa",
        "",
        "Descomprime este zip en la MISMA carpeta donde está AnalizadorCine.exe.",
        "Debe quedar: AnalizadorCine\codecs\ffmpeg.exe y AnalizadorCine\codecs\ffprobe.exe",
        "",
        "El programa lo detecta solo y usa estos FFmpeg en lugar de la versión lite incluida",
        "(abajo en la ventana dirá «FFmpeg completo»). Para volver a la versión lite, borra la carpeta codecs."
    )
    $packZip = "dist\AnalizadorCine-codecs-completos.zip"
    if (Test-Path $packZip) { Remove-Item $packZip -Force }
    Compress-Archive -Path "dist\codecs-pack\AnalizadorCine" -DestinationPath $packZip -CompressionLevel Optimal
    Remove-Item "dist\codecs-pack" -Recurse -Force
}

$mb = { param($p) "{0:N1} MB" -f ((Get-ChildItem $p -Recurse -File | Measure-Object Length -Sum).Sum / 1MB) }
Write-Host ""
Write-Host "Listo:" -ForegroundColor Green
Write-Host "  dist\AnalizadorCine\                    $(& $mb 'dist\AnalizadorCine')  (mueve la carpeta completa)"
Write-Host "  $appZip   $(& $mb $appZip)"
if (Test-Path "dist\AnalizadorCine-codecs-completos.zip") {
    Write-Host "  dist\AnalizadorCine-codecs-completos.zip  $(& $mb 'dist\AnalizadorCine-codecs-completos.zip')  (opcional)"
}
