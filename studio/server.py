"""Servidor HTTP/REST/SSE do Editor Automático (FastAPI)."""
from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import APP_NAME, __version__
from .audio_fx import MOOD_CATALOG, SFX_CATALOG
from .intelligence import (
    CAMERA_MODES,
    COLOR_GRADES,
    SYNC_MODES,
    TRANSITION_OPTIONS,
    evaluate_sync_quality,
    generate_smart_scenes,
)
from .media_engine import AUDIO_EXTS, VIDEO_EXTS, has_ffmpeg_cli
from .project import (
    PROJECTS_DIR,
    ROOT_DIR,
    create_demo_episode,
    create_project,
    ensure_projects_dir,
    export_subtitles_text,
    find_audio_file,
    get_clip_analysis,
    get_full_project_state,
    get_music_analysis,
    get_narration_analysis,
    list_projects,
    load_config,
    load_scenes,
    load_words,
    run_transcription,
    sanitize_slug,
    save_config,
    save_scenes,
    save_script,
    save_words,
)
from .renderer import render_episode

WEB_DIR = Path(__file__).resolve().parent / "web"
FONTS_DIR = ROOT_DIR / "fontes"
REGISTRY_FILE = ensure_projects_dir() / ".registry.json"

app = FastAPI(title=APP_NAME, version=__version__)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------- Registro de projetos externos & Jobs de render
def _load_registry() -> Dict[str, str]:
    if REGISTRY_FILE.exists():
        try:
            data = json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _save_registry(reg: Dict[str, str]) -> None:
    REGISTRY_FILE.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")


def _resolve_project_dir(project_id: str) -> Path:
    ensure_projects_dir()
    candidate = PROJECTS_DIR / project_id
    if candidate.exists() and candidate.is_dir():
        return candidate
    reg = _load_registry()
    if project_id in reg:
        p = Path(reg[project_id])
        if p.exists() and p.is_dir():
            return p
    raise HTTPException(status_code=404, detail=f"Projeto '{project_id}' não encontrado.")


RENDER_JOBS: Dict[str, Dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()


# ---------- Modelos Pydantic
class CreateProjectReq(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    title: str = ""
    formato: str = "9:16"


class OpenPathReq(BaseModel):
    path: str


class ScriptReq(BaseModel):
    script: str


class ConfigReq(BaseModel):
    config: Dict[str, Any]


class ScenesReq(BaseModel):
    scenes: List[Dict[str, Any]]


class WordsReq(BaseModel):
    words: List[List[Any]]


class TranscribeReq(BaseModel):
    method: str = "auto"  # auto | whisper | estimate | srt
    model_size: str = "small"
    language: str = "pt"
    srt_content: str = ""


class SmartSyncReq(BaseModel):
    mode: str = "narrativo_inteligente"
    options: Dict[str, Any] = Field(default_factory=dict)


class RenderReq(BaseModel):
    quality: str = "alta"  # alta | rascunho


class ApplyFixReq(BaseModel):
    type: str
    scene_index: int
    new_time: Optional[float] = None
    new_in_point: Optional[float] = None
    split_time: Optional[float] = None


# ---------- Streaming de vídeo/áudio com Range (206 Partial Content)
def _stream_media_file(path: Path, request: Request):
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="Arquivo de mídia não encontrado.")
    file_size = path.stat().st_size
    content_type = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(path, media_type=content_type, headers={"Accept-Ranges": "bytes"})

    m = re.match(r"bytes=(\d*)-(\d*)", range_header)
    if not m:
        return FileResponse(path, media_type=content_type, headers={"Accept-Ranges": "bytes"})

    start = int(m.group(1)) if m.group(1) else 0
    end = int(m.group(2)) if m.group(2) else min(file_size - 1, start + 2 * 1024 * 1024)
    end = min(end, file_size - 1)
    if start >= file_size or start > end:
        raise HTTPException(status_code=416, detail="Range inválido")
    length = end - start + 1

    def iter_file():
        with path.open("rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
    }
    return StreamingResponse(iter_file(), status_code=206, headers=headers, media_type=content_type)


# ---------- Rotas de Sistema & Catálogos
@app.get("/api/meta")
def api_meta():
    return {
        "app": APP_NAME,
        "version": __version__,
        "ffmpeg_cli": has_ffmpeg_cli(),
        "pyav_engine": True,
        "sync_modes": SYNC_MODES,
        "transitions": TRANSITION_OPTIONS,
        "camera_modes": CAMERA_MODES,
        "color_grades": COLOR_GRADES,
        "sfx_catalog": SFX_CATALOG,
        "mood_catalog": MOOD_CATALOG,
    }


@app.get("/api/projects")
def api_list_projects():
    reg = _load_registry()
    return {"projects": list_projects(reg)}


@app.post("/api/projects")
def api_create_project(req: CreateProjectReq):
    pid, ep_dir = create_project(req.name, req.title, req.formato)
    return get_full_project_state(ep_dir, pid)


@app.post("/api/projects/demo")
def api_create_demo():
    pid, ep_dir = create_demo_episode()
    return get_full_project_state(ep_dir, pid)


@app.post("/api/projects/open-path")
def api_open_path(req: OpenPathReq):
    p = Path(req.path.strip().strip('"'))
    if not p.exists() or not p.is_dir():
        raise HTTPException(status_code=400, detail="Pasta não encontrada neste caminho.")
    pid = sanitize_slug(p.name)
    reg = _load_registry()
    if pid in reg and Path(reg[pid]).resolve() != p.resolve():
        pid = f"{pid}_{abs(hash(str(p.resolve()))) % 1000}"
    reg[pid] = str(p.resolve())
    _save_registry(reg)
    return get_full_project_state(p, pid)


@app.get("/api/projects/{project_id}")
def api_get_project(project_id: str):
    ep_dir = _resolve_project_dir(project_id)
    return get_full_project_state(ep_dir, project_id)


@app.delete("/api/projects/{project_id}")
def api_delete_project(project_id: str):
    reg = _load_registry()
    if project_id in reg:
        reg.pop(project_id)
        _save_registry(reg)
        return {"ok": True, "removed_external": True}
    ep_dir = _resolve_project_dir(project_id)
    if ep_dir.parent.resolve() != PROJECTS_DIR.resolve():
        raise HTTPException(status_code=400, detail="Só é possível excluir projetos internos da pasta projetos/.")
    shutil.rmtree(ep_dir, ignore_errors=True)
    return {"ok": True}


# ---------- Upload e Gerenciamento de Mídia
@app.post("/api/projects/{project_id}/upload/clips")
async def api_upload_clips(project_id: str, files: List[UploadFile] = File(...)):
    ep_dir = _resolve_project_dir(project_id)
    clipes_dir = ep_dir / "clipes"
    clipes_dir.mkdir(parents=True, exist_ok=True)
    added = []
    for f in files:
        safe_name = Path(f.filename or "clipe.mp4").name
        ext = Path(safe_name).suffix.lower()
        if ext not in VIDEO_EXTS:
            continue
        dest = clipes_dir / safe_name
        with dest.open("wb") as out:
            shutil.copyfileobj(f.file, out)
        added.append(get_clip_analysis(ep_dir, dest, force=True))
    return {"added": added, "project": get_full_project_state(ep_dir, project_id)}


@app.delete("/api/projects/{project_id}/clips/{clip_name}")
def api_delete_clip(project_id: str, clip_name: str):
    ep_dir = _resolve_project_dir(project_id)
    target = ep_dir / "clipes" / Path(clip_name).name
    if not target.exists():
        raise HTTPException(status_code=404, detail="Clipe não encontrado.")
    target.unlink()
    # Limpa cenas que apontavam exclusivamente? Mantém aviso ou remove referências
    scenes = [s for s in load_scenes(ep_dir) if s.get("clipe") != target.name]
    save_scenes(ep_dir, scenes)
    return get_full_project_state(ep_dir, project_id)


@app.post("/api/projects/{project_id}/upload/audio/{kind}")
async def api_upload_audio(project_id: str, kind: str, file: UploadFile = File(...)):
    if kind not in ("narracao", "trilha"):
        raise HTTPException(status_code=400, detail="Tipo deve ser 'narracao' ou 'trilha'.")
    ep_dir = _resolve_project_dir(project_id)
    ext = Path(file.filename or ".mp3").suffix.lower()
    if ext not in AUDIO_EXTS:
        raise HTTPException(status_code=400, detail="Formato de áudio não suportado.")
    # Remove versão anterior
    old = find_audio_file(ep_dir, kind)
    if old and old.exists():
        old.unlink()
    dest = ep_dir / f"{kind}{ext}"
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    if kind == "narracao":
        get_narration_analysis(ep_dir, force=True)
    else:
        get_music_analysis(ep_dir, force=True)
    return get_full_project_state(ep_dir, project_id)


@app.post("/api/projects/{project_id}/upload/sfx")
async def api_upload_sfx(project_id: str, file: UploadFile = File(...)):
    ep_dir = _resolve_project_dir(project_id)
    sfx_dir = ep_dir / "sfx"
    sfx_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "sfx.wav").name
    ext = Path(safe_name).suffix.lower()
    if ext not in AUDIO_EXTS:
        raise HTTPException(status_code=400, detail="Formato de SFX não suportado.")
    dest = sfx_dir / safe_name
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    return get_full_project_state(ep_dir, project_id)


@app.get("/api/projects/{project_id}/media/clip/{filename}")
def api_stream_clip(project_id: str, filename: str, request: Request):
    ep_dir = _resolve_project_dir(project_id)
    return _stream_media_file(ep_dir / "clipes" / Path(filename).name, request)


@app.get("/api/projects/{project_id}/media/audio/{kind}")
def api_stream_audio(project_id: str, kind: str, request: Request):
    ep_dir = _resolve_project_dir(project_id)
    f = find_audio_file(ep_dir, kind)
    if not f:
        raise HTTPException(status_code=404, detail="Áudio não encontrado.")
    return _stream_media_file(f, request)


@app.get("/api/projects/{project_id}/media/sfx/{filename}")
def api_stream_sfx(project_id: str, filename: str, request: Request):
    ep_dir = _resolve_project_dir(project_id)
    return _stream_media_file(ep_dir / "sfx" / Path(filename).name, request)


@app.get("/api/projects/{project_id}/media/cache/{filename}")
def api_get_cache_file(project_id: str, filename: str):
    ep_dir = _resolve_project_dir(project_id)
    target = ep_dir / ".studio_cache" / Path(filename).name
    if not target.exists():
        raise HTTPException(status_code=404, detail="Cache não encontrado.")
    return FileResponse(target, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/projects/{project_id}/exports/{filename}")
def api_stream_export(project_id: str, filename: str, request: Request, download: int = Query(0)):
    ep_dir = _resolve_project_dir(project_id)
    safe = Path(filename).name
    if safe not in ("final.mp4", "rascunho.mp4"):
        raise HTTPException(status_code=404, detail="Arquivo inválido.")
    target = ep_dir / safe
    if not target.exists():
        raise HTTPException(status_code=404, detail="Vídeo ainda não renderizado.")
    if download:
        return FileResponse(target, filename=f"{project_id}_{safe}", media_type="video/mp4")
    return _stream_media_file(target, request)


@app.get("/api/projects/{project_id}/download/{fmt}")
def api_download_aux(project_id: str, fmt: str):
    ep_dir = _resolve_project_dir(project_id)
    if fmt == "srt":
        txt = export_subtitles_text(ep_dir, "srt")
        return PlainTextResponse(txt, media_type="application/x-subrip", headers={"Content-Disposition": f'attachment; filename="{project_id}.srt"'})
    if fmt == "vtt":
        txt = export_subtitles_text(ep_dir, "vtt")
        return PlainTextResponse(txt, media_type="text/vtt", headers={"Content-Disposition": f'attachment; filename="{project_id}.vtt"'})
    if fmt == "csv":
        p = ep_dir / "cenas.csv"
        if not p.exists():
            raise HTTPException(status_code=404, detail="cenas.csv ainda não gerado.")
        return FileResponse(p, filename=f"{project_id}_cenas.csv", media_type="text/csv")
    raise HTTPException(status_code=400, detail="Formato inválido.")


# ---------- Edição & Persistência
@app.put("/api/projects/{project_id}/config")
def api_save_config(project_id: str, req: ConfigReq):
    ep_dir = _resolve_project_dir(project_id)
    cfg = save_config(ep_dir, req.config)
    return {"config": cfg}


@app.put("/api/projects/{project_id}/script")
def api_save_script(project_id: str, req: ScriptReq):
    ep_dir = _resolve_project_dir(project_id)
    save_script(ep_dir, req.script)
    return {"ok": True}


@app.put("/api/projects/{project_id}/words")
def api_save_words(project_id: str, req: WordsReq):
    ep_dir = _resolve_project_dir(project_id)
    words = save_words(ep_dir, req.words)
    return {"words": words, "project": get_full_project_state(ep_dir, project_id)}


@app.put("/api/projects/{project_id}/scenes")
def api_save_scenes(project_id: str, req: ScenesReq):
    ep_dir = _resolve_project_dir(project_id)
    scenes = save_scenes(ep_dir, req.scenes)
    narr = get_narration_analysis(ep_dir)
    music = get_music_analysis(ep_dir)
    clips = [get_clip_analysis(ep_dir, p) for p in sorted((ep_dir / "clipes").glob("*")) if p.suffix.lower() in VIDEO_EXTS]
    words = load_words(ep_dir)
    diagnostics = evaluate_sync_quality(scenes, clips, words, narr.get("pauses", []), music.get("beats", []), float(narr.get("duration", 0.0) or 1.0))
    return {"scenes": scenes, "diagnostics": diagnostics}


# ---------- Motor de Inteligência & Transcrição
@app.post("/api/projects/{project_id}/transcribe")
def api_transcribe(project_id: str, req: TranscribeReq):
    ep_dir = _resolve_project_dir(project_id)
    try:
        res = run_transcription(
            ep_dir,
            method=req.method,
            model_size=req.model_size,
            language=req.language,
            srt_content=req.srt_content,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {**res, "project": get_full_project_state(ep_dir, project_id)}


@app.post("/api/projects/{project_id}/smart-sync")
def api_smart_sync(project_id: str, req: SmartSyncReq):
    ep_dir = _resolve_project_dir(project_id)
    clip_files = sorted([p for p in (ep_dir / "clipes").iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS], key=lambda x: x.name.lower())
    if not clip_files:
        raise HTTPException(status_code=400, detail="Envie pelo menos um clipe de vídeo antes de sincronizar.")
    narr = get_narration_analysis(ep_dir)
    if not narr.get("exists"):
        raise HTTPException(status_code=400, detail="Envie a narração antes de sincronizar.")
    music = get_music_analysis(ep_dir)
    clips = [get_clip_analysis(ep_dir, p) for p in clip_files]
    words = load_words(ep_dir)

    result = generate_smart_scenes(
        clips=clips,
        words=words,
        total_dur=float(narr["duration"]),
        mode=req.mode,
        pauses=narr.get("pauses", []),
        music_beats=music.get("beats", []),
        options=req.options,
    )
    save_scenes(ep_dir, result["scenes"], extra_meta={"mode": req.mode})
    return {
        "sync_result": result,
        "project": get_full_project_state(ep_dir, project_id),
    }


@app.post("/api/projects/{project_id}/apply-fix")
def api_apply_fix(project_id: str, req: ApplyFixReq):
    ep_dir = _resolve_project_dir(project_id)
    scenes = load_scenes(ep_dir)
    idx = req.scene_index
    if idx < 0 or idx >= len(scenes):
        raise HTTPException(status_code=400, detail="Índice de cena inválido.")

    if req.type == "snap_cut" and req.new_time is not None:
        scenes[idx]["inicio_na_narracao"] = round(float(req.new_time), 2)
        scenes[idx]["motivo_ia"] = f"Ajustado automaticamente para pausa em {req.new_time:.2f}s"
    elif req.type == "reset_in_point":
        scenes[idx]["inicio_no_clipe"] = round(float(req.new_in_point or 0.0), 2)
        scenes[idx]["motivo_ia"] = "Início do clipe zerado para evitar slow-mo excessivo"
    elif req.type == "split_scene" and req.split_time is not None:
        orig = dict(scenes[idx])
        part2 = dict(orig)
        part2["id"] = f"sc_{int(time.time() * 1000) % 100000}"
        part2["inicio_na_narracao"] = round(float(req.split_time), 2)
        part2["inicio_no_clipe"] = 0.0
        part2["etiqueta"] = ""
        part2["transicao"] = "dissolve"
        part2["motivo_ia"] = "Dividida automaticamente para melhorar o ritmo"
        scenes.insert(idx + 1, part2)

    save_scenes(ep_dir, scenes)
    return get_full_project_state(ep_dir, project_id)


# ---------- Renderização Assíncrona com Progresso via SSE
def _run_render_job(job_id: str, ep_dir: Path, quality: str, cancel_event: threading.Event):
    t0 = time.time()

    def on_progress(info: Dict[str, Any]):
        elapsed = max(0.1, time.time() - t0)
        pct = float(info.get("percent", 0.0))
        eta = round(elapsed * (100.0 - pct) / pct, 1) if pct > 4.0 else None
        with JOBS_LOCK:
            job = RENDER_JOBS.get(job_id)
            if job:
                job.update({**info, "elapsed": round(elapsed, 1), "eta": eta})

    try:
        cfg = load_config(ep_dir)
        scenes = load_scenes(ep_dir)
        words = load_words(ep_dir)
        out_name = "rascunho.mp4" if quality == "rascunho" else "final.mp4"
        res = render_episode(
            ep_dir=ep_dir,
            scenes=scenes,
            words=words,
            config=cfg,
            output_path=ep_dir / out_name,
            quality=quality,
            progress_cb=on_progress,
            cancel_event=cancel_event,
        )
        with JOBS_LOCK:
            RENDER_JOBS[job_id].update({"status": "done", "percent": 100.0, "result": res, "elapsed": round(time.time() - t0, 1), "eta": 0})
    except InterruptedError:
        with JOBS_LOCK:
            RENDER_JOBS[job_id].update({"status": "cancelled", "detail": "Cancelado pelo usuário."})
    except Exception as exc:
        with JOBS_LOCK:
            RENDER_JOBS[job_id].update({"status": "error", "error": str(exc), "detail": str(exc)})


@app.post("/api/projects/{project_id}/render")
def api_start_render(project_id: str, req: RenderReq):
    ep_dir = _resolve_project_dir(project_id)
    job_id = uuid.uuid4().hex[:12]
    cancel_ev = threading.Event()
    with JOBS_LOCK:
        RENDER_JOBS[job_id] = {
            "job_id": job_id,
            "project_id": project_id,
            "quality": req.quality,
            "status": "running",
            "stage": "init",
            "percent": 0.0,
            "detail": "Iniciando motor de renderização...",
            "elapsed": 0.0,
            "eta": None,
            "_cancel": cancel_ev,
        }
    t = threading.Thread(target=_run_render_job, args=(job_id, ep_dir, req.quality, cancel_ev), daemon=True)
    t.start()
    return {"job_id": job_id}


def _safe_job_snapshot(job: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in job.items() if not k.startswith("_")}


@app.get("/api/render/{job_id}")
def api_get_render(job_id: str):
    with JOBS_LOCK:
        job = RENDER_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job não encontrado.")
        return _safe_job_snapshot(job)


@app.post("/api/render/{job_id}/cancel")
def api_cancel_render(job_id: str):
    with JOBS_LOCK:
        job = RENDER_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job não encontrado.")
        job["_cancel"].set()
        return {"ok": True}


@app.get("/api/render/{job_id}/events")
async def api_render_events(job_id: str):
    async def gen():
        while True:
            with JOBS_LOCK:
                job = RENDER_JOBS.get(job_id)
                snap = _safe_job_snapshot(job) if job else None
            if not snap:
                yield f"data: {json.dumps({'status': 'error', 'error': 'Job não encontrado'})}\n\n"
                break
            yield f"data: {json.dumps(snap, ensure_ascii=False)}\n\n"
            if snap["status"] in ("done", "error", "cancelled"):
                break
            await asyncio.sleep(0.35)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- Frontend & Fontes Estáticas
if FONTS_DIR.exists():
    app.mount("/fonts", StaticFiles(directory=str(FONTS_DIR)), name="fonts")

if WEB_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(WEB_DIR)), name="assets")


@app.get("/")
def api_index():
    idx = WEB_DIR / "index.html"
    if not idx.exists():
        return JSONResponse({"status": "ok", "message": "Editor Automático API online"})
    return FileResponse(idx)
