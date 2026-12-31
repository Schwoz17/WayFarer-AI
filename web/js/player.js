// Alert player: speech queue with priorities, panned tones, vibration.
// Alerts (prio 0) cut off any speech immediately; the latest navigation line wins;
// stale navigation lines are dropped. Ported from client/app.js.
import { PRIO, sanitizeSpeech } from "./alerts.js";

export class Player {
  constructor({ lang = "en", onSay = () => {} } = {}) {
    this.lang = lang; this.onSay = onSay;
    this.queue = []; this.speaking = null; this.ctx = null; this.muteTones = false;
    this.lastSpokenAt = 0; this.lastText = "";
    this.rateScale = 1;      // settings: talking speed
    this.vibrationOnly = false;   // settings: no speech or tones, buzz + text instead
    this.ownVoice = null;   // OwnVoice for languages phones have no voice for (Yoruba, Hausa, Igbo)
    this.source = null;
    this.synth = typeof speechSynthesis !== "undefined" ? speechSynthesis : null;
  }

  async unlock() {   // must run inside a tap
    try {
      this.ctx = new (window.AudioContext || window.webkitAudioContext)();
      await this.ctx.resume();
    } catch (e) { this.ctx = null; }
    if (this.synth) this.synth.getVoices();
  }

  voice(lang) {
    if (!this.synth) return null;
    return this.synth.getVoices().find((v) => v.lang && v.lang.toLowerCase().startsWith(lang.toLowerCase())) || null;
  }

  say(text, prio = PRIO.answer, { lang = this.lang, keep = false } = {}) {
    text = sanitizeSpeech(text);
    if (!text) return;
    const item = { text, prio, lang, keep, t: Date.now() };
    if (prio === PRIO.alert) {
      this.queue = this.queue.filter((q) => q.prio !== PRIO.alert);
      const cut = this.speaking;
      if (cut && cut.keep && !cut.retried) { cut.retried = true; this.queue.push(cut); }
      if (this.synth) this.synth.cancel();
      this.stopOwn();
      this.speaking = null;
      this.queue.unshift(item);
    } else {
      if (prio === PRIO.guide) this.queue = this.queue.filter((q) => q.prio !== PRIO.guide || q.keep);
      this.queue.push(item);
      this.queue.sort((a, b) => a.prio - b.prio || a.t - b.t);
    }
    this.pump();
  }

  pump() {
    if (this.speaking) return;
    const now = Date.now();
    this.queue = this.queue.filter((q) => q.prio !== PRIO.guide || now - q.t < (q.keep ? 20000 : 6000));
    const item = this.queue.shift();
    if (!item) return;
    this.speaking = item; this.lastSpokenAt = now;
    if (item.prio !== PRIO.alert || !this.lastText) this.lastText = item.text;
    this.onSay(item);
    if (this.vibrationOnly) {       // text on screen + a buzz; alerts already buzz with their own pattern
      if (item.prio !== PRIO.alert) { try { navigator.vibrate && navigator.vibrate(item.prio === PRIO.guide ? [40] : [20, 40, 20]); } catch (e) {} }
      setTimeout(() => this.done(item), 700); return;
    }
    if (this.ownVoice && this.ownVoice.ready && item.lang === this.ownVoice.lang) { this.playOwn(item); return; }
    if (!this.synth) { setTimeout(() => this.done(item), 300); return; }
    const u = new SpeechSynthesisUtterance(item.text);
    u.lang = item.lang;
    const v = this.voice(item.lang); if (v) u.voice = v;
    u.rate = (item.prio === PRIO.alert ? 1.25 : 1.1) * this.rateScale;
    u.onend = u.onerror = () => this.done(item);
    // Chrome on Android sometimes drops a speak() straight after cancel(): small delay.
    setTimeout(() => this.synth.speak(u), item.prio === PRIO.alert ? 40 : 0);
    setTimeout(() => this.done(item), 1500 + item.text.length * 120);   // safety net if onend never fires
  }

  async playOwn(item) {
    try {
      const audio = await this.ownVoice.synth(item.text);
      if (this.speaking !== item || !this.ctx) { if (!this.ctx) this.done(item); return; }
      const buf = this.ctx.createBuffer(1, audio.length, this.ownVoice.sampleRate);
      buf.copyToChannel(audio, 0);
      const src = this.ctx.createBufferSource();
      src.buffer = buf; src.playbackRate.value = (item.prio === PRIO.alert ? 1.12 : 1.0) * Math.min(1.3, this.rateScale);
      src.connect(this.ctx.destination);
      src.onended = () => { if (this.source === src) this.source = null; this.done(item); };
      this.source = src; src.start();
    } catch (e) { this.done(item); }
  }

  stopOwn() { if (this.source) { try { this.source.onended = null; this.source.stop(); } catch (_) {} this.source = null; } }

  done(item) {
    if (this.speaking === item) { this.speaking = null; this.lastSpokenAt = Date.now(); setTimeout(() => this.pump(), 30); }
  }

  // Panned tone: pitch = urgency, left/right ear = side. Double beep when urgent.
  tone(side = "centre", urgency = 2) {
    if (this.muteTones || !this.ctx) return;
    const ctx = this.ctx, t0 = ctx.currentTime;
    const freq = urgency >= 3 ? 1046 : urgency === 2 ? 784 : 587;
    const beeps = urgency >= 3 ? [[0, 0.09], [0.13, 0.09]] : [[0, 0.14]];
    for (const [start, len] of beeps) {
      const osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.type = "square"; osc.frequency.value = freq;
      gain.gain.setValueAtTime(0.0001, t0 + start);
      gain.gain.exponentialRampToValueAtTime(0.5, t0 + start + 0.01);
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + start + len);
      osc.connect(gain);
      let out = gain;
      if (ctx.createStereoPanner) {
        const pan = ctx.createStereoPanner();
        pan.pan.value = side === "left" ? -1 : side === "right" ? 1 : 0;
        gain.connect(pan); out = pan;
      }
      out.connect(ctx.destination);
      osc.start(t0 + start); osc.stop(t0 + start + len + 0.02);
    }
  }

  // Short blip for the "find" guide: pitch and ear say where the target is.
  blip(freq = 900, pan = 0) {
    if (!this.ctx) return;
    const ctx = this.ctx, o = ctx.createOscillator(), g = ctx.createGain(), t0 = ctx.currentTime;
    o.type = "sine"; o.frequency.value = freq;
    g.gain.setValueAtTime(0.0001, t0); g.gain.exponentialRampToValueAtTime(0.35, t0 + 0.008); g.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.05);
    o.connect(g);
    let out = g;
    if (ctx.createStereoPanner) { const p = ctx.createStereoPanner(); p.pan.value = pan; g.connect(p); out = p; }
    out.connect(ctx.destination); o.start(t0); o.stop(t0 + 0.06);
  }

  // Soft low tick: "still watching", so silence is never ambiguous.
  tick() {
    if (this.muteTones || !this.ctx) return;
    const ctx = this.ctx, o = ctx.createOscillator(), g = ctx.createGain(), t0 = ctx.currentTime;
    o.frequency.value = 220; g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(0.12, t0 + 0.01); g.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.06);
    o.connect(g); g.connect(ctx.destination); o.start(t0); o.stop(t0 + 0.08);
  }

  // Vibration by side and urgency (felt through a chest mount or pocket).
  vibrate(side = "centre", urgency = 2) {
    const pat = urgency >= 3 ? [250, 80, 250] : side === "left" ? [60, 60, 60] : side === "right" ? [180] : [120];
    try { navigator.vibrate && navigator.vibrate(pat); } catch (e) {}
  }
}
