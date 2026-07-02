"""
Módulo de Reconhecimento Óptico de Caracteres (OCR) usando EasyOCR.
"""
import threading
from PIL import Image
import numpy as np
import pyperclip
from loguru import logger

# Inicialização tardia (lazy) para não travar a inicialização do app principal
_reader = None
_lock = threading.Lock()


def get_reader():
    """Retorna a instância do EasyOCR Reader de forma segura entre threads."""
    global _reader
    import easyocr  # Importa apenas se for usado
    with _lock:
        if _reader is None:
            logger.info("Inicializando EasyOCR (pode levar alguns segundos no primeiro uso)...")
            _reader = easyocr.Reader(['pt', 'en'], gpu=False)
            logger.info("EasyOCR inicializado com sucesso!")
        return _reader


def extract_text_from_image(img: Image.Image) -> str:
    """Extrai texto de um objeto PIL.Image e copia para o clipboard."""
    try:
        img_np = np.array(img.convert("RGB"))
        reader = get_reader()
        results = reader.readtext(img_np)
        extracted_text = "\n".join([text for (_, text, _) in results])
        if extracted_text.strip():
            pyperclip.copy(extracted_text)
            logger.success(f"OCR Concluído! Texto copiado: {repr(extracted_text[:60])}...")
            return extracted_text
        else:
            logger.warning("Nenhum texto detectado na imagem.")
            return ""
    except Exception as e:
        logger.error(f"Falha ao rodar o OCR: {e}")
        return ""
