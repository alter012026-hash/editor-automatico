#!/usr/bin/env python3
"""Iniciador do Editor Automático (abre automaticamente no navegador)."""
from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

from studio.project import create_demo_episode, ensure_projects_dir


def main():
    port = int(os.environ.get("EDITOR_AUTO_PORT", os.environ.get("STICKVERSO_PORT", "8765")))
    host = os.environ.get("EDITOR_AUTO_HOST", os.environ.get("STICKVERSO_HOST", "127.0.0.1"))
    url = f"http://{host}:{port}"

    # Cria episódio demo automaticamente na primeira abertura se não houver projetos
    proj_dir = ensure_projects_dir()
    has_any = any(d.is_dir() and not d.name.startswith(".") for d in proj_dir.iterdir())
    if not has_any:
        print("Primeira execução: preparando episódio demonstrativo do Editor Automático...")
        try:
            create_demo_episode()
            print("Demo pronto em projetos/demo_ep01!")
        except Exception as exc:
            print(f"Aviso: não foi possível criar demo automático ({exc}).")

    def open_browser():
        time.sleep(1.1)
        if os.environ.get("EDITOR_AUTO_NO_BROWSER", os.environ.get("STICKVERSO_NO_BROWSER")) != "1":
            webbrowser.open(url)

    print(f"\n==========================================")
    print(f"  Editor Automático v2.0 iniciado!")
    print(f"  Acesse: {url}")
    print(f"  Pressione Ctrl+C para encerrar.")
    print(f"==========================================\n")
    threading.Thread(target=open_browser, daemon=True).start()
    uvicorn.run("studio.server:app", host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
