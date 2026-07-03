"""
window_info.py - Detecção de janela em foco e metadados de processo.

Usa pywin32 (win32gui, win32process, win32api) + psutil para identificar:
- HWND em foco
- PID, nome do app, título da janela
- Retângulo da janela (com ajuste de bordas via DwmGetWindowAttribute se disponível)

API:
  - get_foreground() -> dict com hwnd, pid, app, title, rect (x,y,w,h), is_fullscreen
  - get_window_by_hwnd(hwnd) -> dict
  - get_window_list() -> list[dict]   # janelas visíveis com título

Retângulo é dado em pixels lógicos do Windows (DPI do monitor). O seletor
do PrintFácil precisa lidar com qualquer scaling factor (100%, 125%, 150%).

O conteúdo deste módulo é totalmente read-only - nunca envia dados pra
rede, nunca persiste em disco, nunca muta estado do sistema.
"""
from __future__ import annotations

from typing import List, Optional, TypedDict

import psutil
import win32api
import win32gui
import win32process


class WindowInfo(TypedDict):
    hwnd: int
    pid: int
    app: str  # nome do executável, ex: "chrome.exe"
    title: str
    rect: tuple  # (x, y, w, h) em pixels lógicos
    is_fullscreen: bool


def _get_process_name(pid: int) -> str:
    """Nome do executável do PID, ou '' se inacessível."""
    if pid <= 0:
        return ""
    try:
        return (psutil.Process(pid).name() or "").lower()
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        return ""


def _get_window_rect(hwnd: int) -> tuple:
    """
    Retângulo da janela em pixels lógicos (x, y, w, h).
    Tenta usar DwmGetWindowAttribute (DWA_EXTENDED_FRAME_BOUNDS) para
    excluir o frame/aero shake - dá o retângulo "visível" real. Se não
    disponível, cai no GetWindowRect padrão.
    """
    try:
        import ctypes
        from ctypes import wintypes
        rect = wintypes.RECT()
        # DWMWA_EXTENDED_FRAME_BOUNDS = 9
        DWMWA_EXTENDED_FRAME_BOUNDS = 9
        ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            wintypes.DWORD(DWMWA_EXTENDED_FRAME_BOUNDS),
            ctypes.byref(rect),
            ctypes.sizeof(rect),
        )
        x, y, r, b = rect.left, rect.top, rect.right, rect.bottom
        if r > x and b > y:
            return (x, y, r - x, b - y)
    except Exception:
        pass
    try:
        x, y, r, b = win32gui.GetWindowRect(hwnd)
        if r > x and b > y:
            return (x, y, r - x, b - y)
    except Exception:
        pass
    return (0, 0, 0, 0)


def _is_fullscreen(hwnd: int, rect: tuple, screen_w: int, screen_h: int) -> bool:
    """
    Heurística simples: janela cobre >= 95% da tela.
    Não detecta modo exclusivo de jogos; é bom o suficiente para
    identificar quando o usuário está com o app em tela cheia.
    """
    if not rect or rect[2] <= 0 or rect[3] <= 0:
        return False
    w, h = rect[2], rect[3]
    return w >= int(screen_w * 0.95) and h >= int(screen_h * 0.95)


def get_window_by_hwnd(hwnd: int) -> Optional[WindowInfo]:
    """Busca info de uma HWND específica. Retorna None se inválida/oculta."""
    if not hwnd or not win32gui.IsWindow(hwnd):
        return None
    try:
        title = win32gui.GetWindowText(hwnd) or ""
    except Exception:
        title = ""
    if not title:
        # Janela sem título (toolbox, splash, popup) - pulamos
        return None
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
    except Exception:
        pid = 0
    app = _get_process_name(pid)
    rect = _get_window_rect(hwnd)
    try:
        screen_w = win32api.GetSystemMetrics(0)
        screen_h = win32api.GetSystemMetrics(1)
    except Exception:
        screen_w, screen_h = 0, 0
    return {
        "hwnd": int(hwnd),
        "pid": int(pid),
        "app": app,
        "title": title,
        "rect": rect,
        "is_fullscreen": _is_fullscreen(hwnd, rect, screen_w, screen_h),
    }


def get_foreground() -> Optional[WindowInfo]:
    """Janela atualmente em foco. None se nada válido."""
    try:
        hwnd = win32gui.GetForegroundWindow()
    except Exception:
        return None
    return get_window_by_hwnd(hwnd)


def _enum_callback(hwnd: int, results: list) -> None:
    """Callback do EnumWindows - filtra janelas visíveis com título."""
    if not win32gui.IsWindowVisible(hwnd):
        return
    # Pula janelas sem owner que sejam "tool" windows (sem título)
    title = win32gui.GetWindowText(hwnd)
    if not title:
        return
    # Pula janelas filhas que não são top-level (ex: controles de UI interna)
    try:
        parent = win32gui.GetParent(hwnd)
    except Exception:
        parent = 0
    if parent:
        return
    try:
        ex_style = win32gui.GetWindowLong(hwnd, win32gui.GWL_EXSTYLE)
    except Exception:
        ex_style = 0
    # WS_EX_TOOLWINDOW = 0x80 - oculta do alt-tab; útil mostrar mesmo assim
    # mas pula só as explícitas WS_EX_NOACTIVATE
    WS_EX_NOACTIVATE = 0x8000000
    if ex_style & WS_EX_NOACTIVATE:
        return
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
    except Exception:
        pid = 0
    app = _get_process_name(pid)
    results.append(
        {
            "hwnd": int(hwnd),
            "pid": int(pid),
            "app": app,
            "title": title,
            "rect": _get_window_rect(hwnd),
            "is_fullscreen": False,  # preenchido depois se relevante
        }
    )


def get_window_list() -> List[WindowInfo]:
    """Lista janelas visíveis com título. Pode incluir várias do mesmo app."""
    results: list = []
    try:
        win32gui.EnumWindows(_enum_callback, results)
    except Exception:
        return []
    # Enriquecer com is_fullscreen
    try:
        screen_w = win32api.GetSystemMetrics(0)
        screen_h = win32api.GetSystemMetrics(1)
    except Exception:
        screen_w, screen_h = 0, 0
    for w in results:
        w["is_fullscreen"] = _is_fullscreen(w["hwnd"], w["rect"], screen_w, screen_h)
    return results


def screen_size() -> tuple:
    """Tamanho da tela primária em pixels lógicos. (w, h)"""
    try:
        return (win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1))
    except Exception:
        return (0, 0)
