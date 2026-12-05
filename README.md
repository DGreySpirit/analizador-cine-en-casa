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
resultado sale en tres tarjetas con un semáforo de 7 niveles:

| Tarjeta | Qué revisa |
|---|---|
| **Pantalla / reproductor** | Códec (HEVC, AV1, H.264…), resolución, HDR10 / HDR10+ / Dolby Vision (perfiles 5, 7, 8), profundidad de color y si el equipo lo reproduce directo |
| **Sistema de audio** | Cada pista recorre la ruta *archivo → reproductor → barra*: si pasa intacta, se transcodifica o se bloquea (TrueHD, DTS, Atmos, E-AC-3, AAC 5.1…). Elige la mejor pista del idioma principal |
| **Subtítulos** | Formato (SRT, ASS, PGS), idioma, forzados y si hay un `.srt` externo con el nombre correcto |

| Nivel | Etiqueta | Cuándo |
|---|---|---|
| 1 | **Máxima Calidad** | Lo mejor que tu equipo puede dar (4K HDR nativo, Atmos que llega intacto…) |
| 2 | **Óptimo** | Se reproduce directo y bien |
| 3 | **Aceptable** | Funciona, sin aprovechar todo (1080p en un panel 4K, estéreo, núcleo DTS) |
| 4 | **Solucionable** | Tiene arreglo: otra pista, convertir el audio o bajar un `.srt` |
| 5 | **Subóptimo / Mapeo Incorrecto** | Baja calidad (720p en un TV 4K) o canales mal repartidos (AAC/Opus 5.1 por el USB del Samsung) |
| 6 | **Bloqueado / No recomendado** | No se reproduce. «Bloqueado» en las tarjetas, «No recomendado» en el veredicto global |
| 7 | **Faltante** | No hay audio válido o no hay subtítulos en tu idioma |

El veredicto global y el color del título toman el **peor** de los tres niveles. La excepción: si todo
está en Máxima Calidad u Óptimo y al menos una parte es Máxima Calidad, el resultado es Máxima
Calidad y aparece una tarjeta sorpresa: *«Me atrapaste, es cine»*.

### Equipos incluidos

Se eligen con dos selectores, y el veredicto se recalcula al instante:

- **Pantallas / reproductores:** Samsung OLED S90C, Samsung Crystal UHD TU8000, otros Samsung Tizen,
  Miray 32" HD, Xiaomi Mi Box S (1ra gen), Xiaomi TV Box S (2da y 3ra gen), Chromecast con Google TV 4K.
- **Audio:** altavoces del TV, Samsung HW-Q930C (9.1.4), Samsung HW-Q600C (3.1.2), Sony HT-S20R (5.1).

Los perfiles están en [`cine/profiles.py`](cine/profiles.py) como dataclasses. Para agregar un equipo
basta una entrada nueva.

### Arreglos en un clic

- **Gestor y Conversor de Pistas de Audio (FFmpeg):** aparece en cualquier archivo local con una pista
  bloqueada o con mapeo incorrecto (TrueHD, DTS, Opus, AAC 5.1), o con 2 o más pistas de audio. Lista
  todas las pistas con su idioma, formato, peso y estado en tu equipo, y en cada una eliges
  **Convertir** (a E-AC-3 o AC-3 según el equipo), **Convertir + conservar original** (la convertida
  queda por defecto y el TrueHD/DTS original sigue como pista extra, para un reproductor futuro con
  passthrough sin pérdida), **Conservar intacta** o **Eliminar**, además de cuál queda **por defecto**. El video y los subtítulos se copian sin tocar y el original no se modifica.
  - **Comparador de calidad:** antes de convertir te dice si vale la pena. Convertir un TrueHD a E-AC-3
    5.1 mejora frente a un AC-3 5.1 en una barra Samsung Q; no mejora frente a un E-AC-3 Atmos (FFmpeg
    no genera Atmos) ni frente a un AC-3 640k en la Sony HT-S20R, que ya es el máximo de ese equipo. Si
    no hay otra pista compatible en ese idioma, avisa que la conversión es necesaria.
  - **Selección rápida:** «Solo Inglés + Español» (o los idiomas que elijas en Preferencias), «Solo
    idioma principal» y «Conservar todas».
  - **Ahorro en tiempo real:** `Peso actual: 65.5 GB → Estimado nuevo: ~58.4 GB (Ahorro aprox.: 7.1 GB)`,
    con el peso real de cada pista (`NUMBER_OF_BYTES`) o estimado con bitrate × duración.
  - Bitrate de salida: E-AC-3 a 640, 768, 1024 o 1536 kbps; AC-3 siempre a 640 kbps.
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

### La ventana

- **Barra superior:** los dos selectores de equipo. Lo que elijas queda guardado como predeterminado.
- **Barra lateral** con cuatro vistas:
  - **Diagnóstico:** arrastra un `.mkv` o pega un MediaInfo. Primero sale el veredicto en lenguaje
    normal; los datos técnicos (bitrate, codec_id, canales) quedan en «Ver pistas técnicas detalladas».
    Los botones «Convertir / Optimizar pistas de audio (FFmpeg)» y «Buscar Subtítulos en
    OpenSubtitles» aparecen solo cuando hacen falta, y la tarjeta de Audio muestra el comparador de
    calidad.
  - **Escáner SSD (Lote):** una carpeta completa en una tabla con el nivel de video, audio,
    subtítulos y veredicto de cada archivo, y su tamaño real. Lee 4 archivos a la vez y cada fila se
    llena apenas termina; un archivo dañado queda como «No se pudo leer» sin frenar el resto. Si
    cambias de equipo o de paleta, la tabla se recalcula sin volver a leer los archivos. Un clic en
    una fila abre un detalle abajo con «Convertir / Optimizar pistas de audio», «Buscar Subtítulos
    (OpenSubtitles)», «Abrir en Diagnóstico Completo» y un botón con ícono de carpeta que abre el
    Explorador con el archivo marcado. Tiene el filtro «Mostrar solo archivos con
    problemas».
  - **Guía y Glosario:** qué etiquetas buscar en el nombre de un release para tu equipo (Busca / Sirve
    con matices / Evita, con los colores de tu paleta) y las siglas explicadas.
  - **Preferencias:** tema claro u oscuro, colores del semáforo (11 presets en escala
    divergente: verdes/fríos de Máxima Calidad a Aceptable y cálidos de Solucionable a Faltante. Se ven
    *Matiz Cinematográfico*, *Armonía Editorial*, *Alta Separación* y *Neon Cyberpunk*, y en «Ver más
    presets» otros 7, entre ellos *Accesible (Okabe-Ito)* para daltonismo; o los 7 colores a mano en
    `#RRGGBB`), idioma de
    subtítulos, nombre del `.srt` (`pelicula.srt` o `pelicula.es.srt`), bitrate de conversión,
    **idiomas de audio que conservas** (Inglés, Español Latino, Español de España, Francés…),
    actualizaciones y credenciales de OpenSubtitles.
- **Actualizaciones:** al abrir, la app consulta la última Release del repositorio en GitHub (sin
  enviar datos tuyos). Si hay una versión nueva, avisa y deja un enlace en la barra lateral. Se puede
  desactivar o buscar a mano desde Preferencias.
- Los avisos salen abajo a la derecha y se van solos a los 3 segundos.
- **Atajos:** `Ctrl+O` abre un archivo, `Ctrl+V` pega y analiza un MediaInfo desde cualquier vista,
  `Ctrl+,` abre Preferencias y `Ctrl+1`…`Ctrl+4` cambian de vista.

Todo se guarda en `%APPDATA%\AnalizadorCine\config.json`.

## Descargar y usar

1. Descarga el `.zip` de **Releases**, si hay uno publicado, o compílalo tú (ver abajo).
2. Descomprime la carpeta completa y abre `AnalizadorCine.exe`.
3. Arrastra un video a la ventana, o copia un MediaInfo y pulsa `Ctrl+V`.

### Peso y paquete de códecs

El programa trae un **FFmpeg «lite»** compilado solo con lo que la app usa (unos 12 MB en lugar de
440 MB):

| Incluye | Detalle |
|---|---|
| Contenedores | Lee MKV, MP4/MOV/M4V y TS/M2TS; escribe MKV |
| Audio que lee y convierte | TrueHD/Atmos, DTS (core, HD MA, HRA), E-AC-3, AC-3, AAC, FLAC, Opus, Vorbis, MP3/MP2, ALAC, PCM |
| Audio que genera | AC-3 y E-AC-3, los formatos de la conversión para barras de sonido |
| Video (solo lectura) | HEVC, H.264, AV1, VP9, MPEG-2, MPEG-4, VC-1, incluido HDR10 y Dolby Vision; el video siempre se copia sin tocar |
| Subtítulos | SRT, ASS y mov_text (pasa a SRT al convertir de MP4 a MKV) |

Para formatos poco comunes (AVI, WMA, ATRAC, contenedores raros…) existe el **Paquete de códecs
completo** (`AnalizadorCine-codecs-completos.zip`, opcional). Descomprímelo en la misma carpeta que
`AnalizadorCine.exe`: debe quedar `AnalizadorCine\codecs\ffmpeg.exe` y `codecs\ffprobe.exe`. La app lo
detecta sola y lo usa en lugar del lite; abajo en la ventana dirá «FFmpeg completo». Si el lite no puede
con un archivo, el mensaje de error sugiere instalar el paquete. Para volver al lite, borra la carpeta
`codecs`.

## Compilar desde el código

Necesitas Windows 10/11 y Python 3.12. Para el FFmpeg lite necesitas además
[MSYS2](https://www.msys2.org) (`winget install MSYS2.MSYS2`). Para generar el paquete de códecs
completo hace falta un FFmpeg completo en el PATH (`winget install Gyan.FFmpeg`).

**1. Compilar el FFmpeg lite** (una sola vez; deja `bin\ffmpeg.exe` y `bin\ffprobe.exe`). En la terminal
*MSYS2 UCRT64*:

```bash
pacman -S --needed make diffutils mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-nasm \
                   mingw-w64-ucrt-x86_64-pkgconf mingw-w64-ucrt-x86_64-zlib
cd /c/ruta/a/analizador-cine-en-casa
bash tools/build_ffmpeg_lite.sh
```

La lista de códecs está al principio de [`tools/build_ffmpeg_lite.sh`](tools/build_ffmpeg_lite.sh).

**2. Compilar el programa** (PowerShell):

```powershell
git clone https://github.com/DGreySpirit/analizador-cine-en-casa.git
cd analizador-cine-en-casa
.\build_exe.ps1
```

`build_exe.ps1` crea el `.venv`, corre las pruebas y empaqueta con PyInstaller. Después quita de Qt lo
que la app no usa (Quick, QML, PDF, OpenGL por software, traducciones) y deja tres resultados:

- `dist\AnalizadorCine\`: el programa;
- `dist\AnalizadorCine-v<versión>.zip`: para compartir;
- `dist\AnalizadorCine-codecs-completos.zip`: el complemento opcional.

Si falta `bin\ffmpeg.exe`, el script usa el FFmpeg del PATH, y el programa pesará mucho más.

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
│  ├─ ui.py                Ventana: barra superior, barra lateral, toasts y atajos
│  ├─ views/               Diagnóstico, Escáner SSD, Guía y Glosario, Preferencias
│  ├─ theme.py             Temas claro/oscuro (QSS generado desde la paleta)
│  ├─ widgets.py           Componentes: tarjetas, semáforo, acordeón, toasts, íconos
│  ├─ config.py            config.json compartido (preferencias + OpenSubtitles)
│  ├─ guide.py             Etiquetas recomendadas según tu equipo
│  ├─ subtitles_ui.py      Buscador de subtítulos y formulario de la API
│  ├─ audio_dialog.py      Gestor y Conversor de Pistas de Audio
│  ├─ updater.py           Busca versiones nuevas en GitHub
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
