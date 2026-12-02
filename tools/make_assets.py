"""Genera los recursos gráficos a partir de assets/scorsese_source.png (solo en desarrollo, requiere Pillow).

    python tools/make_assets.py

Crea:
  assets/cine_icon.ico   Ícono desde assets/icon_source.png (256, 64, 48, 32, 16 px)
  assets/cine_icon.png   Versión PNG 256 px (vista previa)
  cine/scorsese_b64.py   Foto B/N embebida en base64 para la tarjeta «Me atrapaste, es cine»
"""
from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets" / "scorsese_source.png"
PIN = ROOT / "assets" / "icon_source.png"          # ilustración del ícono (fondo transparente)
SIZES = [256, 64, 48, 32, 16]


def _square_crop(img: Image.Image) -> Image.Image:
    """Cuadrado con el ancho completo (manos levantadas incluidas): se rellena abajo con negro."""
    w, h = img.size
    side = max(w, h)
    canvas = Image.new("RGB", (side, side), (0, 0, 0))
    canvas.paste(img, ((side - w) // 2, 0))
    return canvas


def _posterize_bw(img: Image.Image, size: int) -> Image.Image:
    """B/N puro de alto contraste: grises + autocontraste + suavizado + umbral (2 tonos, sin ruido)."""
    g = ImageOps.autocontrast(ImageOps.grayscale(img), cutoff=3)
    work = 512
    g = g.resize((work, work), Image.LANCZOS).filter(ImageFilter.GaussianBlur(1.8))
    g = g.point(lambda p: 255 if p > 140 else 0).filter(ImageFilter.MedianFilter(5))
    # Oculta los brazos del sillón (manchas blancas abajo a los lados): queda solo la silueta
    d = ImageDraw.Draw(g)
    d.rectangle((0, int(work * 0.52), int(work * 0.2), work), fill=0)
    d.rectangle((int(work * 0.8), int(work * 0.52), work, work), fill=0)
    # Reducción final con antialias: bordes suaves, siluetas limpias
    return g.resize((size, size), Image.LANCZOS)


def _rounded(img: Image.Image, radius_ratio: float = 0.22) -> Image.Image:
    size = img.size[0]
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=int(size * radius_ratio), fill=255)
    out = img.convert("RGBA")
    out.putalpha(ImageChops.multiply(out.getchannel("A"), mask))
    return out


def make_icon_from_pin(pin: Image.Image) -> None:
    """Ícono a partir de la ilustración con fondo transparente (assets/icon_source.png)."""
    pin = pin.convert("RGBA")
    pin = pin.crop(pin.getchannel("A").getbbox())
    side = int(max(pin.size) * 1.04)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(pin, ((side - pin.width) // 2, (side - pin.height) // 2), pin)
    frames = [canvas.resize((s, s), Image.LANCZOS) for s in SIZES]
    frames[0].save(ROOT / "assets" / "cine_icon.png")
    frames[0].save(ROOT / "assets" / "cine_icon.ico", format="ICO",
                   sizes=[(s, s) for s in SIZES], append_images=frames[1:])
    print("✓ assets/cine_icon.ico (ilustración)")


def make_icon(src: Image.Image) -> None:
    """Ícono alternativo: silueta B/N desde la foto (se usa solo si no hay icon_source.png)."""
    base = _square_crop(src)
    frames = [_rounded(_posterize_bw(base, s)) for s in SIZES]
    frames[0].save(ROOT / "assets" / "cine_icon.png")
    frames[0].save(ROOT / "assets" / "cine_icon.ico", format="ICO",
                   sizes=[(s, s) for s in SIZES], append_images=frames[1:])
    print("✓ assets/cine_icon.ico")


def make_b64(src: Image.Image) -> None:
    g = ImageOps.autocontrast(ImageOps.grayscale(src), cutoff=1)
    g = g.resize((360, int(360 * src.height / src.width)), Image.LANCZOS)
    buf = io.BytesIO()
    g.save(buf, format="JPEG", quality=84, optimize=True, progressive=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    lines = [b64[i:i + 100] for i in range(0, len(b64), 100)]
    body = "\n".join(f'    "{ln}"' for ln in lines)
    code = ('"""Foto B/N embebida (generada por tools/make_assets.py). No editar a mano."""\n\n'
            f"SCORSESE_JPEG_B64 = (\n{body}\n)\n")
    (ROOT / "cine" / "scorsese_b64.py").write_text(code, encoding="utf-8")
    print(f"✓ cine/scorsese_b64.py ({len(buf.getvalue()) // 1024} KB JPEG)")


def main() -> int:
    if not SRC.exists():
        print(f"No existe {SRC}")
        return 1
    src = Image.open(SRC).convert("RGB")
    if PIN.exists():
        make_icon_from_pin(Image.open(PIN))
    else:
        make_icon(src)
    make_b64(src)
    return 0


if __name__ == "__main__":
    sys.exit(main())
