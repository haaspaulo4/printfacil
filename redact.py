"""
redact.py - Auto-redact de dados sensíveis em screenshots.

Pipeline: image_pil -> EasyOCR.readtext -> regex nos textos -> blur gaussiano
nos bboxes retornados pelo OCR. Retorna nova image com regiões sensíveis
desfocadas.

Regras suportadas (todas configuraveis via config['redact']['rules']):
- cpf:     XXX.XXX.XXX-XX (com validação dos dígitos verificadores)
- cnpj:    XX.XXX.XXX/XXXX-XX (com validação)
- email:   padrão RFC-ish
- telefone: BR com DDD (10-11 dígitos, com ou sem formatação)
- cartao:  13-19 dígitos com validação Luhn
- pix:     chaves CPF/CNPJ/e-mail/celular/aleatória (>=32 chars só dígitos)

NUNCA loga os valores detectados. Logs só dizem "N regiões redacted".
Falha de OCR ou de qualquer regra -> imagem original retorna intacta.
"""
from __future__ import annotations

import re
import threading
from typing import List, Optional, Tuple

import numpy as np
from loguru import logger
from PIL import Image, ImageFilter

# ---------- singleton do EasyOCR reader ----------
_reader_lock = threading.Lock()
_reader = None
_reader_init_failed = False


def _get_reader():
    """Inicializa EasyOCR sob demanda (singleton thread-safe)."""
    global _reader, _reader_init_failed
    if _reader is not None:
        return _reader
    if _reader_init_failed:
        return None  # já tentamos antes e falhou; não tenta de novo a cada call
    with _reader_lock:
        if _reader is not None:
            return _reader
        try:
            import easyocr  # import lazy pra não travar startup
            _reader = easyocr.Reader(["pt", "en"], gpu=False, verbose=False)
            return _reader
        except Exception as e:
            logger.warning("EasyOCR indisponível para redact: {}", e)
            _reader_init_failed = True
            return None


# ---------- validadores (puros, sem regex) ----------

def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _validar_cpf(cpf: str) -> bool:
    cpf = _digits(cpf)
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    # dv1
    s = sum(int(cpf[i]) * (10 - i) for i in range(9))
    d1 = (s * 10) % 11
    d1 = 0 if d1 == 10 else d1
    # dv2
    s = sum(int(cpf[i]) * (11 - i) for i in range(10))
    d2 = (s * 10) % 11
    d2 = 0 if d2 == 10 else d2
    return cpf[9] == str(d1) and cpf[10] == str(d2)


def _validar_cnpj(cnpj: str) -> bool:
    cnpj = _digits(cnpj)
    if len(cnpj) != 14 or cnpj == cnpj[0] * 14:
        return False
    pesos1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    pesos2 = [6] + pesos1
    s = sum(int(cnpj[i]) * pesos1[i] for i in range(12))
    d1 = s % 11
    d1 = 0 if d1 < 2 else 11 - d1
    s = sum(int(cnpj[i]) * pesos2[i] for i in range(13))
    d2 = s % 11
    d2 = 0 if d2 < 2 else 11 - d2
    return cnpj[12] == str(d1) and cnpj[13] == str(d2)


def _validar_cartao(num: str) -> bool:
    """Luhn."""
    n = _digits(num)
    if not (13 <= len(n) <= 19):
        return False
    total = 0
    for i, ch in enumerate(reversed(n)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


# ---------- padrões regex compilados ----------

_PATTERNS = {
    # cpf com ou sem pontuação; boundary em não-dígito
    "cpf": re.compile(r"(?<!\d)(?:\d{3}\.?\d{3}\.?\d{3}-?\d{2})(?!\d)"),
    "cnpj": re.compile(r"(?<!\d)(?:\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2})(?!\d)"),
    "email": re.compile(
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
    ),
    # BR: DDD(2) + número(8 ou 9). Aceita espaços, parênteses, hífen
    "telefone": re.compile(
        r"(?<!\d)(?:\(?0?\d{2}\)?\s?)?9?\d{4}[-\s]?\d{4}(?!\d)"
    ),
    # Cartão: 13-19 dígitos (com ou sem separadores). Luhn valida depois.
    "cartao": re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)"),
    # Pix aleatório: >=32 chars só dígitos (UUID-like)
    "pix": re.compile(r"(?<!\d)\d{32,}(?!\d)"),
}

_VALIDATORS = {
    "cpf": _validar_cpf,
    "cnpj": _validar_cnpj,
    "cartao": _validar_cartao,
    # email, telefone, pix: regex já é restritivo o suficiente
}


def _match_rules(text: str, rules: List[str]) -> List[str]:
    """Retorna lista de matches encontrados no texto para as regras ativas."""
    found = []
    for rule in rules:
        pat = _PATTERNS.get(rule)
        if not pat:
            continue
        for m in pat.finditer(text):
            value = m.group(0)
            validator = _VALIDATORS.get(rule)
            if validator and not validator(value):
                continue
            found.append((rule, m.start(), m.end()))
    return found


# ---------- bbox helpers ----------

def _expand_bbox(
    bbox: Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int], Tuple[int, int]],
    image_w: int,
    image_h: int,
    margin: int = 4,
) -> Tuple[int, int, int, int]:
    """EasyOCR devolve bbox como 4 pontos ((x,y),...). Expande margin e clampa."""
    xs = [p[0] for p in bbox]
    ys = [p[1] for p in bbox]
    x0 = max(0, min(xs) - margin)
    y0 = max(0, min(ys) - margin)
    x1 = min(image_w, max(xs) + margin)
    y1 = min(image_h, max(ys) + margin)
    return (x0, y0, x1, y1)


def _merge_bboxes(
    bboxes: List[Tuple[int, int, int, int]],
    distance: int = 8,
) -> List[Tuple[int, int, int, int]]:
    """Une bboxes próximos (mesma linha de texto, com espaço entre palavras).
    Dois retângulos são mesclados se a distância entre eles for menor que `distance`.
    """
    if not bboxes:
        return []

    bboxes = sorted(bboxes, key=lambda b: (b[1], b[0]))
    merged = [list(bboxes[0])]

    for cur in bboxes[1:]:
        prev = merged[-1]
        # Sobreposição ou proximidade vertical e horizontal
        horizontal_gap = cur[0] - prev[2]  # cur.left - prev.right
        vertical_overlap = min(cur[3], prev[3]) - max(cur[1], prev[1])
        if horizontal_gap <= distance and vertical_overlap > 0:
            # Mescla
            prev[0] = min(prev[0], cur[0])
            prev[1] = min(prev[1], cur[1])
            prev[2] = max(prev[2], cur[2])
            prev[3] = max(prev[3], cur[3])
        else:
            merged.append(list(cur))

    return [tuple(b) for b in merged]


# ---------- API pública ----------

def is_enabled() -> bool:
    """Lê config e decide se redact deve rodar."""
    try:
        import config as _cfg
        data = _cfg.load()
        if not data.get("redact", {}).get("enabled", False):
            return False
        rules = data.get("redact", {}).get("rules", [])
        return bool(rules)
    except Exception:
        return False


def active_rules() -> List[str]:
    """Regras ativas do config (na ordem do schema)."""
    try:
        import config as _cfg
        data = _cfg.load()
        rules = data.get("redact", {}).get("rules", [])
        if isinstance(rules, list):
            return [r for r in rules if r in _PATTERNS]
        if isinstance(rules, str):
            return [r.strip() for r in rules.split(",") if r.strip() in _PATTERNS]
        return []
    except Exception:
        return []


def redact_image(
    image: Image.Image,
    rules: Optional[List[str]] = None,
    blur_radius: int = 12,
    margin: int = 4,
) -> Image.Image:
    """
    Aplica blur gaussiano nas regiões de dados sensíveis detectados via OCR.

    Args:
        image: PIL.Image de entrada. Não é mutada.
        rules: lista de regras (default: lê do config). Se vazia, retorna cópia sem modificação.
        blur_radius: raio do GaussianBlur (maior = mais desfocado).
        margin: pixels extras em volta de cada bbox detectado.

    Returns:
        Nova PIL.Image com as regiões sensíveis borradas. Em caso de falha
        (EasyOCR indisponível, image inválida), retorna cópia da original.
    """
    if image is None or not getattr(image, "size", None):
        return image

    if rules is None:
        rules = active_rules()
    if not rules:
        return image.copy() if hasattr(image, "copy") else image

    reader = _get_reader()
    if reader is None:
        # Sem OCR, não temos como detectar -> retorna intacta (fail-safe)
        return image.copy() if hasattr(image, "copy") else image

    try:
        # EasyOCR espera numpy array
        arr = np.array(image.convert("RGB"))
        results = reader.readtext(arr)
    except Exception as e:
        logger.warning("redact: OCR falhou: {}", e)
        return image.copy() if hasattr(image, "copy") else image

    if not results:
        return image.copy() if hasattr(image, "copy") else image

    # results = [(bbox, text, conf), ...]
    bboxes: List[Tuple[int, int, int, int]] = []
    w, h = image.size
    for bbox, text, _conf in results:
        if not text or not text.strip():
            continue
        matches = _match_rules(text, rules)
        if matches:
            bboxes.append(_expand_bbox(bbox, w, h, margin=margin))

    if not bboxes:
        return image.copy() if hasattr(image, "copy") else image

    merged = _merge_bboxes(bboxes, distance=margin * 2)
    logger.info("redact: {} regiões detectadas", len(merged))

    # Aplica blur apenas nas regiões
    out = image.copy().convert("RGB")
    mask = Image.new("L", (w, h), 0)
    from PIL import ImageDraw
    draw = ImageDraw.Draw(mask)
    for box in merged:
        draw.rectangle(box, fill=255)
    blurred = out.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    out.paste(blurred, mask=mask)
    return out
