<p align="center">
  <img src="docs/icon.png" width="160" alt="Ícono de Analizador Cine en Casa">
</p>

<h1 align="center">Analizador Cine en Casa</h1>

<p align="center">
  ¿Esta película se va a ver y escuchar bien en <b>mi</b> TV y <b>mi</b> barra de sonido?<br>
  App de escritorio para Windows que te lo dice antes de darle play (o antes de descargarla).
</p>

<p align="center"><img src="docs/screenshot_main.png" width="900" alt="Ventana principal"></p>

## Qué hace

Le das un archivo `.mkv`/`.mp4`, o pegas el texto de MediaInfo/NFO de un release que todavía no
descargas, y la app cruza el video, el audio y los subtítulos con los equipos que elegiste. El
resultado sale en tres tarjetas con semáforo:

| Tarjeta | Qué revisa |
|---|---|
| **Pantalla / reproductor** | Códec (HEVC, AV1, H.264…), resolución, HDR10 / HDR10+ / Dolby Vision (perfiles 5, 7, 8), profundidad de color y si el equipo lo reproduce directo |
| **Sistema de audio** | Cada pista recorre la ruta *archivo → reproductor → barra*: si pasa intacta, se transcodifica o se bloquea (TrueHD, DTS, Atmos, E-AC-3, AAC 5.1…). Elige la mejor pista del idioma principal |
| **Subtítulos** | Formato (SRT, ASS, PGS), idioma, forzados y si hay un `.srt` externo con el nombre correcto |

- 🟢 **Sage**: perfecto.
- 🟡 **Mustard**: funciona, con algo a revisar.
- 🟠 **Terracotta**: no va a funcionar como esperas.

Cuando todo sale verde aparece una tarjeta sorpresa: *«Me atrapaste, es cine»*.

### Equipos incluidos

Se eligen con dos selectores, y el veredicto se recalcula al instante:

- **Pantallas / reproductores:** Samsung OLED S90C, Samsung Crystal UHD TU8000, otros Samsung Tizen,
  Miray 32" HD, Xiaomi Mi Box S (1ra gen), Xiaomi TV Box S (2da y 3ra gen), Chromecast con Google TV 4K.
- **Audio:** altavoces del TV, Samsung HW-Q930C (9.1.4), Samsung HW-Q600C (3.1.2), Sony HT-S20R (5.1).

Los perfiles están en [`cine/profiles.py`](cine/profiles.py) como dataclasses. Para agregar un equipo
basta una entrada nueva.

### Arreglos en un clic

- **Conversión de audio con FFmpeg:** si una pista no le llega bien a tu barra (por ejemplo TrueHD por
  el USB del Samsung), la app crea una copia del archivo con el audio convertido. Usa **E-AC-3 768k**
  para las Samsung Q y **AC-3 640k** para la Sony o TVs antiguos. El video no se toca.
- **Subtítulos desde OpenSubtitles.com**, al estilo VLSub:

  <img src="docs/screenshot_subtitles.png" width="760" alt="Búsqueda de subtítulos">

  - El título y el IMDb ID se detectan solos. El año y el `SxxEyy` se envían como filtros.
  - Español latino por defecto. OpenSubtitles usa el código `ea`; si no hay nada, se buscan también los
    subtítulos marcados solo como `es`.
  - El hash del archivo marca los subtítulos **sincronizados con tu versión exacta**.
  - Guarda `Pelicula.srt` en UTF-8 junto al video, con el mismo nombre, que es lo que carga el USB de un
    TV Samsung. El semáforo de subtítulos pasa a verde.

### Todo lo demás es local

El análisis usa `ffprobe` y un parser propio de MediaInfo, sin conexión. Solo la búsqueda de subtítulos
usa internet, y siempre en segundo plano para que la interfaz no se congele. Hay un **glosario** que
traduce las siglas (DV P8, JOC, MaxFALL, PGS…) a lenguaje normal.

## Descargar y usar

1. Descarga el `.zip` de **Releases**, si hay uno publicado, o compílalo tú (ver abajo).
2. Descomprime la carpeta completa y abre `AnalizadorCine.exe`.
3. Arrastra un video a la ventana, o pega un MediaInfo en la segunda pestaña.

## Compilar desde el código

Necesitas Windows 10/11, Python 3.12 y `ffmpeg`/`ffprobe` en el PATH (por ejemplo con
`winget install Gyan.FFmpeg`).

```powershell
git clone https://github.com/DGreySpirit/analizador-cine-en-casa.git
cd analizador-cine-en-casa
.\build_exe.ps1          # crea .venv, corre las pruebas y genera dist\AnalizadorCine\AnalizadorCine.exe
```

Para desarrollar:

```powershell
.\.venv\Scripts\python.exe main.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### API Key de OpenSubtitles (no va en el repositorio)

El repositorio **no incluye ninguna API Key**. Para buscar subtítulos:

1. Crea una key gratis en <https://www.opensubtitles.com/en/consumers>.
2. Pégala en la app, en el engranaje **«Configurar OpenSubtitles API»**. Hay otras dos opciones:
   - copia `cine/_secrets.example.py` como `cine/_secrets.py` y pon la key ahí (ese archivo está en
     `.gitignore` y se empaqueta en el `.exe` al compilar);
   - usa la variable de entorno `OPENSUBTITLES_API_KEY`.

Si además inicias sesión con tu cuenta de OpenSubtitles.com, tienes más descargas diarias. La
contraseña se guarda cifrada con DPAPI de Windows en `%APPDATA%\AnalizadorCine\config.json`, fuera del
proyecto.

## Estructura

```
├─ main.py                 Punto de entrada (UI con import diferido para arrancar rápido)
├─ build_exe.ps1           PyInstaller --onedir (arranque rápido, sin descompresión)
├─ cine/
│  ├─ profiles.py          Equipos: códecs, HDR, passthrough de audio, reglas
│  ├─ analyzer.py          Parser de MediaInfo/NFO + motor de diagnóstico cruzado
│  ├─ media_engine.py      ffprobe/ffmpeg en hilos, conversión, IMDb y .srt externos
│  ├─ subtitles_client.py  Cliente REST v1 de OpenSubtitles.com (hash, búsqueda, descarga)
│  ├─ ui.py                Interfaz PySide6
│  └─ models.py · codecs.py · glossary.py · scorsese_b64.py
├─ tools/make_assets.py    Genera el ícono y la foto embebida (Pillow, solo en desarrollo)
├─ assets/                 Ícono, imagen fuente, chevron.svg
└─ tests/                  Pruebas del motor y del cliente de subtítulos (sin red)
```

**Stack:** Python 3.12 · PySide6 (Qt 6) · FFmpeg · PyInstaller.

## Créditos

Creado por **[@DGreySpirit](https://github.com/DGreySpirit)**.

Subtítulos provistos por [OpenSubtitles.com](https://www.opensubtitles.com). Análisis y conversión
con [FFmpeg](https://ffmpeg.org).
