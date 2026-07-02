"""
Script de automação para compilar o PrintFácil para um executável (.exe) standalone usando PyInstaller.
"""
import os
import sys
import subprocess
import shutil
from pathlib import Path

def check_or_install_pyinstaller():
    try:
        import PyInstaller
        print("PyInstaller já está instalado.")
    except ImportError:
        print("PyInstaller não encontrado. Instalando via pip...")
        subprocess.run([sys.executable, "-m", "pip", "install", "pyinstaller"], check=True)

def build_executable():
    print("Iniciando processo de compilação do PrintFácil...")
    check_or_install_pyinstaller()

    # Define caminhos
    current_dir = Path(__file__).parent.resolve()
    main_file = current_dir / "main.py"
    dist_dir = current_dir / "dist"
    build_dir = current_dir / "build"

    # Limpa compilações anteriores se existirem
    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    if build_dir.exists():
        shutil.rmtree(build_dir)

    # Identifica o caminho do customtkinter para garantir que seus recursos (assets/themes) sejam incluídos
    try:
        import customtkinter
        ctk_path = Path(customtkinter.__file__).parent.resolve()
        # No Windows, o separador do PyInstaller para --add-data é ';'
        add_data_ctk = f"--add-data={ctk_path};customtkinter/"
    except ImportError:
        add_data_ctk = ""
        print("Aviso: customtkinter não está instalado. Certifique-se de instalar as dependências antes de compilar.")

    # Comando básico de compilação do PyInstaller
    # --onefile: empacota tudo em um único arquivo executável
    # --noconsole: oculta a janela preta do prompt de comando
    # --clean: limpa o cache do PyInstaller antes de iniciar
    cmd = [
        "pyinstaller",
        "--onefile",
        "--noconsole",
        "--clean",
        f"--name=PrintFacil",
    ]

    if add_data_ctk:
        cmd.append(add_data_ctk)

    # Adiciona a coleta de pacotes grandes como easyocr, numpy, torch se estiverem instalados
    # para evitar problemas de imports dinâmicos no PyInstaller
    for pkg in ["easyocr", "PIL", "loguru", "pynput"]:
        cmd.append(f"--collect-all={pkg}")

    # Arquivo principal de entrada
    cmd.append(str(main_file))

    print(f"Executando comando de compilação:\n{' '.join(cmd)}")

    try:
        subprocess.run(cmd, check=True)
        print("\n==================================================")
        print("COMPILAÇÃO CONCLUÍDA COM SUCESSO!")
        exe_path = dist_dir / "PrintFacil.exe"
        print(f"Seu executável está pronto em: {exe_path}")
        print("==================================================")
    except subprocess.CalledProcessError as e:
        print(f"\nErro durante a compilação: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    build_executable()
