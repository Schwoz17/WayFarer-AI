// Alert policy and safety wording, ported from server/alerts.py. Pure logic.
// Priority: alerts (0) > navigation (1) > answers (2). Alerts interrupt speech.
import { CFG } from "./config.js";
import { LABELS, SIDES } from "./phrases.js";

export const PRIO = { alert: 0, guide: 1, answer: 2 };

export function phrase(ev, lang = "en") {
  lang = LABELS[lang] ? lang : "en";
  const labels = LABELS[lang], sides = SIDES[lang];
  const label = labels[ev.kind] || labels._;
  const s = ev.side || "centre";
  const side = sides[s] || sides.centre;
  if (ev.approaching) return `${label} ${sides.approaching}${s === "centre" ? " " : ", "}${side}`;
  return s === "centre" ? `${label} ${side}` : `${label}, ${side}`;
}

export class Cooldown {
  constructor(seconds = CFG.ALERT_COOLDOWN_S) { this.seconds = seconds; this.last = new Map(); }
  ready(key, now) { const t = this.last.get(key); return t === undefined || now - t >= this.seconds; }
  mark(key, now) {
    this.last.set(key, now);
    if (this.last.size > 256) for (const [k, v] of this.last) if (now - v > 60) this.last.delete(k);
  }
}

export class Stillness {
  constructor(afterS = CFG.STATIONARY_AFTER_S) { this.afterS = afterS; this.steps = null; this.changedAt = null; }
  update(steps, now) {
    if (steps == null) return;
    if (this.steps === null || steps !== this.steps) { this.steps = steps; this.changedAt = now; }
  }
  stationary(now) { return this.changedAt !== null && now - this.changedAt >= this.afterS; }
}

export const isMinor = (ev) => !ev.approaching;

// Fatigue control: per-object cooldown, mute static objects while standing still,
// at most `maxPerFrame` alerts per frame (most urgent first), escalation bypasses cooldown.
export class AlertPolicy {
  constructor(cooldownS = CFG.ALERT_COOLDOWN_S, maxPerFrame = 1) {
    this.cooldown = new Cooldown(cooldownS); this.maxPerFrame = maxPerFrame; this.lastUrgency = new Map();
  }
  escalated(ev) {
    const prev = this.lastUrgency.get(ev.key);
    return prev !== undefined && ((ev.urgency || 1) > prev[0] || (ev.approaching && !prev[1]));
  }
  filter(events, now, stationary = false) {
    const out = [];
    for (const ev of [...events].sort((a, b) => (b.urgency || 1) - (a.urgency || 1))) {
      if (stationary && isMinor(ev)) continue;
      const esc = this.escalated(ev);
      const kindKey = `kind:${ev.kind}:${ev.side}`;
      if (!esc && (!this.cooldown.ready(ev.key, now) || !this.cooldown.ready(kindKey, now))) continue;
      this.lastUrgency.set(ev.key, [ev.urgency || 1, !!ev.approaching]);
      this.cooldown.mark(ev.key, now); this.cooldown.mark(kindKey, now);
      out.push(ev);
      if (out.length >= this.maxPerFrame) break;
    }
    return out;
  }
}

// WayFarer never says a road is safe to cross.
const UNSAFE = /\b(it'?s|it is|you(?:'re| are)?|now|all)?\s*(?:totally |completely |perfectly )?(safe|clear|okay|ok|fine)\s+to\s+(cross|go across|walk across)\b[^.!?]*[.!?]?/gi;
const UNSAFE_FR = /(vous pouvez traverser|traversez maintenant|sans danger pour traverser)[^.!?]*[.!?]?/gi;
export const SAFE_REPLACEMENT = "I can't tell you when it is safe to cross. I only report what I see.";
export function sanitizeSpeech(text) {
  if (!text) return text;
  return text.replace(UNSAFE, SAFE_REPLACEMENT + " ").replace(UNSAFE_FR, SAFE_REPLACEMENT + " ").replace(/\s+/g, " ").trim();
}
