"""
history.py - Histórico pesquisável de screenshots (SQLite + FTS5).

Banco: ~/printfacil_history.db (criado automaticamente, fora do repo).

Schema:
  prints(id INTEGER PK, path TEXT UNIQUE, created_at TEXT, app TEXT,
         window_title TEXT, telegram_url TEXT, ocr_text TEXT, deleted INT)
  prints_fts(content, app, window_title)  -- FTS5 virtual, espelha OCR
  -- triggers mantêm prints_fts em sync com prints

API:
  - add_print(path, app='', window_title='', telegram_url=None, ocr_text=None)
  - search(query, limit=50) -> List[dict]
  - list_recent(limit=5) -> List[dict]
  - mark_deleted(path) -> bool  (soft delete; arquivo não é removido)
  - by_id(id) -> dict | None
  - count() -> int

FTS5 snippet: usamos snippet(prints_fts, 0, '<<', '>>', '...', 32) para
mostrar o trecho casado na busca. Limite de 32 tokens (palavras).
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import List, Optional

DB_PATH = Path.home() / "printfacil_history.db"
_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS prints (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    path          TEXT    NOT NULL UNIQUE,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    app           TEXT    DEFAULT '',
    window_title  TEXT    DEFAULT '',
    telegram_url  TEXT,
    ocr_text      TEXT,
    deleted       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_prints_created ON prints(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_prints_deleted ON prints(deleted);

-- FTS5 em modo 'contented' (sem content=). Os dados vivem na própria
-- tabela FTS, sincronizados via triggers. Mais simples e robusto que
-- contentless mode (que proíbe INSERT direto via triggers).
CREATE VIRTUAL TABLE IF NOT EXISTS prints_fts USING fts5(
    ocr_text, app, window_title,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS prints_ai AFTER INSERT ON prints BEGIN
    INSERT INTO prints_fts(rowid, ocr_text, app, window_title)
    VALUES (new.id,
            COALESCE(new.ocr_text, ''),
            COALESCE(new.app, ''),
            COALESCE(new.window_title, ''));
END;

CREATE TRIGGER IF NOT EXISTS prints_au AFTER UPDATE ON prints BEGIN
    UPDATE prints_fts SET
        ocr_text     = COALESCE(new.ocr_text, ''),
        app          = COALESCE(new.app, ''),
        window_title = COALESCE(new.window_title, '')
    WHERE rowid = old.id;
END;

-- DELETE de 'prints' não apaga 'prints_fts' automaticamente (triggers
-- BEFORE/AFTER DELETE para contentless não funcionam). Soft delete via
-- coluna 'deleted' = 1 evita isso - o arquivo some das queries.
"""


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    # WAL = leituras concorrentes não bloqueiam escrita (e vice-versa)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init() -> None:
    """Cria o banco e schema se não existir. Idempotente. Thread-safe."""
    with _lock:
        conn = _connect()
        try:
            conn.executescript(SCHEMA)
            conn.commit()
        finally:
            conn.close()


def add_print(
    path: str | Path,
    app: str = "",
    window_title: str = "",
    telegram_url: Optional[str] = None,
    ocr_text: Optional[str] = None,
) -> int:
    """Insere (ou atualiza se já existe) um print. Retorna o id."""
    init()
    path_str = str(Path(path).resolve()) if path else ""
    if not path_str:
        raise ValueError("path vazio")
    with _lock:
        conn = _connect()
        try:
            # UPSERT: se path já existe, atualiza; senão insere
            conn.execute(
                """
                INSERT INTO prints (path, app, window_title, telegram_url, ocr_text, deleted)
                VALUES (?, ?, ?, ?, ?, 0)
                ON CONFLICT(path) DO UPDATE SET
                    app=COALESCE(excluded.app, app),
                    window_title=COALESCE(excluded.window_title, window_title),
                    telegram_url=COALESCE(excluded.telegram_url, telegram_url),
                    ocr_text=COALESCE(excluded.ocr_text, ocr_text)
                """,
                (path_str, app, window_title, telegram_url, ocr_text),
            )
            conn.commit()
            row = conn.execute("SELECT id FROM prints WHERE path = ?", (path_str,)).fetchone()
            return int(row["id"]) if row else 0
        finally:
            conn.close()


def search(query: str, limit: int = 50) -> List[dict]:
    """
    Busca full-text. Suporta sintaxe FTS5 (aspas para frase, AND/OR/NOT, prefix*).
    Retorna lista ordenada por relevância. Inclui snippet de 32 tokens ao redor do match.
    """
    init()
    if not query or not query.strip():
        return []
    # Sanitiza: FTS5 quebra em query inválida silenciosamente, mas aspas escapam
    q = query.strip()
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                """
                SELECT
                    p.id, p.path, p.created_at, p.app, p.window_title,
                    p.telegram_url, p.ocr_text,
                    snippet(prints_fts, 0, '<<', '>>', '...', 32) AS preview,
                    bm25(prints_fts) AS score
                FROM prints_fts
                JOIN prints p ON p.id = prints_fts.rowid
                WHERE prints_fts MATCH ?
                  AND p.deleted = 0
                ORDER BY score
                LIMIT ?
                """,
                (q, limit),
            ).fetchall()
            return [dict(r) for r in rows]
        except sqlite3.OperationalError:
            # Query FTS5 malformada -> retorna vazio
            return []
        finally:
            conn.close()


def list_recent(limit: int = 5) -> List[dict]:
    """Lista os N prints mais recentes não deletados."""
    init()
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                """
                SELECT id, path, created_at, app, window_title, telegram_url
                FROM prints
                WHERE deleted = 0
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def mark_deleted(path: str | Path) -> bool:
    """Soft delete. Retorna True se algo foi marcado."""
    init()
    path_str = str(Path(path).resolve()) if path else ""
    if not path_str:
        return False
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE prints SET deleted = 1 WHERE path = ? AND deleted = 0",
                (path_str,),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def by_id(id: int) -> Optional[dict]:
    init()
    with _lock:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT * FROM prints WHERE id = ?", (id,)
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def count() -> int:
    init()
    with _lock:
        conn = _connect()
        try:
            row = conn.execute("SELECT COUNT(*) AS c FROM prints WHERE deleted = 0").fetchone()
            return int(row["c"])
        finally:
            conn.close()


def update_telegram_url(path: str | Path, url: str) -> bool:
    """Atualiza telegram_url após upload bem-sucedido."""
    init()
    path_str = str(Path(path).resolve()) if path else ""
    if not path_str:
        return False
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE prints SET telegram_url = ? WHERE path = ?",
                (url, path_str),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def update_ocr_text(path: str | Path, text: str) -> bool:
    """Atualiza ocr_text após OCR EasyOCR/LLM."""
    init()
    path_str = str(Path(path).resolve()) if path else ""
    if not path_str:
        return False
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE prints SET ocr_text = ? WHERE path = ?",
                (text, path_str),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()
