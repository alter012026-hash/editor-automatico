// Preview instantâneo dos efeitos sonoros sintetizados via Web Audio API
let audioCtx = null;

function getCtx() {
  if (!audioCtx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    audioCtx = new AC();
  }
  if (audioCtx.state === "suspended") {
    audioCtx.resume().catch(() => {});
  }
  return audioCtx;
}

export function previewSfx(name, customUrl = null) {
  const key = (name || "").trim().toLowerCase();
  if (!key || key === "nenhum") return;
  if (customUrl) {
    const a = new Audio(customUrl);
    a.volume = 0.7;
    a.play().catch(() => {});
    return;
  }
  const ctx = getCtx();
  if (!ctx) return;
  const now = ctx.currentTime;

  if (key === "impacto") {
    const osc = ctx.createOscillator();
    const g = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(110, now);
    osc.frequency.exponentialRampToValueAtTime(32, now + 0.6);
    g.gain.setValueAtTime(0.55, now);
    g.gain.exponentialRampToValueAtTime(0.001, now + 0.85);
    osc.connect(g).connect(ctx.destination);
    osc.start(now); osc.stop(now + 0.9);
    return;
  }

  if (key === "whoosh" || key === "vento") {
    const dur = key === "vento" ? 1.4 : 0.55;
    const buf = ctx.createBuffer(1, Math.floor(ctx.sampleRate * dur), ctx.sampleRate);
    const data = buf.getChannelData(0);
    for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1;
    const src = ctx.createBufferSource();
    src.buffer = buf;
    const filter = ctx.createBiquadFilter();
    filter.type = "bandpass";
    filter.frequency.setValueAtTime(key === "vento" ? 280 : 220, now);
    filter.frequency.exponentialRampToValueAtTime(key === "vento" ? 560 : 1800, now + dur * 0.5);
    filter.frequency.exponentialRampToValueAtTime(220, now + dur);
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.001, now);
    g.gain.linearRampToValueAtTime(0.32, now + dur * 0.45);
    g.gain.exponentialRampToValueAtTime(0.001, now + dur);
    src.connect(filter).connect(g).connect(ctx.destination);
    src.start(now); src.stop(now + dur + 0.05);
    return;
  }

  if (key === "riser") {
    const osc = ctx.createOscillator();
    const g = ctx.createGain();
    osc.type = "sawtooth";
    osc.frequency.setValueAtTime(75, now);
    osc.frequency.exponentialRampToValueAtTime(520, now + 1.1);
    const filter = ctx.createBiquadFilter();
    filter.type = "lowpass";
    filter.frequency.setValueAtTime(300, now);
    filter.frequency.exponentialRampToValueAtTime(2200, now + 1.1);
    g.gain.setValueAtTime(0.001, now);
    g.gain.linearRampToValueAtTime(0.22, now + 1.02);
    g.gain.exponentialRampToValueAtTime(0.001, now + 1.18);
    osc.connect(filter).connect(g).connect(ctx.destination);
    osc.start(now); osc.stop(now + 1.2);
    return;
  }

  if (key === "pulso") {
    [0, 0.24].forEach((offset, i) => {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.frequency.setValueAtTime(i === 0 ? 64 : 52, now + offset);
      osc.frequency.exponentialRampToValueAtTime(34, now + offset + 0.16);
      g.gain.setValueAtTime(i === 0 ? 0.5 : 0.36, now + offset);
      g.gain.exponentialRampToValueAtTime(0.001, now + offset + 0.2);
      osc.connect(g).connect(ctx.destination);
      osc.start(now + offset); osc.stop(now + offset + 0.22);
    });
    return;
  }

  if (key === "flash") {
    const osc = ctx.createOscillator();
    const g = ctx.createGain();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(1180, now);
    osc.frequency.exponentialRampToValueAtTime(520, now + 0.35);
    g.gain.setValueAtTime(0.25, now);
    g.gain.exponentialRampToValueAtTime(0.001, now + 0.4);
    osc.connect(g).connect(ctx.destination);
    osc.start(now); osc.stop(now + 0.42);
    return;
  }

  if (key === "grave") {
    const osc = ctx.createOscillator();
    const g = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(98, now);
    osc.frequency.exponentialRampToValueAtTime(28, now + 1.0);
    g.gain.setValueAtTime(0.55, now);
    g.gain.exponentialRampToValueAtTime(0.001, now + 1.15);
    osc.connect(g).connect(ctx.destination);
    osc.start(now); osc.stop(now + 1.2);
  }
}
