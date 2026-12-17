// Рот робота на фронтальном портрете (speak.webp — открытый рот, speak-closed.webp — закрытый).
// Как настоящая челюсть: строки над щелью рта сдвигаются вниз, под щелью — вверх, щель
// сужается до нуля. Кожа вокруг продлевается, поэтому губы остаются ровными и не двоятся.
// Мягкая эллиптическая маска строго по центру рта — без перекосов по краям.
function robotMouth(image, openSource, closedSource) {
  const canvas = document.createElement("canvas");
  canvas.className = "robot-image";
  canvas.hidden = true;
  canvas.setAttribute("aria-hidden", "true");
  image.after(canvas);
  const context = canvas.getContext("2d");

  // Геометрия рта на портрете 435×443 (найдена по разнице кадров «открыт/закрыт»).
  const CX = 236, CY = 137, RX = 24, RY = 17, GAP = 7;
  const W = RX * 2, H = RY * 2, X0 = CX - RX, Y0 = CY - RY, MID = 14;   // MID — строка щели рта

  const load = src => new Promise(resolve => { const img = new Image(); img.onload = () => resolve(img); img.onerror = () => resolve(null); img.src = src; });
  let open = null, closed = null;
  const ready = Promise.all([load(openSource), load(closedSource || openSource)]).then(([o, c]) => { open = o; closed = c || o; });

  const patch = document.createElement("canvas"); patch.width = W; patch.height = H;
  const pctx = patch.getContext("2d");
  const mask = document.createElement("canvas"); mask.width = W; mask.height = H;
  (() => {                                       // эллипс: внутри непрозрачный, к краю мягко исчезает
    const m = mask.getContext("2d");
    m.translate(W / 2, H / 2); m.scale(1, (H - 6) / (W - 10));
    const g = m.createRadialGradient(0, 0, 0, 0, 0, (W - 10) / 2);
    g.addColorStop(0, "rgba(0,0,0,1)"); g.addColorStop(0.72, "rgba(0,0,0,1)"); g.addColorStop(1, "rgba(0,0,0,0)");
    m.fillStyle = g; m.beginPath(); m.arc(0, 0, (W - 10) / 2, 0, Math.PI * 2); m.fill();
  })();

  let previous = "";
  function render(level, shape) {
    if (!context || !open || !closed) return false;
    const L = Math.max(0, Math.min(1, level || 0));
    const wide = shape ? shape[0] : 0.5, round = shape ? shape[1] : 0;
    const key = Math.round(L * 60) + ":" + Math.round(wide * 10) + ":" + Math.round(round * 10);
    canvas.hidden = false;
    if (key === previous) return true;
    previous = key;
    if (canvas.width !== closed.naturalWidth) { canvas.width = closed.naturalWidth; canvas.height = closed.naturalHeight; }
    context.globalAlpha = 1;
    context.drawImage(closed, 0, 0);
    const alpha = Math.min(1, Math.max(0, (L - 0.03) / 0.25)), a = alpha * alpha * (3 - 2 * alpha);
    if (a <= 0) return true;
    // ширина рта: «о/у» уже, «а/и/е» шире — симметрично относительно центра
    const sx = 1 + 0.05 * (wide - 0.5) - 0.12 * round * L, dw = W * sx, dx = (W - dw) / 2;
    const k = (1 - L) * GAP;
    pctx.globalCompositeOperation = "source-over";
    pctx.clearRect(0, 0, W, H);
    for (let y = 0; y < H; y++) {
      const sy = Math.min(H - 1, Math.max(0, y < MID ? y - k : y + k));
      pctx.drawImage(open, X0, Y0 + sy, W, 1, dx, y, dw, 1);
    }
    if (dx > 0) {                                  // поля по бокам при сужении — кожей закрытого кадра
      pctx.globalCompositeOperation = "destination-over";
      pctx.drawImage(closed, X0, Y0, W, H, 0, 0, W, H);
    }
    pctx.globalCompositeOperation = "destination-in";
    pctx.drawImage(mask, 0, 0);
    context.globalAlpha = a;
    context.drawImage(patch, X0, Y0);
    context.globalAlpha = 1;
    return true;
  }

  return {render, hide() { canvas.hidden = true; previous = ""; }, canvas, ready};
}
