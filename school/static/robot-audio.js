// Голос Айгуль: воспроизведение через Web Audio и рот строго по самому звуку.
// Кадры рта (по 20 мс) — громкость звука; если сервер их не прислал (MP3 от edge-tts),
// браузер считает их сам из декодированного аудио. Позиция берётся из часов AudioContext,
// поэтому губы идут точно в такт голосу. Форма рта — по буквам текущего слова (границы слов).
const MOUTH_SHAPE = {};
"аәa".split("").forEach(c => MOUTH_SHAPE[c] = [0.85, 0]);
"оөo".split("").forEach(c => MOUTH_SHAPE[c] = [0.3, 0.8]);
"уұүюu".split("").forEach(c => MOUTH_SHAPE[c] = [0.15, 1]);
"иіыйеэeiy".split("").forEach(c => MOUTH_SHAPE[c] = [1, 0]);
"я".split("").forEach(c => MOUTH_SHAPE[c] = [0.8, 0]);

let ROBOT_AC = null;
function robotAudioContext() {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return null;
  ROBOT_AC = ROBOT_AC || new AC();
  return ROBOT_AC;
}
function unlockRobotAudio() { const ctx = robotAudioContext(); if (ctx && ctx.state === "suspended") ctx.resume(); }

function base64Buffer(b64) {
  const bin = atob(b64), bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes.buffer;
}

// Та же нормировка, что в school/voice.py (mouth_frames): 75-й перцентиль слышимых кадров = 1.
function mouthFramesFromBuffer(buffer, interval) {
  const data = buffer.getChannelData(0), step = Math.max(1, Math.round(buffer.sampleRate * interval)), levels = [];
  for (let i = 0; i < data.length; i += step) {
    let sum = 0; const end = Math.min(data.length, i + step);
    for (let j = i; j < end; j++) sum += data[j] * data[j];
    levels.push(Math.sqrt(sum / (end - i)) * 32768);
  }
  const audible = levels.filter(v => v >= 24).sort((a, b) => a - b);
  if (!audible.length) return levels.map(() => 0);
  const reference = audible[Math.round(0.75 * (audible.length - 1))];
  const floor = Math.max(24, reference * 0.08), scale = Math.max(1, reference - floor);
  return levels.map(v => Math.min(1, Math.max(0, (v - floor) / scale)) ** 0.55);
}

function playRobotAudio(clip, onStart, onFinish, onFailure, onBlocked) {
  const ctx = robotAudioContext();
  const interval = clip.interval || 0.02, words = clip.words || [];
  let frames = clip.frames || null, stopped = false, started = false, source = null, t0 = 0, buffer = null;

  const now = () => ctx.currentTime - t0 - (ctx.outputLatency || ctx.baseLatency || 0);
  const handle = {
    stop() { stopped = true; try { source && source.stop(); } catch (e) {} },
    start() {
      if (stopped || started || !buffer) return;
      started = true;
      source = ctx.createBufferSource(); source.buffer = buffer; source.connect(ctx.destination);
      source.onended = () => { if (!stopped) onFinish(); };
      t0 = ctx.currentTime + 0.03; source.start(t0); onStart();
    },
    mouthLevel() {
      if (!started || !frames) return 0;
      const t = now(); if (t < 0) return 0;
      const index = t / interval, i = Math.floor(index);
      const a = frames[i] || 0, b = frames[i + 1] || 0;
      return a + (b - a) * (index - i);
    },
    mouthShape() {
      if (!started || !words.length) return [0.5, 0];
      const t = now(), w = words.find(w => t >= w.t && t <= w.t + w.d);
      if (!w || !w.w) return [0.5, 0];
      const letters = w.w.toLowerCase().replace(/[^a-zа-яёәғқңөұүһі]/g, "");
      const ch = letters[Math.min(letters.length - 1, Math.floor((t - w.t) / Math.max(w.d, 0.01) * letters.length))];
      return MOUTH_SHAPE[ch] || [0.5, 0];
    }
  };
  if (!ctx) { onFailure(); return handle; }
  ctx.decodeAudioData(base64Buffer(clip.mp3 || clip.wav)).then(decoded => {
    if (stopped) return;
    buffer = decoded;
    if (!frames) frames = mouthFramesFromBuffer(decoded, interval);
    if (ctx.state === "running") return handle.start();
    // Без жеста пользователя браузер может не дать звук — ждём немного, иначе просим нажать ▶.
    const timer = setTimeout(() => { if (!started && !stopped) onBlocked(handle); }, 600);
    ctx.resume().then(() => { if (ctx.state === "running") { clearTimeout(timer); handle.start(); } }).catch(() => {});
  }).catch(() => { if (!stopped) onFailure(); });
  return handle;
}
