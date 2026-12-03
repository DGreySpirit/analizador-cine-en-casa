"""Glosario traductor: siglas técnicas explicadas en español sencillo."""

GLOSSARY: dict[str, str] = {
    "HEVC/x265": "Códec de video moderno (también llamado H.265). «x265» es el programa que lo genera. "
                 "Ocupa la mitad que H.264 con la misma calidad y es el estándar del 4K HDR. Tu TV lo reproduce nativo.",
    "AV1": "Códec de video libre y muy eficiente (usado por Netflix/YouTube). Compatible con tu S90C.",
    "AVC/H.264": "Códec de video más antiguo y universal (x264). Funciona en todo, pero suele venir en 1080p y "
                 "sin HDR, así que no aprovecha tu panel 4K.",
    "Dolby Vision": "Sistema HDR de Dolby con metadatos escena por escena. Los TV Samsung NO lo soportan; "
                    "por eso importa el «perfil»: algunos traen una capa HDR10 de respaldo y otros no.",
    "DV Profile 8.1": "Dolby Vision «híbrido»: la imagen base es HDR10 normal y encima va la capa Dolby Vision. "
                      "Tu Samsung ignora la capa DV y usa la HDR10, sin perder calidad. ✔",
    "DV Profile 5": "Dolby Vision «puro» (típico de streaming). No trae capa HDR10: en un Samsung se ve con colores "
                    "verdes/morados. ✘ Evítalo.",
    "HDR10": "El HDR estándar: más brillo, negros profundos y color amplio (BT.2020, 10-bit). Tu OLED lo aprovecha al máximo.",
    "HDR10+": "HDR10 con metadatos dinámicos (escena por escena), creado por Samsung. Es el mejor HDR para tu TV.",
    "HLG": "HDR pensado para TV en vivo/broadcast. Compatible.",
    "SDR": "Rango dinámico estándar (imagen «normal», sin HDR). Se ve bien, pero desaprovecha el OLED.",
    "10-bit": "Profundidad de color: 1.070 millones de colores (vs 16,7 millones en 8-bit). Evita bandas en degradados.",
    "MLP FBA / TrueHD": "Dolby TrueHD: audio sin pérdida de los Blu-ray (MediaInfo lo llama «MLP FBA»; con «16-ch» "
                        "lleva Atmos). El USB de los TV Samsung NO lo reproduce: la pista queda muda.",
    "DTS / DTS-HD MA / DTS:X": "Familia de audio DTS (DTS-HD MA = sin pérdida; DTS:X = versión con objetos 3D). "
                               "Los TV Samsung actuales no decodifican ni transmiten DTS por USB: queda muda.",
    "E-AC-3": "Dolby Digital Plus (DD+/DDP). El audio de streaming. Tu TV lo pasa intacto a la barra por eARC. "
              "Si dice «JOC» o «Atmos», trae sonido de techo real.",
    "AC-3": "Dolby Digital clásico (DD 5.1). Compatible universal: activa voces centradas y altavoces traseros.",
    "Dolby Atmos / JOC": "Atmos agrega sonido «de altura» (techo). En E-AC-3 se indica como JOC (Joint Object Coding). "
                         "Con tu HW-Q930C activa los 4 parlantes superiores reales (9.1.4).",
    "AAC / Opus": "Códecs de audio comprimido. En estéreo van bien; en 5.1/7.1 el reproductor USB de Samsung suele "
                  "mezclar mal los canales (voces al parlante derecho).",
    "REMUX": "Copia exacta del Blu-ray, sin recomprimir: máxima calidad de imagen y audio (archivos de 40-90 GB). "
             "Suelen traer TrueHD/DTS, así que revisa si hay pista AC-3/E-AC-3 de respaldo.",
    "BDRip": "Blu-ray recomprimido a un tamaño menor (BDRip/BRRip). Buena calidad, menos peso que un REMUX.",
    "WEB-DL": "Descarga directa de una plataforma de streaming, sin recomprimir. Normalmente E-AC-3 (a veces Atmos) "
              "y, si es Dolby Vision, revisa que no sea Perfil 5.",
    "WEBRip": "Captura recomprimida de streaming; algo menos de calidad que un WEB-DL.",
    "PGS": "Subtítulos de imagen de los Blu-ray (S_HDMV/PGS). Son dibujos, no texto: en TV Samsung por USB suelen "
           "fallar o verse mal.",
    "VobSub": "Subtítulos de imagen de los DVD. Igual que PGS: compatibilidad irregular en Samsung.",
    "UTF-8": "Subtítulos de texto (SRT, S_TEXT/UTF8, ASS). El TV los reproduce sin problemas y se ven nítidos.",
    "Forced": "Subtítulos «forzados»: solo traducen carteles o diálogos en otro idioma (ej. élfico). No son la "
              "película completa.",
    "SDH": "Subtítulos para sordos: incluyen descripciones de sonidos ([música], [disparo]).",
    "eARC / Pass-through": "eARC es el canal HDMI que manda el audio del TV a la barra con máxima calidad. "
                           "«Transferencia/Pass-through» hace que el TV no toque el audio y lo envíe tal cual.",
    "WEB": "Release de streaming sin especificar si es WEB-DL o WEBRip.",
    "BluRay Encode": "Encode a partir de Blu-ray (similar a BDRip).",
    "HDTV": "Grabado de una emisión de TV. Calidad variable.",
    "DVDRip": "Copia desde DVD: definición estándar.",
}


def glossary_html(detected: list[str]) -> str:
    def item(term: str, hl: bool) -> str:
        cls = "hl" if hl else ""
        return (f"<div class='{cls}' style='margin:0 0 12px 0'><b style='color:#DF5830'>{term}</b><br>"
                f"<span style='color:#1C1917'>{GLOSSARY[term]}</span></div>")

    det = [t for t in detected if t in GLOSSARY]
    parts = []
    if det:
        parts.append("<p style='color:#57534E;letter-spacing:1px;font-size:11px'>DETECTADO EN ESTE ANÁLISIS</p>")
        parts += [item(t, True) for t in det]
        parts.append("<hr style='border:0;border-top:1px solid #DCD7CE'>")
    parts.append("<p style='color:#57534E;letter-spacing:1px;font-size:11px'>GLOSARIO COMPLETO</p>")
    parts += [item(t, False) for t in GLOSSARY if t not in det]
    return "".join(parts)
