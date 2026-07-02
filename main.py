"""
PrintFácil - Sistema de captura, edição, OCR e automação de screenshots.
Usa selector como Toplevel do Dashboard para garantir a mesma thread Tk.
"""
import sys
import threading
import queue
from pynput import keyboard
from loguru import logger

from capture import capture_fullscreen, save_image, copy_to_clipboard
from selector import SelectionWindow

dashboard_app = None
_pending_capture = None  # Guarda o screenshot até o mainloop pegar


def _finalize_capture(crop, copy):
    """Roda no thread do Dashboard (via after). Salva/copia o resultado."""
    global dashboard_app
    if crop is None or isinstance(crop, bool):
        logger.info("Ação cancelada ou OCR apenas.")
        return
    try:
        path = save_image(crop)
        logger.success(f"Imagem salva em: {path}")
        copy_to_clipboard(crop)
        logger.success("Imagem copiada para a área de transferência!")
        if dashboard_app and dashboard_app.winfo_exists():
            dashboard_app.update_history_list()
    except Exception as e:
        logger.error(f"Erro ao salvar: {e}")


def _open_selector_thread():
    """Roda dentro do mainloop do Dashboard (thread Tk correta)."""
    global _pending_capture, dashboard_app
    if _pending_capture is None:
        return

    screenshot = _pending_capture
    _pending_capture = None

    try:
        dashboard_app.iconify()
    except Exception:
        pass

    try:
        sel = SelectionWindow(screenshot)
        crop, copy = sel.show()

        try:
            dashboard_app.deiconify()
        except Exception:
            pass

        _finalize_capture(crop, copy)
    except Exception as e:
        logger.error(f"Erro no editor: {e}")
        try:
            dashboard_app.deiconify()
        except Exception:
            pass


def run_capture_in_dashboard(dashboard):
    """Captura tela e agenda o seletor no mainloop do Dashboard."""
    global _pending_capture
    logger.info("Capturando tela...")
    try:
        screenshot = capture_fullscreen()
    except Exception as e:
        logger.error(f"Erro na captura: {e}")
        return
    logger.info(f"Tela capturada: {screenshot.size}")
    _pending_capture = screenshot
    # Agenda na thread do Dashboard (resolve o "different apartment")
    dashboard.after(100, _open_selector_thread)


def take_and_select():
    global dashboard_app
    if dashboard_app is not None:
        try:
            if dashboard_app.winfo_exists():
                run_capture_in_dashboard(dashboard_app)
                return
        except Exception:
            pass

    # Modo --no-gui: roda tudo na thread atual (sem Dashboard)
    logger.info("Capturando tela (modo isolado)...")
    try:
        screenshot = capture_fullscreen()
    except Exception as e:
        logger.error(f"Erro na captura: {e}")
        return
    sel = SelectionWindow(screenshot)
    crop, copy = sel.show()
    if crop is None or isinstance(crop, bool):
        return
    path = save_image(crop)
    logger.success(f"Salvo: {path}")
    copy_to_clipboard(crop)
    logger.success("Copiado pro clipboard!")


hotkey_busy = False


def on_hotkey_trigger():
    global hotkey_busy
    if hotkey_busy:
        return
    hotkey_busy = True
    try:
        take_and_select()
    except Exception as e:
        logger.error(f"Falha: {e}")
    finally:
        hotkey_busy = False


def run_hotkey_listener():
    COMBOS = [
        {keyboard.Key.print_screen},
        {keyboard.Key.ctrl, keyboard.Key.shift, keyboard.KeyCode.from_char("s")},
    ]
    current = set()

    def normalize(key):
        if key in (keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            return keyboard.Key.ctrl
        if key in (keyboard.Key.shift_l, keyboard.Key.shift_r):
            return keyboard.Key.shift
        return key

    def on_press(key):
        k = normalize(key)
        current.add(k)
        for combo in COMBOS:
            if combo.issubset(current):
                threading.Thread(target=on_hotkey_trigger, daemon=True).start()
                current.clear()
                break

    def on_release(key):
        current.discard(normalize(key))

    listener = keyboard.Listener(on_press=on_press, on_release=on_release)
    listener.start()
    logger.info("Hotkey Listener global ativado com sucesso.")
    return listener


def main():
    listener = run_hotkey_listener()

    if len(sys.argv) > 1 and sys.argv[1] == "--no-gui":
        logger.info("Iniciando em segundo plano (modo sem GUI).")
        listener.join()
    else:
        from gui import DashboardApp
        global dashboard_app
        logger.info("Iniciando Dashboard principal.")
        dashboard_app = DashboardApp(on_trigger_capture=on_hotkey_trigger)
        dashboard_app.protocol("WM_DELETE_WINDOW", dashboard_app.on_closing)
        dashboard_app.mainloop()


if __name__ == "__main__":
    main()
