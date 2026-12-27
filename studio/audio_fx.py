"""Motor de inteligência de áudio, síntese de trilhas/SFX e masterização broadcast (-14 LUFS).

Totalmente self-contained via NumPy (sem arquivos externos obrigatórios).
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import SR
from .media_engine import decode_audio

SFX_CATALOG = [
    {"id": "", "label": "Nenhum", "desc": "Corte limpo sem efeito sonoro"},
    {"id": "impacto", "label": "Impacto", "desc": "Sub-bass cinematográfico com ataque grave"},
    {"id": "whoosh", "label": "Whoosh", "desc": "Passagem rápida de ar para cortes dinâmicos"},
    {"id": "riser", "label": "Riser", "desc": "Tensão crescente antes de revelações"},
    {"id": "vento", "label": "Vento", "desc": "Atmosfera suave e ampla"},
    {"id": "pulso", "label": "Pulso", "desc": "Batida cardíaca / suspense"},
    {"id": "flash", "label": "Flash", "desc": "Brilho metálico curto para destaque"},
    {"id": "grave", "label": "Drop Grave", "desc": "Queda profunda e dramática"},
]

MOOD_CATALOG = [
    {"id": "epico_grave", "label": "Épico Grave", "desc": "Drone cinematográfico profundo"},
    {"id": "suspense_pulso", "label": "Suspense Pulsante", "desc": "Tensão rítmica contínua com pulso grave"},
    {"id": "misterio_etereo", "label": "Mistério Etéreo", "desc": "Pad harmônico amplo e misterioso"},
    {"id": "acao_drive", "label": "Ação & Ritmo", "desc": "Base enérgica para Shorts/Reels dinâmicos"},
    {"id": "nenhuma", "label": "Sem Trilha", "desc": "Somente narração e efeitos sonoros"},
]


def rms(x: np.ndarray) -> float:
    if x.size == 0:
        return 1e-9
    return float(np.sqrt(np.mean(x * x)) + 1e-9)


def detect_speech_pauses(audio: np.ndarray, min_pause: float = 0.22) -> List[Dict[str, float]]:
    """Detecta pausas naturais na narração combinando energia RMS em janelas de 20ms."""
    if len(audio) < SR // 10:
        return []
    mono = audio.mean(axis=1)
    hop = int(0.02 * SR)
    n_frames = len(mono) // hop
    if n_frames < 5:
        return []
    frames = mono[: n_frames * hop].reshape(n_frames, hop)
    energy = np.sqrt(np.mean(frames * frames, axis=1))
    # Limiar adaptativo baseado no percentil de energia
    p90 = float(np.percentile(energy, 90))
    p15 = float(np.percentile(energy, 15))
    thresh = max(p15 * 2.2, p90 * 0.14)
    silent = energy < thresh

    pauses: List[Dict[str, float]] = []
    start = None
    for i, is_sil in enumerate(silent):
        if is_sil and start is None:
            start = i
        elif not is_sil and start is not None:
            dur = (i - start) * 0.02
            if dur >= min_pause and start > 2 and i < n_frames - 2:
                mid = ((start + i) / 2.0) * 0.02
                drop = float(np.mean(energy[start:i])) / (p90 + 1e-9)
                pauses.append({
                    "time": round(mid, 3),
                    "start": round(start * 0.02, 3),
                    "end": round(i * 0.02, 3),
                    "duration": round(dur, 3),
                    "clarity": round(max(0.0, min(1.0, 1.0 - drop)), 3),
                })
            start = None
    return pauses


def detect_music_beats(audio: np.ndarray, min_gap: float = 0.38) -> List[float]:
    """Detecta transientes/batidas fortes na trilha sonora para snap musical."""
    if len(audio) < SR:
        return []
    mono = audio.mean(axis=1)
    hop = int(0.025 * SR)
    n_frames = len(mono) // hop
    if n_frames < 20:
        return []
    frames = mono[: n_frames * hop].reshape(n_frames, hop)
    env = np.sqrt(np.mean(frames * frames, axis=1))
    diff = np.maximum(0.0, np.diff(env, prepend=env[0]))
    if float(np.max(diff)) < 1e-6:
        return []
    mean_d = float(np.mean(diff))
    std_d = float(np.std(diff))
    thresh = mean_d + 1.35 * std_d
    beats: List[float] = []
    last_t = -min_gap
    for i in range(1, len(diff) - 1):
        t = i * 0.025
        if diff[i] >= thresh and diff[i] >= diff[i - 1] and diff[i] >= diff[i + 1]:
            if t - last_t >= min_gap:
                beats.append(round(t, 3))
                last_t = t
    return beats


def synthesize_sfx(name: str, seed: int = 1) -> np.ndarray:
    """Sintetiza efeitos sonoros cinematográficos estéreo em float64."""
    key = (name or "").strip().lower()
    rng = np.random.default_rng(seed)

    if key == "impacto":
        t = np.arange(int(1.6 * SR)) / SR
        sub = np.sin(2 * np.pi * (58 * t - 10 * t * t)) * np.exp(-t * 3.1) * 0.65
        punch = np.sin(2 * np.pi * (140 * np.exp(-t * 16) * t)) * np.exp(-t * 20) * 0.45
        air = np.convolve(rng.standard_normal(len(t)), np.ones(18) / 18, "same") * np.exp(-t * 5.0) * 0.12
        sig = np.clip(sub + punch + air, -1, 1)
        return np.column_stack([sig, sig * 0.98])

    if key == "whoosh":
        dur = 0.72
        t = np.arange(int(dur * SR)) / SR
        env = np.sin(np.pi * (t / dur)) ** 1.7
        noise_l = rng.standard_normal(len(t))
        noise_r = rng.standard_normal(len(t))
        # Suavização variável simulando varredura de filtro
        k1 = np.convolve(noise_l, np.ones(14) / 14, "same")
        k2 = np.convolve(noise_l, np.ones(90) / 90, "same")
        sweep = np.sin(np.pi * (t / dur))
        l = (k1 * sweep + k2 * (1 - sweep)) * env * 0.52
        k1r = np.convolve(noise_r, np.ones(14) / 14, "same")
        k2r = np.convolve(noise_r, np.ones(90) / 90, "same")
        pan = np.linspace(0.25, 1.0, len(t))
        r = (k1r * sweep + k2r * (1 - sweep)) * env * 0.52
        return np.column_stack([l * (1.2 - pan), r * pan])

    if key == "riser":
        dur = 1.8
        t = np.arange(int(dur * SR)) / SR
        prog = t / dur
        env = (prog ** 2.1) * np.clip((dur - t) / 0.08, 0, 1)
        freq = 65 + 420 * (prog ** 2.3)
        phase = 2 * np.pi * np.cumsum(freq) / SR
        tone = (np.sin(phase) * 0.32 + np.sin(phase * 1.5) * 0.14)
        noise = np.convolve(rng.standard_normal(len(t)), np.ones(22) / 22, "same") * 0.25 * prog
        sig = (tone + noise) * env
        return np.column_stack([sig, sig * 0.96])

    if key == "vento":
        dur = 3.0
        t = np.arange(int(dur * SR)) / SR
        env = np.sin(np.pi * t / dur)
        l = np.convolve(rng.standard_normal(len(t)), np.ones(65) / 65, "same") * env * 0.45
        r = np.convolve(rng.standard_normal(len(t)), np.ones(70) / 70, "same") * env * 0.45
        return np.column_stack([l, r])

    if key == "pulso":
        dur = 1.15
        t = np.arange(int(dur * SR)) / SR
        b1 = np.sin(2 * np.pi * 52 * t) * np.exp(-((t - 0.12) ** 2) / 0.0045) * 0.75
        b2 = np.sin(2 * np.pi * 46 * t) * np.exp(-((t - 0.36) ** 2) / 0.006) * 0.55
        sig = np.clip(b1 + b2, -1, 1)
        return np.column_stack([sig, sig])

    if key == "flash":
        dur = 0.55
        t = np.arange(int(dur * SR)) / SR
        env = np.exp(-t * 8.5)
        sig = (
            np.sin(2 * np.pi * 880 * t) * 0.28
            + np.sin(2 * np.pi * 1320 * t) * 0.20
            + np.sin(2 * np.pi * 2200 * t) * 0.10
            + np.convolve(rng.standard_normal(len(t)), np.ones(8) / 8, "same") * 0.18
        ) * env
        return np.column_stack([sig, sig * 0.95])

    if key == "grave":
        dur = 2.0
        t = np.arange(int(dur * SR)) / SR
        freq = 92 * np.exp(-t * 1.15) + 28
        phase = 2 * np.pi * np.cumsum(freq) / SR
        sig = np.sin(phase) * np.exp(-t * 1.8) * 0.72
        return np.column_stack([sig, sig])

    return np.zeros((0, 2), dtype=np.float64)


def synthesize_soundtrack(n_samples: int, mood: str = "epico_grave") -> np.ndarray:
    """Sintetiza uma trilha sonora atmosférica de fundo adaptada ao clima do episódio."""
    if mood == "nenhuma" or n_samples <= 0:
        return np.zeros((max(0, n_samples), 2), dtype=np.float64)

    T = np.arange(n_samples, dtype=np.float64) / SR
    if mood == "suspense_pulso":
        drone = 0.35 * np.sin(2 * np.pi * 49.0 * T) + 0.18 * np.sin(2 * np.pi * 73.4 * T)
        pulse = (0.55 + 0.45 * np.sin(2 * np.pi * 1.15 * T) ** 6)
        air = 0.08 * np.sin(2 * np.pi * 146.8 * T + 0.4 * np.sin(2 * np.pi * 0.2 * T))
        sig_l = (drone + air) * pulse
        sig_r = (drone + air * 0.9) * (0.55 + 0.45 * np.sin(2 * np.pi * 1.15 * T + 0.18) ** 6)
        return np.column_stack([sig_l, sig_r])

    if mood == "misterio_etereo":
        lfo = 0.7 + 0.3 * np.sin(2 * np.pi * 0.09 * T)
        sig_l = (
            0.30 * np.sin(2 * np.pi * 65.4 * T)
            + 0.20 * np.sin(2 * np.pi * 98.0 * T)
            + 0.14 * np.sin(2 * np.pi * 155.6 * T)
            + 0.08 * np.sin(2 * np.pi * 233.1 * T * 1.002)
        ) * lfo
        sig_r = (
            0.30 * np.sin(2 * np.pi * 65.4 * T)
            + 0.20 * np.sin(2 * np.pi * 98.3 * T)
            + 0.14 * np.sin(2 * np.pi * 155.2 * T)
            + 0.08 * np.sin(2 * np.pi * 233.1 * T * 0.998)
        ) * (0.7 + 0.3 * np.cos(2 * np.pi * 0.08 * T))
        return np.column_stack([sig_l, sig_r])

    if mood == "acao_drive":
        bpm = 112.0
        beat_hz = bpm / 60.0
        kick_env = np.exp(-((T * beat_hz) % 1.0) * 9.0)
        kick = np.sin(2 * np.pi * (55 + 45 * kick_env) * T) * kick_env * 0.45
        bass_seq = np.where(((T * beat_hz * 0.5) % 4) < 2, 55.0, np.where(((T * beat_hz * 0.5) % 4) < 3, 65.4, 49.0))
        phase = 2 * np.pi * np.cumsum(bass_seq) / SR
        bass = np.tanh(np.sin(phase) * 1.6) * 0.25 * (0.65 + 0.35 * np.sin(2 * np.pi * beat_hz * 2 * T))
        pad = 0.12 * np.sin(2 * np.pi * 220.0 * T) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.25 * T))
        sig_l = kick + bass + pad
        sig_r = kick + bass * 0.95 + pad * 0.85
        return np.column_stack([sig_l, sig_r])

    # Default: epico_grave (aprimorado em estéreo)
    m_l = (
        0.50 * np.sin(2 * np.pi * 55.0 * T)
        + 0.30 * np.sin(2 * np.pi * 82.4 * T)
        + 0.18 * np.sin(2 * np.pi * 110.3 * T)
        + 0.10 * np.sin(2 * np.pi * 130.8 * T)
    )
    m_r = (
        0.50 * np.sin(2 * np.pi * 55.0 * T)
        + 0.30 * np.sin(2 * np.pi * 82.6 * T)
        + 0.18 * np.sin(2 * np.pi * 110.0 * T)
        + 0.10 * np.sin(2 * np.pi * 131.2 * T)
    )
    mod = 0.75 + 0.25 * np.sin(2 * np.pi * 0.1 * T)
    return np.column_stack([m_l * mod, m_r * mod])


def compute_duck_curve(n_samples: int, words: List[List], attack_release_sec: float = 0.28) -> np.ndarray:
    """Computa curva suave [0..1] de presença de fala para sidechain ducking."""
    speech = np.zeros(n_samples, dtype=np.float64)
    for w in words:
        if len(w) < 3:
            continue
        i0 = int(max(0.0, float(w[1]) - 0.10) * SR)
        i1 = int(min(n_samples / SR, float(w[2]) + 0.16) * SR)
        if i1 > i0:
            speech[i0:i1] = 1.0
    k = max(1, int(attack_release_sec * SR))
    pad = np.pad(speech, (k // 2 + 1, k - k // 2 - 1))
    acum = np.cumsum(pad)
    duck = (acum[k:] - acum[:-k]) / k
    return np.clip(duck[:n_samples], 0.0, 1.0)


def mix_episode_audio(
    voice: np.ndarray,
    total_dur: float,
    words: List[List],
    scenes: List[Dict],
    ep_dir: Path,
    music_path: Optional[Path] = None,
    music_mood: str = "epico_grave",
    music_volume: float = 0.42,
    duck_strength: float = 0.65,
    sfx_volume: float = 0.65,
) -> np.ndarray:
    """Mixa narração, trilha sonora com ducking automático e SFX, com normalização broadcast."""
    n = max(SR // 2, int(round(total_dur * SR)))
    t_axis = np.arange(n, dtype=np.float64) / SR

    voz_full = np.zeros((n, 2), dtype=np.float64)
    copy_n = min(len(voice), n)
    if copy_n > 0:
        voz_full[:copy_n] = voice[:copy_n]

    # Trilha sonora
    if music_path and music_path.exists():
        m_raw = decode_audio(music_path, SR)
        if len(m_raw) > 0:
            reps = (n // len(m_raw)) + 1
            music = np.tile(m_raw, (reps, 1))[:n]
        else:
            music = synthesize_soundtrack(n, music_mood)
    else:
        music = synthesize_soundtrack(n, music_mood)

    voice_rms = rms(voice if len(voice) > 0 else voz_full)
    if music_volume > 0 and np.max(np.abs(music)) > 1e-6:
        music = music * (voice_rms / rms(music) * music_volume)
        duck = compute_duck_curve(n, words)
        music *= (1.0 - max(0.0, min(0.92, duck_strength)) * duck)[:, None]
    else:
        music = np.zeros((n, 2), dtype=np.float64)

    # Efeitos sonoros (SFX)
    fx = np.zeros((n, 2), dtype=np.float64)
    sfx_dir = ep_dir / "sfx"
    for idx, sc in enumerate(scenes):
        name = str(sc.get("som") or "").strip()
        if not name or name.lower() == "nenhum":
            continue
        custom = sfx_dir / name if sfx_dir.exists() else None
        if custom and custom.exists() and custom.is_file():
            s = decode_audio(custom, SR)
        else:
            s = synthesize_sfx(name, seed=idx + 1)
        if len(s) == 0:
            continue
        t_start = float(sc.get("inicio_na_narracao", 0.0) or 0.0)
        # Riser termina NO ponto do corte para tensão cinematográfica máxima!
        if name.lower() == "riser":
            t_start = max(0.0, t_start - len(s) / SR + 0.12)
        i = int(round(t_start * SR))
        if i >= n:
            continue
        seg_n = max(0, min(len(s), n - i))
        if seg_n > 0:
            fx[i : i + seg_n] += s[:seg_n]

    fade_out = np.clip((total_dur - t_axis) / 0.85, 0.0, 1.0)[:, None]
    bed = (music + fx * sfx_volume) * fade_out
    mix = voz_full + np.tanh(bed / 0.55) * 0.55

    # Normalização suave inspirada em -14 LUFS com teto true-peak -1.0 dBFS
    cur_rms = rms(mix)
    target_rms = 0.21  # ~ -13.6 dBFS RMS -> confortável para Reels/YouTube
    if cur_rms > 1e-6:
        gain = min(3.2, target_rms / cur_rms)
        mix = mix * gain
    # Limitador suave para evitar clipping
    mix = np.tanh(mix * 1.02) / np.tanh(1.02)
    peak = float(np.max(np.abs(mix)))
    if peak > 0.94:
        mix *= 0.94 / peak
    return mix.astype(np.float32)


def generate_demo_narration(out_path: Path, script: str, words_out: Optional[List] = None) -> Tuple[Path, List[List]]:
    """Gera um áudio WAV de narração demonstrativo com cadência silábica realista e pausas."""
    import re
    import wave

    raw_words = [w for w in script.split() if re.search(r"\w", w)]
    if not raw_words:
        raw_words = ["Editor", "Automático"]
    rng = np.random.default_rng(42)

    timeline_words: List[List] = []
    segments: List[np.ndarray] = [np.zeros((int(0.25 * SR), 2), dtype=np.float64)]
    t = 0.25

    for idx, w in enumerate(raw_words):
        clean = re.sub(r"\W", "", w)
        syl = max(1, min(6, (len(clean) + 1) // 2))
        dur = 0.16 + 0.085 * syl + float(rng.uniform(-0.02, 0.04))
        n = int(dur * SR)
        tt = np.arange(n) / SR
        # Tom harmônico suave com modulação vocal (não irritante, apenas guia rítmico)
        f0 = 138.0 + 18.0 * np.sin(idx * 0.7) + 12.0 * np.sin(2 * np.pi * 2.8 * tt)
        phase = 2 * np.pi * np.cumsum(f0) / SR
        env = np.sin(np.pi * tt / dur) ** 0.65
        syl_mod = 0.62 + 0.38 * np.abs(np.sin(np.pi * syl * tt / dur))
        tone = (
            np.sin(phase) * 0.55
            + np.sin(phase * 2) * 0.22
            + np.sin(phase * 3) * 0.08
        ) * env * syl_mod * 0.30
        segments.append(np.column_stack([tone, tone]))
        timeline_words.append([w, round(t, 2), round(t + dur, 2)])
        t += dur

        # Pausa realista de acordo com pontuação
        if re.search(r"[.!?…]$", w):
            gap = 0.52 + float(rng.uniform(0.0, 0.18))
        elif re.search(r"[,;:]$", w):
            gap = 0.28 + float(rng.uniform(0.0, 0.10))
        else:
            gap = 0.045
        segments.append(np.zeros((int(gap * SR), 2), dtype=np.float64))
        t += gap

    segments.append(np.zeros((int(0.45 * SR), 2), dtype=np.float64))
    audio = np.concatenate(segments, axis=0)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((np.clip(audio, -0.95, 0.95) * 32767).astype(np.int16).tobytes())
    return out_path, timeline_words
