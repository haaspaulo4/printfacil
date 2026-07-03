"""
uploader.py - Upload de screenshots para o Telegram via Bot API.

Usa apenas stdlib (urllib) para não adicionar dependências.
- send_photo(): envia PNG e retorna a URL pública https://t.me/c/<chat>/<msg>
                ou None se o token não estiver configurado.
- test_connection(): faz getMe + sendMessage("ping") para validar token+chat.

Falhas são SEMPRE silenciosas para o chamador (retornam None / False). Quem
chamar deve logar via loguru se quiser — o upload NUNCA pode bloquear o save
local do print.
"""
from __future__ import annotations

import json
import mimetypes
import uuid
from io import BytesIO
from typing import Optional, Tuple
from urllib import error as urlerr
from urllib import request as urlreq

from loguru import logger

import config

API_BASE = "https://api.telegram.org/bot{token}/{method}"


# ---------- helpers internos ----------

def _post_multipart(url: str, fields: dict, files: list) -> dict:
    """POST multipart/form-data. fields = {name: str}, files = [(name, filename, data, mime)]."""
    boundary = f"----PrintFacil{uuid.uuid4().hex}"
    body = bytearray()
    for name, value in fields.items():
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        body += str(value).encode("utf-8")
        body += b"\r\n"
    for name, filename, data, mime in files:
        body += f"--{boundary}\r\n".encode()
        body += (
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
        ).encode()
        body += f"Content-Type: {mime}\r\n\r\n".encode()
        body += data
        body += b"\r\n"
    body += f"--{boundary}--\r\n".encode()

    req = urlreq.Request(url, data=bytes(body), method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    req.add_header("Content-Length", str(len(body)))
    with urlreq.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return payload


def _post_json(url: str, payload: dict) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urlreq.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    with urlreq.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _telegram_configured() -> Tuple[Optional[str], Optional[str]]:
    """Lê token e chat_id do config. Retorna (None, None) se incompleto."""
    cfg = config.load()
    tg = cfg.get("telegram", {})
    token = (tg.get("bot_token") or "").strip()
    chat_id = (tg.get("chat_id") or "").strip()
    if not token or not chat_id:
        return None, None
    return token, chat_id


# ---------- API pública ----------

def test_connection() -> Tuple[bool, str]:
    """
    Valida token+chat_id. Retorna (ok, mensagem).
    - getMe: confirma que o token é válido
    - sendMessage("✅ PrintFácil conectado"): confirma que o chat_id aceita msg
    """
    token, chat_id = _telegram_configured()
    if not token or not chat_id:
        return False, "Token ou chat_id ausente. Preencha nas Configurações."
    try:
        me = _post_json(API_BASE.format(token=token, method="getMe"), {})
        if not me.get("ok"):
            return False, f"getMe falhou: {me.get('description', 'desconhecido')}"
        bot_name = me.get("result", {}).get("username", "?")

        send = _post_json(
            API_BASE.format(token=token, method="sendMessage"),
            {"chat_id": chat_id, "text": "✅ PrintFácil conectado"},
        )
        if not send.get("ok"):
            desc = send.get("description", "desconhecido")
            return False, f"sendMessage falhou: {desc} (checou se deu /start no bot?)"
        return True, f"Conectado como @{bot_name}"
    except urlerr.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        return False, f"HTTP {e.code}: {body[:120]}"
    except urlerr.URLError as e:
        return False, f"Sem rede ou DNS: {e.reason}"
    except (TimeoutError, json.JSONDecodeError, OSError) as e:
        return False, f"Erro: {type(e).__name__}: {e}"


def send_photo(image, caption: str = "") -> Optional[str]:
    """
    Envia uma imagem PIL.Image para o Telegram. Retorna URL pública ou None.
    Nunca levanta exceção — falhas são logadas e retornam None.
    """
    token, chat_id = _telegram_configured()
    if not token or not chat_id:
        return None
    if not getattr(image, "save", None):
        logger.warning("uploader.send_photo: objeto não é PIL.Image")
        return None

    try:
        buf = BytesIO()
        image.save(buf, format="PNG")
        data = buf.getvalue()
        mime, _ = mimetypes.guess_type("x.png")
        mime = mime or "image/png"

        fields = {"chat_id": chat_id}
        if caption:
            fields["caption"] = caption[:1024]  # limite do Telegram

        resp = _post_multipart(
            API_BASE.format(token=token, method="sendPhoto"),
            fields=fields,
            files=[("photo", "print.png", data, mime)],
        )
        if not resp.get("ok"):
            logger.warning(
                "Telegram sendPhoto falhou: {}",
                resp.get("description", "desconhecido"),
            )
            return None

        result = resp.get("result", {}) or {}
        chat = result.get("chat", {}) or {}
        msg_id = result.get("message_id")
        chat_id_num = chat.get("id")
        if msg_id is None or chat_id_num is None:
            return None

        # Link público: para supergrupos/canais, t.me/c/<id>/<msg>.
        # Para chats privados não há link público, mas o file_id fica
        # disponível para reenvio (não usado aqui).
        # chat_id do Telegram vem negativo para grupos; usamos o valor absoluto.
        return f"https://t.me/c/{abs(int(chat_id_num))}/{int(msg_id)}"
    except urlerr.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        logger.warning("Telegram HTTP {}: {}", e.code, body[:120])
        return None
    except urlerr.URLError as e:
        logger.warning("Telegram sem rede: {}", e.reason)
        return None
    except (TimeoutError, OSError) as e:
        logger.warning("Telegram erro: {}: {}", type(e).__name__, e)
        return None
