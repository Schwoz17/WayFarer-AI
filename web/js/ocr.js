// OCR post-processing (pure, unit-tested): DB text-box extraction and CTC decoding.

// DB post-processing, axis-aligned (signs and door plates are mostly upright):
// threshold the probability map, find connected regions, score them, grow them (unclip).
export function dbBoxes(prob, w, h, { thresh = 0.3, boxThresh = 0.55, unclip = 1.6, minSize = 3 } = {}) {
  const seen = new Uint8Array(w * h), boxes = [], stack = [];
  for (let start = 0; start < w * h; start++) {
    if (seen[start] || prob[start] < thresh) continue;
    let x0 = w, y0 = h, x1 = 0, y1 = 0, sum = 0, n = 0;
    stack.push(start); seen[start] = 1;
    while (stack.length) {
      const p = stack.pop(), x = p % w, y = (p / w) | 0;
      sum += prob[p]; n++;
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
      const nb = [p - 1, p + 1, p - w, p + w];
      for (let k = 0; k < 4; k++) {
        const q = nb[k];
        if (q < 0 || q >= w * h || seen[q] || prob[q] < thresh) continue;
        if ((k === 0 && x === 0) || (k === 1 && x === w - 1)) continue;
        seen[q] = 1; stack.push(q);
      }
    }
    const bw = x1 - x0 + 1, bh = y1 - y0 + 1;
    if (Math.min(bw, bh) < minSize || sum / n < boxThresh) continue;
    const d = (bw * bh * unclip) / (2 * (bw + bh));          // DB unclip distance
    boxes.push({ box: [Math.max(0, x0 - d), Math.max(0, y0 - d), Math.min(w, x1 + 1 + d), Math.min(h, y1 + 1 + d)], score: sum / n });
  }
  return boxes.sort((a, b) => (b.box[2] - b.box[0]) * (b.box[3] - b.box[1]) - (a.box[2] - a.box[0]) * (a.box[3] - a.box[1]));
}

// CTC greedy decode. logits: [T, C] (row-major), class 0 = blank, class i = dict[i-1].
export function ctcDecode(logits, T, C, dict) {
  let text = "", confSum = 0, nChars = 0, prev = -1;
  for (let t = 0; t < T; t++) {
    let best = 0, bv = -Infinity;
    for (let c = 0; c < C; c++) { const v = logits[t * C + c]; if (v > bv) { bv = v; best = c; } }
    if (best !== 0 && best !== prev) {
      // probability of the winning class (the model outputs softmax already; if not, approximate)
      let p = bv;
      if (bv > 1 || bv < 0) { let s = 0; for (let c = 0; c < C; c++) s += Math.exp(logits[t * C + c] - bv); p = 1 / s; }
      text += dict[best - 1] ?? ""; confSum += p; nChars++;
    }
    prev = best;
  }
  return { text, conf: nChars ? confSum / nChars : 0 };
}
