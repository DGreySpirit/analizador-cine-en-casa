#!/usr/bin/env bash
# FFmpeg «lite» para Analizador Cine en Casa: solo lo que la app necesita para analizar y convertir audio.
#
# Requiere MSYS2 (shell UCRT64) con:
#   pacman -S --needed make diffutils mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-nasm \
#                       mingw-w64-ucrt-x86_64-pkgconf mingw-w64-ucrt-x86_64-zlib
# Uso (desde UCRT64):   bash tools/build_ffmpeg_lite.sh   →   bin/ffmpeg.exe y bin/ffprobe.exe (estáticos)
#
# Qué entra (todo lo demás queda fuera; para eso existe el «Paquete de códecs completo»):
#   Contenedores de entrada : MKV, MP4/MOV/M4V, TS/M2TS
#   Salida                   : MKV
#   Audio (decodificar)      : TrueHD/MLP, DTS (core, HD MA/HRA), E-AC-3, AC-3, AAC, FLAC, Opus, Vorbis, MP3/MP2, ALAC, PCM
#   Audio (codificar)        : AC-3 y E-AC-3 (lo que pide la conversión para las barras de sonido)
#   Video                    : HEVC, H.264, AV1, VP9, MPEG-2, MPEG-4, VC-1 (solo para leer HDR / Dolby Vision; el video se copia)
#   Subtítulos               : SRT, ASS, mov_text (→ SRT al pasar de MP4 a MKV)
set -euo pipefail

FF_VERSION="${FF_VERSION:-9.1}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="${WORK:-$HOME/ffmpeg-lite-build}"
OUT="$ROOT/bin"
JOBS="$(nproc)"

mkdir -p "$WORK" "$OUT"
cd "$WORK"
if [ ! -d "ffmpeg-$FF_VERSION" ]; then
    curl -fsSL -o "ffmpeg-$FF_VERSION.tar.xz" "https://ffmpeg.org/releases/ffmpeg-$FF_VERSION.tar.xz"
    tar -xf "ffmpeg-$FF_VERSION.tar.xz"
fi
cd "ffmpeg-$FF_VERSION"

join() { local IFS=,; echo "$*"; }

DEMUXERS=(matroska mov mpegts)
MUXERS=(matroska null)
PROTOCOLS=(file pipe)
AUDIO_DEC=(truehd mlp dca eac3 ac3 aac aac_latm flac opus vorbis mp3 mp3float mp2 mp2float alac
           pcm_s16le pcm_s16be pcm_s24le pcm_s24be pcm_s32le pcm_f32le pcm_bluray pcm_dvd)
VIDEO_DEC=(hevc h264 av1 vp9 mpeg2video mpeg4 vc1)
SUB_DEC=(subrip srt ass ssa movtext)
ENCODERS=(ac3 eac3 subrip srt)
PARSERS=(hevc h264 av1 vp9 mpegvideo mpeg4video vc1 aac aac_latm ac3 dca mlp flac opus vorbis mpegaudio)
BSFS=(extract_extradata aac_adtstoasc hevc_mp4toannexb h264_mp4toannexb av1_frame_split vp9_superframe_split)
FILTERS=(aresample aformat anull atrim abuffer abuffersink format null trim buffer buffersink
         crop hflip vflip transpose pan)

./configure \
    --prefix="$WORK/install" \
    --extra-version=cine-lite \
    --pkg-config-flags=--static --extra-ldflags=-static \
    --enable-static --disable-shared --enable-small \
    --disable-debug --disable-doc --disable-network --disable-autodetect \
    --disable-everything --disable-avdevice --disable-ffplay \
    --enable-ffmpeg --enable-ffprobe --enable-zlib \
    --enable-swresample \
    --enable-protocol="$(join "${PROTOCOLS[@]}")" \
    --enable-demuxer="$(join "${DEMUXERS[@]}")" \
    --enable-muxer="$(join "${MUXERS[@]}")" \
    --enable-decoder="$(join "${AUDIO_DEC[@]}" "${VIDEO_DEC[@]}" "${SUB_DEC[@]}")" \
    --enable-encoder="$(join "${ENCODERS[@]}")" \
    --enable-parser="$(join "${PARSERS[@]}")" \
    --enable-bsf="$(join "${BSFS[@]}")" \
    --enable-filter="$(join "${FILTERS[@]}")"

make -j"$JOBS"
strip -s ffmpeg.exe ffprobe.exe
cp -f ffmpeg.exe ffprobe.exe "$OUT/"
ls -la "$OUT/ffmpeg.exe" "$OUT/ffprobe.exe"
"$OUT/ffmpeg.exe" -hide_banner -version | head -1
