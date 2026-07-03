"""
Módulo GUI (Dashboard e Widget Flutuante) em CustomTkinter para o PrintFácil.
Compatível com o selector.py via Toplevel compartilhado.
"""
import os
import sys
import threading
import winreg
from pathlib import Path
import customtkinter as ctk
from PIL import Image, ImageTk
from loguru import logger
from capture import SAVE_DIR, save_image, copy_to_clipboard
from selector import SelectionWindow
import history
import scroll_capture
import config
import config_ui

# Inicialização do CustomTkinter
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("green")

REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "PrintFacil"

def set_run_at_startup(enabled: bool):
    """Ativa ou desativa a inicialização com o Windows via registro."""
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH, 0, winreg.KEY_SET_VALUE)
        if enabled:
            executable = sys.executable
            if getattr(sys, 'frozen', False):
                run_cmd = f'"{sys.executable}"'
            else:
                main_script = Path(__file__).parent / "main.py"
                run_cmd = f'"{executable}" "{main_script.resolve()}"'
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, run_cmd)
            logger.info("Inicialização com o Windows ativada.")
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
                logger.info("Inicialização com o Windows desativada.")
            except FileNotFoundError:
                pass
        winreg.CloseKey(key)
    except Exception as e:
        logger.error(f"Erro ao configurar inicialização com o Windows: {e}")

def is_run_at_startup_enabled() -> bool:
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH, 0, winreg.KEY_READ)
        try:
            winreg.QueryValueEx(key, APP_NAME)
            winreg.CloseKey(key)
            return True
        except FileNotFoundError:
            winreg.CloseKey(key)
            return False
    except Exception:
        return False


class FloatingWidget:
    def __init__(self, on_trigger_capture):
        self.on_trigger_capture = on_trigger_capture
        self.root = ctk.CTk()
        self.root.title("PrintFácil Widget")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.8)
        self.root.geometry("50x50+100+100")

        self.btn = ctk.CTkButton(
            self.root, text="📷", width=40, height=40, corner_radius=20,
            command=self.trigger, font=("Segoe UI", 16)
        )
        self.btn.pack(padx=5, pady=5)

        self.root.bind("<Button-1>", self.start_drag)
        self.root.bind("<B1-Motion>", self.drag)
        self.start_x = 0
        self.start_y = 0

    def start_drag(self, event):
        self.start_x = event.x
        self.start_y = event.y

    def drag(self, event):
        x = self.root.winfo_x() + event.x - self.start_x
        y = self.root.winfo_y() + event.y - self.start_y
        self.root.geometry(f"50x50+{x}+{y}")

    def trigger(self):
        self.root.attributes("-alpha", 0.0)
        self.root.after(100, self.run_capture)

    def run_capture(self):
        self.on_trigger_capture()
        self.root.attributes("-alpha", 0.8)

    def show(self):
        self.root.mainloop()

    def destroy(self):
        try:
            self.root.destroy()
        except Exception:
            pass


class DashboardApp(ctk.CTk):
    """Janela principal de gerenciamento do PrintFácil."""
    def __init__(self, on_trigger_capture):
        super().__init__()
        self.on_trigger_capture = on_trigger_capture
        self.floating_widget_instance = None

        # EXPORTA A ROOT PRA O SELECTOR USAR COMO TOPLEVEL
        # Isso resolve o conflito de "pyimage1 doesn't exist"
        SelectionWindow._shared_root = self

        self.title("PrintFácil Dashboard")
        self.geometry("460x620")
        self.resizable(False, False)

        self.lbl_title = ctk.CTkLabel(
            self, text="PrintFácil", font=("Segoe UI", 24, "bold"), text_color="#00ff00"
        )
        self.lbl_title.pack(pady=10)

        self.action_frame = ctk.CTkFrame(self)
        self.action_frame.pack(fill="x", padx=20, pady=5)

        self.btn_capture = ctk.CTkButton(
            self.action_frame, text="Capturar Tela (Print Screen)", height=40,
            font=("Segoe UI", 13, "bold"), command=self.trigger_capture
        )
        self.btn_capture.pack(fill="x", padx=15, pady=5)

        # Captura Rolante
        self.btn_scroll_capture = ctk.CTkButton(
            self.action_frame, text="Captura Rolante (Scroll)", fg_color="#c35500", hover_color="#924000",
            font=("Segoe UI", 12), command=self.trigger_scroll_capture
        )
        self.btn_scroll_capture.pack(fill="x", padx=15, pady=2)

        self.btn_open_folder = ctk.CTkButton(
            self.action_frame, text="Abrir Pasta de Prints", fg_color="#1f538d", hover_color="#14375e",
            font=("Segoe UI", 12), command=self.open_folder
        )
        self.btn_open_folder.pack(fill="x", padx=15, pady=2)

        # Configurações Avançadas
        self.btn_config = ctk.CTkButton(
            self.action_frame, text="Configurações Avançadas ⚙", fg_color="#555555", hover_color="#333333",
            font=("Segoe UI", 12), command=self.open_config_window
        )
        self.btn_config.pack(fill="x", padx=15, pady=2)

        self.config_frame = ctk.CTkFrame(self)
        self.config_frame.pack(fill="x", padx=20, pady=5)

        self.lbl_config = ctk.CTkLabel(self.config_frame, text="Configurações Rápidas", font=("Segoe UI", 11, "bold"))
        self.lbl_config.pack(anchor="w", padx=15, pady=3)

        self.switch_startup = ctk.CTkSwitch(
            self.config_frame, text="Iniciar com o Windows", font=("Segoe UI", 11),
            command=self.toggle_startup
        )
        self.switch_startup.pack(anchor="w", padx=15, pady=3)
        if is_run_at_startup_enabled():
            self.switch_startup.select()

        self.switch_widget = ctk.CTkSwitch(
            self.config_frame, text="Mostrar Atalho Flutuante (Câmera)", font=("Segoe UI", 11),
            command=self.toggle_floating_widget
        )
        self.switch_widget.pack(anchor="w", padx=15, pady=3)

        self.history_frame = ctk.CTkFrame(self)
        self.history_frame.pack(fill="both", expand=True, padx=20, pady=5)

        self.lbl_history = ctk.CTkLabel(self.history_frame, text="Pesquisa e Histórico", font=("Segoe UI", 11, "bold"))
        self.lbl_history.pack(anchor="w", padx=15, pady=3)

        # Campo de Pesquisa FTS5
        self.search_entry = ctk.CTkEntry(
            self.history_frame, placeholder_text="🔍 Digite para pesquisar nos prints (OCR)...",
            font=("Segoe UI", 11)
        )
        self.search_entry.pack(fill="x", padx=15, pady=3)
        self.search_entry.bind("<KeyRelease>", lambda e: self.update_history_list())

        self.history_list = ctk.CTkScrollableFrame(self.history_frame, height=140)
        self.history_list.pack(fill="both", expand=True, padx=10, pady=5)

        self.update_history_list()

    def trigger_capture(self):
        self.iconify()
        self.after(200, self.on_trigger_capture)

    def trigger_scroll_capture(self):
        """Captura rolante: minimiza o dashboard, costura frames e salva."""
        try:
            self.iconify()
        except Exception:
            pass

        def worker():
            try:
                final_img = scroll_capture.capture_scrolling_window(
                    pages=5, delay=0.5, header=100, footer=80
                )
                if final_img is None:
                    logger.warning("Captura rolante não retornou imagem.")
                    return
                path = save_image(final_img)
                logger.success(f"Captura rolante salva em: {path}")
                copy_to_clipboard(final_img)
                logger.success("Captura rolante copiada para a área de transferência!")
                if self.winfo_exists():
                    self.after(0, self.update_history_list)
            except Exception as e:
                logger.error(f"Falha na captura rolante: {e}")
            finally:
                if self.winfo_exists():
                    self.after(0, self.deiconify)

        threading.Thread(target=worker, daemon=True).start()

    def open_config_window(self):
        """Abre (ou foca) a janela de configurações sem travar o mainloop do dashboard."""
        try:
            existing = getattr(self, "_config_window", None)
            if existing and existing.winfo_exists():
                existing.focus_force()
                existing.lift()
                return
            from config_ui import ConfigWindow
            self._config_window = ConfigWindow()
            # Não chama mainloop — Toplevel já roda no mesmo thread Tk do dashboard
            self._config_window.root.protocol(
                "WM_DELETE_WINDOW", self._on_config_close
            )
        except Exception as e:
            logger.error(f"Não foi possível abrir configurações: {e}")

    def _on_config_close(self):
        if getattr(self, "_config_window", None):
            try:
                self._config_window.root.destroy()
            except Exception:
                pass
            self._config_window = None

    def open_folder(self):
        try:
            os.startfile(SAVE_DIR)
        except Exception as e:
            logger.error(f"Não foi possível abrir a pasta: {e}")

    def toggle_startup(self):
        enabled = self.switch_startup.get() == 1
        set_run_at_startup(enabled)

    def toggle_floating_widget(self):
        enabled = self.switch_widget.get() == 1
        if enabled:
            if not self.floating_widget_instance:
                def run_widget():
                    self.floating_widget_instance = FloatingWidget(self.on_trigger_capture)
                    self.floating_widget_instance.show()
                threading.Thread(target=run_widget, daemon=True).start()
                logger.info("Widget flutuante ativado.")
        else:
            if self.floating_widget_instance:
                self.floating_widget_instance.destroy()
                self.floating_widget_instance = None
                logger.info("Widget flutuante desativado.")

    def update_history_list(self):
        for widget in self.history_list.winfo_children():
            widget.destroy()

        pngs = sorted(SAVE_DIR.glob("print_*.png"), key=lambda p: p.stat().st_mtime, reverse=True)[:5]

        if not pngs:
            lbl = ctk.CTkLabel(self.history_list, text="Nenhum print recente tirado ainda.", font=("Segoe UI", 11, "italic"))
            lbl.pack(pady=20)
            return

        for path in pngs:
            row = ctk.CTkFrame(self.history_list, fg_color="transparent")
            row.pack(fill="x", pady=2)

            lbl_name = ctk.CTkLabel(row, text=path.name, font=("Segoe UI", 11))
            lbl_name.pack(side="left", padx=5)

            btn_open = ctk.CTkButton(
                row, text="Abrir", width=50, height=20, font=("Segoe UI", 10),
                command=lambda p=path: os.startfile(p)
            )
            btn_open.pack(side="right", padx=2)

            btn_del = ctk.CTkButton(
                row, text="Excluir", width=50, height=20, fg_color="#cc0000", hover_color="#990000",
                font=("Segoe UI", 10), command=lambda p=path: self.delete_print(p)
            )
            btn_del.pack(side="right", padx=2)

    def delete_print(self, path: Path):
        try:
            path.unlink(missing_ok=True)
            logger.info(f"Print removido: {path.name}")
            self.update_history_list()
        except Exception as e:
            logger.error(f"Erro ao remover print: {e}")

    def on_closing(self):
        if self.floating_widget_instance:
            self.floating_widget_instance.destroy()
        # Limpa referência compartilhada
        SelectionWindow._shared_root = None
        self.destroy()
