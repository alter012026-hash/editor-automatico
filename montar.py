#!/usr/bin/env python3
"""Montador de episódios narrados (CLI + Motor Inteligente v2.0 via PyAV).

Uso:
  python montar.py PASTA_DO_EPISODIO [--modo narrativo_inteligente|cronologico_pausas|ritmo_dinamico|cinematografico] [--rascunho]
  python montar.py --studio     (abre a interface gráfica moderna Editor Automático)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
if str(AQUI) not in sys.path:
    sys.path.insert(0, str(AQUI))

from studio.intelligence import generate_smart_scenes
from studio.project import (
    get_clip_analysis,
    get_music_analysis,
    get_narration_analysis,
    list_clips,
    load_config,
    load_scenes,
    load_words,
    run_transcription,
    save_scenes,
)
from studio.renderer import render_episode


def main():
    parser = argparse.ArgumentParser(description="Editor Automático — Montador inteligente de episódios narrados")
    parser.add_argument("pasta", nargs="?", help="Pasta do episódio (com clipes/ e narracao.*)")
    parser.add_argument("--studio", action="store_true", help="Abre a interface gráfica Editor Automático")
    parser.add_argument("--modo", default="narrativo_inteligente",
                        choices=["narrativo_inteligente", "cronologico_pausas", "ritmo_dinamico", "cinematografico"],
                        help="Modo do motor de inteligência para gerar cenas")
    parser.add_argument("--rascunho", action="store_true", help="Renderiza preview rápido em menor resolução")
    parser.add_argument("--resincronizar", action="store_true", help="Recria cenas.csv usando o motor inteligente")
    args = parser.parse_args()

    if args.studio or not args.pasta:
        import iniciar_studio
        iniciar_studio.main()
        return

    ep_dir = Path(args.pasta).resolve()
    if not ep_dir.exists():
        sys.exit(f"Pasta não encontrada: {ep_dir}")

    clip_paths = list_clips(ep_dir)
    narr = get_narration_analysis(ep_dir)
    if not clip_paths or not narr.get("exists"):
        sys.exit("A pasta precisa conter clipes/*.mp4 e narracao.*")

    cfg = load_config(ep_dir)
    words = load_words(ep_dir)
    if not words:
        print("Transcrevendo narração...")
        res = run_transcription(ep_dir, method="auto", model_size=cfg.get("modelo_whisper", "small"), language=cfg.get("idioma", "pt"))
        words = res["words"]
        if res.get("warning"):
            print("Aviso:", res["warning"])

    scenes = load_scenes(ep_dir)
    if not scenes or args.resincronizar:
        print(f"Analisando clipes e sincronizando cenas ({args.modo})...")
        clips = [get_clip_analysis(ep_dir, p) for p in clip_paths]
        music = get_music_analysis(ep_dir)
        plan = generate_smart_scenes(
            clips=clips,
            words=words,
            total_dur=float(narr["duration"]),
            mode=args.modo,
            pauses=narr.get("pauses", []),
            music_beats=music.get("beats", []),
        )
        scenes = plan["scenes"]
        save_scenes(ep_dir, scenes, extra_meta={"mode": args.modo})
        diag = plan["diagnostics"]
        print(f"Sincronização concluída! Score: {diag['score']}/100 ({diag['grade']}) · {len(scenes)} cenas.")

    quality = "rascunho" if args.rascunho else "alta"
    out_name = "rascunho.mp4" if args.rascunho else "final.mp4"

    last_pct = -1

    def prog(info):
        nonlocal last_pct
        p = int(info.get("percent", 0))
        if p >= last_pct + 5 or p == 100:
            last_pct = p
            print(f"  [{p:3d}%] {info.get('detail', '')}")

    res = render_episode(ep_dir, scenes, words, cfg, output_path=ep_dir / out_name, quality=quality, progress_cb=prog)
    print(f"\nPronto: {res['output_path']} ({res['width']}x{res['height']} @ {res['fps']}fps, {res['duration']}s)")


if __name__ == "__main__":
    main()
