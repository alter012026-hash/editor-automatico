// Timeline multi-faixa interativa de alta precisão (Editor Automático)
import { previewSfx } from "./sfx_preview.js";

export function formatTime(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const mins = Math.floor(s / 60);
  const rem = s - mins * 60;
  return `${String(mins).padStart(2, "0")}:${rem.toFixed(2).padStart(5, "0")}`;
}

export class TimelineController {
  constructor(opts) {
    this.scrollEl = document.getElementById("timelineScroll");
    this.canvasEl = document.getElementById("timelineCanvas");
    this.rulerCanvas = document.getElementById("rulerCanvas");
    this.waveCanvas = document.getElementById("waveCanvas");
    this.duckCanvas = document.getElementById("duckCanvas");
    this.laneScenes = document.getElementById("laneScenes");
    this.laneSubs = document.getElementById("laneSubs");
    this.laneSfx = document.getElementById("laneSfx");
    this.playheadEl = document.getElementById("playhead");

    this.pxPerSec = 72;
    this.snapPauses = true;
    this.onSeek = opts.onSeek;
    this.onSelectScene = opts.onSelectScene;
    this.onScenesCommit = opts.onScenesCommit; // (newScenes, pushUndo)
    this.getState = opts.getState;

    this._drag = null;
    this._bindEvents();
  }

  setZoom(px) {
    this.pxPerSec = Math.max(24, Math.min(200, px));
    this.render();
  }

  fitToView() {
    const st = this.getState();
    const dur = Math.max(5, st.project?.total_duration || 10);
    const w = Math.max(300, this.scrollEl.clientWidth - 28);
    this.setZoom(Math.round(w / dur));
    return this.pxPerSec;
  }

  _bindEvents() {
    const scrubFromEvent = (e) => {
      const rect = this.canvasEl.getBoundingClientRect();
      const x = Math.max(0, e.clientX - rect.left);
      const t = x / this.pxPerSec;
      const st = this.getState();
      const dur = Math.max(0.5, st.project?.total_duration || 10);
      this.onSeek(Math.min(dur, t));
    };

    let scrubbing = false;
    this.rulerCanvas.addEventListener("pointerdown", (e) => {
      scrubbing = true;
      this.rulerCanvas.setPointerCapture(e.pointerId);
      scrubFromEvent(e);
    });
    this.rulerCanvas.addEventListener("pointermove", (e) => {
      if (scrubbing) scrubFromEvent(e);
    });
    this.rulerCanvas.addEventListener("pointerup", () => { scrubbing = false; });

    this.waveCanvas.addEventListener("click", (e) => scrubFromEvent(e));

    window.addEventListener("pointermove", (e) => {
      if (!this._drag) return;
      const dx = e.clientX - this._drag.startX;
      const dt = dx / this.pxPerSec;
      let newT = Math.max(this._drag.minT, Math.min(this._drag.maxT, this._drag.origT + dt));
      if (this.snapPauses) {
        const snapTarget = this._findSnapPoint(newT);
        if (snapTarget !== null) newT = snapTarget;
      }
      newT = Math.round(newT * 100) / 100;
      const st = this.getState();
      st.project.scenes[this._drag.idx].inicio_na_narracao = newT;
      this.renderScenes();
      this.renderSfx();
      this.onSeek(newT);
    });

    window.addEventListener("pointerup", () => {
      if (!this._drag) return;
      const d = this._drag;
      this._drag = null;
      const st = this.getState();
      const updated = structuredClone(st.project.scenes);
      this.onScenesCommit(updated, true, d.prevSnapshot);
    });
  }

  _findSnapPoint(t) {
    const st = this.getState();
    const thresh = Math.min(0.28, 12 / this.pxPerSec);
    let best = null;
    let bestDist = thresh;
    for (const p of (st.project?.narration?.pauses || [])) {
      const d = Math.abs(p.time - t);
      if (d < bestDist) { bestDist = d; best = p.time; }
    }
    for (const bt of (st.project?.music?.beats || [])) {
      const d = Math.abs(bt - t);
      if (d < bestDist * 0.8) { bestDist = d; best = bt; }
    }
    return best;
  }

  updatePlayhead(t, autoScroll = false) {
    const x = Math.max(0, t * this.pxPerSec);
    this.playheadEl.style.left = `${x}px`;
    if (autoScroll) {
      const viewLeft = this.scrollEl.scrollLeft;
      const viewW = this.scrollEl.clientWidth;
      if (x > viewLeft + viewW - 80 || x < viewLeft) {
        this.scrollEl.scrollLeft = Math.max(0, x - viewW * 0.25);
      }
    }
  }

  render() {
    const st = this.getState();
    const proj = st.project;
    if (!proj) return;
    const dur = Math.max(4, proj.total_duration || 10);
    const totalW = Math.max(this.scrollEl.clientWidth, Math.ceil((dur + 1.5) * this.pxPerSec));
    this.canvasEl.style.width = `${totalW}px`;

    this.renderRuler(totalW, dur);
    this.renderScenes();
    this.renderSubs();
    this.renderWaveform(totalW, dur);
    this.renderDucking(totalW, dur);
    this.renderSfx();
    this.updatePlayhead(st.currentTime, false);
  }

  renderRuler(totalW, dur) {
    const c = this.rulerCanvas;
    const dpr = window.devicePixelRatio || 1;
    c.width = totalW * dpr;
    c.height = 24 * dpr;
    c.style.width = `${totalW}px`;
    const ctx = c.getContext("2d");
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, totalW, 24);

    const stepMajor = this.pxPerSec >= 110 ? 1 : (this.pxPerSec >= 55 ? 2 : 5);
    const stepMinor = stepMajor >= 5 ? 1 : 0.5;
    ctx.font = "10px 'JetBrains Mono', monospace";
    ctx.fillStyle = "#7c89a0";
    ctx.strokeStyle = "rgba(255,255,255,0.16)";

    for (let t = 0; t <= dur + 2; t += stepMinor) {
      const x = Math.round(t * this.pxPerSec) + 0.5;
      const isMajor = Math.abs(t % stepMajor) < 0.01 || Math.abs((t % stepMajor) - stepMajor) < 0.01;
      ctx.beginPath();
      ctx.moveTo(x, isMajor ? 8 : 16);
      ctx.lineTo(x, 24);
      ctx.stroke();
      if (isMajor) {
        const lbl = t >= 60 ? `${Math.floor(t / 60)}:${String(Math.round(t % 60)).padStart(2, "0")}` : `${Math.round(t)}s`;
        ctx.fillText(lbl, x + 3, 12);
      }
    }

    // Marcadores de pausa na régua
    const pauses = this.getState().project?.narration?.pauses || [];
    ctx.fillStyle = "rgba(56,189,248,0.55)";
    for (const p of pauses) {
      ctx.fillRect(p.time * this.pxPerSec - 1, 20, 2, 4);
    }
  }

  renderScenes() {
    const st = this.getState();
    const proj = st.project;
    if (!proj) return;
    const scenes = proj.scenes || [];
    const totalDur = Math.max(1, proj.total_duration || proj.voice_duration || 10);
    const clipMap = new Map((proj.clips || []).map((c) => [c.name, c]));

    this.laneScenes.innerHTML = "";
    scenes.forEach((sc, idx) => {
      const t0 = Number(sc.inicio_na_narracao || 0);
      const t1 = idx + 1 < scenes.length ? Number(scenes[idx + 1].inicio_na_narracao || totalDur) : totalDur;
      const dur = Math.max(0.25, t1 - t0);
      const left = t0 * this.pxPerSec;
      const width = Math.max(24, dur * this.pxPerSec - 2);

      const block = document.createElement("div");
      block.className = `scene-block${st.selectedSceneIdx === idx ? " selected" : ""}`;
      block.style.left = `${left}px`;
      block.style.width = `${width}px`;

      const clip = clipMap.get(sc.clipe);
      if (clip?.thumb) {
        const bg = document.createElement("div");
        bg.className = "scene-block-bg";
        bg.style.backgroundImage = `url(/api/projects/${encodeURIComponent(proj.id)}/media/cache/${encodeURIComponent(clip.thumb)})`;
        block.appendChild(bg);
      }

      const slowmo = clip ? dur / Math.max(0.1, (clip.duration || 4) - (sc.inicio_no_clipe || 0)) : 1;
      const warnSlow = slowmo > 2.05;

      const top = document.createElement("div");
      top.className = "scene-block-top";
      top.innerHTML = `<span class="sb-name">${idx + 1}. ${sc.clipe}</span><span class="sb-pill">${dur.toFixed(1)}s</span>`;
      block.appendChild(top);

      const bot = document.createElement("div");
      bot.className = "scene-block-bot";
      const pills = [];
      if (sc.transicao && sc.transicao !== "corte") pills.push(`<span class="sb-pill cyan">${sc.transicao.replace("_", " ")}</span>`);
      if (sc.etiqueta) pills.push(`<span class="sb-pill">${sc.etiqueta}</span>`);
      if (warnSlow) pills.push(`<span class="sb-pill warn">⚠ ${slowmo.toFixed(1)}×</span>`);
      bot.innerHTML = pills.join(" ");
      block.appendChild(bot);

      block.addEventListener("click", (e) => {
        e.stopPropagation();
        this.onSelectScene(idx);
      });

      if (idx > 0) {
        const handle = document.createElement("div");
        handle.className = "scene-handle";
        handle.title = "Arraste para ajustar o ponto de corte";
        handle.addEventListener("pointerdown", (e) => {
          e.stopPropagation();
          e.preventDefault();
          this.onSelectScene(idx);
          const minT = Number(scenes[idx - 1].inicio_na_narracao || 0) + 0.5;
          const maxT = (idx + 1 < scenes.length ? Number(scenes[idx + 1].inicio_na_narracao) : totalDur) - 0.5;
          this._drag = {
            idx,
            startX: e.clientX,
            origT: t0,
            minT,
            maxT: Math.max(minT + 0.1, maxT),
            prevSnapshot: structuredClone(scenes),
          };
        });
        block.appendChild(handle);
      }

      this.laneScenes.appendChild(block);
    });
  }

  renderSubs() {
    const st = this.getState();
    const words = st.project?.words || [];
    const voiceDur = st.project?.voice_duration || 10;
    this.laneSubs.innerHTML = "";
    if (!words.length) return;

    // Agrupa blocos de até 3 palavras
    const groups = [];
    let g = [];
    for (let i = 0; i < words.length; i++) {
      g.push(words[i]);
      const pause = i + 1 < words.length && words[i + 1][1] - words[i][2] > 0.30;
      if (g.length >= 3 || pause || /[.!?:…]$/.test(words[i][0]) || i + 1 === words.length) {
        groups.push(g);
        g = [];
      }
    }
    groups.forEach((grp, idx) => {
      const t0 = Number(grp[0][1]);
      const prox = idx + 1 < groups.length ? Number(groups[idx + 1][0][1]) : voiceDur;
      const t1 = Math.min(prox, Number(grp[grp.length - 1][2]) + 0.35);
      const pill = document.createElement("div");
      pill.className = "sub-pill-tl";
      pill.style.left = `${t0 * this.pxPerSec}px`;
      pill.style.width = `${Math.max(20, (t1 - t0) * this.pxPerSec - 2)}px`;
      pill.textContent = grp.map((w) => w[0]).join(" ");
      pill.title = `${formatTime(t0)} → ${pill.textContent}`;
      pill.addEventListener("click", () => this.onSeek(t0));
      this.laneSubs.appendChild(pill);
    });
  }

  renderWaveform(totalW, dur) {
    const c = this.waveCanvas;
    const dpr = window.devicePixelRatio || 1;
    const h = 44;
    c.width = totalW * dpr;
    c.height = h * dpr;
    c.style.width = `${totalW}px`;
    const ctx = c.getContext("2d");
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, totalW, h);

    const wf = this.getState().project?.narration?.waveform;
    if (!wf || !wf.peaks?.length) {
      ctx.fillStyle = "rgba(255,255,255,0.16)";
      ctx.font = "11px sans-serif";
      ctx.fillText("Sem narração carregada", 12, 26);
      return;
    }

    const voiceDur = wf.duration || dur;
    const waveW = voiceDur * this.pxPerSec;
    const mid = h / 2;
    const bins = wf.peaks.length;
    const step = waveW / bins;

    // Pausas em azul suave
    ctx.fillStyle = "rgba(56,189,248,0.14)";
    for (const p of (this.getState().project?.narration?.pauses || [])) {
      ctx.fillRect(p.start * this.pxPerSec, 0, Math.max(2, (p.end - p.start) * this.pxPerSec), h);
    }

    // Barras da waveform
    ctx.fillStyle = "rgba(56,189,248,0.68)";
    for (let i = 0; i < bins; i++) {
      const pk = wf.peaks[i];
      const bh = Math.max(1.5, pk * (h * 0.82));
      ctx.fillRect(i * step, mid - bh / 2, Math.max(1, step * 0.72), bh);
    }
  }

  renderDucking(totalW, dur) {
    const c = this.duckCanvas;
    const dpr = window.devicePixelRatio || 1;
    const h = 36;
    c.width = totalW * dpr;
    c.height = h * dpr;
    c.style.width = `${totalW}px`;
    const ctx = c.getContext("2d");
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, totalW, h);

    const st = this.getState();
    const vol = Number(st.project?.config?.volume_trilha ?? 0.42);
    const duck = Number(st.project?.config?.duck_strength ?? 0.65);
    const words = st.project?.words || [];
    if (vol <= 0.01) return;

    // Desenha curva estilizada de ducking da trilha
    ctx.beginPath();
    ctx.moveTo(0, h);
    const step = 0.25;
    for (let t = 0; t <= dur; t += step) {
      const speaking = words.some((w) => t >= w[1] - 0.1 && t <= w[2] + 0.15);
      const level = vol * (speaking ? 1 - duck * 0.75 : 1);
      const y = h - Math.max(3, Math.min(h - 4, level * h * 1.15));
      ctx.lineTo(t * this.pxPerSec, y);
    }
    ctx.lineTo(dur * this.pxPerSec, h);
    ctx.closePath();
    ctx.fillStyle = "rgba(255,196,30,0.12)";
    ctx.fill();
    ctx.strokeStyle = "rgba(255,196,30,0.55)";
    ctx.lineWidth = 1.25;
    ctx.stroke();

    // Batidas musicais
    ctx.fillStyle = "rgba(255,196,30,0.65)";
    for (const bt of (st.project?.music?.beats || [])) {
      ctx.fillRect(bt * this.pxPerSec - 0.5, 0, 1.5, 8);
    }
  }

  renderSfx() {
    const st = this.getState();
    const proj = st.project;
    this.laneSfx.innerHTML = "";
    if (!proj) return;
    for (const sc of (proj.scenes || [])) {
      const name = (sc.som || "").trim();
      if (!name || name.toLowerCase() === "nenhum") continue;
      const pin = document.createElement("button");
      pin.className = "sfx-pin";
      pin.style.left = `${Number(sc.inicio_na_narracao || 0) * this.pxPerSec}px`;
      pin.textContent = `♪ ${name}`;
      pin.title = `Ouvir SFX '${name}' em ${formatTime(sc.inicio_na_narracao)}`;
      pin.addEventListener("click", (e) => {
        e.stopPropagation();
        const isCustom = (proj.sfx_custom || []).includes(name);
        previewSfx(name, isCustom ? `/api/projects/${encodeURIComponent(proj.id)}/media/sfx/${encodeURIComponent(name)}` : null);
      });
      this.laneSfx.appendChild(pin);
    }
  }
}
