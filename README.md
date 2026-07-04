# PrintFácil

Sistema de captura, edição, OCR e automação de screenshots para Windows. Feito em Python com Tkinter, com hotkey global (Print Screen), dashboard de gerenciamento, widget flutuante arrastável, ferramentas de anotação e extração de texto por OCR.

## Funcionalidades

- **Hotkey global** (`Print Screen`): dispara a captura de qualquer lugar do Windows, sem precisar trocar de janela.
- **Dashboard** (CustomTkinter): botões, configurações, lista dos últimos 5 prints com "Abrir" e "Excluir".
- **Widget flutuante** arrastável (botão de câmera) que aciona a mesma captura.
- **Editor overlay fullscreen** com seleção por arrasto, ferramentas de anotação (pincel, retângulo, seta, blur) e undo (`Ctrl+Z`).
- **Salvamento automático** em `~/Pictures/printfacil/print_YYYYMMDD_HHMMSS.png`, com flush no disco e notificação do Explorer (o arquivo aparece na pasta imediatamente).
- **Clipboard** automático: a imagem recortada vai direto pra área de transferência.
- **OCR** integrado (EasyOCR, pt/en) — extrai texto da seleção e copia pro clipboard.
- **Iniciar com o Windows** via chave de registro `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` (toggle no dashboard).
- **Captura Rolante** (Scroll Capture): Simula Page Down na janela ativa, captura frames sequenciais via `mss` e faz stitching (costura) inteligente usando NumPy.
- **Janela de Configurações**: Interface organizada em 4 abas (Telegram, Auto-redact, Captura, LLM) que salva preferências locais via `config.py`.

## Atalhos

| Tecla | Ação |
|---|---|
| `Print Screen` (global) | Captura a tela |
| Arrastar com mouse | Selecionar área |
| `Esc` | Cancelar |
| `Enter` | Confirmar (salvar sem copiar de novo) |
| `Tab` | Confirmar e copiar |
| `Ctrl+Z` | Desfazer última anotação |

## Como rodar (desenvolvimento)

```bash
pip install mss Pillow pynput customtkinter loguru pyperclip numpy easyocr pywin32
python main.py
```

### Dependências principais

- `mss` — captura de tela rápida
- `Pillow` — manipulação de imagem
- `pynput` — hotkey listener global
- `customtkinter` — UI moderna em cima do Tkinter
- `loguru` — logging
- `easyocr` — OCR (inicializado sob demanda, não trava o app no startup)
- `pyperclip` — copiar texto do OCR

## Como gerar o `.exe`

```bash
python build.py
```

Resultado em `dist/PrintFacil.exe` (PyInstaller `--onefile --noconsole`, com assets do CustomTkinter e `collect-all` pra `easyocr`, `PIL`, `loguru`, `pynput`).

## Estrutura

```
printfacil/
├── main.py            # Entry point, hotkey listener, orquestra Dashboard/Seletor
├── gui.py             # Dashboard (CustomTkinter) e FloatingWidget arrastável
├── selector.py        # Editor overlay fullscreen com ferramentas e OCR
├── capture.py         # Captura fullscreen (mss), save com flush, clipboard via PowerShell
├── ocr.py             # EasyOCR pt/en, inicialização lazy
├── scroll_capture.py  # Captura rolante e costura de frames via NumPy/PIL
├── config_ui.py       # Interface de configurações (Toplevel com 4 abas)
├── config.py          # Gerenciamento de preferências do usuário
├── history.py         # Histórico local de capturas
├── window_info.py     # Captura de rect/bounding box de janelas ativas
├── build.py           # Empacotamento PyInstaller
├── PrintFacil.spec    # Spec do PyInstaller (referência)
└── README.md          # Este arquivo
```

## Bugs conhecidos / armadilhas

### `mainloop()` aninhado em `Toplevel` trava o salvamento (corrigido)

O editor de seleção era um `Toplevel` do Dashboard e o `show()` chamava `self.root.mainloop()` por dentro. Mas `mainloop()` só funciona em uma `Tk` raiz — em `Toplevel` o comportamento é indefinido (geralmente trava, especialmente quando chamado de dentro de um callback `after()` do Dashboard que já está com o próprio mainloop rodando). Sintoma: `Tela capturada: (1440, 900)` aparece no log, mas o salvamento nunca acontece, mesmo após clicar "Salvar" no editor.

Correção: `show()` agora espera via `self.root.wait_variable(self._done)` (um `tk.BooleanVar`) e `_safe_destroy()` seta essa variável antes de destruir a janela. Isso bloqueia de forma segura num `Toplevel` sem aninhar `mainloop()`.

## Licença

Projeto pessoal.
