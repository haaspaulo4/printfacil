"""
config.py - Persistência de configurações do PrintFácil.

Arquivo: ~/printfacil_config.json
- NUNCA versionado (cobre via .gitignore e nome fora do repo).
- Escrito com permissão restrita ao usuário (0o600 no Unix;
  no Windows herda ACL do profile).
- Em caso de JSON inválido, faz backup .bak e reseta com defaults.
- Nenhum valor sensível é ecoado em logs, prints ou mensagens de erro.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any, Dict

CONFIG_PATH = Path.home() / "printfacil_config.json"
BACKUP_PATH = Path.home() / "printfacil_config.json.bak"

DEFAULTS: Dict[str, Any] = {
    "telegram": {
        "bot_token": "",
        "chat_id": "",
        "api_id": "",
        "api_hash": "",
        "auto_share": False,
        "copy_url": True,
    },
    "redact": {
        "enabled": False,
        "rules": ["cpf", "cnpj", "email"],
    },
    "capture": {
        "delay_seconds": 0,
        "save_dir": None,
        "naming": "timestamp",
    },
    "advanced": {
        "autostart": False,
        "floating_widget": True,
    },
    "llm": {
        "base_url": "",
        "model": "",
        "api_key": "",
        "enabled": False,
    },
}


def _ensure_perms(path: Path) -> None:
    """Restringe permissões do arquivo de config (Unix: 0o600)."""
    try:
        if os.name == "posix":
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass  # Windows ou FS que não suporta chmod


def _merge_defaults(data: Dict[str, Any]) -> Dict[str, Any]:
    """Garante que toda chave dos DEFAULTS exista, mesmo se o JSON for antigo."""
    out: Dict[str, Any] = {}
    for key, default in DEFAULTS.items():
        if key not in data or not isinstance(data[key], dict):
            out[key] = dict(default) if isinstance(default, dict) else default
        else:
            merged = dict(default)
            merged.update(data[key])
            out[key] = merged
    return out


def load() -> Dict[str, Any]:
    """Carrega config do disco. Se inválido, faz backup e retorna DEFAULTS."""
    if not CONFIG_PATH.exists():
        return dict(DEFAULTS)
    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("config raiz não é objeto")
        return _merge_defaults(data)
    except (json.JSONDecodeError, ValueError, OSError):
        # Backup do arquivo corrompido e reset silencioso
        try:
            if CONFIG_PATH.exists():
                CONFIG_PATH.replace(BACKUP_PATH)
        except OSError:
            pass
        return dict(DEFAULTS)


def save(data: Dict[str, Any]) -> None:
    """Persiste config no disco com permissão restrita."""
    merged = _merge_defaults(data) if isinstance(data, dict) else dict(DEFAULTS)
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(merged, f, indent=2, ensure_ascii=False)
        os.replace(tmp, CONFIG_PATH)
        _ensure_perms(CONFIG_PATH)
    except OSError:
        # Se não conseguir escrever, melhor perder a config do que crashar
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def clear_section(section: str) -> Dict[str, Any]:
    """Zera uma seção inteira (ex: 'telegram') e persiste."""
    data = load()
    if section in DEFAULTS:
        data[section] = dict(DEFAULTS[section])
    save(data)
    return data


# ---------- helpers de redação segura para logs ----------

def mask(value: str, keep: int = 4) -> str:
    """Mascara um valor sensível para exibição: 'abcdef1234' -> '••••••1234'."""
    if not value:
        return ""
    if len(value) <= keep:
        return "•" * len(value)
    return "•" * (len(value) - keep) + value[-keep:]
