"""
Módulo de captura de tela e manipulação de clipboard.
"""
import os
import subprocess
from pathlib import Path
from datetime import datetime
import mss
from PIL import Image
from loguru import logger

SAVE_DIR = Path.home() / "Pictures" / "printfacil"
SAVE_DIR.mkdir(parents=True, exist_ok=True)


def capture_fullscreen() -> Image.Image:
    """Captura a tela inteira e retorna um PIL.Image."""
    with mss.MSS() as sct:
        if len(sct.monitors) < 2:
            raise RuntimeError("Nenhum monitor detectado")
        monitor = sct.monitors[1]
        shot = sct.grab(monitor)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def save_image(img: Image.Image) -> Path:
    """Salva a imagem na pasta de destino com timestamp.

    Força o flush do arquivo para o disco e notifica o Windows
    para que o Explorer mostre o arquivo imediatamente (evita o
    problema de 'só aparece quando fecha o programa').
    """
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = SAVE_DIR / f"print_{timestamp}.png"

    # Salva em modo binário explícito para garantir flush imediato
    img.save(path, "PNG", optimize=False)
    path_str = str(path.resolve())

    # Força o flush do arquivo no nível do sistema operacional
    try:
        with open(path, "rb") as f:
            os.fsync(f.fileno())
    except Exception:
        pass

    # Notifica o Windows Explorer que o arquivo mudou (atualiza visualização)
    try:
        # SHCNE_CREATE = 0x00000002, SHCNF_PATH = 0x0005
        subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"$s = New-Object -ComObject Shell.Application; "
             f"$folder = $s.NameSpace((Split-Path '{path_str}')); "
             f"$folder.ParseName((Split-Path '{path_str}' -Leaf))"],
            check=False, capture_output=True
        )
    except Exception:
        pass

    return path


def copy_to_clipboard(img: Image.Image):
    """Copia a imagem para a área de transferência do Windows via PowerShell."""
    tmp = SAVE_DIR / "_tmp_clipboard.png"
    img.save(tmp, "PNG")
    try:
        with open(tmp, "rb") as f:
            os.fsync(f.fileno())
    except Exception:
        pass
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", f'Set-Clipboard -Path "{tmp}"'],
        check=False, capture_output=True
    )
    if result.returncode != 0:
        logger.warning(f"PowerShell retornou código {result.returncode}: {result.stderr.decode(errors='ignore')}")
    try:
        tmp.unlink(missing_ok=True)
    except Exception:
        pass
