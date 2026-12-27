// Editor Automático v2.0 — Controlador principal da interface
import { TimelineController, formatTime } from "./timeline.js";
import { previewSfx } from "./sfx_preview.js";

const state = {
  meta: null,
  projects: [],
  project: null,
  selectedSceneIdx: 0,
  syncMode: "narrativo_inteligente",
  currentTime: 0,
  playing: false,
  loop: false,
  muted: false,
  playbackRate: 1.0,
  activeClipName: null,
  undoStack: [],
  redoStack: [],
  saveTimer: null,
  renderJobId: null,
  renderEventSource: null,
  rafId: null,
  lastFrameTs: 0,
  safeZone: false,
};

// DOM shortcuts
const $ = (id) => document.getElementById(id);

const videoEl = $("previewVideo");
const audioEl = $("audioNarration");

const timeline = new TimelineController({
  getState: () => state,
  onSeek: (t) => seekTo(t),
  onSelectScene: (idx) => selectScene(idx),
  onScenesCommit: (newScenes, pushUndo, prevSnap) => {
    if (pushUndo && prevSnap) {
      state.undoStack.push(prevSnap);
      state.redoStack = [];
    }
    state.project.scenes = normalizeScenesClient(newScenes);
    renderInspector();
    timeline.render();
    scheduleSaveScenes();
  },
});

// ---------- API Helpers
async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  if (!res.ok) {
    let msg = `Erro HTTP ${res.status}`;
    try {
      const data = await res.json();
      msg = data.detail || data.error || msg;
    } catch {}
    throw new Error(msg);
  }
  return res.json();
}

function toast(msg, type = "info") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  $("toastStack").appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transition = "opacity 0.25s";
    setTimeout(() => el.remove(), 260);
  }, 3400);
}

function setSaveState(text) {
  $("saveState").textContent = text;
}

function normalizeScenesClient(scenes) {
  const arr = [...scenes].sort((a, b) => Number(a.inicio_na_narracao || 0) - Number(b.inicio_na_narracao || 0));
  if (arr.length) arr[0].inicio_na_narracao = 0;
  return arr;
}

// ---------- Boot
async function init() {
  bindStaticEvents();
  try {
    state.meta = await api("/api/meta");
    populateCatalogs();
    await refreshProjectList();
    if (!state.projects.length) {
      toast("Gerando episódio demonstrativo inicial...", "info");
      const demo = await api("/api/projects/demo", { method: "POST" });
      await refreshProjectList();
      loadProjectState(demo);
    } else {
      await openProject(state.projects[0].id);
    }
    startPreviewLoop();
  } catch (err) {
    toast(`Falha ao iniciar: ${err.message}`, "err");
  }
}

function populateCatalogs() {
  // Sync modes
  const grid = $("syncModesGrid");
  grid.innerHTML = "";
  for (const m of state.meta.sync_modes) {
    const btn = document.createElement("button");
    btn.className = `mode-card${m.id === state.syncMode ? " active" : ""}`;
    btn.dataset.mode = m.id;
    btn.innerHTML = `<div class="mode-title">${m.label}</div><div class="mode-badge">${m.badge}</div><div class="mode-desc">${m.desc}</div>`;
    btn.addEventListener("click", () => {
      state.syncMode = m.id;
      grid.querySelectorAll(".mode-card").forEach((b) => b.classList.toggle("active", b.dataset.mode === m.id));
      if (m.id === "ritmo_dinamico") { $("optTargetSec").value = "3.2"; $("optAllowReuse").checked = true; }
      if (m.id === "cinematografico") { $("optTargetSec").value = "5.6"; $("optDefaultZoom").value = "1.07"; }
      if (m.id === "narrativo_inteligente") { $("optTargetSec").value = "4.2"; $("optDefaultZoom").value = "1.10"; }
      updateAiLabels();
    });
    grid.appendChild(btn);
  }

  // Color grades
  const cg = $("cfgColorGrade");
  cg.innerHTML = state.meta.color_grades.map((g) => `<option value="${g.id}">${g.label}</option>`).join("");

  // Music moods
  const mm = $("cfgMusicMood");
  mm.innerHTML = state.meta.mood_catalog.map((g) => `<option value="${g.id}">${g.label}</option>`).join("");
}

async function refreshProjectList() {
  const data = await api("/api/projects");
  state.projects = data.projects || [];
  const sel = $("projectSelect");
  sel.innerHTML = state.projects
    .map((p) => `<option value="${p.id}">${p.title || p.id}${p.external ? " (pasta)" : ""}</option>`)
    .join("");
  if (state.project) sel.value = state.project.id;
}

async function openProject(pid) {
  pausePlayback();
  const data = await api(`/api/projects/${encodeURIComponent(pid)}`);
  loadProjectState(data);
  $("projectSelect").value = pid;
}

function loadProjectState(proj) {
  state.project = proj;
  state.undoStack = [];
  state.redoStack = [];
  state.currentTime = 0;
  state.activeClipName = null;
  state.selectedSceneIdx = proj.scenes?.length ? 0 : -1;

  // Audio source
  if (proj.narration?.exists) {
    audioEl.src = `/api/projects/${encodeURIComponent(proj.id)}/media/audio/narracao?v=${proj.narration.mtime || 1}`;
  } else {
    audioEl.removeAttribute("src");
  }

  applyAccentColor(proj.config?.cor_destaque || "#ffc41e");
  renderAll();
  setTimeout(() => {
    const px = timeline.fitToView();
    $("tlZoom").value = px;
  }, 40);
  syncPreviewFrame(0, true);
}

function applyAccentColor(hex) {
  document.documentElement.style.setProperty("--accent", hex);
}

// ---------- Rendering UI
function renderAll() {
  if (!state.project) return;
  renderMediaPane();
  renderScriptPane();
  renderDiagnostics();
  renderStylePane();
  renderMonitorStage();
  renderInspector();
  timeline.render();
  $("tcTotal").textContent = formatTime(state.project.total_duration || 0);
  $("tcCurrent").textContent = formatTime(state.currentTime);
}

function renderMediaPane() {
  const p = state.project;
  $("clipCountBadge").textContent = p.clips.length;
  const list = $("clipList");
  list.innerHTML = "";
  if (!p.clips.length) {
    list.innerHTML = `<div class="hint-text" style="text-align:center;padding:8px 0;">Nenhum clipe adicionado ainda.</div>`;
  }
  p.clips.forEach((c) => {
    const card = document.createElement("div");
    card.className = "clip-card";
    const thumbUrl = c.thumb ? `/api/projects/${encodeURIComponent(p.id)}/media/cache/${encodeURIComponent(c.thumb)}` : "";
    const energyPct = Math.round((c.motion_energy || 0.3) * 100);
    card.innerHTML = `
      <img class="clip-thumb" src="${thumbUrl}" alt="${c.name}" />
      <div class="clip-info">
        <div class="clip-name" title="${c.name}">${c.name}</div>
        <div class="clip-meta">
          <span>${Number(c.duration || 0).toFixed(1)}s</span>
          <span>${c.width}×${c.height}</span>
          <span class="color-dot" style="background:${c.dominant_color || "#555"}" title="Cor dominante · humor: ${c.mood}"></span>
        </div>
        <div class="energy-bar" title="Energia de movimento: ${energyPct}%"><i style="width:${energyPct}%"></i></div>
      </div>
      <button class="clip-del" title="Remover clipe">✕</button>
    `;
    card.querySelector(".clip-del").addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!confirm(`Remover o clipe "${c.name}"?`)) return;
      try {
        const updated = await api(`/api/projects/${encodeURIComponent(p.id)}/clips/${encodeURIComponent(c.name)}`, { method: "DELETE" });
        loadProjectState(updated);
        toast(`Clipe ${c.name} removido`, "ok");
      } catch (err) { toast(err.message, "err"); }
    });
    card.addEventListener("click", () => {
      const idx = (p.scenes || []).findIndex((s) => s.clipe === c.name);
      if (idx >= 0) {
        selectScene(idx);
        seekTo(Number(p.scenes[idx].inicio_na_narracao || 0));
      }
    });
    list.appendChild(card);
  });

  $("narrationMeta").textContent = p.narration?.exists
    ? `${p.narration.filename} · ${Number(p.narration.duration).toFixed(1)}s · ${p.narration.pauses?.length || 0} pausas`
    : "Nenhum arquivo";
  $("musicMeta").textContent = p.music?.exists
    ? `${p.music.filename} · ${Number(p.music.duration).toFixed(1)}s · ${p.music.beats?.length || 0} batidas`
    : "Trilha sintetizada ativa";

  const sfxBox = $("customSfxList");
  sfxBox.innerHTML = "";
  if (!p.sfx_custom?.length) {
    sfxBox.innerHTML = `<span class="hint-text">7 SFX integrados disponíveis no Inspetor.</span>`;
  } else {
    p.sfx_custom.forEach((f) => {
      const b = document.createElement("button");
      b.className = "chip";
      b.style.cursor = "pointer";
      b.textContent = `♪ ${f}`;
      b.addEventListener("click", () => previewSfx(f, `/api/projects/${encodeURIComponent(p.id)}/media/sfx/${encodeURIComponent(f)}`));
      sfxBox.appendChild(b);
    });
  }
}

function renderScriptPane() {
  const p = state.project;
  $("scriptEditor").value = p.script || "";
  $("wordCountBadge").textContent = p.words?.length || 0;
  const wrap = $("transcriptWords");
  wrap.innerHTML = "";
  if (!p.words?.length) {
    wrap.innerHTML = `<span class="hint-text">Transcreva a narração ou clique em "Rápido" para sincronizar o roteiro.</span>`;
    return;
  }
  p.words.forEach((w, i) => {
    const sp = document.createElement("button");
    sp.className = "t-word";
    sp.dataset.idx = i;
    sp.dataset.t = w[1];
    sp.textContent = w[0];
    sp.title = `${formatTime(w[1])} – ${formatTime(w[2])}`;
    sp.addEventListener("click", () => seekTo(Number(w[1])));
    wrap.appendChild(sp);
  });
}

function renderDiagnostics() {
  const d = state.project?.diagnostics || { score: 0, grade: "Pendente", metrics: {}, suggestions: [] };
  const score = Number(d.score || 0);
  const badge = $("btnSyncBadge");
  badge.classList.remove("ok", "warn", "bad");
  badge.classList.add(score >= 82 ? "ok" : score >= 60 ? "warn" : "bad");
  $("syncScoreText").textContent = score ? `Sync ${score}/100` : "Sync --";

  const gb = $("diagGradeBadge");
  gb.textContent = score ? `${score}/100 · ${d.grade}` : "Pendente";
  gb.className = `chip ${score >= 82 ? "chip-ok" : score >= 60 ? "chip-warn" : "chip-bad"}`;

  const mBox = $("diagMetrics");
  mBox.innerHTML = "";
  for (const [k, v] of Object.entries(d.metrics || {})) {
    const col = v >= 82 ? "var(--green)" : v >= 60 ? "var(--accent)" : "var(--rose)";
    const row = document.createElement("div");
    row.className = "metric-row";
    row.innerHTML = `<span class="metric-label">${k}</span><div class="metric-bar"><i style="width:${v}%;background:${col}"></i></div><span class="metric-val">${v}%</span>`;
    mBox.appendChild(row);
  }

  const sBox = $("diagSuggestions");
  sBox.innerHTML = "";
  if (!d.suggestions?.length && score > 0) {
    sBox.innerHTML = `<div class="hint-text" style="color:var(--green)">✓ Nenhuma correção pendente! Excelente sincronia.</div>`;
    return;
  }
  (d.suggestions || []).forEach((sg) => {
    const item = document.createElement("div");
    item.className = `suggestion-item ${sg.severity || ""}`;
    item.innerHTML = `<div class="suggestion-msg">${sg.message}</div>`;
    if (sg.type && sg.type !== "info" && sg.action_label) {
      const btn = document.createElement("button");
      btn.className = "btn btn-xs btn-secondary";
      btn.style.alignSelf = "flex-start";
      btn.textContent = `✦ ${sg.action_label}`;
      btn.addEventListener("click", async () => {
        try {
          const updated = await api(`/api/projects/${encodeURIComponent(state.project.id)}/apply-fix`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(sg),
          });
          state.project = updated;
          renderDiagnostics();
          renderInspector();
          timeline.render();
          toast("Correção aplicada!", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
      item.appendChild(btn);
    }
    sBox.appendChild(item);
  });
}

function renderStylePane() {
  const c = state.project.config || {};
  document.querySelectorAll("#formatGrid .fmt-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.fmt === (c.formato || "auto"));
  });
  document.querySelectorAll("#subStyleGrid .substyle-card").forEach((b) => {
    b.classList.toggle("active", b.dataset.substyle === (c.estilo_legenda || "hormozi_pop"));
  });
  $("cfgAccentColor").value = c.cor_destaque || "#ffc41e";
  $("cfgColorGrade").value = c.color_grade || "padrao";
  $("cfgSubHeight").value = c.altura_legenda ?? 0.73;
  $("lblSubHeight").textContent = `${Math.round((c.altura_legenda ?? 0.73) * 100)}%`;
  $("cfgProgressBar").checked = c.barra_progresso !== false;
  $("cfgVignette").checked = c.vinheta !== false;
  $("cfgTitle").value = c.titulo || "";
  $("cfgSubtitle").value = c.subtitulo || "";
  $("cfgOutro").value = c.chamada_final || "";
  $("cfgOutroSec").value = c.segundos_finais ?? 3.5;
  $("cfgMusicMood").value = c.music_mood || "epico_grave";
  $("cfgMusicVol").value = c.volume_trilha ?? 0.42;
  $("lblMusicVol").textContent = `${Math.round((c.volume_trilha ?? 0.42) * 100)}%`;
  $("cfgDuck").value = c.duck_strength ?? 0.65;
  $("lblDuck").textContent = `${Math.round((c.duck_strength ?? 0.65) * 100)}%`;
  $("cfgSfxVol").value = c.volume_sfx ?? 0.65;
  $("lblSfxVol").textContent = `${Math.round((c.volume_sfx ?? 0.65) * 100)}%`;
}

function resolveEffectiveFormat() {
  const f = state.project?.config?.formato || "auto";
  if (f !== "auto") return f;
  const first = state.project?.clips?.[0];
  if (!first) return "9:16";
  if (first.height > first.width) return "9:16";
  if (first.width === first.height) return "1:1";
  return "16:9";
}

function renderMonitorStage() {
  const fmt = resolveEffectiveFormat();
  const stage = $("previewStage");
  stage.className = "preview-stage";
  if (fmt === "16:9") stage.classList.add("ratio-169");
  else if (fmt === "4:5") stage.classList.add("ratio-45");
  else if (fmt === "1:1") stage.classList.add("ratio-11");
  else stage.classList.add("ratio-916");
  $("monitorFormatBadge").textContent = fmt;
  $("previewVignette").style.display = state.project?.config?.vinheta !== false ? "block" : "none";
  $("overlayProgress").style.display = state.project?.config?.barra_progresso !== false ? "block" : "none";
  $("stageEmpty").classList.toggle("hidden", !!(state.project?.clips?.length && state.project?.scenes?.length));
}

function selectScene(idx) {
  state.selectedSceneIdx = idx;
  timeline.renderScenes();
  renderInspector();
}

function renderInspector() {
  const body = $("inspectorBody");
  const p = state.project;
  const scenes = p?.scenes || [];
  const idx = state.selectedSceneIdx;
  if (!scenes.length || idx < 0 || idx >= scenes.length) {
    $("inspSceneId").textContent = "—";
    body.innerHTML = `<div class="insp-empty">Selecione uma cena na timeline para ajustar clipe, ponto de entrada, câmera, transição e som.</div>`;
    return;
  }

  const sc = scenes[idx];
  const totalDur = p.total_duration || p.voice_duration || 10;
  const t0 = Number(sc.inicio_na_narracao || 0);
  const t1 = idx + 1 < scenes.length ? Number(scenes[idx + 1].inicio_na_narracao || totalDur) : totalDur;
  const dur = Math.max(0.1, t1 - t0);
  const clip = (p.clips || []).find((c) => c.name === sc.clipe);
  const clipDur = clip ? Number(clip.duration || 4) : 4;
  const avail = Math.max(0.1, clipDur - Number(sc.inicio_no_clipe || 0));
  const slowmo = dur / avail;
  const slowClass = slowmo > 2.05 ? "bad" : slowmo > 1.5 ? "warn" : "";

  $("inspSceneId").textContent = `Cena ${idx + 1}/${scenes.length}`;

  const clipOpts = (p.clips || []).map((c) => `<option value="${c.name}"${c.name === sc.clipe ? " selected" : ""}>${c.name} (${Number(c.duration).toFixed(1)}s)</option>`).join("");
  const camOpts = (state.meta?.camera_modes || []).map((m) => `<option value="${m.id}"${m.id === (sc.camera_mode || "zoom_in") ? " selected" : ""}>${m.label}</option>`).join("");
  const transOpts = (state.meta?.transitions || []).map((m) => `<option value="${m.id}"${m.id === (sc.transicao || "corte") ? " selected" : ""}>${m.label}</option>`).join("");
  const cgOpts = (state.meta?.color_grades || []).map((g) => `<option value="${g.id}"${g.id === (sc.color_grade || "padrao") ? " selected" : ""}>${g.label}</option>`).join("");
  const sfxItems = [...(state.meta?.sfx_catalog || [])];
  for (const cf of (p.sfx_custom || [])) sfxItems.push({ id: cf, label: `${cf} (custom)` });
  const sfxOpts = sfxItems.map((s) => `<option value="${s.id}"${s.id === (sc.som || "") ? " selected" : ""}>${s.label}</option>`).join("");

  body.innerHTML = `
    ${sc.motivo_ia ? `<div class="ai-rationale"><strong>✦ DECISÃO DO MOTOR IA</strong>${sc.motivo_ia}</div>` : ""}

    <label class="field">
      <span>Clipe de Vídeo</span>
      <select id="inspClip" class="input">${clipOpts}</select>
    </label>

    <div class="grid-2 mt-10">
      <label class="field">
        <span>Início na fala (s)</span>
        <input id="inspStart" type="number" step="0.05" min="0" value="${t0.toFixed(2)}" class="input mono" ${idx === 0 ? "disabled" : ""} />
      </label>
      <label class="field">
        <span>Duração</span>
        <input value="${dur.toFixed(2)}s" class="input mono" disabled />
      </label>
    </div>

    <div class="card-subtle mt-10">
      <div class="field-row">
        <span>Início dentro do clipe</span>
        <strong id="inspInVal">${Number(sc.inicio_no_clipe || 0).toFixed(2)}s</strong>
      </div>
      <input id="inspInPoint" type="range" min="0" max="${Math.max(0.1, clipDur - 0.3).toFixed(2)}" step="0.05" value="${Number(sc.inicio_no_clipe || 0).toFixed(2)}" class="slider mt-6" />
      <canvas id="motionSpark" class="motion-spark" width="240" height="28"></canvas>
      <div class="btn-row mt-6">
        <button id="btnBestInPoint" class="btn btn-xs btn-secondary flex-1">✦ Melhor Trecho IA</button>
      </div>
      <div class="slowmo-meter ${slowClass}">
        ${slowmo > 2.05 ? `⚠ Risco de congelar (${slowmo.toFixed(2)}×)` : slowmo > 1.05 ? `Slow-mo suave: ${slowmo.toFixed(2)}×` : "Velocidade normal (1.0×)"}
      </div>
    </div>

    <div class="grid-2 mt-10">
      <label class="field">
        <span>Movimento</span>
        <select id="inspCam" class="input">${camOpts}</select>
      </label>
      <label class="field">
        <span>Transição</span>
        <select id="inspTrans" class="input">${transOpts}</select>
      </label>
    </div>

    <label class="field mt-10">
      <div class="field-row"><span>Intensidade do Zoom</span><strong id="inspZoomVal">${Number(sc.zoom || 1.1).toFixed(2)}×</strong></div>
      <input id="inspZoom" type="range" min="1.00" max="1.35" step="0.01" value="${Number(sc.zoom || 1.1).toFixed(2)}" class="slider" />
    </label>

    <div class="grid-2 mt-10">
      <label class="field">
        <span>Etiqueta (badge)</span>
        <input id="inspBadge" class="input" maxlength="28" value="${sc.etiqueta || ""}" placeholder="Ex: 1998" />
      </label>
      <label class="field">
        <span>Cor da Cena</span>
        <select id="inspGrade" class="input">${cgOpts}</select>
      </label>
    </div>

    <div class="field mt-10">
      <span>Efeito Sonoro no Corte</span>
      <div class="btn-row">
        <select id="inspSfx" class="input flex-1">${sfxOpts}</select>
        <button id="btnPlaySfx" class="btn btn-sm btn-secondary" title="Ouvir SFX">▶</button>
      </div>
    </div>

    <div class="btn-row mt-14 flex-wrap">
      <button id="btnInspSnap" class="btn btn-xs btn-secondary" ${idx === 0 ? "disabled" : ""}>Alinhar à Pausa</button>
      <button id="btnInspDup" class="btn btn-xs btn-secondary">Duplicar</button>
      <button id="btnInspDel" class="btn btn-xs btn-danger-ghost">Excluir</button>
    </div>
  `;

  drawMotionSparkline($("motionSpark"), clip, Number(sc.inicio_no_clipe || 0));

  const mutate = (fn, pushUndo = true) => {
    if (pushUndo) {
      state.undoStack.push(structuredClone(state.project.scenes));
      state.redoStack = [];
    }
    fn(state.project.scenes[idx]);
    state.project.scenes = normalizeScenesClient(state.project.scenes);
    timeline.render();
    syncPreviewFrame(state.currentTime, true);
    scheduleSaveScenes();
  };

  $("inspClip").addEventListener("change", (e) => { mutate((s) => { s.clipe = e.target.value; s.inicio_no_clipe = 0; }); renderInspector(); });
  $("inspStart").addEventListener("change", (e) => { mutate((s) => { s.inicio_na_narracao = Math.max(0.1, Number(e.target.value || 0)); }); renderInspector(); });
  $("inspInPoint").addEventListener("input", (e) => {
    const v = Number(e.target.value);
    $("inspInVal").textContent = `${v.toFixed(2)}s`;
    state.project.scenes[idx].inicio_no_clipe = v;
    drawMotionSparkline($("motionSpark"), clip, v);
    syncPreviewFrame(state.currentTime, true);
    scheduleSaveScenes();
  });
  $("btnBestInPoint").addEventListener("click", () => {
    if (!clip) return;
    const best = Number(clip.best_in_point || 0);
    mutate((s) => { s.inicio_no_clipe = best; });
    renderInspector();
    toast(`Melhor trecho aplicado (${best.toFixed(2)}s)`, "ok");
  });
  $("inspCam").addEventListener("change", (e) => mutate((s) => { s.camera_mode = e.target.value; }));
  $("inspTrans").addEventListener("change", (e) => mutate((s) => { s.transicao = e.target.value; }));
  $("inspZoom").addEventListener("input", (e) => {
    const v = Number(e.target.value);
    $("inspZoomVal").textContent = `${v.toFixed(2)}×`;
    state.project.scenes[idx].zoom = v;
    syncPreviewFrame(state.currentTime, false);
    scheduleSaveScenes();
  });
  $("inspBadge").addEventListener("input", (e) => { state.project.scenes[idx].etiqueta = e.target.value; syncPreviewFrame(state.currentTime, false); timeline.renderScenes(); scheduleSaveScenes(); });
  $("inspGrade").addEventListener("change", (e) => mutate((s) => { s.color_grade = e.target.value; }));
  $("inspSfx").addEventListener("change", (e) => { mutate((s) => { s.som = e.target.value; }); previewCurrentSfx(e.target.value); });
  $("btnPlaySfx").addEventListener("click", () => previewCurrentSfx($("inspSfx").value));
  $("btnInspSnap").addEventListener("click", () => snapSceneToNearestPause(idx));
  $("btnInspDup").addEventListener("click", () => duplicateScene(idx));
  $("btnInspDel").addEventListener("click", () => deleteSelectedScene());
}

function previewCurrentSfx(name) {
  const isCustom = (state.project?.sfx_custom || []).includes(name);
  previewSfx(name, isCustom ? `/api/projects/${encodeURIComponent(state.project.id)}/media/sfx/${encodeURIComponent(name)}` : null);
}

function drawMotionSparkline(canvas, clip, inPoint) {
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  const curve = clip?.motion_curve || [];
  if (!curve.length) return;
  ctx.beginPath();
  ctx.moveTo(0, h);
  curve.forEach((pt, i) => {
    const x = (i / Math.max(1, curve.length - 1)) * w;
    const y = h - Math.max(2, (pt.norm || 0) * (h - 4));
    ctx.lineTo(x, y);
  });
  ctx.lineTo(w, h);
  ctx.closePath();
  ctx.fillStyle = "rgba(56,189,248,0.22)";
  ctx.fill();
  ctx.strokeStyle = "#38bdf8";
  ctx.lineWidth = 1.4;
  ctx.stroke();

  // Marcador do ponto de entrada
  const xIn = Math.min(w - 1, Math.max(0, (inPoint / Math.max(0.1, clip.duration || 1)) * w));
  ctx.fillStyle = "#ffc41e";
  ctx.fillRect(xIn, 0, 2, h);
}

// ---------- Persistence
function scheduleSaveScenes() {
  setSaveState("Salvando...");
  clearTimeout(state.saveTimer);
  state.saveTimer = setTimeout(saveScenesNow, 450);
}

async function saveScenesNow() {
  if (!state.project) return;
  try {
    const res = await api(`/api/projects/${encodeURIComponent(state.project.id)}/scenes`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scenes: state.project.scenes }),
    });
    state.project.diagnostics = res.diagnostics;
    renderDiagnostics();
    setSaveState("Salvo");
  } catch (err) {
    setSaveState("Erro");
    toast(`Erro ao salvar cenas: ${err.message}`, "err");
  }
}

let cfgTimer = null;
function scheduleSaveConfig() {
  setSaveState("Salvando...");
  clearTimeout(cfgTimer);
  cfgTimer = setTimeout(async () => {
    if (!state.project) return;
    try {
      await api(`/api/projects/${encodeURIComponent(state.project.id)}/config`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ config: state.project.config }),
      });
      setSaveState("Salvo");
    } catch { setSaveState("Erro"); }
  }, 400);
}

// ---------- Timeline Actions
function addSceneAtPlayhead() {
  const p = state.project;
  if (!p?.clips?.length) { toast("Envie pelo menos um clipe primeiro.", "err"); return; }
  state.undoStack.push(structuredClone(p.scenes));
  state.redoStack = [];
  const t = Math.round(Math.min(p.total_duration || 10, state.currentTime) * 100) / 100;
  const clip = p.clips[p.scenes.length % p.clips.length];
  p.scenes.push({
    id: `sc_${Date.now() % 100000}`,
    clipe: clip.name,
    inicio_na_narracao: p.scenes.length === 0 ? 0 : t,
    inicio_no_clipe: Number(clip.best_in_point || 0),
    etiqueta: "",
    zoom: 1.1,
    camera_mode: "zoom_in",
    transicao: "dissolve",
    color_grade: "padrao",
    som: "",
    motivo_ia: "Adicionada manualmente",
  });
  p.scenes = normalizeScenesClient(p.scenes);
  state.selectedSceneIdx = p.scenes.findIndex((s) => Math.abs(s.inicio_na_narracao - t) < 0.05);
  timeline.render();
  renderInspector();
  scheduleSaveScenes();
}

function splitSceneAtPlayhead() {
  const p = state.project;
  const t = state.currentTime;
  const idx = findSceneIndexAt(t);
  if (idx < 0) return;
  const sc = p.scenes[idx];
  const t0 = Number(sc.inicio_na_narracao || 0);
  const t1 = idx + 1 < p.scenes.length ? Number(p.scenes[idx + 1].inicio_na_narracao) : (p.total_duration || 10);
  if (t <= t0 + 0.35 || t >= t1 - 0.35) {
    toast("Posicione o playhead dentro da cena para dividir.", "err");
    return;
  }
  state.undoStack.push(structuredClone(p.scenes));
  state.redoStack = [];
  const copy = structuredClone(sc);
  copy.id = `sc_${Date.now() % 100000}`;
  copy.inicio_na_narracao = Math.round(t * 100) / 100;
  copy.inicio_no_clipe = Math.round(((sc.inicio_no_clipe || 0) + (t - t0)) * 100) / 100;
  copy.etiqueta = "";
  copy.som = "";
  copy.motivo_ia = "Dividida no playhead";
  p.scenes.splice(idx + 1, 0, copy);
  state.selectedSceneIdx = idx + 1;
  timeline.render();
  renderInspector();
  scheduleSaveScenes();
  toast("Cena dividida!", "ok");
}

function duplicateScene(idx) {
  const p = state.project;
  const sc = p.scenes[idx];
  const t0 = Number(sc.inicio_na_narracao || 0);
  const t1 = idx + 1 < p.scenes.length ? Number(p.scenes[idx + 1].inicio_na_narracao) : (p.total_duration || 10);
  const mid = Math.round(((t0 + t1) / 2) * 100) / 100;
  state.undoStack.push(structuredClone(p.scenes));
  const copy = structuredClone(sc);
  copy.id = `sc_${Date.now() % 100000}`;
  copy.inicio_na_narracao = mid;
  copy.motivo_ia = "Duplicada";
  p.scenes.splice(idx + 1, 0, copy);
  state.selectedSceneIdx = idx + 1;
  timeline.render();
  renderInspector();
  scheduleSaveScenes();
}

function deleteSelectedScene() {
  const p = state.project;
  if (!p?.scenes || p.scenes.length <= 1) { toast("Mantenha pelo menos uma cena.", "err"); return; }
  if (state.selectedSceneIdx < 0) return;
  state.undoStack.push(structuredClone(p.scenes));
  p.scenes.splice(state.selectedSceneIdx, 1);
  p.scenes = normalizeScenesClient(p.scenes);
  state.selectedSceneIdx = Math.max(0, state.selectedSceneIdx - 1);
  timeline.render();
  renderInspector();
  scheduleSaveScenes();
}

function snapSceneToNearestPause(idx) {
  if (idx <= 0) return;
  const pauses = state.project?.narration?.pauses || [];
  if (!pauses.length) { toast("Nenhuma pausa detectada na narração.", "err"); return; }
  const cur = state.project.scenes[idx].inicio_na_narracao;
  const prevT = state.project.scenes[idx - 1].inicio_na_narracao + 0.5;
  const nextT = (idx + 1 < state.project.scenes.length ? state.project.scenes[idx + 1].inicio_na_narracao : state.project.total_duration) - 0.5;
  const valid = pauses.filter((p) => p.time >= prevT && p.time <= nextT);
  if (!valid.length) { toast("Sem pausas válidas neste intervalo.", "err"); return; }
  const best = valid.reduce((a, b) => Math.abs(b.time - cur) < Math.abs(a.time - cur) ? b : a);
  state.undoStack.push(structuredClone(state.project.scenes));
  state.project.scenes[idx].inicio_na_narracao = Math.round(best.time * 100) / 100;
  timeline.render();
  renderInspector();
  seekTo(best.time);
  scheduleSaveScenes();
  toast(`Ajustado à pausa em ${best.time.toFixed(2)}s`, "ok");
}

function undo() {
  if (!state.undoStack.length) return;
  state.redoStack.push(structuredClone(state.project.scenes));
  state.project.scenes = state.undoStack.pop();
  state.selectedSceneIdx = Math.min(state.selectedSceneIdx, state.project.scenes.length - 1);
  timeline.render();
  renderInspector();
  scheduleSaveScenes();
}

function redo() {
  if (!state.redoStack.length) return;
  state.undoStack.push(structuredClone(state.project.scenes));
  state.project.scenes = state.redoStack.pop();
  state.selectedSceneIdx = Math.min(state.selectedSceneIdx, state.project.scenes.length - 1);
  timeline.render();
  renderInspector();
  scheduleSaveScenes();
}

// ---------- Real-Time Composite Preview Engine
function findSceneIndexAt(t) {
  const scenes = state.project?.scenes || [];
  let found = 0;
  for (let i = 0; i < scenes.length; i++) {
    if (t >= Number(scenes[i].inicio_na_narracao || 0)) found = i;
    else break;
  }
  return scenes.length ? found : -1;
}

function gradeToCssFilter(grade) {
  switch (grade) {
    case "cinema_quente": return "sepia(0.18) saturate(1.12) contrast(1.08)";
    case "thriller_frio": return "hue-rotate(12deg) saturate(0.88) contrast(1.14) brightness(0.95)";
    case "epico_dourado": return "sepia(0.24) saturate(1.22) contrast(1.12)";
    case "vibrante": return "saturate(1.36) contrast(1.08)";
    case "noir": return "grayscale(1) contrast(1.32)";
    default: return "none";
  }
}

function seekTo(t) {
  const dur = Math.max(0.1, state.project?.total_duration || 10);
  state.currentTime = Math.max(0, Math.min(dur, t));
  if (audioEl.src && state.currentTime <= (state.project.voice_duration || dur)) {
    try { audioEl.currentTime = state.currentTime; } catch {}
  }
  syncPreviewFrame(state.currentTime, true);
  timeline.updatePlayhead(state.currentTime, false);
  $("tcCurrent").textContent = formatTime(state.currentTime);
}

function togglePlayback() {
  if (state.playing) pausePlayback();
  else startPlayback();
}

function startPlayback() {
  if (!state.project) return;
  const dur = state.project.total_duration || 10;
  if (state.currentTime >= dur - 0.05) seekTo(0);
  state.playing = true;
  state.lastFrameTs = performance.now();
  $("iconPlay").classList.add("hidden");
  $("iconPause").classList.remove("hidden");
  if (audioEl.src && !state.muted && state.currentTime < (state.project.voice_duration || dur)) {
    audioEl.playbackRate = state.playbackRate;
    audioEl.muted = false;
    try { audioEl.currentTime = state.currentTime; } catch {}
    audioEl.play().catch(() => {});
  }
}

function pausePlayback() {
  state.playing = false;
  $("iconPlay").classList.remove("hidden");
  $("iconPause").classList.add("hidden");
  audioEl.pause();
  videoEl.pause();
}

function startPreviewLoop() {
  const tick = (now) => {
    if (state.playing && state.project) {
      const dt = Math.min(0.12, (now - state.lastFrameTs) / 1000) * state.playbackRate;
      state.lastFrameTs = now;
      const vDur = state.project.voice_duration || 0;
      const tot = state.project.total_duration || vDur || 10;
      if (!audioEl.paused && audioEl.src && state.currentTime < vDur) {
        state.currentTime = audioEl.currentTime;
      } else {
        state.currentTime += dt;
      }
      if (state.currentTime >= tot) {
        if (state.loop) {
          seekTo(0);
          startPlayback();
        } else {
          state.currentTime = tot;
          pausePlayback();
        }
      }
      syncPreviewFrame(state.currentTime, false);
      timeline.updatePlayhead(state.currentTime, true);
      $("tcCurrent").textContent = formatTime(state.currentTime);
    }
    state.rafId = requestAnimationFrame(tick);
  };
  state.rafId = requestAnimationFrame(tick);
}

function syncPreviewFrame(t, forceSeekVideo) {
  const p = state.project;
  if (!p) return;
  const scenes = p.scenes || [];
  const cfg = p.config || {};
  const vDur = p.voice_duration || p.total_duration || 10;
  const tot = p.total_duration || vDur;

  // Cena ativa
  const idx = findSceneIndexAt(t);
  $("monitorSceneBadge").textContent = idx >= 0 ? `Cena ${idx + 1}/${scenes.length}` : "Cena --/--";

  if (idx >= 0) {
    const sc = scenes[idx];
    const t0 = Number(sc.inicio_na_narracao || 0);
    const t1 = idx + 1 < scenes.length ? Number(scenes[idx + 1].inicio_na_narracao || tot) : tot;
    const scDur = Math.max(0.2, t1 - t0);
    const tIn = Math.max(0, t - t0);
    const prog = Math.min(1, tIn / scDur);
    const eased = 0.5 - 0.5 * Math.cos(Math.PI * prog);

    const clip = (p.clips || []).find((c) => c.name === sc.clipe);
    const url = `/api/projects/${encodeURIComponent(p.id)}/media/clip/${encodeURIComponent(sc.clipe)}`;
    if (state.activeClipName !== sc.clipe) {
      state.activeClipName = sc.clipe;
      videoEl.src = url;
      videoEl.load();
    }

    const s0 = Number(sc.inicio_no_clipe || 0);
    const cDur = clip ? Number(clip.duration || 4) : 4;
    const avail = Math.max(0.1, cDur - s0);
    const slowmo = Math.max(1.0, Math.min(2.0, scDur / avail));
    const targetClipTime = Math.min(Math.max(0, cDur - 0.05), s0 + tIn / slowmo);

    if (forceSeekVideo || Math.abs((videoEl.currentTime || 0) - targetClipTime) > 0.26) {
      try { videoEl.currentTime = targetClipTime; } catch {}
    }
    videoEl.playbackRate = Math.max(0.25, Math.min(4, state.playbackRate / slowmo));
    if (state.playing) videoEl.play().catch(() => {});
    else videoEl.pause();

    // Ken Burns CSS transform
    const zMax = Number(sc.zoom || 1.1);
    const cam = sc.camera_mode || "zoom_in";
    let tx = 0, scale = 1;
    if (cam === "zoom_out") scale = zMax - (zMax - 1) * eased;
    else if (cam === "pan_left") { scale = Math.max(1.08, zMax); tx = (0.5 - eased) * -((scale - 1) * 80); }
    else if (cam === "pan_right") { scale = Math.max(1.08, zMax); tx = (eased - 0.5) * -((scale - 1) * 80); }
    else if (cam === "estatico") scale = 1;
    else scale = 1 + (zMax - 1) * eased;

    const grade = sc.color_grade && sc.color_grade !== "padrao" ? sc.color_grade : (cfg.color_grade || "padrao");
    videoEl.style.transform = `scale(${scale.toFixed(4)}) translateX(${tx.toFixed(2)}%)`;
    videoEl.style.filter = gradeToCssFilter(grade);

    // Transição visual rápida
    const fadeLayer = $("previewFadeLayer");
    const tr = sc.transicao || "corte";
    if (idx > 0 && tr === "flash_branco" && tIn < 0.22) {
      fadeLayer.style.background = "#fff";
      fadeLayer.style.opacity = String(1 - tIn / 0.22);
    } else if (idx > 0 && tr === "fade_preto" && tIn < 0.28) {
      fadeLayer.style.background = "#000";
      fadeLayer.style.opacity = String(1 - tIn / 0.28);
    } else {
      fadeLayer.style.opacity = "0";
    }

    // Badge (etiqueta)
    const eti = (sc.etiqueta || "").trim();
    if (eti && t < vDur) {
      $("overlayBadge").textContent = eti.toUpperCase();
      $("overlayBadge").classList.remove("hidden");
    } else {
      $("overlayBadge").classList.add("hidden");
    }

    // Tom narrativo tag
    $("liveBeatTag").textContent = sc.tom ? `TOM: ${sc.tom}` : `ZOOM ${zMax.toFixed(2)}×`;
  }

  // Título inicial (0–3.2s)
  if (cfg.titulo && t < 3.2) {
    $("ovTitleMain").textContent = cfg.titulo.toUpperCase();
    $("ovTitleSub").textContent = (cfg.subtitulo || "").toUpperCase();
    $("overlayTitle").classList.remove("hidden");
  } else {
    $("overlayTitle").classList.add("hidden");
  }

  // CTA Final
  if (cfg.chamada_final && t >= vDur) {
    $("overlayOutro").textContent = cfg.chamada_final.toUpperCase();
    $("overlayOutro").classList.remove("hidden");
  } else {
    $("overlayOutro").classList.add("hidden");
  }

  // Barra de progresso
  $("overlayProgressBar").style.width = `${Math.min(100, (t / Math.max(0.1, tot)) * 100)}%`;

  // Legendas animadas
  const subEl = $("overlaySubtitle");
  subEl.style.top = `${(cfg.altura_legenda ?? 0.73) * 100}%`;
  const words = p.words || [];
  if (!words.length || t >= vDur) {
    subEl.innerHTML = "";
    return;
  }

  // Destaca palavra ativa na aba Roteiro
  let activeWordIdx = -1;
  for (let i = 0; i < words.length; i++) {
    if (t >= words[i][1] && t <= words[i][2] + 0.1) { activeWordIdx = i; break; }
  }
  document.querySelectorAll("#transcriptWords .t-word.active").forEach((el) => el.classList.remove("active"));
  if (activeWordIdx >= 0) {
    const wEl = document.querySelector(`#transcriptWords .t-word[data-idx="${activeWordIdx}"]`);
    if (wEl) wEl.classList.add("active");
  }

  // Agrupa bloco ativo
  const groups = [];
  let g = [];
  for (let i = 0; i < words.length; i++) {
    g.push(words[i]);
    const pause = i + 1 < words.length && words[i + 1][1] - words[i][2] > 0.30;
    if (g.length >= 3 || pause || /[.!?:…]$/.test(words[i][0]) || i + 1 === words.length) {
      groups.push(g); g = [];
    }
  }
  let html = "";
  const style = cfg.estilo_legenda || "hormozi_pop";
  for (let gi = 0; gi < groups.length; gi++) {
    const grp = groups[gi];
    const t0 = Number(grp[0][1]);
    const prox = gi + 1 < groups.length ? Number(groups[gi + 1][0][1]) : vDur;
    const tEnd = Math.min(prox, Number(grp[grp.length - 1][2]) + 0.38);
    if (t >= t0 && t < tEnd) {
      let act = 0;
      grp.forEach((w, k) => { if (t >= w[1]) act = k; });
      const spans = grp.map((w, k) => {
        const txt = String(w[0]).toUpperCase().replace(/[,.:]+$/, "");
        const spoken = t >= w[1];
        if ((style === "hormozi_pop" || style === "impacto_box") && !spoken) return "";
        if (style === "impacto_box" && k === act) return `<span class="sw active-box">${txt}</span>`;
        if (k === act) return `<span class="sw active">${txt}</span>`;
        if (!spoken && style === "karaoke_glow") return `<span class="sw future">${txt}</span>`;
        return `<span class="sw">${txt}</span>`;
      }).join("");
      html = `<div class="sub-wrap${style === "cinema_clean" ? " clean-pill" : ""}">${spans}</div>`;
      break;
    }
  }
  subEl.innerHTML = html;
}

// ---------- Uploads
async function uploadClips(fileList) {
  if (!fileList?.length || !state.project) return;
  const fd = new FormData();
  for (const f of fileList) fd.append("files", f);
  toast(`Enviando e analisando ${fileList.length} clipe(s)...`, "info");
  try {
    const res = await api(`/api/projects/${encodeURIComponent(state.project.id)}/upload/clips`, { method: "POST", body: fd });
    loadProjectState(res.project);
    toast(`${res.added.length} clipe(s) analisado(s) com sucesso!`, "ok");
  } catch (err) { toast(err.message, "err"); }
}

async function uploadAudio(kind, file) {
  if (!file || !state.project) return;
  const fd = new FormData();
  fd.append("file", file);
  toast(`Analisando ${kind}...`, "info");
  try {
    const proj = await api(`/api/projects/${encodeURIComponent(state.project.id)}/upload/audio/${kind}`, { method: "POST", body: fd });
    loadProjectState(proj);
    toast(`${kind === "narracao" ? "Narração" : "Trilha"} carregada e analisada!`, "ok");
  } catch (err) { toast(err.message, "err"); }
}

// ---------- Render Modal + SSE
async function startRender(quality) {
  if (!state.project) return;
  if (!state.project.clips?.length || !state.project.narration?.exists || !state.project.scenes?.length) {
    toast("Você precisa de clipes, narração e cenas sincronizadas antes de renderizar.", "err");
    return;
  }
  // Garante tudo salvo
  await saveScenesNow();

  $("modalRender").classList.remove("hidden");
  $("renderModalTitle").textContent = quality === "rascunho" ? "Renderizando Rascunho Rápido" : "Renderizando Vídeo Final HD";
  $("renderProgressView").classList.remove("hidden");
  $("renderDoneView").classList.add("hidden");
  $("renderErrorView").classList.add("hidden");
  $("renderBarFill").style.width = "2%";
  $("renderPctLabel").textContent = "0%";

  try {
    const { job_id } = await api(`/api/projects/${encodeURIComponent(state.project.id)}/render`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ quality }),
    });
    state.renderJobId = job_id;
    if (state.renderEventSource) state.renderEventSource.close();
    const es = new EventSource(`/api/render/${job_id}/events`);
    state.renderEventSource = es;
    es.onmessage = (ev) => {
      const data = JSON.parse(ev.data);
      const pct = Math.round(data.percent || 0);
      $("renderBarFill").style.width = `${pct}%`;
      $("renderPctLabel").textContent = `${pct}%`;
      $("renderStageLabel").textContent = data.stage === "audio" ? "Mixando áudio" : data.stage === "video" ? "Renderizando cenas" : data.stage === "mux" ? "Finalizando MP4" : "Preparando";
      $("renderDetailText").textContent = data.detail || "";
      $("renderEtaText").textContent = data.eta != null ? `ETA ${data.eta}s` : "ETA --";

      if (data.status === "done") {
        es.close();
        state.renderEventSource = null;
        showRenderDone(data.result);
      } else if (data.status === "error" || data.status === "cancelled") {
        es.close();
        state.renderEventSource = null;
        $("renderProgressView").classList.add("hidden");
        $("renderErrorView").classList.remove("hidden");
        $("renderErrorText").textContent = data.error || data.detail || "Cancelado.";
      }
    };
  } catch (err) {
    $("renderProgressView").classList.add("hidden");
    $("renderErrorView").classList.remove("hidden");
    $("renderErrorText").textContent = err.message;
  }
}

function showRenderDone(res) {
  $("renderProgressView").classList.add("hidden");
  $("renderDoneView").classList.remove("hidden");
  const pid = encodeURIComponent(state.project.id);
  const fn = encodeURIComponent(res.filename);
  const mb = (res.size_bytes / (1024 * 1024)).toFixed(2);
  $("exportPreviewVideo").src = `/api/projects/${pid}/exports/${fn}?t=${Date.now()}`;
  $("exportSpecs").textContent = `${res.width}×${res.height} · ${res.fps}fps · ${res.duration}s · ${mb} MB · H.264/AAC`;
  $("dlMp4").href = `/api/projects/${pid}/exports/${fn}?download=1`;
  $("dlSrt").href = `/api/projects/${pid}/download/srt`;
  $("dlVtt").href = `/api/projects/${pid}/download/vtt`;
  $("dlCsv").href = `/api/projects/${pid}/download/csv`;
  toast("Vídeo renderizado com sucesso!", "ok");
}

// ---------- Tabs & Labels
function switchTab(tab) {
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".step-pill").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab-pane").forEach((p) => p.classList.toggle("active", p.id === `pane-${tab}`));
}

function updateAiLabels() {
  $("lblTargetSec").textContent = `${Number($("optTargetSec").value).toFixed(1)}s`;
  $("lblDefaultZoom").textContent = `${Number($("optDefaultZoom").value).toFixed(2)}×`;
}

// ---------- Event Binding
function bindStaticEvents() {
  // Tabs & Stepper
  document.querySelectorAll(".tab-btn, .step-pill").forEach((b) => {
    b.addEventListener("click", () => switchTab(b.dataset.tab));
  });

  // Project switcher
  $("projectSelect").addEventListener("change", (e) => openProject(e.target.value));
  $("btnNewProject").addEventListener("click", () => $("modalProject").classList.remove("hidden"));
  $("btnShortcuts").addEventListener("click", () => $("modalShortcuts").classList.remove("hidden"));
  $("btnSyncBadge").addEventListener("click", () => switchTab("ai"));

  // Close modals
  document.querySelectorAll("[data-close]").forEach((b) => {
    b.addEventListener("click", () => $(b.dataset.close).classList.add("hidden"));
  });

  // Create / Open / Demo project
  $("btnConfirmCreateProject").addEventListener("click", async () => {
    const name = $("newProjName").value.trim();
    if (!name) return;
    try {
      const proj = await api("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, title: $("newProjTitle").value.trim(), formato: $("newProjFmt").value }),
      });
      $("modalProject").classList.add("hidden");
      await refreshProjectList();
      loadProjectState(proj);
      toast("Episódio criado!", "ok");
    } catch (err) { toast(err.message, "err"); }
  });

  $("btnConfirmOpenPath").addEventListener("click", async () => {
    const p = $("openProjPath").value.trim();
    if (!p) return;
    try {
      const proj = await api("/api/projects/open-path", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: p }),
      });
      $("modalProject").classList.add("hidden");
      await refreshProjectList();
      loadProjectState(proj);
      toast("Pasta aberta no Studio!", "ok");
    } catch (err) { toast(err.message, "err"); }
  });

  $("btnCreateDemo").addEventListener("click", async () => {
    toast("Gerando episódio demo com 4 clipes animados...", "info");
    try {
      const demo = await api("/api/projects/demo", { method: "POST" });
      $("modalProject").classList.add("hidden");
      await refreshProjectList();
      loadProjectState(demo);
      toast("Episódio demo pronto!", "ok");
    } catch (err) { toast(err.message, "err"); }
  });

  $("btnDeleteCurrentProj").addEventListener("click", async () => {
    if (!state.project || !confirm(`Remover o episódio "${state.project.id}"?`)) return;
    try {
      await api(`/api/projects/${encodeURIComponent(state.project.id)}`, { method: "DELETE" });
      $("modalProject").classList.add("hidden");
      state.project = null;
      await refreshProjectList();
      if (state.projects.length) await openProject(state.projects[0].id);
      toast("Episódio removido.", "ok");
    } catch (err) { toast(err.message, "err"); }
  });

  // Uploads
  const dz = $("clipDropzone");
  dz.addEventListener("click", () => $("inputClips").click());
  $("inputClips").addEventListener("change", (e) => uploadClips(e.target.files));
  dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("dragover"); });
  dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
  dz.addEventListener("drop", (e) => { e.preventDefault(); dz.classList.remove("dragover"); uploadClips(e.dataTransfer.files); });

  $("btnUploadNarration").addEventListener("click", () => $("inputNarration").click());
  $("inputNarration").addEventListener("change", (e) => uploadAudio("narracao", e.target.files[0]));
  $("btnUploadMusic").addEventListener("click", () => $("inputMusic").click());
  $("inputMusic").addEventListener("change", (e) => uploadAudio("trilha", e.target.files[0]));
  $("btnUploadSfx").addEventListener("click", () => $("inputSfx").click());
  $("inputSfx").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f || !state.project) return;
    const fd = new FormData(); fd.append("file", f);
    try {
      const proj = await api(`/api/projects/${encodeURIComponent(state.project.id)}/upload/sfx`, { method: "POST", body: fd });
      loadProjectState(proj);
      toast(`SFX "${f.name}" adicionado!`, "ok");
    } catch (err) { toast(err.message, "err"); }
  });

  // Script & Transcription
  $("btnSaveScript").addEventListener("click", async () => {
    if (!state.project) return;
    state.project.script = $("scriptEditor").value;
    await api(`/api/projects/${encodeURIComponent(state.project.id)}/script`, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ script: state.project.script }),
    });
    toast("Roteiro salvo!", "ok");
  });

  const runTrans = async (method, srt_content = "") => {
    if (!state.project) return;
    await api(`/api/projects/${encodeURIComponent(state.project.id)}/script`, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ script: $("scriptEditor").value }),
    });
    toast(method === "whisper" ? "Transcrevendo com Whisper (pode levar alguns segundos)..." : "Sincronizando palavras...", "info");
    try {
      const res = await api(`/api/projects/${encodeURIComponent(state.project.id)}/transcribe`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ method, model_size: $("whisperModel").value, language: $("whisperLang").value, srt_content }),
      });
      state.project = res.project;
      renderScriptPane();
      timeline.render();
      toast(`${res.word_count} palavras sincronizadas (${res.method})!`, "ok");
      if (res.warning) toast(res.warning, "info");
    } catch (err) { toast(err.message, "err"); }
  };

  $("btnTranscribeWhisper").addEventListener("click", () => runTrans("whisper"));
  $("btnEstimateWords").addEventListener("click", () => runTrans("estimate"));
  $("btnToggleSrtImport").addEventListener("click", () => $("srtImportBox").classList.toggle("hidden"));
  $("btnApplySrt").addEventListener("click", () => runTrans("srt", $("srtInput").value));

  // AI Sync Engine
  $("optTargetSec").addEventListener("input", updateAiLabels);
  $("optDefaultZoom").addEventListener("input", updateAiLabels);
  $("btnRunSmartSync").addEventListener("click", async () => {
    if (!state.project) return;
    const btn = $("btnRunSmartSync");
    btn.disabled = true;
    try {
      const res = await api(`/api/projects/${encodeURIComponent(state.project.id)}/smart-sync`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode: state.syncMode,
          options: {
            target_scene_sec: Number($("optTargetSec").value),
            default_zoom: Number($("optDefaultZoom").value),
            allow_reuse: $("optAllowReuse").checked,
            auto_camera: $("optAutoCamera").checked,
            auto_transitions: $("optAutoTransitions").checked,
            auto_sfx: $("optAutoSfx").checked,
            auto_badges: $("optAutoBadges").checked,
            auto_color: $("optAutoColor").checked,
            snap_beats: $("optSnapBeats").checked,
          },
        }),
      });
      state.undoStack.push(structuredClone(state.project.scenes || []));
      state.project = res.project;
      state.selectedSceneIdx = 0;
      renderAll();
      syncPreviewFrame(state.currentTime, true);
      const d = res.sync_result.diagnostics;
      toast(`Sincronizado! ${d.scene_count} cenas · Score ${d.score}/100 (${d.grade})`, "ok");
    } catch (err) { toast(err.message, "err"); }
    finally { btn.disabled = false; }
  });

  // Style & Audio Config
  const updateCfg = (patch, reRenderMonitor = true) => {
    if (!state.project) return;
    Object.assign(state.project.config, patch);
    if (patch.cor_destaque) applyAccentColor(patch.cor_destaque);
    if (reRenderMonitor) renderMonitorStage();
    syncPreviewFrame(state.currentTime, false);
    timeline.renderDucking(timeline.canvasEl.offsetWidth || 800, state.project.total_duration || 10);
    scheduleSaveConfig();
  };

  document.querySelectorAll("#formatGrid .fmt-btn").forEach((b) => {
    b.addEventListener("click", () => {
      document.querySelectorAll("#formatGrid .fmt-btn").forEach((x) => x.classList.toggle("active", x === b));
      updateCfg({ formato: b.dataset.fmt });
    });
  });
  document.querySelectorAll("#subStyleGrid .substyle-card").forEach((b) => {
    b.addEventListener("click", () => {
      document.querySelectorAll("#subStyleGrid .substyle-card").forEach((x) => x.classList.toggle("active", x === b));
      updateCfg({ estilo_legenda: b.dataset.substyle }, false);
    });
  });
  $("cfgAccentColor").addEventListener("input", (e) => updateCfg({ cor_destaque: e.target.value }, false));
  document.querySelectorAll(".swatch").forEach((s) => {
    s.addEventListener("click", () => {
      $("cfgAccentColor").value = s.dataset.col;
      updateCfg({ cor_destaque: s.dataset.col }, false);
    });
  });
  $("cfgColorGrade").addEventListener("change", (e) => updateCfg({ color_grade: e.target.value }, false));
  $("cfgSubHeight").addEventListener("input", (e) => {
    const v = Number(e.target.value);
    $("lblSubHeight").textContent = `${Math.round(v * 100)}%`;
    updateCfg({ altura_legenda: v }, false);
  });
  $("cfgProgressBar").addEventListener("change", (e) => updateCfg({ barra_progresso: e.target.checked }));
  $("cfgVignette").addEventListener("change", (e) => updateCfg({ vinheta: e.target.checked }));
  $("cfgTitle").addEventListener("input", (e) => updateCfg({ titulo: e.target.value }, false));
  $("cfgSubtitle").addEventListener("input", (e) => updateCfg({ subtitulo: e.target.value }, false));
  $("cfgOutro").addEventListener("input", (e) => {
    const val = e.target.value;
    const vDur = state.project.voice_duration || 0;
    state.project.total_duration = vDur + (val.trim() ? Number(state.project.config.segundos_finais || 3.5) : 0);
    $("tcTotal").textContent = formatTime(state.project.total_duration);
    updateCfg({ chamada_final: val }, false);
    timeline.render();
  });
  $("cfgOutroSec").addEventListener("change", (e) => {
    const v = Number(e.target.value || 3.5);
    const vDur = state.project.voice_duration || 0;
    state.project.total_duration = vDur + (state.project.config.chamada_final?.trim() ? v : 0);
    $("tcTotal").textContent = formatTime(state.project.total_duration);
    updateCfg({ segundos_finais: v }, false);
    timeline.render();
  });
  $("cfgMusicMood").addEventListener("change", (e) => updateCfg({ music_mood: e.target.value }, false));
  $("cfgMusicVol").addEventListener("input", (e) => {
    const v = Number(e.target.value);
    $("lblMusicVol").textContent = `${Math.round(v * 100)}%`;
    updateCfg({ volume_trilha: v }, false);
  });
  $("cfgDuck").addEventListener("input", (e) => {
    const v = Number(e.target.value);
    $("lblDuck").textContent = `${Math.round(v * 100)}%`;
    updateCfg({ duck_strength: v }, false);
  });
  $("cfgSfxVol").addEventListener("input", (e) => {
    const v = Number(e.target.value);
    $("lblSfxVol").textContent = `${Math.round(v * 100)}%`;
    updateCfg({ volume_sfx: v }, false);
  });

  // Monitor controls
  $("btnSafeZone").addEventListener("click", (e) => {
    state.safeZone = !state.safeZone;
    $("safeZoneOverlay").classList.toggle("hidden", !state.safeZone);
    e.currentTarget.classList.toggle("active", state.safeZone);
  });
  $("btnMute").addEventListener("click", (e) => {
    state.muted = !state.muted;
    audioEl.muted = state.muted;
    e.currentTarget.textContent = state.muted ? "Mudo" : "Som";
  });
  $("playbackRate").addEventListener("change", (e) => {
    state.playbackRate = Number(e.target.value);
    audioEl.playbackRate = state.playbackRate;
  });

  // Transport
  $("btnPlayPause").addEventListener("click", togglePlayback);
  $("btnJumpStart").addEventListener("click", () => seekTo(0));
  $("btnLoop").addEventListener("click", (e) => {
    state.loop = !state.loop;
    e.currentTarget.classList.toggle("active", state.loop);
  });
  $("btnPrevScene").addEventListener("click", () => {
    const idx = Math.max(0, findSceneIndexAt(state.currentTime - 0.1) - 1);
    selectScene(idx);
    seekTo(Number(state.project?.scenes?.[idx]?.inicio_na_narracao || 0));
  });
  $("btnNextScene").addEventListener("click", () => {
    const maxI = (state.project?.scenes?.length || 1) - 1;
    const idx = Math.min(maxI, findSceneIndexAt(state.currentTime) + 1);
    selectScene(idx);
    seekTo(Number(state.project?.scenes?.[idx]?.inicio_na_narracao || 0));
  });

  // Timeline toolbar
  $("btnUndo").addEventListener("click", undo);
  $("btnRedo").addEventListener("click", redo);
  $("btnAddScene").addEventListener("click", addSceneAtPlayhead);
  $("btnSplitScene").addEventListener("click", splitSceneAtPlayhead);
  $("btnDeleteScene").addEventListener("click", deleteSelectedScene);
  $("chkSnapPauses").addEventListener("change", (e) => { timeline.snapPauses = e.target.checked; });
  $("tlZoom").addEventListener("input", (e) => timeline.setZoom(Number(e.target.value)));
  $("btnZoomOut").addEventListener("click", () => { const z = Math.max(24, timeline.pxPerSec - 16); $("tlZoom").value = z; timeline.setZoom(z); });
  $("btnZoomIn").addEventListener("click", () => { const z = Math.min(200, timeline.pxPerSec + 16); $("tlZoom").value = z; timeline.setZoom(z); });
  $("btnZoomFit").addEventListener("click", () => { $("tlZoom").value = timeline.fitToView(); });

  // Export
  $("btnDraft").addEventListener("click", () => startRender("rascunho"));
  $("btnExport").addEventListener("click", () => startRender("alta"));
  $("btnCancelRender").addEventListener("click", async () => {
    if (state.renderJobId) {
      await api(`/api/render/${state.renderJobId}/cancel`, { method: "POST" });
    }
  });

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select") return;
    if (e.code === "Space") { e.preventDefault(); togglePlayback(); }
    else if (e.code === "ArrowLeft") { e.preventDefault(); seekTo(state.currentTime - (e.shiftKey ? 0.1 : 0.5)); }
    else if (e.code === "ArrowRight") { e.preventDefault(); seekTo(state.currentTime + (e.shiftKey ? 0.1 : 0.5)); }
    else if (e.code === "Home") { e.preventDefault(); seekTo(0); }
    else if (e.key.toLowerCase() === "s" && !e.ctrlKey && !e.metaKey) { splitSceneAtPlayhead(); }
    else if (e.key === "Delete") { deleteSelectedScene(); }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undo(); }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") { e.preventDefault(); redo(); }
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); saveScenesNow(); toast("Projeto salvo!", "ok"); }
    else if (e.key === "?") { $("modalShortcuts").classList.toggle("hidden"); }
  });

  window.addEventListener("resize", () => timeline.render());
}

init();
