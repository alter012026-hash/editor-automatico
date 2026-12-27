"""Motor universal de mídia baseado em PyAV (zero dependência de ffmpeg.exe externo).

Fornece inspeção de vídeo/áudio, decodificação de áudio para NumPy float32 estéreo,
extração de miniaturas/filmstrips, análise visual de movimento/nitidez/cor/luminância
e detecção de frames pretos para otimização inteligente de ponto de entrada.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import av
import numpy as np
from PIL import Image

from . import SR

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".opus", ".wma"}


def has_ffmpeg_cli() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def probe_video(path: Path | str) -> Dict[str, Any]:
    """Retorna metadados completos do vídeo usando PyAV."""
    p = Path(path)
    with av.open(str(p)) as container:
        if not container.streams.video:
            raise ValueError(f"Arquivo sem stream de vídeo: {p.name}")
        v = container.streams.video[0]
        width = int(v.codec_context.width or v.width or 0)
        height = int(v.codec_context.height or v.height or 0)
        # Respeita rotação em vídeos gravados no celular
        rotation = 0
        try:
            for sd in (getattr(v, "side_data", None) or []):
                if hasattr(sd, "rotation"):
                    rotation = int(sd.rotation) % 360
            if rotation == 0 and v.metadata and "rotate" in v.metadata:
                rotation = int(v.metadata["rotate"]) % 360
        except Exception:
            rotation = 0
        if rotation in (90, 270):
            width, height = height, width

        fps = 24.0
        if v.average_rate:
            fps = float(v.average_rate)
        elif v.guessed_rate:
            fps = float(v.guessed_rate)
        fps = max(1.0, min(120.0, fps))

        dur = 0.0
        if container.duration is not None:
            dur = float(container.duration) / float(av.time_base)
        elif v.duration is not None and v.time_base is not None:
            dur = float(v.duration * v.time_base)
        dur = max(0.0, dur)

        return {
            "width": width,
            "height": height,
            "fps": round(fps, 3),
            "duration": round(dur, 3),
            "codec": v.codec_context.name if v.codec_context else "unknown",
            "has_audio": len(container.streams.audio) > 0,
            "size_bytes": p.stat().st_size if p.exists() else 0,
            "aspect": round(width / max(height, 1), 4),
            "orientation": "vertical" if height > width else ("square" if width == height else "horizontal"),
        }


def probe_audio(path: Path | str) -> Dict[str, Any]:
    """Retorna metadados de um arquivo de áudio usando PyAV."""
    p = Path(path)
    with av.open(str(p)) as container:
        if not container.streams.audio:
            raise ValueError(f"Arquivo sem stream de áudio: {p.name}")
        a = container.streams.audio[0]
        dur = 0.0
        if container.duration is not None:
            dur = float(container.duration) / float(av.time_base)
        elif a.duration is not None and a.time_base is not None:
            dur = float(a.duration * a.time_base)
        return {
            "duration": round(max(0.0, dur), 3),
            "sample_rate": int(a.rate or SR),
            "channels": int(a.channels or 1),
            "codec": a.codec_context.name if a.codec_context else "unknown",
            "size_bytes": p.stat().st_size if p.exists() else 0,
        }


def decode_audio(path: Path | str, sample_rate: int = SR) -> np.ndarray:
    """Decodifica qualquer áudio/vídeo para float64 estéreo shape (N, 2) em [-1, 1]."""
    p = Path(path)
    chunks: List[np.ndarray] = []
    with av.open(str(p)) as container:
        if not container.streams.audio:
            return np.zeros((0, 2), dtype=np.float64)
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=sample_rate)
        for frame in container.decode(stream):
            for out_frame in resampler.resample(frame):
                arr = out_frame.to_ndarray()  # (2, samples)
                if arr.ndim == 1:
                    arr = np.vstack([arr, arr])
                chunks.append(arr[:2].T)
        # Flush resampler
        for out_frame in resampler.resample(None):
            arr = out_frame.to_ndarray()
            if arr.ndim == 1:
                arr = np.vstack([arr, arr])
            chunks.append(arr[:2].T)
    if not chunks:
        return np.zeros((0, 2), dtype=np.float64)
    audio = np.concatenate(chunks, axis=0).astype(np.float64, copy=False)
    return np.nan_to_num(audio, nan=0.0, posinf=0.0, neginf=0.0)


def compute_waveform_peaks(audio: np.ndarray, bins: int = 800) -> Dict[str, Any]:
    """Gera envelope normalizado (peaks + rms) para visualização fluida na timeline."""
    n = len(audio)
    if n == 0:
        return {"bins": bins, "duration": 0.0, "peaks": [0.0] * bins, "rms": [0.0] * bins}
    mono = audio.mean(axis=1)
    bins = max(60, min(2000, bins))
    edges = np.linspace(0, n, bins + 1, dtype=int)
    peaks = np.zeros(bins, dtype=np.float32)
    rms = np.zeros(bins, dtype=np.float32)
    for i in range(bins):
        seg = mono[edges[i]:edges[i + 1]]
        if seg.size:
            peaks[i] = float(np.max(np.abs(seg)))
            rms[i] = float(np.sqrt(np.mean(seg * seg)))
    max_p = float(np.max(peaks)) or 1.0
    peaks = np.clip(peaks / max_p, 0.0, 1.0)
    rms = np.clip(rms / max_p, 0.0, 1.0)
    return {
        "bins": int(bins),
        "duration": round(n / SR, 3),
        "peaks": [round(float(x), 3) for x in peaks],
        "rms": [round(float(x), 3) for x in rms],
    }


def _color_mood(rgb: Tuple[float, float, float], brightness: float) -> str:
    r, g, b = rgb
    if brightness < 0.22:
        return "sombrio"
    if brightness > 0.72:
        return "luminoso"
    sat = (max(r, g, b) - min(r, g, b)) / (max(r, g, b) + 1e-6)
    if sat < 0.14:
        return "neutro"
    if r > b + 0.08 and r >= g:
        return "quente"
    if b > r + 0.08:
        return "frio"
    if g > r and g > b:
        return "organico"
    return "equilibrado"


def analyze_video_clip(
    path: Path | str,
    cache_dir: Optional[Path] = None,
    samples: int = 18,
    filmstrip_frames: int = 6,
) -> Dict[str, Any]:
    """Analisa um clipe de vídeo: nitidez, brilho, contraste, paleta, curva de movimento e miniaturas."""
    p = Path(path)
    meta = probe_video(p)
    dur = max(0.1, meta["duration"])
    sample_count = max(6, min(32, int(samples)))

    gray_frames: List[Tuple[float, np.ndarray]] = []
    color_samples: List[np.ndarray] = []
    sharpness_scores: List[float] = []
    brightness_scores: List[float] = []
    contrast_scores: List[float] = []
    strip_images: List[Image.Image] = []
    thumb_image: Optional[Image.Image] = None

    with av.open(str(p)) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        tb = float(stream.time_base) if stream.time_base else (1.0 / 24.0)
        targets = [dur * (i + 0.5) / sample_count for i in range(sample_count)]
        strip_targets = [dur * (i + 0.5) / max(1, filmstrip_frames) for i in range(max(1, filmstrip_frames))]

        # Decodifica sequencialmente para máxima compatibilidade e precisão
        next_idx = 0
        next_strip = 0
        thumb_target = min(dur * 0.28, max(0.0, dur - 0.1))
        last_img: Optional[Image.Image] = None

        for frame in container.decode(stream):
            t = float(frame.pts * tb) if frame.pts is not None else 0.0
            if t < 0:
                t = 0.0
            need_sample = next_idx < len(targets) and t >= targets[next_idx]
            need_strip = next_strip < len(strip_targets) and t >= strip_targets[next_strip]
            need_thumb = thumb_image is None and t >= thumb_target
            if not (need_sample or need_strip or need_thumb):
                continue

            img = frame.to_image().convert("RGB")
            last_img = img

            if need_thumb:
                tw = 320
                th = max(120, int(tw * img.height / max(img.width, 1)))
                if th > 480:
                    th = 480
                    tw = max(120, int(th * img.width / max(img.height, 1)))
                thumb_image = img.resize((tw, th), Image.BILINEAR)

            if need_strip:
                sh = 72
                sw = max(48, int(sh * img.width / max(img.height, 1)))
                strip_images.append(img.resize((sw, sh), Image.BILINEAR))
                next_strip += 1

            if need_sample:
                small = img.resize((128, 72), Image.BILINEAR)
                arr = np.asarray(small, dtype=np.float32) / 255.0
                gray = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
                # Laplacian proxy for sharpness
                lap = (
                    -4 * gray[1:-1, 1:-1]
                    + gray[:-2, 1:-1]
                    + gray[2:, 1:-1]
                    + gray[1:-1, :-2]
                    + gray[1:-1, 2:]
                )
                sharpness_scores.append(float(np.var(lap) * 1000.0))
                brightness_scores.append(float(np.mean(gray)))
                contrast_scores.append(float(np.std(gray)))
                color_samples.append(arr.reshape(-1, 3).mean(axis=0))
                gray_frames.append((round(t, 2), gray))
                next_idx += 1

            if next_idx >= len(targets) and next_strip >= len(strip_targets) and thumb_image is not None:
                break

        if thumb_image is None and last_img is not None:
            tw = 320
            th = max(120, int(tw * last_img.height / max(last_img.width, 1)))
            thumb_image = last_img.resize((tw, th), Image.BILINEAR)

    # Curva de movimento entre amostras
    motion_curve: List[Dict[str, float]] = []
    diffs: List[float] = []
    for i in range(1, len(gray_frames)):
        t_prev, g_prev = gray_frames[i - 1]
        t_cur, g_cur = gray_frames[i]
        diff = float(np.mean(np.abs(g_cur - g_prev)))
        diffs.append(diff)
        motion_curve.append({"t": round((t_prev + t_cur) / 2, 2), "energy": round(diff, 4)})
    max_diff = max(diffs) if diffs else 0.0
    mean_motion = float(np.mean(diffs)) if diffs else 0.0
    if max_diff > 1e-6:
        for pt in motion_curve:
            pt["norm"] = round(min(1.0, pt["energy"] / max_diff), 3)
    else:
        for pt in motion_curve:
            pt["norm"] = 0.0

    # Evita frames pretos iniciais/finais
    valid_start = 0.0
    for (t, _), b in zip(gray_frames, brightness_scores):
        if b > 0.045:
            valid_start = max(0.0, t - 0.15)
            break
    valid_end = dur
    for (t, _), b in zip(reversed(gray_frames), reversed(brightness_scores)):
        if b > 0.045:
            valid_end = min(dur, t + 0.15)
            break
    if valid_end - valid_start < 0.5:
        valid_start, valid_end = 0.0, dur

    # Melhor ponto de entrada (pico de movimento + boa nitidez + não preto)
    best_in = valid_start
    best_score = -1.0
    for i, pt in enumerate(motion_curve):
        t = pt["t"]
        if t < valid_start or t > max(valid_start, valid_end - 0.8):
            continue
        b = brightness_scores[min(i + 1, len(brightness_scores) - 1)] if brightness_scores else 0.5
        s = sharpness_scores[min(i + 1, len(sharpness_scores) - 1)] if sharpness_scores else 1.0
        if b < 0.05:
            continue
        score = pt["norm"] * 0.72 + min(1.0, s / 20.0) * 0.28
        if score > best_score:
            best_score = score
            best_in = max(valid_start, round(t - 0.25, 2))

    avg_rgb = (
        tuple(float(x) for x in np.mean(np.vstack(color_samples), axis=0))
        if color_samples
        else (0.35, 0.35, 0.4)
    )
    avg_brightness = float(np.mean(brightness_scores)) if brightness_scores else 0.4
    avg_contrast = float(np.mean(contrast_scores)) if contrast_scores else 0.2
    avg_sharpness = float(np.mean(sharpness_scores)) if sharpness_scores else 0.0
    hex_color = "#{:02x}{:02x}{:02x}".format(
        int(max(0, min(255, avg_rgb[0] * 255))),
        int(max(0, min(255, avg_rgb[1] * 255))),
        int(max(0, min(255, avg_rgb[2] * 255))),
    )
    energy_level = round(min(1.0, mean_motion / 0.12), 3)

    # Salvar thumbnail e filmstrip
    thumb_path = None
    strip_path = None
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        stem = p.stem
        if thumb_image is not None:
            thumb_file = cache_dir / f"{stem}_thumb.jpg"
            thumb_image.save(thumb_file, "JPEG", quality=84)
            thumb_path = thumb_file.name
        if strip_images:
            total_w = sum(im.width for im in strip_images)
            h_strip = strip_images[0].height
            sheet = Image.new("RGB", (total_w, h_strip))
            cx = 0
            for im in strip_images:
                sheet.paste(im, (cx, 0))
                cx += im.width
            strip_file = cache_dir / f"{stem}_strip.jpg"
            sheet.save(strip_file, "JPEG", quality=78)
            strip_path = strip_file.name

    analysis = {
        **meta,
        "name": p.name,
        "stem": p.stem,
        "mtime": round(p.stat().st_mtime, 2) if p.exists() else 0.0,
        "brightness": round(avg_brightness, 3),
        "contrast": round(avg_contrast, 3),
        "sharpness": round(avg_sharpness, 2),
        "motion_avg": round(mean_motion, 4),
        "motion_energy": energy_level,
        "dominant_color": hex_color,
        "mood": _color_mood(avg_rgb, avg_brightness),
        "valid_start": round(valid_start, 2),
        "valid_end": round(valid_end, 2),
        "best_in_point": round(best_in, 2),
        "motion_curve": motion_curve,
        "thumb": thumb_path,
        "strip": strip_path,
        "keywords": _extract_filename_keywords(p.stem),
    }

    if cache_dir is not None:
        (cache_dir / f"{p.stem}_meta.json").write_text(
            json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return analysis


def _extract_filename_keywords(stem: str) -> List[str]:
    import re

    tokens = re.split(r"[\s_\-.,;:/\\()\[\]]+", stem.lower())
    stop = {"clipe", "clip", "cena", "scene", "vid", "video", "ep", "final", "v1", "v2", "ok", "mp4"}
    return [t for t in tokens if len(t) >= 3 and not t.isdigit() and t not in stop]


def extract_clip_frames(
    path: Path | str,
    start_sec: float,
    needed_dur: float,
    target_fps: int,
    width: int,
    height: int,
    max_slowmo: float = 2.0,
) -> Tuple[List[Image.Image], float]:
    """Extrai e redimensiona frames com cover-crop (lanczos) + desaceleração suave até max_slowmo.

    Retorna (lista_de_imagens_RGB, fator_slowmo_aplicado).
    """
    meta = probe_video(path)
    clip_dur = max(0.05, meta["duration"])
    s0 = max(0.0, min(start_sec, max(0.0, clip_dur - 0.1)))
    avail = max(0.05, clip_dur - s0)
    slowmo = max(1.0, min(max_slowmo, needed_dur / avail))
    total_out = max(1, int(math.ceil(needed_dur * target_fps)) + 2)
    src_needed = min(avail, needed_dur / slowmo + 0.25)

    # Coleta frames originais necessários com seus timestamps relativos
    src_frames: List[Tuple[float, Image.Image]] = []
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        tb = float(stream.time_base) if stream.time_base else (1.0 / max(1.0, meta["fps"]))
        # Seek próximo ao início para clipes longos
        if s0 > 1.5:
            try:
                container.seek(int(s0 / tb), stream=stream, backward=True, any_frame=False)
            except Exception:
                pass
        first_fit: Optional[Image.Image] = None
        for frame in container.decode(stream):
            t = float(frame.pts * tb) if frame.pts is not None else 0.0
            if t < s0 - 0.08:
                first_fit = _cover_resize(frame.to_image().convert("RGB"), width, height)
                continue
            rel_t = max(0.0, t - s0)
            img = _cover_resize(frame.to_image().convert("RGB"), width, height)
            src_frames.append((rel_t, img))
            if rel_t > src_needed + 0.15 and len(src_frames) >= 2:
                break
        if not src_frames and first_fit is not None:
            src_frames.append((0.0, first_fit))

    if not src_frames:
        return [Image.new("RGB", (width, height), (12, 14, 20))], slowmo

    # Reamostra para target_fps aplicando fator slowmo (nearest-neighbor temporal nítido)
    out: List[Image.Image] = []
    idx = 0
    n_src = len(src_frames)
    for k in range(total_out):
        src_t = (k / target_fps) / slowmo
        while idx + 1 < n_src and src_frames[idx + 1][0] <= src_t:
            idx += 1
        out.append(src_frames[idx][1])
    return out, round(slowmo, 2)


def _cover_resize(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    sw, sh = img.size
    if sw == target_w and sh == target_h:
        return img
    scale = max(target_w / max(sw, 1), target_h / max(sh, 1))
    nw = max(target_w, int(round(sw * scale)))
    nh = max(target_h, int(round(sh * scale)))
    resized = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - target_w) // 2
    top = (nh - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def create_placeholder_video(
    out_path: Path,
    width: int = 720,
    height: int = 1280,
    fps: int = 24,
    duration: float = 5.0,
    theme: str = "horizonte",
    label: str = "EDITOR AUTOMATICO",
) -> Path:
    """Gera um clipe MP4 animado procedural (usado pelo gerador de episódio demo)."""
    from PIL import ImageDraw, ImageFont

    out_path.parent.mkdir(parents=True, exist_ok=True)
    n_frames = max(12, int(fps * duration))
    themes = {
        "horizonte": ((14, 24, 52), (240, 120, 48), (255, 200, 75)),
        "abismo": ((8, 12, 24), (36, 98, 148), (110, 220, 255)),
        "tempestade": ((22, 16, 36), (120, 46, 96), (255, 110, 140)),
        "despertar": ((12, 28, 26), (40, 140, 115), (255, 206, 72)),
    }
    c_top, c_mid, c_acc = themes.get(theme, themes["horizonte"])
    rng = np.random.default_rng(abs(hash(theme + label)) % 10000)
    stars = np.column_stack([
        rng.uniform(0, width, 45),
        rng.uniform(0, height * 0.65, 45),
        rng.uniform(1.0, 3.5, 45),
        rng.uniform(0.0, 6.28, 45),
    ])

    yy = np.linspace(0, 1, height, dtype=np.float32)[:, None]
    grad = np.zeros((height, width, 3), dtype=np.uint8)
    for ch in range(3):
        vals = c_top[ch] * (1 - yy) + c_mid[ch] * (yy ** 1.35)
        grad[:, :, ch] = np.clip(vals, 0, 255).astype(np.uint8)
    base_bg = Image.fromarray(grad, mode="RGB")

    with av.open(str(out_path), mode="w", options={"movflags": "+faststart"}) as out:
        stream = out.add_stream("libx264", rate=fps)
        stream.width = width
        stream.height = height
        stream.pix_fmt = "yuv420p"
        stream.options = {"crf": "23", "preset": "veryfast"}

        for i in range(n_frames):
            p = i / max(1, n_frames - 1)
            t = i / fps
            im = base_bg.copy()
            d = ImageDraw.Draw(im, "RGBA")

            # Estrelas cintilantes
            for sx, sy, sr, ph in stars:
                alpha = int(120 + 115 * math.sin(t * 2.5 + ph))
                d.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(255, 255, 255, alpha))

            # Sol / portal / lua crescente com movimento cinematográfico
            cx = width * (0.5 + 0.14 * math.sin(p * math.pi * 1.1))
            cy = height * (0.44 - 0.1 * p)
            r_orb = int(min(width, height) * (0.16 + 0.03 * math.sin(t * 1.8)))
            for ring in range(4, 0, -1):
                rr = r_orb + ring * 26
                d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=(*c_acc, 24))
            d.ellipse((cx - r_orb, cy - r_orb, cx + r_orb, cy + r_orb), fill=(*c_acc, 235))

            # Montanhas / silhueta em paralaxe
            horizon_y = int(height * 0.68)
            for layer, (col, amp, spd) in enumerate([
                ((16, 20, 34, 210), 75, 0.35),
                ((10, 12, 22, 245), 48, 0.7),
            ]):
                pts = [(0, height)]
                steps = 16
                for k in range(steps + 1):
                    px = width * k / steps
                    py = horizon_y + layer * 44 - amp * math.sin(k * 0.8 + t * spd + layer * 2.1) ** 2
                    pts.append((px, py))
                pts.append((width, height))
                d.polygon(pts, fill=col)

            # Personagem minimalista em silhueta
            sx = width * (0.38 + 0.24 * p)
            sy = horizon_y + 16
            bob = math.sin(t * 6.0) * 6
            scale = min(width, height) / 720.0
            head_r = int(18 * scale)
            torso = int(56 * scale)
            leg = int(46 * scale)
            # Cabeça
            hx, hy = sx, sy - leg - torso - head_r + bob
            d.ellipse((hx - head_r, hy - head_r, hx + head_r, hy + head_r), fill=(8, 10, 16, 255), outline=(*c_acc, 190), width=max(2, int(3 * scale)))
            # Corpo
            w_line = max(4, int(9 * scale))
            d.line([(sx, hy + head_r), (sx, sy - leg + bob)], fill=(8, 10, 16, 255), width=w_line)
            # Braços
            arm_sw = math.sin(t * 6.0) * 18 * scale
            d.line([(sx, hy + head_r + 12 * scale), (sx - 26 * scale + arm_sw, hy + head_r + 44 * scale)], fill=(8, 10, 16, 255), width=max(3, int(7 * scale)))
            d.line([(sx, hy + head_r + 12 * scale), (sx + 26 * scale - arm_sw, hy + head_r + 44 * scale)], fill=(8, 10, 16, 255), width=max(3, int(7 * scale)))
            # Pernas caminhando
            leg_sw = math.sin(t * 6.0) * 24 * scale
            d.line([(sx, sy - leg + bob), (sx - leg_sw, sy + 12 * scale)], fill=(8, 10, 16, 255), width=max(4, int(8 * scale)))
            d.line([(sx, sy - leg + bob), (sx + leg_sw, sy + 12 * scale)], fill=(8, 10, 16, 255), width=max(4, int(8 * scale)))

            # Partículas atmosféricas
            for k in range(14):
                px = (k * 97 + t * (45 + k * 5)) % width
                py = (height * 0.25 + k * 47 - t * 25) % (height * 0.72)
                d.ellipse((px - 2, py - 2, px + 2, py + 2), fill=(*c_acc, 130))

            frame = av.VideoFrame.from_ndarray(np.asarray(im, dtype=np.uint8), format="rgb24")
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    return out_path
