"""
llm.py - Cliente LLM para extração estruturada de imagens (tabelas, formulários,
texto misto). Compatível com qualquer endpoint estilo OpenAI Chat Completions
(via HTTP). Sem dependências novas - só urllib stdlib.

Configuração lida de config['llm']:
  - base_url: ex. "https://api.openai.com/v1" ou "https://Omni.haasgrow.tech/v1"
  - model:    ex. "gpt-4o-mini", "haas-free", "claude-haiku-4-5-20251001"
  - api_key:  começa com "sk-..." ou outro prefixo do provedor
  - enabled:  bool, master switch

Uso típico:
  from PIL import Image
  result = llm.extract_structured(image)  # devolve Markdown
  # ou:
  result = llm.chat_text("resuma: ...", system="Você é assistente...")

Falhas são SEMPRE silenciosas para o chamador (retornam None). Quem
chamar deve logar via loguru se quiser. NUNCA ecoa a API key em logs.

Privacidade:
  - A imagem é enviada em base64 (data URL) para o provedor. Documente isso
    na UI ("a imagem sai do seu PC para o provedor LLM configurado").
  - Se redact estiver ativo, recomenda-se rodar redact primeiro para
    censurar dados sensíveis antes de enviar.
"""
from __future__ import annotations

import base64
import io
import json
import mimetypes
import uuid
from typing import Optional
from urllib import error as urlerr
from urllib import request as urlreq

from loguru import logger

import config


# ---------- helpers internos ----------

def _llm_settings() -> tuple[str, str, str, bool]:
    """Lê (base_url, model, api_key, enabled) do config."""
    try:
        data = config.load().get("llm", {}) or {}
    except Exception:
        data = {}
    base_url = (data.get("base_url") or "").rstrip("/")
    model = (data.get("model") or "").strip()
    api_key = (data.get("api_key") or "").strip()
    enabled = bool(data.get("enabled", False))
    return base_url, model, api_key, enabled


def _is_configured() -> bool:
    base_url, model, api_key, enabled = _llm_settings()
    return enabled and bool(base_url) and bool(model) and bool(api_key)


def _post_json(url: str, payload: dict, api_key: str, timeout: int = 60) -> dict:
    """POST JSON com Bearer auth. Lança HTTPError/URLError pro caller tratar."""
    data = json.dumps(payload).encode("utf-8")
    req = urlreq.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {api_key}")
    with urlreq.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
    return json.loads(body)


# ---------- imagem -> data URL ----------

def _image_to_data_url(image, max_side: int = 1568) -> str:
    """
    Codifica PIL.Image em data URL (base64).
    Reduz para max_side (limite de muitos provedores de visão). Mantém aspect ratio.
    """
    if not getattr(image, "size", None):
        raise ValueError("objeto não é PIL.Image")
    w, h = image.size
    scale = min(1.0, max_side / max(w, h))
    if scale < 1.0:
        image = image.resize((int(w * scale), int(h * scale)), getattr(image, "LANCZOS", 1))
    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=True)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    mime, _ = mimetypes.guess_type("x.png")
    mime = mime or "image/png"
    return f"data:{mime};base64,{encoded}"


# ---------- API pública ----------

SYSTEM_PROMPT_EXTRACT = (
    "Você é um assistente de extração de dados visuais. Analise a imagem e "
    "produza uma representação em Markdown:\n"
    "- Texto solto: como parágrafos ou bullets.\n"
    "- Tabelas: como tabelas Markdown (| col1 | col2 |...|).\n"
    "- Formulários/campos: como blocos '**Campo:** valor'.\n"
    "- NÃO invente informação que não esteja visível. Se incerto, escreva [ilegível].\n"
    "- Responda APENAS o Markdown resultante, sem preâmbulo."
)


def extract_structured(
    image,
    system_prompt: str = SYSTEM_PROMPT_EXTRACT,
    model: Optional[str] = None,
    timeout: int = 60,
) -> Optional[str]:
    """
    Envia a imagem para o LLM configurado e devolve o Markdown extraído.
    Retorna None se LLM não estiver configurado, ou se a chamada falhar.
    NUNCA levanta exceção (caller é free para ignorar erros).
    """
    if not _is_configured():
        return None
    if not getattr(image, "save", None):
        return None

    base_url, default_model, api_key, _ = _llm_settings()
    chosen_model = (model or default_model).strip()

    try:
        data_url = _image_to_data_url(image)
    except Exception as e:
        logger.warning("llm: falha ao codificar imagem: {}", e)
        return None

    payload = {
        "model": chosen_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Extraia o conteúdo desta imagem em Markdown."},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ],
        "temperature": 0.2,
    }
    url = f"{base_url}/chat/completions"

    try:
        resp = _post_json(url, payload, api_key, timeout=timeout)
    except urlerr.HTTPError as e:
        # NÃO ecoar a api_key (Bearer header) nem a URL completa com query
        try:
            body = e.read().decode("utf-8", errors="ignore")[:200]
        except Exception:
            body = ""
        logger.warning("llm: HTTP {} (modelo={}): {}", e.code, chosen_model, body)
        return None
    except urlerr.URLError as e:
        logger.warning("llm: sem rede: {}", e.reason)
        return None
    except (TimeoutError, json.JSONDecodeError, OSError) as e:
        logger.warning("llm: erro: {}: {}", type(e).__name__, e)
        return None

    try:
        return resp["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        logger.warning("llm: resposta em formato inesperado: {}", e)
        return None


def chat_text(
    user_text: str,
    system: str = "Você é um assistente útil e conciso.",
    model: Optional[str] = None,
    timeout: int = 30,
) -> Optional[str]:
    """
    Chat de texto puro (sem imagem). Útil para reformatar o resultado do OCR
    (ex: pedir pra quebrar em seções, traduzir, simplificar).
    Retorna None se LLM não estiver configurado, ou se a chamada falhar.
    """
    if not _is_configured():
        return None
    if not user_text or not user_text.strip():
        return None

    base_url, default_model, api_key, _ = _llm_settings()
    chosen_model = (model or default_model).strip()
    payload = {
        "model": chosen_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user_text},
        ],
        "temperature": 0.3,
    }
    url = f"{base_url}/chat/completions"
    try:
        resp = _post_json(url, payload, api_key, timeout=timeout)
    except (urlerr.HTTPError, urlerr.URLError, TimeoutError, OSError) as e:
        logger.warning("llm chat_text: {}", e)
        return None
    try:
        return resp["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return None


def test_connection() -> tuple[bool, str]:
    """
    Valida a config LLM. Faz um chat minimo "responda 'ok'".
    Retorna (ok, mensagem). msg nunca inclui a key.
    """
    base_url, model, api_key, enabled = _llm_settings()
    if not enabled:
        return False, "LLM desativado. Ative nas Configurações."
    if not base_url or not model or not api_key:
        return False, "Preencha base_url, model e api_key."

    payload = {
        "model": model,
        "messages": [
            {"role": "user", "content": "responda apenas: ok"},
        ],
        "max_tokens": 5,
        "temperature": 0,
    }
    try:
        resp = _post_json(f"{base_url}/chat/completions", payload, api_key, timeout=15)
    except urlerr.HTTPError as e:
        try:
            body = e.read().decode("utf-8", errors="ignore")[:150]
        except Exception:
            body = ""
        return False, f"HTTP {e.code}: {body}"
    except urlerr.URLError as e:
        return False, f"Sem rede: {e.reason}"
    except (TimeoutError, json.JSONDecodeError, OSError) as e:
        return False, f"Erro: {type(e).__name__}: {e}"

    try:
        content = resp["choices"][0]["message"]["content"]
        return True, f"OK (modelo {model} respondeu: {content[:40]!r})"
    except (KeyError, IndexError, TypeError):
        return True, "OK (resposta recebida, formato incomum)"
