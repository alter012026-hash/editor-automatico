"""Motor de Inteligência do Editor Automático — Análise Narrativa, Sincronização Semântica e Auto-Direção.

Combina:
1. Transcrição Whisper + alinhamento difuso com roteiro.txt (ou importação SRT/VTT / modo rápido)
2. Análise semântica e emocional dos trechos da narração (PT-BR & EN)
3. Casamento inteligente (vídeo × energia narrativa × ordem × palavras-chave)
4. Otimização de ponto de entrada (`inicio_no_clipe`) pela curva real de movimento/nitidez
5. Auto-direção de câmera (Ken Burns variado), transições, color grading, etiquetas e SFX
6. Diagnóstico explicável de sincronização (0–100) com sugestões de correção em 1 clique
"""
from __future__ import annotations

import difflib
import math
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

PT_STOPWORDS = {
    "a", "o", "as", "os", "um", "uma", "uns", "umas", "de", "do", "da", "dos", "das",
    "em", "no", "na", "nos", "nas", "por", "para", "com", "sem", "sob", "sobre",
    "e", "ou", "mas", "porém", "porem", "que", "se", "como", "mais", "menos", "muito",
    "muita", "muitos", "muitas", "já", "ja", "ainda", "também", "tambem", "só", "so",
    "não", "nao", "sim", "ele", "ela", "eles", "elas", "eu", "você", "voce", "nós", "nos",
    "meu", "minha", "seu", "sua", "esse", "essa", "isso", "este", "esta", "isto",
    "aquele", "aquela", "aquilo", "foi", "era", "é", "ser", "está", "esta", "estava",
    "ter", "tinha", "tem", "vai", "vão", "vao", "pode", "podem", "até", "ate", "entre",
    "depois", "antes", "agora", "aqui", "ali", "lá", "la", "então", "entao", "quando",
    "onde", "porque", "porquê", "qual", "quem", "tudo", "nada", "cada", "mesmo",
    "the", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with", "is", "was",
}

INTENSITY_WORDS = {
    "repente", "explosao", "explosão", "choque", "impacto", "medo", "perigo", "morte",
    "sangue", "guerra", "fogo", "furia", "fúria", "grito", "correu", "correr", "corre",
    "queda", "caiu", "abismo", "sombra", "sombrio", "escuro", "segredo", "verdade",
    "nunca", "ninguem", "ninguém", "impossivel", "impossível", "ultimo", "último",
    "fim", "agora", "descobriu", "revelou", "chocou", "inacreditavel", "inacreditável",
    "alerta", "urgente", "quebrou", "parou", "sumiu", "desapareceu", "monstro",
    "batalha", "ataque", "velocidade", "energia", "portal", "horizonte", "destino",
}

CALM_WORDS = {
    "silencio", "silêncio", "calma", "calmo", "vento", "paz", "ceu", "céu", "noite",
    "estrela", "estrelas", "sonho", "lembra", "lembranca", "lembrança", "tempo",
    "espera", "esperava", "respirou", "olhou", "horizonte", "longe", "suave", "devagar",
    "antigo", "historia", "história", "inicio", "início", "comeco", "começo",
}

REVEAL_MARKERS = {
    "mas", "porém", "porem", "então", "entao", "de repente", "a verdade", "o problema",
    "ninguém sabia", "ninguem sabia", "só que", "so que", "no entanto", "enquanto isso",
    "acontece que", "descobriu", "revelou", "finalmente", "foi aí", "foi ai",
}

ACTION_WORDS = {
    "correu", "pulou", "lutou", "atacou", "voou", "atravessou", "quebrou", "abriu",
    "fechou", "explodiu", "avançou", "avancou", "escapou", "fugiu", "girou", "subiu",
    "caiu", "disparou", "levantou", "bateu", "encarou", "partiu",
}

SYNC_MODES = [
    {
        "id": "narrativo_inteligente",
        "label": "Narrativo IA",
        "desc": "Equilibra ordem da história, pausas naturais, energia emocional e afinidade visual dos clipes.",
        "badge": "Recomendado",
    },
    {
        "id": "cronologico_pausas",
        "label": "Cronológico Preciso",
        "desc": "Mantém a ordem exata dos arquivos (01, 02, 03…) cravando cortes nas pausas da fala e batidas.",
        "badge": "Fiel à ordem",
    },
    {
        "id": "ritmo_dinamico",
        "label": "Ritmo Dinâmico",
        "desc": "Cortes ágeis (2–4.2s) para retenção máxima em Reels, Shorts e TikTok. Reutiliza melhores trechos.",
        "badge": "Alta retenção",
    },
    {
        "id": "cinematografico",
        "label": "Cinematográfico",
        "desc": "Planos mais longos (4.5–8.5s), dissoluções suaves, Ken Burns sutil e atmosfera envolvente.",
        "badge": "Cinema",
    },
]

TRANSITION_OPTIONS = [
    {"id": "corte", "label": "Corte Seco"},
    {"id": "fade_preto", "label": "Fade Preto"},
    {"id": "flash_branco", "label": "Flash Branco"},
    {"id": "dissolve", "label": "Dissolve"},
    {"id": "zoom_punch", "label": "Zoom Punch"},
    {"id": "slide_esq", "label": "Slide Rápido"},
    {"id": "blur_rapido", "label": "Blur Suave"},
]

CAMERA_MODES = [
    {"id": "zoom_in", "label": "Zoom In"},
    {"id": "zoom_out", "label": "Zoom Out"},
    {"id": "pan_left", "label": "Pan Esquerda"},
    {"id": "pan_right", "label": "Pan Direita"},
    {"id": "estatico", "label": "Estático"},
]

COLOR_GRADES = [
    {"id": "padrao", "label": "Original"},
    {"id": "cinema_quente", "label": "Cinema Quente"},
    {"id": "thriller_frio", "label": "Thriller Frio"},
    {"id": "epico_dourado", "label": "Épico Dourado"},
    {"id": "vibrante", "label": "Vibrante"},
    {"id": "noir", "label": "Noir"},
]


def _clean_word(w: str) -> str:
    return re.sub(r"\W", "", w.lower())


def align_script_to_words(pal: List[List], script_text: str) -> List[List]:
    """Alinha a grafia exata do roteiro com os timestamps da transcrição."""
    texto = [w for w in script_text.split() if re.search(r"\w", w)]
    if not texto:
        return pal
    if not pal:
        return pal
    sm = difflib.SequenceMatcher(
        None, [_clean_word(p[0]) for p in pal], [_clean_word(w) for w in texto], autojunk=False
    )
    saida: List[List] = []
    for _tag, i1, i2, j1, j2 in sm.get_opcodes():
        if j1 == j2:
            continue
        ini = float(pal[i1][1]) if i1 < len(pal) else float(pal[-1][2])
        fim = float(pal[i2 - 1][2]) if i2 > i1 else ini + 0.25 * (j2 - j1)
        if fim <= ini:
            fim = ini + 0.18 * (j2 - j1)
        passo = (fim - ini) / (j2 - j1)
        for n, j in enumerate(range(j1, j2)):
            saida.append([texto[j], round(ini + n * passo, 2), round(ini + (n + 1) * passo, 2)])
    return saida


def estimate_word_timestamps(script_text: str, total_dur: float) -> List[List]:
    """Estimativa inteligente de timestamps proporcional a sílabas e pontuação (sem Whisper)."""
    words = [w for w in script_text.split() if re.search(r"\w", w)]
    if not words or total_dur <= 0:
        return []
    weights = []
    gaps = []
    for w in words:
        cw = _clean_word(w)
        weights.append(max(1.0, len(cw) * 0.55 + 0.8))
        if re.search(r"[.!?…]$", w):
            gaps.append(2.4)
        elif re.search(r"[,;:]$", w):
            gaps.append(1.2)
        else:
            gaps.append(0.25)
    total_units = sum(weights) + sum(gaps[:-1] if len(gaps) > 1 else [])
    usable_dur = max(0.5, total_dur - 0.3)
    unit_sec = usable_dur / max(1.0, total_units)
    t = 0.15
    out: List[List] = []
    for i, (w, wt, gp) in enumerate(zip(words, weights, gaps)):
        d = wt * unit_sec
        out.append([w, round(t, 2), round(min(total_dur, t + d), 2)])
        t += d + (gp * unit_sec if i + 1 < len(words) else 0.0)
    return out


def parse_srt_or_vtt(content: str) -> List[List]:
    """Importa legendas SRT ou VTT convertendo em lista de palavras com timestamps."""
    text = content.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"^WEBVTT[^\n]*\n+", "", text.strip())
    pattern = re.compile(
        r"(\d{2}:\d{2}:\d{2}[,.]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[,.]\d{3})\s*\n(.*?)(?=\n\n|\Z)",
        re.S,
    )

    def to_sec(ts: str) -> float:
        h, m, s = ts.replace(",", ".").split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    out: List[List] = []
    for m in pattern.finditer(text):
        t0, t1 = to_sec(m.group(1)), to_sec(m.group(2))
        body = re.sub(r"<[^>]+>", "", m.group(3)).replace("\n", " ").strip()
        ws = [w for w in body.split() if re.search(r"\w", w)]
        if not ws:
            continue
        step = max(0.05, (t1 - t0) / len(ws))
        for i, w in enumerate(ws):
            out.append([w, round(t0 + i * step, 2), round(t0 + (i + 1) * step, 2)])
    return out


def words_to_srt(words: List[List], dur: float) -> str:
    blocks = build_subtitle_blocks(words, dur)
    lines = []

    def fmt(s: float) -> str:
        ms = int(round(max(0.0, s) * 1000))
        h, ms = divmod(ms, 3600000)
        m, ms = divmod(ms, 60000)
        sec, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"

    for idx, (g, end_t) in enumerate(blocks, 1):
        lines.append(str(idx))
        lines.append(f"{fmt(float(g[0][1]))} --> {fmt(end_t)}")
        lines.append(" ".join(p[0] for p in g))
        lines.append("")
    return "\n".join(lines)


def words_to_vtt(words: List[List], dur: float) -> str:
    srt = words_to_srt(words, dur)
    return "WEBVTT\n\n" + re.sub(r"(\d{2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", srt)


def transcribe_with_whisper(
    narracao_path: Path,
    roteiro_path: Optional[Path] = None,
    model_size: str = "small",
    language: str = "pt",
    progress_cb: Optional[Callable[[str], None]] = None,
) -> List[List]:
    """Transcreve narração com faster-whisper e alinha ao roteiro se existir."""
    from faster_whisper import WhisperModel

    if progress_cb:
        progress_cb(f"Carregando modelo Whisper ({model_size})...")
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    if progress_cb:
        progress_cb("Transcrevendo narração com timestamps por palavra...")
    segs, _ = model.transcribe(str(narracao_path), language=language or "pt", word_timestamps=True)
    pal = [[w.word.strip(), round(w.start, 2), round(w.end, 2)] for s in segs for w in (s.words or []) if w.word.strip()]
    if roteiro_path and roteiro_path.exists():
        txt = roteiro_path.read_text(encoding="utf-8-sig").strip()
        if txt:
            if progress_cb:
                progress_cb("Alinhando grafia exata do roteiro.txt...")
            pal = align_script_to_words(pal, txt)
    return pal


def build_subtitle_blocks(words: List[List], dur: float, max_words: int = 3) -> List[Tuple[List[List], float]]:
    """Agrupa palavras em blocos curtos e naturais respeitando pausas e pontuação."""
    if not words:
        return []
    grupos: List[List[List]] = []
    g: List[List] = []
    for i, p in enumerate(words):
        g.append(p)
        pausa = i + 1 < len(words) and float(words[i + 1][1]) - float(p[2]) > 0.30
        if len(g) >= max_words or pausa or re.search(r"[.!?:…]$", str(p[0])) or i + 1 == len(words):
            grupos.append(g)
            g = []
    out: List[Tuple[List[List], float]] = []
    for i, grp in enumerate(grupos):
        prox = float(grupos[i + 1][0][1]) if i + 1 < len(grupos) else dur
        end_t = min(prox, float(grp[-1][2]) + 0.38)
        out.append((grp, max(float(grp[0][1]) + 0.15, end_t)))
    return out


def analyze_narrative_beats(words: List[List], total_dur: float) -> List[Dict[str, Any]]:
    """Segmenta a narração em batidas narrativas e calcula intensidade, tom, palavras-chave e etiquetas."""
    if not words:
        return [{
            "index": 0,
            "start": 0.0,
            "end": round(total_dur, 2),
            "duration": round(total_dur, 2),
            "text": "",
            "intensity": 0.5,
            "tone": "abertura",
            "keywords": [],
            "badge_candidate": "",
        }]

    raw_beats: List[List[List]] = []
    cur: List[List] = []
    for i, w in enumerate(words):
        cur.append(w)
        gap = (float(words[i + 1][1]) - float(w[2])) if i + 1 < len(words) else 1.0
        txt = str(w[0])
        is_end_punct = bool(re.search(r"[.!?…]$", txt))
        is_clause = bool(re.search(r"[,;:]$", txt)) and len(cur) >= 5
        too_long = len(cur) >= 14 or (float(w[2]) - float(cur[0][1]) >= 6.0 and gap > 0.12)
        if is_end_punct or gap >= 0.42 or (is_clause and gap >= 0.18) or too_long or i + 1 == len(words):
            raw_beats.append(cur)
            cur = []

    beats: List[Dict[str, Any]] = []
    total_b = len(raw_beats)
    for idx, grp in enumerate(raw_beats):
        start = 0.0 if idx == 0 else float(grp[0][1])
        end = float(raw_beats[idx + 1][0][1]) if idx + 1 < total_b else total_dur
        dur = max(0.3, end - start)
        text = " ".join(str(x[0]) for x in grp)
        text_low = text.lower()
        clean_tokens = [_clean_word(str(x[0])) for x in grp]
        clean_tokens = [t for t in clean_tokens if t]

        # Intensidade dramática (0..1)
        score = 0.34
        if "!" in text:
            score += 0.24
        if "?" in text:
            score += 0.14
        if any(tok in INTENSITY_WORDS for tok in clean_tokens):
            score += 0.22
        if any(tok in ACTION_WORDS for tok in clean_tokens):
            score += 0.16
        if any(tok in CALM_WORDS for tok in clean_tokens):
            score -= 0.18
        if any(m in text_low for m in REVEAL_MARKERS):
            score += 0.14
        if re.search(r"\b\d{2,}\b", text):
            score += 0.10
        wps = len(clean_tokens) / max(0.5, dur)
        if wps > 3.2:
            score += 0.10
        intensity = round(max(0.08, min(1.0, score)), 2)

        # Classificação de tom narrativo
        if idx == 0:
            tone = "abertura"
        elif idx == total_b - 1 and total_b >= 3:
            tone = "encerramento"
        elif "?" in text:
            tone = "pergunta"
        elif any(m in text_low for m in REVEAL_MARKERS):
            tone = "revelacao"
        elif intensity >= 0.72:
            tone = "climax"
        elif any(tok in ACTION_WORDS for tok in clean_tokens):
            tone = "acao"
        elif any(tok in CALM_WORDS for tok in clean_tokens) or intensity < 0.32:
            tone = "calma"
        else:
            tone = "tensao"

        keywords = []
        seen = set()
        for tok in clean_tokens:
            if len(tok) >= 4 and tok not in PT_STOPWORDS and tok not in seen:
                seen.add(tok)
                keywords.append(tok)

        # Sugestão automática de etiqueta concisa (números, datas, palavras fortes ou abertura/clímax)
        badge_skip = {
            "repente", "entao", "então", "agora", "antes", "depois", "quando", "ainda",
            "apenas", "muito", "toda", "todo", "todos", "todas", "primeira", "primeiro",
            "coisa", "forma", "jeito", "parecia", "estava", "tinha", "foram", "mesmo",
        }
        badge_words = [k for k in keywords if k not in badge_skip and len(k) >= 5]
        badge = ""
        num_match = re.search(r"\b((?:19|20)\d{2}|\d+\s*(?:anos|dias|horas|minutos|segundos|metros|km|%))\b", text, re.I)
        if num_match:
            badge = num_match.group(1).upper()
        elif tone in ("revelacao", "climax") and badge_words:
            # Prefere a palavra mais longa/específica do trecho (geralmente substantivo-chave)
            badge = max(badge_words, key=len).upper()

        beats.append({
            "index": idx,
            "start": round(start, 2),
            "end": round(end, 2),
            "duration": round(dur, 2),
            "text": text,
            "intensity": intensity,
            "tone": tone,
            "wps": round(wps, 2),
            "keywords": keywords[:6],
            "badge_candidate": badge[:22],
        })
    return beats


def _pick_best_in_point(clip: Dict[str, Any], needed_dur: float, intensity: float, used_offsets: List[float]) -> float:
    """Seleciona o melhor segundo inicial dentro do clipe baseado em movimento, nitidez e evita repetição."""
    clip_dur = float(clip.get("duration", 4.0) or 4.0)
    v_start = float(clip.get("valid_start", 0.0) or 0.0)
    v_end = float(clip.get("valid_end", clip_dur) or clip_dur)
    max_start = max(v_start, v_end - min(needed_dur * 0.65, clip_dur * 0.72))
    curve = clip.get("motion_curve") or []

    if clip_dur <= needed_dur * 1.15:
        return round(v_start, 2)

    if not curve:
        return round(min(max_start, float(clip.get("best_in_point", v_start) or v_start)), 2)

    # Para narrativa intensa busca pico de movimento; para calma busca movimento suave
    target_energy = 0.25 + 0.7 * intensity
    best_t = v_start
    best_score = -999.0
    for pt in curve:
        t = max(v_start, float(pt.get("t", 0.0)) - 0.35)
        if t > max_start:
            continue
        norm = float(pt.get("norm", 0.5))
        match = 1.0 - abs(norm - target_energy)
        # Penaliza offsets já usados quando o clipe é reutilizado
        overlap_penalty = 0.0
        for u in used_offsets:
            if abs(t - u) < max(1.2, needed_dur * 0.6):
                overlap_penalty += 0.65
        s = match - overlap_penalty
        if s > best_score:
            best_score = s
            best_t = t
    return round(max(0.0, min(clip_dur - 0.25, best_t)), 2)


def _match_score(beat: Dict[str, Any], clip: Dict[str, Any], order_ratio: float, clip_ratio: float) -> Tuple[float, List[str]]:
    reasons: List[str] = []
    score = 0.0

    # Similaridade de palavras-chave (nome do arquivo × texto narrado)
    b_kw = set(beat.get("keywords", []))
    c_kw = set(clip.get("keywords", []))
    overlap = b_kw & c_kw
    if overlap:
        score += 1.6 * len(overlap)
        reasons.append(f"palavra-chave '{next(iter(overlap))}'")

    # Afinidade de energia (movimento do clipe × intensidade narrativa)
    c_energy = float(clip.get("motion_energy", 0.45))
    b_int = float(beat.get("intensity", 0.5))
    energy_fit = 1.0 - abs(c_energy - b_int)
    score += energy_fit * 1.15
    if energy_fit > 0.72:
        reasons.append("energia visual alinhada")

    # Afinidade de humor/paleta de cor com o tom narrativo
    mood = clip.get("mood", "equilibrado")
    tone = beat.get("tone", "tensao")
    mood_map = {
        "climax": {"quente", "sombrio"},
        "tensao": {"sombrio", "frio"},
        "revelacao": {"luminoso", "quente", "frio"},
        "calma": {"frio", "organico", "luminoso"},
        "acao": {"quente", "equilibrado"},
        "abertura": {"quente", "sombrio", "luminoso"},
    }
    if mood in mood_map.get(tone, set()):
        score += 0.45

    # Proximidade cronológica suave
    order_fit = 1.0 - abs(order_ratio - clip_ratio)
    score += order_fit * 1.25
    return score, reasons


def _snap_to_pause_or_beat(
    target_t: float,
    min_t: float,
    max_t: float,
    words: List[List],
    pauses: List[Dict[str, float]],
    beats_music: List[float],
    snap_beats: bool = True,
) -> Tuple[float, str]:
    """Ajusta um corte candidato para a melhor pausa de fala ou batida musical próxima."""
    candidates: List[Tuple[float, float, str]] = []
    # Pausas entre palavras (prioridade máxima)
    for i in range(1, len(words)):
        t_word = float(words[i][1])
        if t_word <= min_t or t_word >= max_t:
            continue
        gap = t_word - float(words[i - 1][2])
        if gap < 0.06:
            continue
        dist = abs(t_word - target_t)
        punct_bonus = 0.75 if re.search(r"[.!?…]$", str(words[i - 1][0])) else (0.35 if re.search(r"[,;:]$", str(words[i - 1][0])) else 0.0)
        score = dist - gap * 4.2 - punct_bonus
        candidates.append((score, round(t_word, 2), "pausa na fala" if gap > 0.2 else "virada de frase"))

    # Pausas acústicas (energia RMS)
    for p in pauses:
        t_p = float(p["time"])
        if t_p <= min_t or t_p >= max_t:
            continue
        dist = abs(t_p - target_t)
        score = dist - float(p["duration"]) * 3.8 - float(p["clarity"]) * 0.4
        candidates.append((score, round(t_p, 2), "respiro acústico"))

    # Batidas da trilha sonora (bônus se próximo)
    if snap_beats and beats_music:
        for bt in beats_music:
            if bt <= min_t or bt >= max_t:
                continue
            dist = abs(bt - target_t)
            if dist < 0.55:
                candidates.append((dist - 0.15, round(bt, 2), "batida da trilha"))

    if not candidates:
        return round(max(min_t, min(max_t, target_t)), 2), "divisão proporcional"
    candidates.sort(key=lambda x: x[0])
    return candidates[0][1], candidates[0][2]


def generate_smart_scenes(
    clips: List[Dict[str, Any]],
    words: List[List],
    total_dur: float,
    mode: str = "narrativo_inteligente",
    pauses: Optional[List[Dict[str, float]]] = None,
    music_beats: Optional[List[float]] = None,
    options: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Gera plano de cenas completo, sincronizado, dirigido e auditado pela inteligência."""
    if not clips:
        raise ValueError("Adicione pelo menos um clipe de vídeo antes de sincronizar.")
    opts = {
        "target_scene_sec": 3.4 if mode == "ritmo_dinamico" else (5.6 if mode == "cinematografico" else 4.2),
        "allow_reuse": mode in ("ritmo_dinamico", "narrativo_inteligente"),
        "auto_sfx": True,
        "auto_badges": True,
        "auto_camera": True,
        "auto_transitions": True,
        "auto_color": False,
        "snap_beats": True,
        "default_zoom": 1.12 if mode == "ritmo_dinamico" else (1.07 if mode == "cinematografico" else 1.10),
    }
    if options:
        opts.update(options)

    pauses = pauses or []
    music_beats = music_beats or []
    nar_beats = analyze_narrative_beats(words, total_dur)
    target_sec = max(1.6, min(12.0, float(opts["target_scene_sec"])))

    # 1. Define pontos de corte ao longo da narração
    cut_points: List[Tuple[float, str, Dict[str, Any]]] = [(0.0, "abertura do episódio", nar_beats[0])]
    if mode == "cronologico_pausas":
        n_scenes = len(clips)
        for idx in range(1, n_scenes):
            raw_t = total_dur * idx / n_scenes
            min_t = cut_points[-1][0] + 1.0
            max_t = total_dur - max(0.8, (n_scenes - idx) * 0.8)
            if min_t >= max_t:
                t_cut, why = round(raw_t, 2), "ajuste compacto"
            else:
                t_cut, why = _snap_to_pause_or_beat(raw_t, min_t, max_t, words, pauses, music_beats, bool(opts["snap_beats"]))
            b = next((x for x in nar_beats if x["start"] <= t_cut <= x["end"]), nar_beats[min(len(nar_beats) - 1, idx)])
            cut_points.append((t_cut, why, b))
    else:
        desired_n = max(1, int(round(total_dur / target_sec)))
        if not opts["allow_reuse"]:
            desired_n = min(len(clips), desired_n)
        else:
            desired_n = max(min(len(clips), desired_n), min(desired_n, max(len(clips) * 2, 4)))
        desired_n = max(1, min(60, desired_n))

        # Prefere fronteiras de batidas narrativas próximas ao ritmo ideal
        for idx in range(1, desired_n):
            raw_t = total_dur * idx / desired_n
            min_t = cut_points[-1][0] + max(1.1, target_sec * 0.45)
            max_t = total_dur - max(0.9, (desired_n - idx) * max(0.9, target_sec * 0.35))
            if min_t >= max_t:
                continue
            # Checa se alguma batida narrativa cai perto
            beat_cands = [b for b in nar_beats[1:] if min_t <= b["start"] <= max_t and abs(b["start"] - raw_t) <= target_sec * 0.48]
            if beat_cands:
                chosen_b = min(beat_cands, key=lambda b: abs(b["start"] - raw_t) - b["intensity"] * 0.55)
                t_cut = round(chosen_b["start"], 2)
                why = f"início de trecho ({chosen_b['tone']})"
                # Refina ligeiramente se houver batida musical muito próxima
                if opts["snap_beats"] and music_beats:
                    near_bt = [bt for bt in music_beats if abs(bt - t_cut) <= 0.22 and min_t <= bt <= max_t]
                    if near_bt:
                        t_cut = round(min(near_bt, key=lambda bt: abs(bt - t_cut)), 2)
                        why += " + batida"
                cut_points.append((t_cut, why, chosen_b))
            else:
                t_cut, why = _snap_to_pause_or_beat(raw_t, min_t, max_t, words, pauses, music_beats, bool(opts["snap_beats"]))
                chosen_b = next((x for x in nar_beats if x["start"] <= t_cut <= x["end"]), nar_beats[-1])
                cut_points.append((t_cut, why, chosen_b))

    # 2. Escolhe o clipe ideal, in-point, movimento, transição e SFX para cada cena
    camera_cycle = ["zoom_in", "pan_right", "zoom_out", "pan_left"]
    used_offsets: Dict[str, List[float]] = {c["name"]: [] for c in clips}
    last_clip_name = ""
    last_cam = ""
    last_sfx_t = -99.0
    scenes: List[Dict[str, Any]] = []

    n_total = len(cut_points)
    for i, (t_ini, cut_reason, beat) in enumerate(cut_points):
        t_fim = cut_points[i + 1][0] if i + 1 < n_total else total_dur
        sc_dur = max(0.35, t_fim - t_ini)
        order_ratio = i / max(1, n_total - 1)

        if mode == "cronologico_pausas":
            chosen = clips[i % len(clips)]
            match_reasons = ["ordem cronológica"]
        else:
            best_clip = None
            best_sc = -999.0
            best_reasons: List[str] = []
            for ci, clip in enumerate(clips):
                clip_ratio = ci / max(1, len(clips) - 1)
                sc_val, m_reasons = _match_score(beat, clip, order_ratio, clip_ratio)
                # Penaliza repetir imediatamente o mesmo clipe (se houver outros)
                if len(clips) > 1 and clip["name"] == last_clip_name:
                    sc_val -= 2.2
                # Penaliza reutilização excessiva
                use_cnt = len(used_offsets[clip["name"]])
                if not opts["allow_reuse"] and use_cnt > 0:
                    sc_val -= 100.0
                else:
                    sc_val -= use_cnt * 0.85
                # Bônus se o clipe cobre confortavelmente a duração (sem freeze/slow-mo forte)
                c_dur = float(clip.get("duration", 4.0) or 4.0)
                if c_dur >= sc_dur:
                    sc_val += 0.45
                elif c_dur * 2.0 < sc_dur:
                    sc_val -= 0.75
                if sc_val > best_sc:
                    best_sc = sc_val
                    best_clip = clip
                    best_reasons = m_reasons
            chosen = best_clip or clips[i % len(clips)]
            match_reasons = best_reasons or ["fluxo narrativo"]

        last_clip_name = chosen["name"]
        in_point = _pick_best_in_point(chosen, sc_dur, float(beat.get("intensity", 0.5)), used_offsets[chosen["name"]])
        used_offsets[chosen["name"]].append(in_point)

        # Câmera / Ken Burns
        zoom_base = float(opts["default_zoom"])
        if opts["auto_camera"]:
            tone = beat.get("tone", "tensao")
            if mode == "cinematografico":
                cam_candidates = ["zoom_in", "pan_right", "zoom_out", "pan_left"]
                cam_mode = cam_candidates[i % len(cam_candidates)]
                zoom_val = round(min(1.12, zoom_base + 0.02 * beat.get("intensity", 0.5)), 2)
            elif tone in ("climax", "acao"):
                cam_mode = "zoom_in" if last_cam != "zoom_in" else "zoom_out"
                zoom_val = round(min(1.24, zoom_base + 0.08), 2)
            elif tone == "calma":
                cam_mode = "pan_right" if last_cam != "pan_right" else "pan_left"
                zoom_val = round(max(1.05, zoom_base - 0.02), 2)
            else:
                cam_mode = camera_cycle[i % len(camera_cycle)]
                if cam_mode == last_cam:
                    cam_mode = camera_cycle[(i + 1) % len(camera_cycle)]
                zoom_val = round(zoom_base, 2)
        else:
            cam_mode = "zoom_in"
            zoom_val = round(zoom_base, 2)
        last_cam = cam_mode

        # Transição
        trans = "corte"
        if opts["auto_transitions"] and i > 0:
            tone = beat.get("tone", "tensao")
            if mode == "cinematografico":
                trans = "dissolve" if i % 2 == 1 else "fade_preto"
            elif tone == "climax":
                trans = "flash_branco" if mode == "ritmo_dinamico" else "zoom_punch"
            elif tone == "revelacao":
                trans = "zoom_punch" if mode == "ritmo_dinamico" else "fade_preto"
            elif tone == "calma":
                trans = "dissolve"
            elif mode == "ritmo_dinamico":
                trans = "slide_esq" if i % 3 == 0 else ("zoom_punch" if i % 2 == 0 else "corte")
            else:
                trans = "dissolve" if sc_dur >= 4.5 else "corte"

        # Efeito sonoro (com cooldown para evitar poluição sonora)
        sfx = ""
        if opts["auto_sfx"]:
            tone = beat.get("tone", "tensao")
            if i == 0:
                sfx = "impacto"
                last_sfx_t = t_ini
            elif t_ini - last_sfx_t >= max(3.2, target_sec * 1.15):
                if tone in ("climax", "revelacao"):
                    sfx = "impacto"
                    last_sfx_t = t_ini
                elif tone == "tensao" and i + 1 < n_total and beat.get("intensity", 0) > 0.62:
                    sfx = "riser"
                    last_sfx_t = t_ini
                elif tone == "acao" or trans in ("slide_esq", "zoom_punch"):
                    sfx = "whoosh"
                    last_sfx_t = t_ini
                elif tone == "calma" and sc_dur >= 4.0:
                    sfx = "vento"
                    last_sfx_t = t_ini

        # Color grade opcional
        color_grade = "padrao"
        if opts["auto_color"]:
            tone = beat.get("tone", "tensao")
            color_grade = {
                "climax": "epico_dourado",
                "tensao": "thriller_frio",
                "acao": "vibrante",
                "calma": "cinema_quente",
                "revelacao": "epico_dourado",
            }.get(tone, "padrao")

        # Etiqueta automática (moderada: não colocar em toda cena)
        badge = ""
        if opts["auto_badges"] and beat.get("badge_candidate") and (i == 0 or tone in ("revelacao", "climax") or any(ch.isdigit() for ch in beat["badge_candidate"])):
            badge = beat["badge_candidate"]

        # Risco de slow-mo/congelamento
        avail = max(0.1, float(chosen.get("duration", 4.0)) - in_point)
        slowmo = round(max(1.0, sc_dur / avail), 2)

        rationale_parts = [f"Corte: {cut_reason}"]
        rationale_parts.extend(match_reasons)
        if in_point > 0.25:
            rationale_parts.append(f"início em {in_point:.1f}s (melhor movimento)")
        if sfx:
            rationale_parts.append(f"SFX '{sfx}' ({beat.get('tone')})")

        scenes.append({
            "id": f"sc_{i + 1:03d}",
            "clipe": chosen["name"],
            "inicio_na_narracao": round(t_ini, 2),
            "inicio_no_clipe": in_point,
            "etiqueta": badge,
            "zoom": zoom_val,
            "camera_mode": cam_mode,
            "transicao": trans,
            "color_grade": color_grade,
            "som": sfx,
            "tom": beat.get("tone", "tensao"),
            "intensidade": beat.get("intensity", 0.5),
            "motivo_ia": " · ".join(rationale_parts),
            "slowmo_est": slowmo,
        })

    diagnostics = evaluate_sync_quality(scenes, clips, words, pauses, music_beats, total_dur)
    return {
        "scenes": scenes,
        "beats": nar_beats,
        "diagnostics": diagnostics,
        "mode": mode,
    }


def evaluate_sync_quality(
    scenes: List[Dict[str, Any]],
    clips: List[Dict[str, Any]],
    words: List[List],
    pauses: List[Dict[str, float]],
    music_beats: List[float],
    total_dur: float,
) -> Dict[str, Any]:
    """Audita a qualidade da sincronização (0–100) e devolve sugestões acionáveis em 1 clique."""
    if not scenes or total_dur <= 0:
        return {"score": 0, "metrics": {}, "suggestions": []}

    clip_map = {c["name"]: c for c in clips}
    sorted_sc = sorted(scenes, key=lambda x: float(x.get("inicio_na_narracao", 0.0) or 0.0))

    durs = []
    pause_hits = 0
    beat_hits = 0
    freeze_risks = 0
    suggestions: List[Dict[str, Any]] = []

    cut_times = [float(s.get("inicio_na_narracao", 0.0) or 0.0) for s in sorted_sc]
    word_starts = [float(w[1]) for w in words]

    for i, sc in enumerate(sorted_sc):
        t0 = cut_times[i]
        t1 = cut_times[i + 1] if i + 1 < len(sorted_sc) else total_dur
        sc_dur = max(0.05, t1 - t0)
        durs.append(sc_dur)

        # Verifica alinhamento com pausa ou início de palavra (exceto cena 1 em 0s)
        if i > 0 and words:
            near_p = any(abs(p["time"] - t0) <= 0.35 for p in pauses)
            near_gap = any(
                abs(float(words[k][1]) - t0) <= 0.22 and (float(words[k][1]) - float(words[k - 1][2]) >= 0.08 or re.search(r"[.!?,;:…]$", str(words[k - 1][0])))
                for k in range(1, len(words))
            )
            if near_p or near_gap:
                pause_hits += 1
            else:
                # Sugere melhor pausa próxima
                near_word = min(range(1, len(words)), key=lambda k: abs(float(words[k][1]) - t0), default=None)
                if near_word is not None:
                    best_t = round(float(words[near_word][1]), 2)
                    if abs(best_t - t0) <= 1.2 and (i == 0 or best_t > cut_times[i - 1] + 0.5):
                        suggestions.append({
                            "id": f"snap_{i}",
                            "severity": "media",
                            "type": "snap_cut",
                            "scene_index": i,
                            "new_time": best_t,
                            "message": f"Cena {i + 1} corta perto da fala em {t0:.2f}s — alinhar em {best_t:.2f}s.",
                            "action_label": "Alinhar",
                        })

        if i > 0 and music_beats and any(abs(b - t0) <= 0.28 for b in music_beats):
            beat_hits += 1

        # Verifica risco de slow-mo exagerado / congelamento
        c = clip_map.get(sc.get("clipe", ""))
        if c:
            s0 = float(sc.get("inicio_no_clipe", 0.0) or 0.0)
            avail = max(0.1, float(c.get("duration", 4.0)) - s0)
            ratio = sc_dur / avail
            if ratio > 2.05:
                freeze_risks += 1
                suggestions.append({
                    "id": f"freeze_{i}",
                    "severity": "alta",
                    "type": "reset_in_point" if s0 > 0.4 else "split_scene",
                    "scene_index": i,
                    "new_in_point": 0.0 if s0 > 0.4 else s0,
                    "split_time": round(t0 + sc_dur / 2, 2),
                    "message": f"Cena {i + 1} ({sc.get('clipe')}) excede 2× slow-mo ({ratio:.1f}×) e vai congelar no final.",
                    "action_label": "Zerar início" if s0 > 0.4 else "Dividir cena",
                })
        else:
            suggestions.append({
                "id": f"missing_{i}",
                "severity": "alta",
                "type": "info",
                "scene_index": i,
                "message": f"Clipe '{sc.get('clipe')}' não foi encontrado na pasta clipes/.",
            })

        if sc_dur < 1.0 and total_dur > 5:
            suggestions.append({
                "id": f"short_{i}",
                "severity": "baixa",
                "type": "info",
                "scene_index": i,
                "message": f"Cena {i + 1} é muito curta ({sc_dur:.2f}s) — pode ficar apressada.",
            })
        elif sc_dur > 9.5:
            suggestions.append({
                "id": f"long_{i}",
                "severity": "media",
                "type": "split_scene",
                "scene_index": i,
                "split_time": round(t0 + sc_dur / 2, 2),
                "message": f"Cena {i + 1} tem {sc_dur:.1f}s — dividir ajuda a manter a retenção.",
                "action_label": "Dividir ao meio",
            })

    # Cálculo das sub-métricas
    n_cuts = max(1, len(sorted_sc) - 1)
    pause_pct = 100 if len(sorted_sc) == 1 else int(round((pause_hits / n_cuts) * 100))
    beat_pct = int(round((beat_hits / n_cuts) * 100)) if music_beats and len(sorted_sc) > 1 else 75

    avg_dur = sum(durs) / len(durs)
    # Ritmo ideal entre 2.5s e 6.0s
    if 2.5 <= avg_dur <= 6.0:
        pacing_score = 96
    elif avg_dur < 2.5:
        pacing_score = max(45, int(96 - (2.5 - avg_dur) * 28))
    else:
        pacing_score = max(45, int(96 - (avg_dur - 6.0) * 9))

    coverage_score = max(25, 100 - freeze_risks * 24)
    variety_score = min(100, int(round((len({s.get("clipe") for s in sorted_sc}) / max(1, min(len(clips), len(sorted_sc)))) * 100)))

    total_score = int(round(
        pacing_score * 0.28
        + pause_pct * 0.30
        + coverage_score * 0.24
        + variety_score * 0.12
        + beat_pct * 0.06
    ))
    total_score = max(10, min(100, total_score))

    return {
        "score": total_score,
        "grade": "Excelente" if total_score >= 86 else ("Bom" if total_score >= 70 else ("Regular" if total_score >= 50 else "Revisar")),
        "scene_count": len(sorted_sc),
        "avg_scene_sec": round(avg_dur, 2),
        "min_scene_sec": round(min(durs), 2),
        "max_scene_sec": round(max(durs), 2),
        "metrics": {
            "ritmo": pacing_score,
            "pausas": pause_pct,
            "cobertura": coverage_score,
            "variedade": variety_score,
            "musicalidade": beat_pct,
        },
        "freeze_risks": freeze_risks,
        "suggestions": suggestions[:10],
    }
