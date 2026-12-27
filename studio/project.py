"""Gerenciador de projetos/episódios, cache inteligente, compatibilidade CSV/JSON e gerador Demo."""
from __future__ import annotations

import csv
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import SR
from .audio_fx import detect_music_beats, detect_speech_pauses, generate_demo_narration
from .intelligence import (
    align_script_to_words,
    analyze_narrative_beats,
    estimate_word_timestamps,
    evaluate_sync_quality,
    generate_smart_scenes,
    parse_srt_or_vtt,
    transcribe_with_whisper,
    words_to_srt,
    words_to_vtt,
)
from .media_engine import (
    AUDIO_EXTS,
    VIDEO_EXTS,
    analyze_video_clip,
    compute_waveform_peaks,
    create_placeholder_video,
    decode_audio,
    probe_audio,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
PROJECTS_DIR = ROOT_DIR / "projetos"

DEFAULT_CONFIG: Dict[str, Any] = {
    "titulo": "",
    "subtitulo": "",
    "chamada_final": "",
    "segundos_finais": 3.5,
    "altura_legenda": 0.73,
    "volume_trilha": 0.42,
    "duck_strength": 0.65,
    "volume_sfx": 0.65,
    "formato": "auto",
    "fps": 24,
    "estilo_legenda": "hormozi_pop",
    "cor_destaque": "#ffc41e",
    "color_grade": "padrao",
    "music_mood": "epico_grave",
    "barra_progresso": True,
    "vinheta": True,
    "idioma": "pt",
    "modelo_whisper": "small",
}


def sanitize_slug(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_\- ]+", "", (name or "").strip()).strip().replace(" ", "_").lower()
    return s[:48] or f"ep_{int(time.time())}"


def _cache_dir(ep_dir: Path) -> Path:
    d = ep_dir / ".studio_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def ensure_projects_dir() -> Path:
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    return PROJECTS_DIR


def find_audio_file(ep_dir: Path, prefix: str) -> Optional[Path]:
    for p in sorted(ep_dir.iterdir()):
        if p.is_file() and p.stem.lower() == prefix and p.suffix.lower() in AUDIO_EXTS:
            return p
    return None


def list_clips(ep_dir: Path) -> List[Path]:
    cd = ep_dir / "clipes"
    if not cd.exists():
        return []
    return sorted([p for p in cd.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS], key=lambda x: x.name.lower())


def list_sfx_files(ep_dir: Path) -> List[str]:
    sd = ep_dir / "sfx"
    if not sd.exists():
        return []
    return sorted([p.name for p in sd.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS])


def load_config(ep_dir: Path) -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    p = ep_dir / "config.json"
    if p.exists():
        try:
            loaded = json.loads(p.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    return cfg


def save_config(ep_dir: Path, cfg: Dict[str, Any]) -> Dict[str, Any]:
    merged = load_config(ep_dir)
    merged.update(cfg)
    (ep_dir / "config.json").write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return merged


def load_script(ep_dir: Path) -> str:
    p = ep_dir / "roteiro.txt"
    return p.read_text(encoding="utf-8-sig") if p.exists() else ""


def save_script(ep_dir: Path, text: str) -> None:
    (ep_dir / "roteiro.txt").write_text(text or "", encoding="utf-8")


def load_words(ep_dir: Path) -> List[List]:
    p = ep_dir / "legendas.json"
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        if isinstance(data, list):
            return [[str(w[0]), round(float(w[1]), 2), round(float(w[2]), 2)] for w in data if len(w) >= 3]
    except Exception:
        pass
    return []


def save_words(ep_dir: Path, words: List[List]) -> List[List]:
    clean = [[str(w[0]).strip(), round(float(w[1]), 2), round(float(w[2]), 2)] for w in words if len(w) >= 3 and str(w[0]).strip()]
    clean.sort(key=lambda x: x[1])
    (ep_dir / "legendas.json").write_text(json.dumps(clean, ensure_ascii=False, indent=0), encoding="utf-8")
    return clean


def load_scenes(ep_dir: Path) -> List[Dict[str, Any]]:
    # Prefere metadados ricos do studio_state se existirem
    studio_p = ep_dir / "projeto_studio.json"
    if studio_p.exists():
        try:
            st = json.loads(studio_p.read_text(encoding="utf-8-sig"))
            if isinstance(st.get("scenes"), list) and st["scenes"]:
                return _normalize_scenes(st["scenes"])
        except Exception:
            pass

    csv_p = ep_dir / "cenas.csv"
    if csv_p.exists():
        try:
            with csv_p.open(encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f, delimiter=";"))
            num = lambda s, d=0.0: float(str(s).replace(",", ".")) if s else d
            scenes = []
            for i, r in enumerate(rows):
                if not r.get("clipe"):
                    continue
                scenes.append({
                    "id": f"sc_{i + 1:03d}",
                    "clipe": r["clipe"].strip(),
                    "inicio_na_narracao": round(num(r.get("inicio_na_narracao"), 0.0), 2),
                    "inicio_no_clipe": round(num(r.get("inicio_no_clipe"), 0.0), 2),
                    "etiqueta": (r.get("etiqueta") or "").strip(),
                    "zoom": round(num(r.get("zoom"), 1.10), 2),
                    "camera_mode": "zoom_in",
                    "transicao": "corte",
                    "color_grade": "padrao",
                    "som": (r.get("som") or "").strip(),
                    "motivo_ia": "Importado de cenas.csv",
                })
            return _normalize_scenes(scenes)
        except Exception:
            pass
    return []


def _normalize_scenes(scenes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for i, sc in enumerate(scenes):
        if not sc.get("clipe"):
            continue
        out.append({
            "id": sc.get("id") or f"sc_{i + 1:03d}",
            "clipe": str(sc["clipe"]).strip(),
            "inicio_na_narracao": round(max(0.0, float(sc.get("inicio_na_narracao", 0.0) or 0.0)), 2),
            "inicio_no_clipe": round(max(0.0, float(sc.get("inicio_no_clipe", 0.0) or 0.0)), 2),
            "etiqueta": str(sc.get("etiqueta") or "").strip(),
            "zoom": round(max(1.0, min(1.45, float(sc.get("zoom", 1.10) or 1.10))), 2),
            "camera_mode": str(sc.get("camera_mode") or "zoom_in"),
            "transicao": str(sc.get("transicao") or "corte"),
            "color_grade": str(sc.get("color_grade") or "padrao"),
            "som": str(sc.get("som") or "").strip(),
            "tom": str(sc.get("tom") or ""),
            "intensidade": float(sc.get("intensidade", 0.5) or 0.5),
            "motivo_ia": str(sc.get("motivo_ia") or ""),
        })
    out.sort(key=lambda x: x["inicio_na_narracao"])
    if out:
        out[0]["inicio_na_narracao"] = 0.0
    return out


def save_scenes(ep_dir: Path, scenes: List[Dict[str, Any]], extra_meta: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    clean = _normalize_scenes(scenes)
    # 1. Compatibilidade total com cenas.csv (Excel PT-BR)
    csv_p = ep_dir / "cenas.csv"
    with csv_p.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["clipe", "inicio_na_narracao", "inicio_no_clipe", "etiqueta", "zoom", "som"])
        for sc in clean:
            w.writerow([
                sc["clipe"],
                f"{sc['inicio_na_narracao']:.2f}",
                f"{sc['inicio_no_clipe']:.2f}",
                sc["etiqueta"],
                f"{sc['zoom']:.2f}",
                sc["som"],
            ])

    # 2. Estado estendido do Studio
    studio_p = ep_dir / "projeto_studio.json"
    st = {}
    if studio_p.exists():
        try:
            st = json.loads(studio_p.read_text(encoding="utf-8-sig"))
        except Exception:
            st = {}
    st["scenes"] = clean
    st["updated_at"] = time.time()
    if extra_meta:
        st.update(extra_meta)
    studio_p.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    return clean


def get_clip_analysis(ep_dir: Path, clip_path: Path, force: bool = False) -> Dict[str, Any]:
    cd = _cache_dir(ep_dir)
    meta_file = cd / f"{clip_path.stem}_meta.json"
    if not force and meta_file.exists():
        try:
            cached = json.loads(meta_file.read_text(encoding="utf-8"))
            if abs(float(cached.get("mtime", -1)) - round(clip_path.stat().st_mtime, 2)) < 0.05:
                if not cached.get("thumb") or (cd / cached["thumb"]).exists():
                    return cached
        except Exception:
            pass
    return analyze_video_clip(clip_path, cache_dir=cd)


def get_narration_analysis(ep_dir: Path, force: bool = False) -> Dict[str, Any]:
    narr = find_audio_file(ep_dir, "narracao")
    if not narr:
        return {"exists": False, "duration": 0.0, "filename": None, "waveform": None, "pauses": []}
    cd = _cache_dir(ep_dir)
    cache_p = cd / "narracao_analysis.json"
    mtime = round(narr.stat().st_mtime, 2)
    if not force and cache_p.exists():
        try:
            cached = json.loads(cache_p.read_text(encoding="utf-8"))
            if cached.get("filename") == narr.name and abs(float(cached.get("mtime", -1)) - mtime) < 0.05:
                return cached
        except Exception:
            pass
    audio = decode_audio(narr, SR)
    dur = round(len(audio) / SR, 3)
    waveform = compute_waveform_peaks(audio, bins=600)
    pauses = detect_speech_pauses(audio, min_pause=0.20)
    result = {
        "exists": True,
        "filename": narr.name,
        "mtime": mtime,
        "duration": dur,
        "size_bytes": narr.stat().st_size,
        "waveform": waveform,
        "pauses": pauses,
    }
    cache_p.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def get_music_analysis(ep_dir: Path, force: bool = False) -> Dict[str, Any]:
    trilha = find_audio_file(ep_dir, "trilha")
    if not trilha:
        return {"exists": False, "duration": 0.0, "filename": None, "beats": []}
    cd = _cache_dir(ep_dir)
    cache_p = cd / "trilha_analysis.json"
    mtime = round(trilha.stat().st_mtime, 2)
    if not force and cache_p.exists():
        try:
            cached = json.loads(cache_p.read_text(encoding="utf-8"))
            if cached.get("filename") == trilha.name and abs(float(cached.get("mtime", -1)) - mtime) < 0.05:
                return cached
        except Exception:
            pass
    audio = decode_audio(trilha, SR)
    dur = round(len(audio) / SR, 3)
    beats = detect_music_beats(audio)
    result = {
        "exists": True,
        "filename": trilha.name,
        "mtime": mtime,
        "duration": dur,
        "size_bytes": trilha.stat().st_size,
        "beats": beats[:200],
    }
    cache_p.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def get_full_project_state(ep_dir: Path, project_id: str) -> Dict[str, Any]:
    """Carrega estado completo de um episódio para a UI do Studio."""
    ep_dir.mkdir(parents=True, exist_ok=True)
    (ep_dir / "clipes").mkdir(exist_ok=True)
    (ep_dir / "sfx").mkdir(exist_ok=True)

    cfg = load_config(ep_dir)
    script = load_script(ep_dir)
    words = load_words(ep_dir)
    clips_raw = list_clips(ep_dir)
    clips = [get_clip_analysis(ep_dir, p) for p in clips_raw]
    narr = get_narration_analysis(ep_dir)
    music = get_music_analysis(ep_dir)
    scenes = load_scenes(ep_dir)
    sfx_custom = list_sfx_files(ep_dir)

    voice_dur = float(narr.get("duration", 0.0) or 0.0)
    outro_sec = float(cfg.get("segundos_finais", 3.5) or 3.5) if str(cfg.get("chamada_final") or "").strip() else 0.0
    total_dur = round(voice_dur + outro_sec, 2)

    diagnostics = (
        evaluate_sync_quality(scenes, clips, words, narr.get("pauses", []), music.get("beats", []), voice_dur)
        if scenes and clips and voice_dur > 0
        else {"score": 0, "grade": "Pendente", "metrics": {}, "suggestions": []}
    )
    beats = analyze_narrative_beats(words, voice_dur) if words and voice_dur > 0 else []

    # Exports existentes
    exports = []
    for fname in ("final.mp4", "rascunho.mp4"):
        fp = ep_dir / fname
        if fp.exists():
            exports.append({
                "filename": fname,
                "size_bytes": fp.stat().st_size,
                "mtime": round(fp.stat().st_mtime, 1),
            })

    return {
        "id": project_id,
        "name": cfg.get("titulo") or project_id,
        "path": str(ep_dir),
        "config": cfg,
        "script": script,
        "words": words,
        "clips": clips,
        "narration": narr,
        "music": music,
        "scenes": scenes,
        "beats": beats,
        "sfx_custom": sfx_custom,
        "diagnostics": diagnostics,
        "voice_duration": round(voice_dur, 2),
        "total_duration": total_dur,
        "exports": exports,
    }


def list_projects(registry: Dict[str, str]) -> List[Dict[str, Any]]:
    ensure_projects_dir()
    items = []
    seen_paths = set()

    # Projetos dentro de projetos/
    for d in sorted(PROJECTS_DIR.iterdir()):
        if d.is_dir() and not d.name.startswith("."):
            seen_paths.add(str(d.resolve()))
            items.append(_summary_card(d.name, d))

    # Projetos externos abertos pelo usuário
    for pid, pstr in list(registry.items()):
        p = Path(pstr)
        if p.exists() and p.is_dir() and str(p.resolve()) not in seen_paths:
            seen_paths.add(str(p.resolve()))
            items.append(_summary_card(pid, p, external=True))
    return items


def _summary_card(pid: str, ep_dir: Path, external: bool = False) -> Dict[str, Any]:
    cfg = load_config(ep_dir)
    clips = list_clips(ep_dir)
    narr = find_audio_file(ep_dir, "narracao")
    has_final = (ep_dir / "final.mp4").exists()
    thumb = None
    if clips:
        ca = ep_dir / ".studio_cache" / f"{clips[0].stem}_thumb.jpg"
        if ca.exists():
            thumb = ca.name
    return {
        "id": pid,
        "title": cfg.get("titulo") or pid,
        "path": str(ep_dir),
        "external": external,
        "clip_count": len(clips),
        "has_narration": narr is not None,
        "has_final": has_final,
        "thumb": thumb,
    }


def create_project(name: str, title: str = "", formato: str = "9:16") -> Tuple[str, Path]:
    ensure_projects_dir()
    slug = sanitize_slug(name)
    ep_dir = PROJECTS_DIR / slug
    suffix = 2
    while ep_dir.exists():
        ep_dir = PROJECTS_DIR / f"{slug}_{suffix}"
        suffix += 1
    slug = ep_dir.name
    (ep_dir / "clipes").mkdir(parents=True, exist_ok=True)
    (ep_dir / "sfx").mkdir(parents=True, exist_ok=True)
    cfg = dict(DEFAULT_CONFIG)
    cfg["titulo"] = title or name.upper()
    cfg["formato"] = formato
    save_config(ep_dir, cfg)
    return slug, ep_dir


def create_demo_episode(slug: str = "demo_ep01") -> Tuple[str, Path]:
    """Cria um episódio demonstrativo completo e funcional pronto para editar, sincronizar e renderizar."""
    ensure_projects_dir()
    ep_dir = PROJECTS_DIR / slug
    if ep_dir.exists():
        shutil.rmtree(ep_dir, ignore_errors=True)
    (ep_dir / "clipes").mkdir(parents=True, exist_ok=True)
    (ep_dir / "sfx").mkdir(parents=True, exist_ok=True)

    script = (
        "Quando o horizonte apagou pela primeira vez, ninguém acreditou. "
        "De repente, um sinal antigo ecoou do abismo profundo! "
        "Cada passo na tempestade parecia o último. "
        "Mas a verdade estava escondida além da luz do despertar."
    )
    save_script(ep_dir, script)

    cfg = {
        **DEFAULT_CONFIG,
        "titulo": "O ÚLTIMO HORIZONTE",
        "subtitulo": "EP. 01 · DEMO",
        "chamada_final": "A SEGUIR: EP. 02",
        "segundos_finais": 3.0,
        "formato": "9:16",
        "estilo_legenda": "hormozi_pop",
        "cor_destaque": "#ffc41e",
        "color_grade": "epico_dourado",
        "music_mood": "epico_grave",
        "barra_progresso": True,
        "vinheta": True,
    }
    save_config(ep_dir, cfg)

    # 4 clipes animados temáticos (nomes semânticos para o motor IA!)
    clip_specs = [
        ("01_horizonte.mp4", "horizonte", 4.6),
        ("02_abismo.mp4", "abismo", 4.8),
        ("03_tempestade.mp4", "tempestade", 4.4),
        ("04_despertar.mp4", "despertar", 5.0),
    ]
    for fname, theme, dur in clip_specs:
        create_placeholder_video(ep_dir / "clipes" / fname, width=540, height=960, fps=24, duration=dur, theme=theme, label=fname)

    # Narração sintética rítmica + timestamps precisos
    narr_path, words = generate_demo_narration(ep_dir / "narracao.wav", script)
    save_words(ep_dir, words)

    # Analisa mídia e executa o Motor de Inteligência!
    clips = [get_clip_analysis(ep_dir, ep_dir / "clipes" / fname, force=True) for fname, _, _ in clip_specs]
    narr = get_narration_analysis(ep_dir, force=True)
    result = generate_smart_scenes(
        clips=clips,
        words=words,
        total_dur=narr["duration"],
        mode="narrativo_inteligente",
        pauses=narr["pauses"],
        options={"allow_reuse": False, "auto_sfx": True, "auto_badges": True, "auto_camera": True, "auto_transitions": True},
    )
    save_scenes(ep_dir, result["scenes"], extra_meta={"mode": "narrativo_inteligente", "demo": True})
    return slug, ep_dir


def run_transcription(ep_dir: Path, method: str = "auto", model_size: str = "small", language: str = "pt", srt_content: str = "") -> Dict[str, Any]:
    """Transcreve ou gera timestamps por Whisper, SRT/VTT importado ou estimativa rápida."""
    narr = find_audio_file(ep_dir, "narracao")
    script = load_script(ep_dir)

    if method == "srt" and srt_content.strip():
        words = parse_srt_or_vtt(srt_content)
        if not words:
            raise ValueError("Nenhuma legenda válida encontrada no conteúdo SRT/VTT.")
        save_words(ep_dir, words)
        return {"method": "srt", "word_count": len(words), "words": words}

    if not narr:
        raise FileNotFoundError("Envie o arquivo de narração antes de transcrever.")

    info = probe_audio(narr)
    dur = float(info["duration"] or 1.0)

    if method == "estimate":
        if not script.strip():
            raise ValueError("Escreva o roteiro antes de usar a estimativa rápida.")
        words = estimate_word_timestamps(script, dur)
        save_words(ep_dir, words)
        return {"method": "estimate", "word_count": len(words), "words": words}

    # Whisper (auto ou explícito)
    try:
        words = transcribe_with_whisper(
            narr,
            ep_dir / "roteiro.txt" if script.strip() else None,
            model_size=model_size,
            language=language,
        )
        save_words(ep_dir, words)
        return {"method": "whisper", "word_count": len(words), "words": words}
    except Exception as exc:
        if method == "auto" and script.strip():
            words = estimate_word_timestamps(script, dur)
            save_words(ep_dir, words)
            return {
                "method": "estimate_fallback",
                "word_count": len(words),
                "words": words,
                "warning": f"Whisper indisponível ({exc}); usei estimativa sincronizada pelo roteiro.",
            }
        raise


def export_subtitles_text(ep_dir: Path, fmt: str = "srt") -> str:
    words = load_words(ep_dir)
    narr = get_narration_analysis(ep_dir)
    dur = float(narr.get("duration", 0.0) or 1.0)
    if fmt == "vtt":
        return words_to_vtt(words, dur)
    return words_to_srt(words, dur)
