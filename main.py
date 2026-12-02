"""Analizador Cine en Casa — punto de entrada.

Desarrollo:  python main.py
Compilar:    .\\build_exe.ps1   (PyInstaller --onedir: arranque en menos de 1 s)
"""
import os
import sys


def main() -> int:
    if os.name == "nt":
        # Agrupa la ventana con su propio ícono en la barra de tareas (no el de python.exe)
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AnalizadorCine.App")
        except (AttributeError, OSError):
            pass
    from cine.ui import run   # import diferido: nada pesado antes de crear la app
    return run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
