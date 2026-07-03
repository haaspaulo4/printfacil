"""
config_ui.py - Janela de Configurações do PrintFácil (CTk).

Abrível de forma independente: não depende do Dashboard. Mostra campos
para Telegram (mascarados por padrão), auto-redact, captura e LLM.
Operações sensíveis (token, chat_id, api_hash, api_key LLM):
- NUNCA aparecem em logs/toasts.
- NUNCA são ecoadas em mensagens de erro.
- São mascaradas na UI com show="•" e botão 👁 para revelar.
"""
from __future__ import annotations

import threading
import customtkinter as ctk
from loguru import logger

import config
import uploader


class ConfigWindow:
    """Janela modal-ish de configurações. Fecha com Esc ou [Fechar]."""

    def __init__(self):
        self.cfg = config.load()
        self.root = ctk.CTkToplevel()
        self.root.title("PrintFácil — Configurações")
        self.root.geometry("520x620")
        self.root.minsize(480, 560)

        # Estado de visibilidade dos campos sensíveis
        self._show_secrets = False
        # Coletores de widgets com _cfg_key para salvar em lote
        self._all_entries: list = []
        self._all_switches: list = []
        self._rule_vars: dict = {}

        # Tabview com seções
        self.tabs = ctk.CTkTabview(self.root, width=480, height=520)
        self.tabs.pack(fill="both", expand=True, padx=10, pady=10)
        self.tabs.add("Telegram")
        self.tabs.add("Auto-redact")
        self.tabs.add("Captura")
        self.tabs.add("LLM")

        self._build_telegram_tab()
        self._build_redact_tab()
        self._build_capture_tab()
        self._build_llm_tab()

        # Rodapé com status + fechar
        footer = ctk.CTkFrame(self.root)
        footer.pack(fill="x", padx=10, pady=(0, 10))
        self.lbl_status = ctk.CTkLabel(footer, text="", font=("Segoe UI", 11))
        self.lbl_status.pack(side="left", padx=10, pady=8)
        ctk.CTkButton(footer, text="Fechar", command=self._on_close, width=100).pack(
            side="right", padx=10, pady=8
        )
        self.root.bind("<Escape>", lambda e: self._on_close())

    # ---------- helpers ----------

    def _set_status(self, msg: str, error: bool = False) -> None:
        color = "#d33" if error else "#2a8"
        self.lbl_status.configure(text=msg, text_color=color)

    def _secret_entry(self, parent, key: str, placeholder: str) -> ctk.CTkEntry:
        """Entry mascarada, com botão de revelação. key = 'telegram.bot_token' etc."""
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=4)
        e = ctk.CTkEntry(row, placeholder_text=placeholder, show="•", width=360)
        e.pack(side="left", padx=(0, 6))
        current = self._get_cfg_value(key)
        if current:
            e.insert(0, current)
        btn = ctk.CTkButton(
            row, text="👁", width=36,
            command=lambda: self._toggle_secret(e, btn),
        )
        btn.pack(side="left")
        e._cfg_key = key  # type: ignore[attr-defined]
        self._all_entries.append(e)
        return e

    def _toggle_secret(self, entry: ctk.CTkEntry, btn: ctk.CTkButton) -> None:
        self._show_secrets = not self._show_secrets
        entry.configure(show="" if self._show_secrets else "•")
        btn.configure(text="🙈" if self._show_secrets else "👁")

    def _get_cfg_value(self, dotted_key: str) -> str:
        node = self.cfg
        for part in dotted_key.split("."):
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                return ""
        if isinstance(node, bool):
            return "true" if node else "false"
        return str(node) if node is not None else ""

    def _set_cfg_value(self, dotted_key: str, value) -> None:
        parts = dotted_key.split(".")
        node = self.cfg
        for part in parts[:-1]:
            if part not in node or not isinstance(node[part], dict):
                node[part] = {}
            node = node[part]
        # Detecta tipo pelo DEFAULTS para serializar corretamente
        default = config.DEFAULTS
        for part in parts:
            default = default.get(part, {}) if isinstance(default, dict) else None
        if isinstance(default, bool):
            value = str(value).lower() in ("true", "1", "yes", "on")
        elif isinstance(default, int):
            try:
                value = int(str(value).strip() or 0)
            except ValueError:
                value = 0
        node[parts[-1]] = value

    def _save_all(self) -> None:
        """Coleta todos os campos e persiste no config."""
        for entry in getattr(self, "_all_entries", []):
            key = getattr(entry, "_cfg_key", None)
            if not key:
                continue
            value = entry.get().strip()
            self._set_cfg_value(key, value)
        for sw in getattr(self, "_all_switches", []):
            key = getattr(sw, "_cfg_key", None)
            if not key:
                continue
            value = bool(sw.get())
            self._set_cfg_value(key, value)
        try:
            config.save(self.cfg)
            self._set_status("Configurações salvas.")
        except OSError as e:
            self._set_status(f"Erro ao salvar: {e}", error=True)

    # ---------- tabs ----------

    def _build_telegram_tab(self):
        tab = self.tabs.tab("Telegram")

        info = ctk.CTkLabel(
            tab,
            text="Credenciais nunca são logadas. Use 👁 para revelar.",
            font=("Segoe UI", 10, "italic"),
        )
        info.pack(anchor="w", padx=10, pady=(8, 4))

        ctk.CTkLabel(tab, text="Bot Token").pack(anchor="w", padx=10)
        self._secret_entry(tab, "telegram.bot_token", "123456:ABC-DEF...")

        ctk.CTkLabel(tab, text="Chat ID").pack(anchor="w", padx=10)
        self._secret_entry(tab, "telegram.chat_id", "123456789 ou -100...")

        adv = ctk.CTkFrame(tab, fg_color="transparent")
        adv.pack(fill="x", padx=10, pady=(10, 0))
        ctk.CTkLabel(adv, text="Avançado (opcional, MTProto)", font=("Segoe UI", 11, "bold")).pack(
            anchor="w", pady=(0, 4)
        )
        ctk.CTkLabel(adv, text="API ID").pack(anchor="w")
        self._secret_entry(adv, "telegram.api_id", "12345678")
        ctk.CTkLabel(adv, text="API Hash").pack(anchor="w")
        self._secret_entry(adv, "telegram.api_hash", "abcdef0123...")

        sw_share = ctk.CTkSwitch(
            tab, text="Compartilhar print no Telegram automaticamente após salvar"
        )
        sw_share.pack(anchor="w", padx=10, pady=(12, 4))
        if self._get_cfg_value("telegram.auto_share") == "true":
            sw_share.select()
        sw_share._cfg_key = "telegram.auto_share"  # type: ignore[attr-defined]
        self._all_switches.append(sw_share)

        sw_url = ctk.CTkSwitch(tab, text="Copiar URL pública do Telegram para o clipboard")
        sw_url.pack(anchor="w", padx=10, pady=4)
        if self._get_cfg_value("telegram.copy_url") == "true":
            sw_url.select()
        sw_url._cfg_key = "telegram.copy_url"  # type: ignore[attr-defined]
        self._all_switches.append(sw_url)

        # Botões de ação
        actions = ctk.CTkFrame(tab, fg_color="transparent")
        actions.pack(fill="x", padx=10, pady=12)
        ctk.CTkButton(actions, text="Testar conexão", command=self._on_test).pack(
            side="left", padx=4
        )
        ctk.CTkButton(actions, text="Limpar credenciais", fg_color="#a33",
                       hover_color="#822", command=self._on_clear_tg).pack(
            side="left", padx=4
        )
        ctk.CTkButton(actions, text="Salvar", command=self._save_all).pack(
            side="right", padx=4
        )

    def _build_redact_tab(self):
        tab = self.tabs.tab("Auto-redact")

        ctk.CTkLabel(
            tab, text="Detecta e desfoca dados sensíveis antes de mostrar o seletor.",
            font=("Segoe UI", 11),
        ).pack(anchor="w", padx=10, pady=(8, 4))

        sw_enabled = ctk.CTkSwitch(tab, text="Ativar auto-redact")
        sw_enabled.pack(anchor="w", padx=10, pady=8)
        if self._get_cfg_value("redact.enabled") == "true":
            sw_enabled.select()
        sw_enabled._cfg_key = "redact.enabled"  # type: ignore[attr-defined]
        self._all_switches.append(sw_enabled)

        ctk.CTkLabel(tab, text="Regras ativas:").pack(anchor="w", padx=10, pady=(8, 2))
        rules = [
            ("cpf", "CPF"),
            ("cnpj", "CNPJ"),
            ("email", "E-mail"),
            ("telefone", "Telefone"),
            ("cartao", "Cartão de crédito"),
            ("pix", "Chave Pix"),
        ]
        self._rule_vars = {}
        current = (self._get_cfg_value("redact.rules") or "").split(",")
        current = [r.strip() for r in current if r.strip()]
        for key, label in rules:
            v = ctk.BooleanVar(value=key in current)
            cb = ctk.CTkCheckBox(tab, text=label, variable=v)
            cb.pack(anchor="w", padx=20, pady=2)
            self._rule_vars[key] = v

        ctk.CTkButton(tab, text="Salvar", command=self._save_redact).pack(
            anchor="e", padx=10, pady=12
        )

    def _build_capture_tab(self):
        tab = self.tabs.tab("Captura")

        ctk.CTkLabel(tab, text="Delay padrão (segundos, 0-10)").pack(
            anchor="w", padx=10, pady=(8, 2)
        )
        delay = ctk.CTkEntry(tab, width=120)
        delay.pack(anchor="w", padx=10, pady=2)
        delay.insert(0, self._get_cfg_value("capture.delay_seconds") or "0")
        delay._cfg_key = "capture.delay_seconds"  # type: ignore[attr-defined]
        self._all_entries.append(delay)

        ctk.CTkLabel(tab, text="Pasta de salvamento (vazio = padrão)").pack(
            anchor="w", padx=10, pady=(8, 2)
        )
        sd = ctk.CTkEntry(tab, width=400)
        sd.pack(anchor="w", padx=10, pady=2)
        sd.insert(0, self._get_cfg_value("capture.save_dir") or "")
        sd._cfg_key = "capture.save_dir"  # type: ignore[attr-defined]
        self._all_entries.append(sd)

        ctk.CTkLabel(tab, text="Padrão de nome").pack(anchor="w", padx=10, pady=(8, 2))
        self._naming_var = ctk.StringVar(
            value=self._get_cfg_value("capture.naming") or "timestamp"
        )
        ctk.CTkOptionMenu(
            tab,
            values=["timestamp", "app_window_timestamp"],
            variable=self._naming_var,
        ).pack(anchor="w", padx=10, pady=2)

        ctk.CTkButton(tab, text="Salvar", command=self._save_all).pack(
            anchor="e", padx=10, pady=12
        )

    def _build_llm_tab(self):
        tab = self.tabs.tab("LLM")

        ctk.CTkLabel(
            tab,
            text="LLM para extrair tabelas/formulários quando o OCR comum falhar.",
            font=("Segoe UI", 11),
        ).pack(anchor="w", padx=10, pady=(8, 4))

        ctk.CTkLabel(tab, text="Base URL").pack(anchor="w", padx=10)
        e = ctk.CTkEntry(tab, width=400, placeholder_text="https://api.openai.com/v1")
        e.pack(anchor="w", padx=10, pady=2)
        e.insert(0, self._get_cfg_value("llm.base_url"))
        e._cfg_key = "llm.base_url"  # type: ignore[attr-defined]
        self._all_entries.append(e)

        ctk.CTkLabel(tab, text="Modelo").pack(anchor="w", padx=10)
        e = ctk.CTkEntry(tab, width=400, placeholder_text="gpt-4o-mini, haas-free, etc.")
        e.pack(anchor="w", padx=10, pady=2)
        e.insert(0, self._get_cfg_value("llm.model"))
        e._cfg_key = "llm.model"  # type: ignore[attr-defined]
        self._all_entries.append(e)

        ctk.CTkLabel(tab, text="API Key").pack(anchor="w", padx=10)
        self._secret_entry(tab, "llm.api_key", "sk-...")

        sw = ctk.CTkSwitch(tab, text="Ativar LLM extract no editor")
        sw.pack(anchor="w", padx=10, pady=8)
        if self._get_cfg_value("llm.enabled") == "true":
            sw.select()
        sw._cfg_key = "llm.enabled"  # type: ignore[attr-defined]
        self._all_switches.append(sw)

        ctk.CTkButton(tab, text="Salvar", command=self._save_all).pack(
            anchor="e", padx=10, pady=12
        )

    # ---------- ações ----------

    def _on_test(self):
        self._save_all()  # garante que testamos com os valores atuais
        self._set_status("Testando...")
        def _run():
            ok, msg = uploader.test_connection()
            # msg nunca inclui o token (uploader testa sem ecoar)
            self.root.after(0, lambda: self._set_status(msg, error=not ok))
        threading.Thread(target=_run, daemon=True).start()

    def _on_clear_tg(self):
        from tkinter import messagebox
        if not messagebox.askyesno(
            "Limpar credenciais",
            "Apagar token, chat_id, api_id e api_hash do Telegram?\nNão dá pra desfazer.",
            parent=self.root,
        ):
            return
        self.cfg = config.clear_section("telegram")
        # Limpa as entries da UI
        for entry in self._all_entries:
            key = getattr(entry, "_cfg_key", "")
            if key.startswith("telegram."):
                entry.delete(0, "end")
        for sw in self._all_switches:
            key = getattr(sw, "_cfg_key", "")
            if key in ("telegram.auto_share", "telegram.copy_url"):
                sw.deselect()
        self._set_status("Credenciais Telegram removidas.")

    def _save_redact(self):
        rules = [k for k, v in self._rule_vars.items() if v.get()]
        self._set_cfg_value("redact.rules", ",".join(rules))
        self._save_all()
        self._set_status("Regras de redact salvas.")

    def _on_close(self):
        self._save_all()
        try:
            self.root.destroy()
        except Exception:
            pass


def open_config_window():
    """Helper: abre (ou foca) a janela de configurações."""
    win = ConfigWindow()
    win.root.mainloop()
