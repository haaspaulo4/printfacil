"""
delay_capture.py - Captura de tela com temporizador (delay capture).

Fornece funções para realizar a captura após um determinado número de segundos,
exibindo um feedback visual simples ou reproduzindo um som de contagem regressiva.
"""

import time
import threading
import loguru
import capture  # Usa o módulo de captura existente

logger = loguru.logger.bind(name="delay_capture")


def capture_with_delay(seconds: float = 3.0, callback=None) -> None:
    """
    Executa a captura de tela após um delay especificado em uma thread separada.
    Se um callback for fornecido, ele será chamado com o resultado da captura (Image.Image).
    """
    logger.info(f"Temporizador ativado: capturando em {seconds} segundos...")

    def _worker():
        # Contagem regressiva simples no log
        for r in range(int(seconds), 0, -1):
            logger.info(f"Capturando em {r}s...")
            time.sleep(1.0)

        # Fração restante do segundo
        fraction = seconds - int(seconds)
        if fraction > 0:
            time.sleep(fraction)

        logger.info("Temporizador esgotado! Capturando...")
        try:
            # Captura a tela usando o módulo de captura nativo do projeto
            img = capture.capture_fullscreen()
            if callback:
                callback(img)
        except Exception as e:
            logger.error(f"Erro ao capturar tela após delay: {e}")
            if callback:
                callback(None)

    threading.Thread(target=_worker, daemon=True).start()
