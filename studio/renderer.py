"""Renderizador cinematográfico sincronizado baseado em PyAV (H.264/AAC MP4).

Suporta:
- Formatos: auto, 9:16 (1080x1920), 16:9 (1920x1080), 1:1 (1080x1080), 4:5 (1080x1350)
- Qualidade: 'alta' (1080p CRF 19) e 'rascunho' (preview rápido ~60% da resolução)
- Ken Burns suave com easing (zoom_in, zoom_out, pan_left, pan_right, estatico)
- Transições reais entre cenas (corte, fade_preto, flash_branco, dissolve, zoom_punch, slide_esq, blur_rapido)
- Color grading cinematográfico vetorizado em NumPy + vinheta sutil
- 4 estilos de legenda animada com fonte Montserrat variável (Hormozi Pop, Karaoke Glow, Cinema Clean, Impacto Box)
- Cartão de título animado, etiquetas com slide-in, barra de progresso e CTA final
- Progresso frame a frame e cancelamento seguro
"""
from __future__ import annotations

import math
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import DEFAULT_FPS, SR
from .audio_fx import mix_episode_audio
from .intelligence import build_subtitle_blocks
from .media_engine import decode_audio, extract_clip_frames, probe_video

FONT_PATH = Path(__file__).resolve().parent.parent / "fontes" / "Montserrat.ttf"
_FONT_CACHE: Dict[Tuple[int, str], ImageFont.FreeTypeFont] = {}
_VIGNETTE_CACHE: Dict[Tuple[int, int], np.ndarray] = {}


def _get_font(size: int, weight: str = "Black") -> ImageFont.FreeTypeFont:
    key = (max(12, int(size)), weight)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    if FONT_PATH.exists():
        f = ImageFont.truetype(str(FONT_PATH), key[0])
        try:
            f.set_variation_by_name(weight)
        except Exception:
            pass
    else:
        f = ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f


def _hex_to_rgb(hex_color: str, fallback=(255, 196, 30)) -> Tuple[int, int, int]:
    h = (hex_color or "").strip().lstrip("#")
    if len(h) == 6:
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        except ValueError:
            pass
    return fallback


def _resolve_dimensions(fmt: str, first_clip: Path, quality: str) -> Tuple[int, int]:
    fmt = (fmt or "auto").lower()
    if fmt == "9:16":
        w, h = 1080, 1920
    elif fmt == "16:9":
        w, h = 1920, 1080
    elif fmt == "1:1":
        w, h = 1080, 1080
    elif fmt == "4:5":
        w, h = 1080, 1350
    else:
        meta = probe_video(first_clip)
        w, h = (1080, 1920) if meta["height"] > meta["width"] else (1920, 1080)

    if quality == "rascunho":
        scale = 0.56
        w = max(360, int(round(w * scale / 2) * 2))
        h = max(360, int(round(h * scale / 2) * 2))
    else:
        w = w - (w % 2)
        h = h - (h % 2)
    return w, h


def _ease_in_out(p: float) -> float:
    p = max(0.0, min(1.0, p))
    return 0.5 - 0.5 * math.cos(math.pi * p)


def _ease_out_cubic(p: float) -> float:
    p = max(0.0, min(1.0, p))
    return 1.0 - (1.0 - p) ** 3


def _apply_camera(img: Image.Image, W: int, H: int, progress: float, zoom_max: float, mode: str) -> Image.Image:
    zoom_max = max(1.0, min(1.45, float(zoom_max or 1.0)))
    if mode == "estatico" or zoom_max <= 1.002:
        return img
    ep = _ease_in_out(progress)
    if mode == "zoom_out":
        z = zoom_max - (zoom_max - 1.0) * ep
        cw, ch = W / z, H / z
        x0, y0 = (W - cw) / 2.0, (H - ch) / 2.0
    elif mode == "pan_left":
        z = max(1.08, zoom_max)
        cw, ch = W / z, H / z
        x0 = (W - cw) * (1.0 - ep)
        y0 = (H - ch) / 2.0
    elif mode == "pan_right":
        z = max(1.08, zoom_max)
        cw, ch = W / z, H / z
        x0 = (W - cw) * ep
        y0 = (H - ch) / 2.0
    else:  # zoom_in
        z = 1.0 + (zoom_max - 1.0) * ep
        cw, ch = W / z, H / z
        x0, y0 = (W - cw) / 2.0, (H - ch) / 2.0
    return img.resize((W, H), Image.BICUBIC, box=(x0, y0, x0 + cw, y0 + ch))


def _vignette_mask(W: int, H: int) -> np.ndarray:
    key = (W, H)
    if key in _VIGNETTE_CACHE:
        return _VIGNETTE_CACHE[key]
    yy, xx = np.ogrid[:H, :W]
    nx = (xx - W / 2.0) / (W / 2.0)
    ny = (yy - H / 2.0) / (H / 2.0)
    r2 = nx * nx + ny * ny
    vig = np.clip(1.0 - 0.22 * np.maximum(0.0, r2 - 0.35), 0.68, 1.0).astype(np.float32)
    vig = vig[:, :, None]
    _VIGNETTE_CACHE[key] = vig
    return vig


def _apply_color_grade(arr: np.ndarray, grade: str, vignette: bool = True) -> np.ndarray:
    if (grade in ("", "padrao", None)) and not vignette:
        return arr
    f = arr.astype(np.float32)
    if grade == "cinema_quente":
        f[:, :, 0] *= 1.08
        f[:, :, 1] *= 1.02
        f[:, :, 2] *= 0.90
        f = (f - 128.0) * 1.08 + 126.0
    elif grade == "thriller_frio":
        f[:, :, 0] *= 0.88
        f[:, :, 1] *= 1.00
        f[:, :, 2] *= 1.12
        f = (f - 128.0) * 1.12 + 120.0
    elif grade == "epico_dourado":
        f[:, :, 0] *= 1.13
        f[:, :, 1] *= 1.04
        f[:, :, 2] *= 0.82
        f = (f - 128.0) * 1.11 + 125.0
    elif grade == "vibrante":
        gray = (0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2])[:, :, None]
        f = gray + (f - gray) * 1.32
        f = (f - 128.0) * 1.08 + 128.0
    elif grade == "noir":
        gray = (0.299 * f[:, :, 0] + 0.587 * f[:, :, 1] + 0.114 * f[:, :, 2])
        gray = (gray - 128.0) * 1.28 + 124.0
        f[:, :, 0] = gray * 0.99
        f[:, :, 1] = gray * 0.99
        f[:, :, 2] = gray * 1.03

    if vignette:
        f *= _vignette_mask(arr.shape[1], arr.shape[0])
    return np.clip(f, 0, 255).astype(np.uint8)


def _apply_transition(
    cur_im: Image.Image,
    prev_im: Optional[Image.Image],
    t_in_scene: float,
    trans: str,
    W: int,
    H: int,
) -> Image.Image:
    if prev_im is None or trans in ("", "corte", None):
        return cur_im
    dur_map = {
        "fade_preto": 0.36,
        "flash_branco": 0.24,
        "dissolve": 0.42,
        "zoom_punch": 0.26,
        "slide_esq": 0.28,
        "blur_rapido": 0.28,
    }
    td = dur_map.get(trans, 0.3)
    if t_in_scene >= td:
        return cur_im
    p = max(0.0, min(1.0, t_in_scene / td))
    ep = _ease_out_cubic(p)

    if trans == "dissolve":
        return Image.blend(prev_im, cur_im, ep)

    if trans == "fade_preto":
        if p < 0.5:
            k = 1.0 - p * 2.0
            arr = (np.asarray(prev_im, dtype=np.float32) * k).astype(np.uint8)
            return Image.fromarray(arr, mode="RGB")
        k = (p - 0.5) * 2.0
        arr = (np.asarray(cur_im, dtype=np.float32) * k).astype(np.uint8)
        return Image.fromarray(arr, mode="RGB")

    if trans == "flash_branco":
        strength = (1.0 - ep) ** 1.7
        arr = np.asarray(cur_im, dtype=np.float32)
        arr = arr * (1.0 - strength) + 255.0 * strength
        return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB")

    if trans == "zoom_punch":
        z = 1.0 + 0.16 * (1.0 - ep)
        cw, ch = W / z, H / z
        return cur_im.resize((W, H), Image.BICUBIC, box=((W - cw) / 2, (H - ch) / 2, (W + cw) / 2, (H + ch) / 2))

    if trans == "slide_esq":
        offset = int(round((1.0 - ep) * W))
        canvas = Image.new("RGB", (W, H))
        canvas.paste(prev_im, (offset - W, 0))
        canvas.paste(cur_im, (offset, 0))
        return canvas

    if trans == "blur_rapido":
        radius = (1.0 - ep) * 14.0
        base = Image.blend(prev_im, cur_im, ep)
        return base.filter(ImageFilter.GaussianBlur(radius=radius)) if radius > 0.6 else base

    return cur_im


def render_episode(
    ep_dir: Path,
    scenes: List[Dict[str, Any]],
    words: List[List],
    config: Dict[str, Any],
    output_path: Optional[Path] = None,
    quality: str = "alta",
    progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """Renderiza o episódio completo para MP4 H.264/AAC e retorna metadados do arquivo gerado."""
    if not scenes:
        raise ValueError("Nenhuma cena configurada para renderizar.")

    clipes_dir = ep_dir / "clipes"
    narr_path = next((p for p in sorted(ep_dir.glob("narracao.*")) if p.is_file()), None)
    if not narr_path:
        raise FileNotFoundError("Arquivo narracao.* não encontrado na pasta do episódio.")
    music_path = next((p for p in sorted(ep_dir.glob("trilha.*")) if p.is_file()), None)

    def report(stage: str, pct: float, detail: str = "", scene_idx: int = 0, scene_total: int = len(scenes), frame: int = 0, total_frames: int = 0):
        if progress_cb:
            progress_cb({
                "stage": stage,
                "percent": round(max(0.0, min(100.0, pct)), 1),
                "detail": detail,
                "scene_idx": scene_idx,
                "scene_total": scene_total,
                "frame": frame,
                "total_frames": total_frames,
            })

    if cancel_event and cancel_event.is_set():
        raise InterruptedError("Renderização cancelada.")

    report("audio", 4, "Decodificando narração e preparando mixagem...")
    voice = decode_audio(narr_path, SR)
    voice_dur = len(voice) / SR
    outro_text = str(config.get("chamada_final") or "").strip()
    outro_sec = float(config.get("segundos_finais", 3.5) or 3.5) if outro_text else 0.0
    total_dur = max(1.0, voice_dur + outro_sec)

    sorted_scenes = sorted(scenes, key=lambda c: float(c.get("inicio_na_narracao", 0.0) or 0.0))
    first_clip_path = clipes_dir / sorted_scenes[0]["clipe"]
    if not first_clip_path.exists():
        raise FileNotFoundError(f"Clipe inicial não encontrado: {first_clip_path.name}")

    W, H = _resolve_dimensions(config.get("formato", "auto"), first_clip_path, quality)
    fps = int(config.get("fps", DEFAULT_FPS) or DEFAULT_FPS)
    fps = max(15, min(60, fps))
    base = min(W, H)

    # Mixagem de áudio broadcast
    report("audio", 10, "Aplicando sidechain ducking, SFX e normalização...")
    mixed_audio = mix_episode_audio(
        voice=voice,
        total_dur=total_dur,
        words=words,
        scenes=sorted_scenes,
        ep_dir=ep_dir,
        music_path=music_path,
        music_mood=str(config.get("music_mood", "epico_grave")),
        music_volume=float(config.get("volume_trilha", 0.42)),
        duck_strength=float(config.get("duck_strength", 0.65)),
        sfx_volume=float(config.get("volume_sfx", 0.65)),
    )

    # Fontes & cores
    accent_rgb = _hex_to_rgb(config.get("cor_destaque", "#ffc41e"), (255, 196, 30))
    white_rgb = (255, 255, 255)
    sub_style = str(config.get("estilo_legenda", "hormozi_pop"))
    sub_y_ratio = float(config.get("altura_legenda", 0.73))
    global_grade = str(config.get("color_grade", "padrao"))
    show_progress_bar = bool(config.get("barra_progresso", True))
    use_vignette = bool(config.get("vinheta", True))
    title_text = str(config.get("titulo") or "").strip()
    subtitle_text = str(config.get("subtitulo") or "").strip()

    f_leg = _get_font(int(base * 0.072), "Black")
    f_eti = _get_font(int(base * 0.032), "Bold")
    f_tit = _get_font(int(base * 0.092), "Black")
    f_sub = _get_font(int(base * 0.042), "Bold")
    f_cta = _get_font(int(base * 0.082), "Black")

    blocks = build_subtitle_blocks(words, voice_dur)
    measure = ImageDraw.Draw(Image.new("L", (1, 1))).textlength

    def draw_centered_text(d: ImageDraw.ImageDraw, y: float, text: str, font: ImageFont.FreeTypeFont, color, alpha: int = 255, stroke: int = 6):
        if not text:
            return
        sz = font.size
        f_use = font
        while measure(text, font=f_use) > W * 0.90 and sz > 20:
            sz -= 4
            f_use = _get_font(sz, "Black")
        fill = (*color, alpha)
        sc = max(2, int(round(stroke * (base / 1080.0))))
        d.text((W / 2, y), text, font=f_use, fill=fill, anchor="mm", stroke_width=sc, stroke_fill=(0, 0, 0, alpha))

    def draw_subtitles(d: ImageDraw.ImageDraw, t: float):
        for grp, end_t in blocks:
            t_first = float(grp[0][1])
            if not (t_first <= t < end_t):
                continue
            # Quebra em linhas elegantes
            lines: List[List[Tuple[int, str, float, float]]] = [[]]
            for i, p in enumerate(grp):
                s = str(p[0]).upper().rstrip(",.:")
                ti, tf = float(p[1]), float(p[2])
                cur_txt = " ".join([x[1] for x in lines[-1]] + [s])
                if lines[-1] and measure(cur_txt, font=f_leg) > W * 0.86:
                    lines.append([])
                lines[-1].append((i, s, ti, tf))

            active_idx = 0
            for i, p in enumerate(grp):
                if t >= float(p[1]):
                    active_idx = i

            stroke_w = max(3, int(round(8 * (base / 1080.0))))
            y_base = H * sub_y_ratio
            line_h = f_leg.size * 1.26

            if sub_style == "cinema_clean":
                # Pill discreto elegante
                max_lw = max(measure(" ".join(x[1] for x in ln), font=f_leg) for ln in lines)
                total_h = len(lines) * line_h
                pad_x = int(base * 0.036)
                pad_y = int(base * 0.018)
                rx0 = W / 2 - max_lw / 2 - pad_x
                ry0 = y_base - total_h / 2 - pad_y
                d.rounded_rectangle((rx0, ry0, rx0 + max_lw + pad_x * 2, ry0 + total_h + pad_y * 2), radius=int(base * 0.02), fill=(8, 10, 18, 185))

            for n_ln, ln in enumerate(lines):
                ln_text = " ".join(a[1] for a in ln)
                x = (W - measure(ln_text, font=f_leg)) / 2
                y = y_base + (n_ln - (len(lines) - 1) / 2) * line_h
                for i, s, ti, tf in ln:
                    w_px = measure(s, font=f_leg)
                    is_active = i == active_idx
                    spoken = t >= ti

                    if sub_style == "hormozi_pop":
                        if not spoken:
                            x += measure(s + " ", font=f_leg)
                            continue
                        dt = max(0.0, t - ti)
                        pop = 1.0 + 0.10 * max(0.0, 1.0 - dt / 0.12) if is_active else 1.0
                        f_word = _get_font(int(round(f_leg.size * pop)), "Black") if pop > 1.01 else f_leg
                        col = (*accent_rgb, 255) if is_active else (*white_rgb, 255)
                        cx = x + w_px / 2
                        d.text((cx, y + 3), s, font=f_word, fill=(0, 0, 0, 140), anchor="mm", stroke_width=stroke_w, stroke_fill=(0, 0, 0, 140))
                        d.text((cx, y), s, font=f_word, fill=col, anchor="mm", stroke_width=stroke_w, stroke_fill=(0, 0, 0, 255))

                    elif sub_style == "karaoke_glow":
                        col = (*accent_rgb, 255) if is_active else ((*white_rgb, 240) if spoken else (195, 202, 214, 150))
                        d.text((x, y), s, font=f_leg, fill=col, anchor="lm", stroke_width=stroke_w, stroke_fill=(0, 0, 0, 220))

                    elif sub_style == "impacto_box":
                        if not spoken:
                            x += measure(s + " ", font=f_leg)
                            continue
                        if is_active:
                            pad_h = int(base * 0.012)
                            pad_v = int(base * 0.008)
                            d.rounded_rectangle(
                                (x - pad_h, y - f_leg.size * 0.56 - pad_v, x + w_px + pad_h, y + f_leg.size * 0.56 + pad_v),
                                radius=int(base * 0.014),
                                fill=(*accent_rgb, 255),
                            )
                            d.text((x, y), s, font=f_leg, fill=(10, 12, 18, 255), anchor="lm")
                        else:
                            d.text((x, y), s, font=f_leg, fill=(*white_rgb, 255), anchor="lm", stroke_width=stroke_w, stroke_fill=(0, 0, 0, 255))

                    else:  # cinema_clean
                        col = (*accent_rgb, 255) if is_active else (*white_rgb, 240)
                        d.text((x, y), s, font=f_leg, fill=col, anchor="lm", stroke_width=max(2, stroke_w // 2), stroke_fill=(0, 0, 0, 180))

                    x += measure(s + " ", font=f_leg)
            return

    out_path = Path(output_path) if output_path else (ep_dir / "final.mp4")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".rendering.mp4")
    if tmp_path.exists():
        tmp_path.unlink(missing_ok=True)

    total_frames = max(1, int(round(total_dur * fps)))
    done_frames = 0
    prev_scene_last_img: Optional[Image.Image] = None

    crf = "25" if quality == "rascunho" else "19"
    preset = "ultrafast" if quality == "rascunho" else "veryfast"

    with av.open(str(tmp_path), mode="w", options={"movflags": "+faststart"}) as container:
        v_stream = container.add_stream("libx264", rate=fps)
        v_stream.width = W
        v_stream.height = H
        v_stream.pix_fmt = "yuv420p"
        v_stream.options = {"crf": crf, "preset": preset, "profile": "high" if quality == "alta" else "main"}

        a_stream = container.add_stream("aac", rate=SR)
        a_stream.bit_rate = 192000 if quality == "alta" else 128000
        # Garante layout estéreo
        try:
            a_stream.layout = "stereo"
        except Exception:
            pass

        # Renderiza frames cena a cena
        for n, sc in enumerate(sorted_scenes):
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Renderização cancelada pelo usuário.")

            t_ini = 0.0 if n == 0 else float(sc.get("inicio_na_narracao", 0.0) or 0.0)
            t_fim = float(sorted_scenes[n + 1].get("inicio_na_narracao", total_dur)) if n + 1 < len(sorted_scenes) else total_dur
            target_end_frame = min(total_frames, int(round(t_fim * fps)))
            if target_end_frame <= done_frames:
                continue

            clip_file = clipes_dir / sc["clipe"]
            if not clip_file.exists():
                raise FileNotFoundError(f"Clipe ausente: {sc['clipe']}")

            needed_dur = max(0.1, (target_end_frame - done_frames) / fps)
            s0 = float(sc.get("inicio_no_clipe", 0.0) or 0.0)
            report(
                "video",
                14 + 72 * (done_frames / total_frames),
                f"Extraindo cena {n + 1}/{len(sorted_scenes)}: {sc['clipe']}",
                scene_idx=n + 1,
                scene_total=len(sorted_scenes),
                frame=done_frames,
                total_frames=total_frames,
            )

            raw_frames, _slowmo = extract_clip_frames(
                path=clip_file,
                start_sec=s0,
                needed_dur=needed_dur,
                target_fps=fps,
                width=W,
                height=H,
                max_slowmo=2.0,
            )
            cam_mode = str(sc.get("camera_mode") or "zoom_in")
            zoom_val = float(sc.get("zoom", 1.08) or 1.08)
            trans = str(sc.get("transicao") or "corte")
            sc_grade = str(sc.get("color_grade") or "")
            use_grade = sc_grade if sc_grade and sc_grade != "padrao" else global_grade
            badge_text = str(sc.get("etiqueta") or "").strip().upper()

            local_start = done_frames
            last_rendered: Optional[Image.Image] = None

            for f_idx in range(done_frames, target_end_frame):
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Renderização cancelada pelo usuário.")

                t = f_idx / fps
                t_in_sc = max(0.0, t - t_ini)
                prog_sc = min(1.0, t_in_sc / max(needed_dur, 0.1))

                src_im = raw_frames[min(f_idx - local_start, len(raw_frames) - 1)]
                im = _apply_camera(src_im, W, H, prog_sc, zoom_val, cam_mode)

                # Sharpen leve somente em qualidade alta
                if quality == "alta":
                    im = im.filter(ImageFilter.UnsharpMask(radius=1.6, percent=38, threshold=3))

                # Color grade + vinheta
                graded = _apply_color_grade(np.asarray(im, dtype=np.uint8), use_grade, vignette=use_vignette)
                im = Image.fromarray(graded, mode="RGB")

                # Transição entre cenas
                if n > 0 and trans != "corte":
                    im = _apply_transition(im, prev_scene_last_img, t_in_sc, trans, W, H)

                last_rendered = im

                # Escurecimento suave no CTA final
                if outro_text and t >= voice_dur:
                    dim = 1.0 - 0.72 * min(1.0, (t - voice_dur) / 0.55)
                    im = Image.fromarray((np.asarray(im, dtype=np.float32) * dim).astype(np.uint8), mode="RGB")

                d = ImageDraw.Draw(im, "RGBA")

                # Etiqueta animada (slide-in + fade-out no fim da cena)
                if badge_text and t < voice_dur:
                    in_a = min(1.0, t_in_sc / 0.25)
                    out_a = min(1.0, max(0.0, (t_fim - t) / 0.22)) if n + 1 < len(sorted_scenes) else 1.0
                    a_factor = _ease_out_cubic(min(in_a, out_a))
                    alpha = int(255 * a_factor)
                    if alpha > 8:
                        slide = int((1.0 - _ease_out_cubic(in_a)) * (-base * 0.04))
                        x0 = int(base * 0.055) + slide
                        y0 = int(H * 0.088)
                        bw = measure(badge_text, font=f_eti) + base * 0.068
                        bh = f_eti.size * 2.05
                        d.rounded_rectangle((x0, y0, x0 + bw, y0 + bh), radius=int(base * 0.014), fill=(10, 12, 22, int(205 * a_factor)))
                        d.rectangle((x0 + int(base * 0.016), y0 + bh * 0.26, x0 + int(base * 0.025), y0 + bh * 0.74), fill=(*accent_rgb, alpha))
                        d.text((x0 + int(base * 0.042), y0 + bh / 2), badge_text, font=f_eti, fill=(255, 255, 255, alpha), anchor="lm")

                # Título de abertura animado (0–3.2s)
                if title_text and t < 3.2:
                    fade_in = _ease_out_cubic(min(1.0, t / 0.35))
                    fade_out = min(1.0, max(0.0, (3.2 - t) / 0.45))
                    ta = int(255 * min(fade_in, fade_out))
                    dy = (1.0 - fade_in) * (base * 0.03)
                    draw_centered_text(d, H * 0.18 + dy, title_text.upper(), f_tit, accent_rgb, alpha=ta, stroke=7)
                    if subtitle_text:
                        draw_centered_text(d, H * 0.18 + f_tit.size * 0.95 + dy, subtitle_text.upper(), f_sub, white_rgb, alpha=ta, stroke=5)

                # Legendas sincronizadas
                if t < voice_dur:
                    draw_subtitles(d, t)

                # Chamada final (outro)
                if outro_text and t >= voice_dur + 0.15:
                    ca = _ease_out_cubic(min(1.0, (t - voice_dur - 0.15) / 0.4))
                    draw_centered_text(d, H * 0.50, outro_text.upper(), f_cta, white_rgb, alpha=int(255 * ca), stroke=7)

                # Barra de progresso de retenção
                if show_progress_bar:
                    bar_h = max(4, int(round(H * 0.0045)))
                    bar_w = int(round(W * min(1.0, t / max(0.1, total_dur))))
                    d.rectangle((0, H - bar_h, W, H), fill=(255, 255, 255, 45))
                    d.rectangle((0, H - bar_h, bar_w, H), fill=(*accent_rgb, 240))

                vframe = av.VideoFrame.from_ndarray(np.asarray(im, dtype=np.uint8), format="rgb24")
                for packet in v_stream.encode(vframe):
                    container.mux(packet)

                if (f_idx + 1) % 8 == 0 or f_idx + 1 == target_end_frame:
                    pct = 14 + 72 * ((f_idx + 1) / total_frames)
                    report(
                        "video",
                        pct,
                        f"Cena {n + 1}/{len(sorted_scenes)} · frame {f_idx + 1}/{total_frames}",
                        scene_idx=n + 1,
                        scene_total=len(sorted_scenes),
                        frame=f_idx + 1,
                        total_frames=total_frames,
                    )

            prev_scene_last_img = last_rendered
            done_frames = target_end_frame

        # Flush vídeo
        for packet in v_stream.encode():
            container.mux(packet)

        # Mux áudio AAC estéreo
        report("mux", 90, "Codificando áudio AAC estéreo e finalizando MP4...")
        chunk_size = int(getattr(a_stream.codec_context, "frame_size", 1024) or 1024)
        n_audio = len(mixed_audio)
        pos = 0
        pts = 0
        while pos < n_audio:
            end = min(n_audio, pos + chunk_size)
            chunk = mixed_audio[pos:end]
            if len(chunk) < chunk_size:
                pad = np.zeros((chunk_size - len(chunk), 2), dtype=np.float32)
                chunk = np.vstack([chunk, pad])
            planar = np.ascontiguousarray(chunk.T, dtype=np.float32)
            aframe = av.AudioFrame.from_ndarray(planar, format="fltp", layout="stereo")
            aframe.sample_rate = SR
            aframe.pts = pts
            pts += chunk_size
            for packet in a_stream.encode(aframe):
                container.mux(packet)
            pos += chunk_size
        for packet in a_stream.encode():
            container.mux(packet)

    if tmp_path.exists():
        tmp_path.replace(out_path)

    report("done", 100, f"Renderização concluída: {out_path.name}", scene_idx=len(sorted_scenes), scene_total=len(sorted_scenes), frame=total_frames, total_frames=total_frames)
    size_bytes = out_path.stat().st_size if out_path.exists() else 0
    return {
        "output_path": str(out_path),
        "filename": out_path.name,
        "width": W,
        "height": H,
        "fps": fps,
        "duration": round(total_dur, 2),
        "quality": quality,
        "size_bytes": size_bytes,
    }
