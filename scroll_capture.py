"""
scroll_capture.py - Captura de tela rolante (scrolling capture).

Captura janelas roláveis em sequência e faz a costura (stitching) automática das imagens
utilizando NumPy para encontrar a sobreposição perfeita de pixels, ignorando cabeçalhos,
rodapés e barras de rolagem estáticas.
"""

import time
import threading
import numpy as np
from PIL import Image
import mss
import loguru

# Se win32 estiver disponível, importamos para automação e controle fino
try:
    import win32gui
    import win32con
    import win32api
    import window_info
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False

logger = loguru.logger.bind(name="scroll_capture")


def simulate_page_down():
    """Simula o pressionamento da tecla Page Down globalmente usando a API do Windows."""
    if not HAS_WIN32:
        logger.warning("win32 não disponível. Não é possível enviar comandos de teclado.")
        return False
    try:
        # Envia Page Down (VK_NEXT) pressionar e soltar
        win32api.keybd_event(win32con.VK_NEXT, 0, 0, 0)
        time.sleep(0.05)
        win32api.keybd_event(win32con.VK_NEXT, 0, win32con.KEYEVENTF_KEYUP, 0)
        return True
    except Exception as e:
        logger.error(f"Erro ao simular Page Down: {e}")
        return False


def find_best_overlap(img1: Image.Image, img2: Image.Image, header: int = 80, footer: int = 50, scrollbar: int = 40) -> int:
    """
    Encontra a melhor altura de sobreposição (overlap_height) entre img1 (anterior) e img2 (atual).
    O rodapé de img1 deve se alinhar com o topo de img2.
    Retorna o número de pixels de sobreposição. Se não encontrar, retorna 0.
    """
    w, h = img1.size

    # Converte para escala de cinza para processamento rápido
    gray1 = np.array(img1.convert("L"))
    gray2 = np.array(img2.convert("L"))

    # Define a região útil de comparação (ignora cabeçalhos, rodapés e barra de rolagem lateral)
    y_start = max(0, header)
    y_end = max(y_start + 10, h - footer)
    x_start = max(0, 10)
    x_end = max(x_start + 10, w - scrollbar)

    # Extrai as regiões úteis
    g1_use = gray1[y_start:y_end, x_start:x_end]
    g2_use = gray2[y_start:y_end, x_start:x_end]

    use_h, use_w = g1_use.shape
    if use_h < 20 or use_w < 20:
        logger.warning("Área útil de comparação muito pequena para costurar.")
        return 0

    # Amostra colunas para acelerar o cálculo (por exemplo, 1 a cada 4 colunas)
    sample_step = max(1, use_w // 100)
    g1_sample = g1_use[:, ::sample_step]
    g2_sample = g2_use[:, ::sample_step]

    best_overlap = 0
    min_mae = float("inf")
    all_matches = []

    # Procuramos sobreposição 'overlap' (em pixels da área útil)
    # A rolagem mínima esperada é de pelo menos 30 pixels
    min_overlap_p = 30
    max_overlap_p = use_h - 30

    if max_overlap_p <= min_overlap_p:
        return 0

    # Calcula MAE para todas as sobreposições possíveis
    for overlap in range(min_overlap_p, max_overlap_p):
        diff = np.abs(g1_sample[-overlap:, :] - g2_sample[:overlap, :])
        mae = np.mean(diff)
        all_matches.append((mae, overlap))

    if not all_matches:
        return 0

    # Ordena pelo menor MAE
    all_matches.sort(key=lambda x: x[0])
    best_mae = all_matches[0][0]

    # Se o menor erro for muito alto (acima de 15 tons de cinza), sem match confiável
    if best_mae > 15.0:
        logger.debug(f"Menor MAE encontrado ({best_mae:.2f}) excede o limiar de confiança. Sem costura precisa.")
        return 0

    # Filtra os que estão muito próximos do melhor MAE (tolerância de 1.5 tons de cinza)
    # E escolhe o de maior overlap (menor deslocamento físico do scroll)
    good_matches = [m for m in all_matches if m[0] <= best_mae + 1.5]
    good_matches.sort(key=lambda x: x[1], reverse=True)

    best_overlap = good_matches[0][1]

    # Mapeia de volta para as coordenadas reais da imagem
    scroll_delta = use_h - best_overlap
    return scroll_delta


def stitch_images(images: list, header: int = 80, footer: int = 50, scrollbar: int = 40) -> Image.Image:
    """
    Costura uma lista de imagens capturadas sequencialmente em uma única imagem longa.
    Preserva o cabeçalho e rodapé da primeira e última imagem, respectivamente.
    """
    if not images:
        raise ValueError("Lista de imagens vazia.")
    if len(images) == 1:
        return images[0]

    first_img = images[0]
    w, h = first_img.size

    # Começamos com a primeira imagem inteira
    result_img = first_img

    for i in range(1, len(images)):
        next_img = images[i]

        # Encontra o quanto o conteúdo desceu nesta transição
        delta = find_best_overlap(result_img, next_img, header, footer, scrollbar)

        if delta <= 10:
            # Se não houve rolagem ou não detectamos, apenas colamos a imagem abaixo com corte do cabeçalho
            logger.warning(f"Sem transição detectada na página {i}. Usando fallback de concatenação simples.")
            delta = h - header - footer

        # O novo pedaço a ser adicionado é de next_img[header + delta : -footer]
        # Mas para simplificar e garantir precisão:
        # Nós recortamos da imagem atual o pedaço que vai de (h - footer - delta) até o fim (incluindo rodapé)
        # E removemos o rodapé antigo da imagem acumulada.

        curr_w, curr_h = result_img.size

        # Crop do novo pedaço da próxima imagem (tirando o cabeçalho redundante e o conteúdo que já apareceu)
        # O topo do novo pedaço começa em: header + delta
        # Queremos manter o rodapé da nova imagem
        new_piece = next_img.crop((0, header + delta, w, h))
        new_piece_h = h - (header + delta)

        # Remove o rodapé da imagem atual acumulada para colar o novo pedaço por cima
        base_without_footer = result_img.crop((0, 0, w, curr_h - footer))

        # Cria uma nova imagem longa acumulada
        stitched_h = (curr_h - footer) + new_piece_h
        new_canvas = Image.new("RGB", (w, stitched_h))

        new_canvas.paste(base_without_footer, (0, 0))
        new_canvas.paste(new_piece, (0, curr_h - footer))

        result_img = new_canvas
        logger.info(f"Página {i} costurada com sucesso. Delta de rolagem: {delta}px. Altura total acumulada: {stitched_h}px.")

    return result_img


def capture_scrolling_window(pages: int = 5, delay: float = 0.5, header: int = 100, footer: int = 80) -> Image.Image:
    """
    Captura uma janela ativa rolando-a automaticamente e costurando os frames.
    """
    if not HAS_WIN32:
        logger.error("win32 não disponível. scrolling capture precisa do Windows.")
        return None

    # 1) Obtém a janela em foco
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        logger.error("Nenhuma janela em foco encontrada para capturar.")
        return None

    title = win32gui.GetWindowText(hwnd)
    logger.info(f"Iniciando captura rolante na janela: '{title}' (páginas máximas: {pages})")

    # 2) Obtém a geometria da janela na tela
    try:
        rect = window_info.get_window_rect(hwnd)
    except Exception as e:
        logger.error(f"Não foi possível obter o rect da janela: {e}")
        return None

    x1, y1, x2, y2 = rect
    width = x2 - x1
    height = y2 - y1

    if width <= 100 or height <= 100:
        logger.error(f"Janela com dimensões muito pequenas para captura: {width}x{height}")
        return None

    captured_images = []

    with mss.mss() as sct:
        monitor = {"top": y1, "left": x1, "width": width, "height": height}

        for p in range(pages):
            logger.info(f"Capturando página {p + 1}/{pages}...")

            # Traz a janela para foco absoluto antes de capturar e rolar
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass

            time.sleep(0.1)

            # Captura o frame atual
            sct_img = sct.grab(monitor)
            img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
            captured_images.append(img)

            # Se for a última página, não rola
            if p == pages - 1:
                break

            # Rola a página para baixo
            logger.debug("Enviando comando de rolagem (Page Down)...")
            simulate_page_down()

            # Aguarda a renderização do scroll
            time.sleep(delay)

    logger.info(f"Captura concluída. {len(captured_images)} frames capturados. Iniciando costura...")

    try:
        final_img = stitch_images(captured_images, header=header, footer=footer)
        logger.info("Costura de tela rolante finalizada com sucesso!")
        return final_img
    except Exception as e:
        logger.error(f"Falha ao costurar imagens: {e}")
        # Retorna a primeira imagem capturada como fallback de segurança
        return captured_images[0] if captured_images else None
