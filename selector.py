"""
Módulo de seleção, desenho e edição de screenshots.
Compatível com múltiplas instâncias Tk (Dashboard + Seletor).
"""
import math
import tkinter as tk
import queue
import threading
from PIL import Image, ImageTk, ImageDraw, ImageFilter
from loguru import logger
from ocr import extract_text_from_image

OVERLAY_ALPHA = 0.4
SELECTION_BG = "#00ff00"
TOOL_COLOR = "#ff0000"
LINE_WIDTH = 3


class SelectionWindow:
    def __init__(self, screenshot: Image.Image):
        self.screenshot = screenshot
        self.start_x = self.start_y = 0
        self.rect_id = None
        self.confirmed = False
        self.cancelled = False
        self.copy_mode = False
        self.destroyed = False
        self._selection_box = None
        self.active_tool = "select"
        self.drawings = []
        self.current_drawing_id = None
        self.current_drawing_points = []
        self.toolbar_window = None
        self.toolbar = None
        self._live_blurs = []

        # Usa Toplevel na root do Dashboard (passada via atributo de classe)
        # OU cria um Tk novo isolado se não houver root compartilhada
        parent = getattr(SelectionWindow, "_shared_root", None)
        if parent is not None and parent.winfo_exists():
            self.root = tk.Toplevel(parent)
        else:
            self.root = tk.Tk()

        # Flag de "terminou" — substitui o mainloop() aninhado.
        # Espera via wait_variable, que é o jeito certo de bloquear num Toplevel
        # sem conflitar com o mainloop do Dashboard.
        self._done = tk.BooleanVar(value=False)

        self.root.title("PrintFácil")
        self.root.attributes("-fullscreen", True)
        self.root.attributes("-topmost", True)
        self.root.configure(cursor="cross")
        self.root.protocol("WM_DELETE_WINDOW", self.cancel)
        # Garante foco absoluto quando abre
        self.root.focus_force()

        # Imagem de fundo escurecida
        darkened = screenshot.copy()
        dark_layer = Image.new("RGB", darkened.size, (0, 0, 0))
        darkened = Image.blend(darkened, dark_layer, OVERLAY_ALPHA)
        self.bg_photo = ImageTk.PhotoImage(darkened)

        # Canvas
        self.canvas = tk.Canvas(self.root, highlightthickness=0, bg="black")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.create_image(0, 0, image=self.bg_photo, anchor="nw")

        w, h = screenshot.size
        self.info_text = self.canvas.create_text(
            w // 2, 30,
            text="Arraste para selecionar a área do print",
            fill="white", font=("Segoe UI", 14, "bold")
        )

        # Bindings
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.root.bind("<Escape>", lambda e: self.cancel())
        self.root.bind("<Return>", lambda e: self.confirm(copy=False))
        self.root.bind("<Tab>", lambda e: self.confirm(copy=True))
        self.root.bind("<Control-z>", lambda e: self.undo())

    def _is_alive(self) -> bool:
        if self.destroyed:
            return False
        try:
            return bool(self.root.winfo_exists()) and bool(self.canvas.winfo_exists())
        except tk.TclError:
            return False

    def on_press(self, event):
        if not self._is_alive():
            return
        self.start_x, self.start_y = event.x, event.y
        if self.active_tool == "select":
            if self.rect_id:
                self.canvas.delete(self.rect_id)
            if self.toolbar_window:
                self.canvas.delete(self.toolbar_window)
                self.toolbar_window = None
            self.rect_id = self.canvas.create_rectangle(
                self.start_x, self.start_y, self.start_x, self.start_y,
                outline=SELECTION_BG, width=2, dash=(4, 2)
            )
            self._selection_box = None
        else:
            if not self._selection_box:
                return
            x1, y1, x2, y2 = self._selection_box
            ex = max(x1, min(event.x, x2))
            ey = max(y1, min(event.y, y2))
            self.start_x, self.start_y = ex, ey
            if self.active_tool == "pen":
                self.current_drawing_points = [(ex, ey)]
                self.current_drawing_id = self.canvas.create_line(
                    ex, ey, ex, ey, fill=TOOL_COLOR, width=LINE_WIDTH, capstyle=tk.ROUND, joinstyle=tk.ROUND
                )
            elif self.active_tool == "rect":
                self.current_drawing_id = self.canvas.create_rectangle(
                    ex, ey, ex, ey, outline=TOOL_COLOR, width=LINE_WIDTH
                )
            elif self.active_tool == "arrow":
                self.current_drawing_id = self.canvas.create_line(
                    ex, ey, ex, ey, fill=TOOL_COLOR, width=LINE_WIDTH, arrow=tk.LAST
                )
            elif self.active_tool == "blur":
                self.current_drawing_id = self.canvas.create_rectangle(
                    ex, ey, ex, ey, outline="#00ffff", width=1, dash=(2, 2)
                )

    def on_drag(self, event):
        if not self._is_alive():
            return
        if self.active_tool == "select" and self.rect_id:
            self.canvas.coords(self.rect_id, self.start_x, self.start_y, event.x, event.y)
        elif self.current_drawing_id:
            x1, y1, x2, y2 = self._selection_box
            ex = max(x1, min(event.x, x2))
            ey = max(y1, min(event.y, y2))
            if self.active_tool == "pen":
                self.current_drawing_points.append((ex, ey))
                coords = []
                for pt in self.current_drawing_points:
                    coords.extend(pt)
                self.canvas.coords(self.current_drawing_id, *coords)
            elif self.active_tool in ("rect", "arrow", "blur"):
                self.canvas.coords(self.current_drawing_id, self.start_x, self.start_y, ex, ey)

    def on_release(self, event):
        if not self._is_alive():
            return
        if self.active_tool == "select":
            box = self.get_selection()
            if box:
                self._selection_box = box
                self.show_toolbar(box)
                self.canvas.itemconfigure(self.info_text, text="Use as ferramentas para editar ou confirme (Enter/Tab)")
            else:
                self._selection_box = None
        elif self.current_drawing_id:
            x1, y1, x2, y2 = self._selection_box
            ex = max(x1, min(event.x, x2))
            ey = max(y1, min(event.y, y2))
            drawing_data = {
                "id": self.current_drawing_id,
                "type": self.active_tool,
                "start": (self.start_x, self.start_y),
                "end": (ex, ey),
                "color": TOOL_COLOR,
                "width": LINE_WIDTH
            }
            if self.active_tool == "pen":
                drawing_data["points"] = list(self.current_drawing_points)
            self.drawings.append(drawing_data)
            if self.active_tool == "blur":
                self.apply_live_blur_to_canvas(self.start_x, self.start_y, ex, ey)
            self.current_drawing_id = None
            self.current_drawing_points = []

    def apply_live_blur_to_canvas(self, x1, y1, x2, y2):
        bx1, bx2 = sorted([x1, x2])
        by1, by2 = sorted([y1, y2])
        if bx2 - bx1 < 3 or by2 - by1 < 3:
            return
        cropped = self.screenshot.crop((bx1, by1, bx2, by2))
        blurred = cropped.filter(ImageFilter.GaussianBlur(15))
        photo = ImageTk.PhotoImage(blurred)
        self._live_blurs.append(photo)
        self.canvas.create_image(bx1, by1, image=photo, anchor="nw")

    def undo(self):
        if not self._is_alive() or not self.drawings:
            return
        last = self.drawings.pop()
        self.canvas.delete(last["id"])
        if last["type"] == "blur":
            self.rebuild_canvas()

    def rebuild_canvas(self):
        if not self._is_alive():
            return
        self.canvas.delete("all")
        self._live_blurs = []
        self.canvas.create_image(0, 0, image=self.bg_photo, anchor="nw")
        w, h = self.screenshot.size
        self.info_text = self.canvas.create_text(
            w // 2, 30,
            text="Use as ferramentas para editar ou confirme (Enter/Tab)",
            fill="white", font=("Segoe UI", 14, "bold")
        )
        if self._selection_box:
            x1, y1, x2, y2 = self._selection_box
            self.rect_id = self.canvas.create_rectangle(
                x1, y1, x2, y2, outline=SELECTION_BG, width=2, dash=(4, 2)
            )
            self.show_toolbar(self._selection_box)
        for draw in self.drawings:
            dtype = draw["type"]
            if dtype == "pen":
                coords = []
                for pt in draw["points"]:
                    coords.extend(pt)
                draw["id"] = self.canvas.create_line(
                    *coords, fill=draw["color"], width=draw["width"], capstyle=tk.ROUND, joinstyle=tk.ROUND
                )
            elif dtype == "rect":
                x1, y1 = draw["start"]
                x2, y2 = draw["end"]
                draw["id"] = self.canvas.create_rectangle(x1, y1, x2, y2, outline=draw["color"], width=draw["width"])
            elif dtype == "arrow":
                x1, y1 = draw["start"]
                x2, y2 = draw["end"]
                draw["id"] = self.canvas.create_line(x1, y1, x2, y2, fill=draw["color"], width=draw["width"], arrow=tk.LAST)
            elif dtype == "blur":
                x1, y1 = draw["start"]
                x2, y2 = draw["end"]
                self.apply_live_blur_to_canvas(x1, y1, x2, y2)

    def show_toolbar(self, box):
        if self.toolbar_window:
            self.canvas.delete(self.toolbar_window)
        x1, y1, x2, y2 = box
        screen_h = self.root.winfo_screenheight()
        if y2 + 50 < screen_h:
            tb_y = y2 + 10
            anchor = "nw"
        else:
            tb_y = y1 - 45
            anchor = "sw"
        tb_x = x1
        self.toolbar = tk.Frame(self.root, bg="#1a1a1a", bd=1, relief="raised", padx=4, pady=4)
        tools = [
            ("Mover", "select", "Selecionar/mover área"),
            ("Caneta", "pen", "Desenhar livremente"),
            ("Seta", "arrow", "Desenhar setas direcionais"),
            ("Retangulo", "rect", "Desenhar caixas de destaque"),
            ("Censurar", "blur", "Desfocar dados sensíveis"),
        ]
        self.tool_buttons = {}
        for label, name, desc in tools:
            btn = tk.Button(
                self.toolbar, text=label, bg="#2a2a2a", fg="white",
                activebackground=SELECTION_BG, activeforeground="black",
                relief="flat", padx=8, pady=2, font=("Segoe UI", 9, "bold"),
                command=lambda n=name: self.set_tool(n)
            )
            btn.pack(side="left", padx=2)
            self.tool_buttons[name] = btn
        lbl = tk.Label(self.toolbar, text="|", bg="#1a1a1a", fg="#444444", font=("Segoe UI", 12))
        lbl.pack(side="left", padx=4)
        actions = [
            ("Ler Texto (OCR)", self.run_ocr, "#3366cc"),
            ("Desfazer", self.undo, "#444444"),
            ("Copiar", lambda: self.confirm(copy=True), "#00aa00"),
            ("Salvar", lambda: self.confirm(copy=False), "#cc6600"),
            ("Fechar", self.cancel, "#cc0000")
        ]
        for label, cmd, color in actions:
            btn = tk.Button(
                self.toolbar, text=label, bg=color, fg="white",
                activebackground="white", activeforeground="black",
                relief="flat", padx=10, pady=2, font=("Segoe UI", 9, "bold"),
                command=cmd
            )
            btn.pack(side="left", padx=2)
        self.update_tool_buttons_ui()
        self.toolbar_window = self.canvas.create_window(tb_x, tb_y, window=self.toolbar, anchor=anchor)

    def set_tool(self, tool_name):
        self.active_tool = tool_name
        self.update_tool_buttons_ui()
        if tool_name == "select":
            self.root.configure(cursor="cross")
        else:
            self.root.configure(cursor="pencil")

    def update_tool_buttons_ui(self):
        for name, btn in self.tool_buttons.items():
            if name == self.active_tool:
                btn.configure(bg=SELECTION_BG, fg="black")
            else:
                btn.configure(bg="#2a2a2a", fg="white")

    def run_ocr(self):
        box = self.get_selection()
        if not box:
            return
        cropped = self.screenshot.crop(box)
        self.info_text_update("Executando OCR, por favor aguarde...")
        def work():
            text = extract_text_from_image(cropped)
            if text:
                self.copy_mode = True
                self.confirmed = True
                self._selection_box = None
                self._safe_destroy()
            else:
                self.info_text_update("Nenhum texto encontrado no print.")
        threading.Thread(target=work, daemon=True).start()

    def info_text_update(self, text):
        if self._is_alive():
            self.root.after(0, lambda: self.canvas.itemconfigure(self.info_text, text=text))

    def get_selection(self):
        if not self._is_alive() or not self.rect_id:
            return None
        try:
            x1, y1, x2, y2 = self.canvas.coords(self.rect_id)
        except tk.TclError:
            return None
        x1, x2 = sorted([int(x1), int(x2)])
        y1, y2 = sorted([int(y1), int(y2)])
        if x2 - x1 < 5 or y2 - y1 < 5:
            return None
        return (x1, y1, x2, y2)

    def confirm(self, copy: bool):
        if self.destroyed:
            return
        box = self.get_selection()
        if box:
            self._selection_box = box
            self.copy_mode = copy
            self.confirmed = True
        self._safe_destroy()

    def cancel(self):
        if self.destroyed:
            return
        self.cancelled = True
        self._safe_destroy()

    def _safe_destroy(self):
        if self.destroyed:
            return
        self.destroyed = True
        # Libera a espera do show() ANTES de destruir a janela,
        # e agenda o destroy na thread Tk correta.
        def _close():
            try:
                self._done.set(True)
            except tk.TclError:
                pass
            try:
                self.root.destroy()
            except tk.TclError:
                pass
        try:
            self.root.after(0, _close)
        except tk.TclError:
            _close()

    def apply_drawings_to_image(self) -> Image.Image:
        img = self.screenshot.copy()
        draw = ImageDraw.Draw(img)
        for d in self.drawings:
            dtype = d["type"]
            color = d["color"]
            width = d["width"]
            if dtype == "pen":
                pts = d["points"]
                for i in range(len(pts) - 1):
                    draw.line([pts[i], pts[i+1]], fill=color, width=width, joint="round")
            elif dtype == "rect":
                x1, y1 = d["start"]
                x2, y2 = d["end"]
                draw.rectangle([x1, y1, x2, y2], outline=color, width=width)
            elif dtype == "arrow":
                x1, y1 = d["start"]
                x2, y2 = d["end"]
                self.draw_pil_arrow(draw, x1, y1, x2, y2, color, width)
            elif dtype == "blur":
                x1, y1 = d["start"]
                x2, y2 = d["end"]
                bx1, bx2 = sorted([x1, x2])
                by1, by2 = sorted([y1, y2])
                if bx2 - bx1 > 2 and by2 - by1 > 2:
                    crop_area = (bx1, by1, bx2, by2)
                    blurred_sub = img.crop(crop_area).filter(ImageFilter.GaussianBlur(15))
                    img.paste(blurred_sub, crop_area)
        return img

    def draw_pil_arrow(self, draw, x1, y1, x2, y2, color, width):
        draw.line([x1, y1, x2, y2], fill=color, width=width)
        angle = math.atan2(y2 - y1, x2 - x1)
        arrow_length = 15
        arrow_angle = math.pi / 6
        p1_x = x2 - arrow_length * math.cos(angle - arrow_angle)
        p1_y = y2 - arrow_length * math.sin(angle - arrow_angle)
        p2_x = x2 - arrow_length * math.cos(angle + arrow_angle)
        p2_y = y2 - arrow_length * math.sin(angle + arrow_angle)
        draw.polygon([(x2, y2), (p1_x, p1_y), (p2_x, p2_y)], fill=color)

    def show(self):
        # Bloqueia até _safe_destroy setar _done. wait_variable é o jeito
        # correto de esperar num Toplevel sem aninhar mainloop() (que não
        # funciona em Toplevel e causa o travamento do print).
        try:
            self.root.wait_variable(self._done)
        except tk.TclError:
            pass
        if self.cancelled or not self.confirmed:
            return None, False
        if self._selection_box is None:
            return None, True
        edited_image = self.apply_drawings_to_image()
        cropped = edited_image.crop(self._selection_box)
        return cropped, self.copy_mode
