// Indoor navigator, ported from server/navigator.py (rules only; no language model on the phone).
// Goal chain (floor -> room, or a place), door-number trend, wrong-way and wrong-floor detection,
// signs with room ranges, and a silence guard: never silent > 5 s while navigating.
// Safety: a direction is given only when a sign, a door-number trend or stairs support it;
// otherwise it asks the person to stop and turn slowly. It never guesses.
import { t } from "./phrases.js";
import { stripArrows } from "./signs.js";

export const NAV_CFG = { SILENCE_MAX_S: 5, REPEAT_MIN_S: 6, UNSURE_AFTER_S: 15, ARRIVE_M: 2.0 };
export const ARRIVE_VIBRATE = [120, 60, 120, 60, 400];

export function roomNumber(label) { const d = String(label ?? "").match(/\d+/g); return d ? parseInt(d.join(""), 10) : null; }
export function floorOfRoom(label) {
  const n = roomNumber(label); if (n == null) return null;
  const digits = (String(label).match(/\d+/g) || []).join("");
  return digits.length < 3 || digits.startsWith("0") ? null : Math.floor(n / 100);
}
export function sameRoom(a, b) { if (!a || !b) return false; const f = (x) => String(x).toUpperCase().replace(/[\s.\-]/g, ""); return f(a) === f(b); }
export function numberTrend(nums) {
  const d = nums.filter((n, i) => i === 0 || n !== nums[i - 1]);
  if (d.length < 2) return 0;
  let up = 0, down = 0; for (let i = 1; i < d.length; i++) d[i] > d[i - 1] ? up++ : down++;
  return up > down ? 1 : down > up ? -1 : 0;
}
// Doors with the target's odd/even parity are usually on the same side of the corridor.
export function paritySide(doors, target) {
  const sides = doors.filter(([n, s]) => n % 2 === target % 2 && (s === "left" || s === "right")).map(([, s]) => s);
  return sides.length >= 2 && new Set(sides.slice(-3)).size === 1 ? sides[sides.length - 1] : null;
}

export class Navigator {
  constructor(lang = "en") { this.lang = lang; this.currentFloor = null; this.active = false; this.arrived = false; this.goal = {}; this.reset(0); }
  reset(now) {
    this.lastInstruction = ""; this.lastDirection = false; this.lastSpokenT = now; this.lastProgressT = now; this.lastUnsureT = now;
    this.spoken = new Map(); this.seenRooms = []; this.floorChangeT = -1e9;
  }
  w(key, vars = {}) { return t(key, this.lang, vars); }
  side(s) { return this.w(`pos_${s || "centre"}`); }
  dist(m) { return m == null ? "" : m <= 1.2 ? this.w("very_close") : this.w("about_m", { m: Math.round(m) }); }
  place(p) { return this.w(`place_${p}`); }

  say(text, now, { direction = false, key = null, landmark = null, vibrate = null, progress = true } = {}) {
    this.lastInstruction = text; this.lastDirection = direction; this.lastSpokenT = now;
    if (key) this.spoken.set(key, now);
    if (progress) this.lastProgressT = now;
    return { say: text, landmark, vibrate };
  }
  fresh(key, now, every = NAV_CFG.REPEAT_MIN_S) { return now - (this.spoken.get(key) ?? -1e9) >= every; }
  noteSpoken(now) { this.lastSpokenT = Math.max(this.lastSpokenT, now); }

  start({ room = null, floor = null, place = null }, now) {
    if (room && floor == null) floor = floorOfRoom(room);
    this.goal = { room, floor, place }; this.active = true; this.arrived = false; this.reset(now);
    let lines;
    if (room) {
      lines = [this.w("nav_start_room", { room })];
      if (floor != null && floor !== this.currentFloor) { lines.push(this.w("nav_floor_hint", { room, floor })); this.spoken.set("need_floor", now); }
    } else if (floor != null) lines = [this.w("nav_start_floor", { floor })];
    else lines = [this.w("nav_start_place", { place: this.place(place) })];
    return [this.say(lines.join(" "), now)];
  }
  stop() { this.active = false; }
  needsFloorChange() { return this.goal.floor != null && this.currentFloor != null && this.currentFloor !== this.goal.floor; }

  update(obs, now) {
    if (!this.active) return [];
    const out = [], g = this.goal, target = roomNumber(g.room);
    for (const d of obs.doors || []) {
      const n = roomNumber(d.label);
      if (n != null) { this.seenRooms.push([now, n, d.side, floorOfRoom(d.label)]); if (this.seenRooms.length > 12) this.seenRooms.shift(); }
    }
    this.inferFloor(now, out);

    // 1. The target door itself.
    if (g.room) {
      for (const d of obs.doors || []) {
        if (!sameRoom(d.label, g.room)) continue;
        if ((d.approx_m ?? 99) <= NAV_CFG.ARRIVE_M) {
          this.active = false; this.arrived = true;
          out.push(this.say(this.w("arrived_room", { room: g.room, side: this.side(d.side) }), now,
            { landmark: { kind: "door", label: `room ${g.room}`, side: d.side }, vibrate: ARRIVE_VIBRATE }));
          return out;
        }
        if (this.fresh(`target:${g.room}`, now, 4))
          out.push(this.say(this.w("door_target", { room: g.room, side: this.side(d.side), dist: this.dist(d.approx_m) }), now, { key: `target:${g.room}`, direction: true }));
        return out.slice(0, 2);
      }
    }
    // 2. A place goal (toilets, exit, lift, stairs, reception, entrance) from signs.
    if (g.place) { const r = this.placeRules(obs, now); if (r.length) return [...out, ...r].slice(0, 2); }
    // 3. Floor change needed.
    if (this.needsFloorChange()) { const r = this.floorRules(obs, now); if (r.length) return [...out, ...r].slice(0, 2); }
    // 4. A sign whose room range contains the target.
    if (target != null) {
      for (const s of obs.signs || []) {
        const rng = s.rooms;
        if (rng && rng[0] <= target && target <= rng[1] && this.fresh("sign:" + s.text.toLowerCase(), now, 20)) {
          out.push(this.signInstruction(s, now)); return out.slice(0, 2);
        }
      }
    }
    // 5. Door numbers on this floor: which way are they going?
    if (target != null && (obs.doors || []).length && !this.needsFloorChange()) {
      const r = this.corridorRules(target, now); if (r.length) return [...out, ...r].slice(0, 2);
    }
    // 6. Nothing decided for a while: stop and scan, never guess.
    if (!out.length && now - this.lastProgressT > NAV_CFG.UNSURE_AFTER_S && now - this.lastUnsureT > NAV_CFG.UNSURE_AFTER_S) {
      this.lastUnsureT = now; out.push(this.say(this.w("unsure"), now, { progress: false }));
    }
    return out.slice(0, 2);
  }

  inferFloor(now, out) {
    const recent = this.seenRooms.filter(([ts, , , f]) => now - ts < 30 && f != null);
    if (!recent.length) return;
    const f1 = recent[recent.length - 1][3];
    const justClimbed = now - this.floorChangeT < 90 && f1 === this.goal.floor;
    const agree = recent.length >= 2 && recent[recent.length - 2][3] === f1;
    if ((agree || justClimbed) && f1 !== this.currentFloor) {
      const prev = this.currentFloor; this.currentFloor = f1;
      if (this.goal.floor != null && f1 === this.goal.floor && this.goal.room) out.push(this.say(this.w("on_floor", { floor: f1, room: this.goal.room }), now));
      else if (this.goal.floor != null && f1 !== this.goal.floor && this.goal.room && prev !== f1)
        out.push(this.say(this.w("door_wrong_floor", { here: f1, room: this.goal.room, floor: this.goal.floor }), now));
    }
  }

  floorRules(obs, now) {
    const g = this.goal, up = this.currentFloor == null || g.floor > this.currentFloor;
    const st = obs.stairs || {}, lf = obs.lift || {};
    if (st.seen || lf.seen) this.floorChangeT = now;
    if (st.seen && this.fresh("stairs", now, 8))
      return [this.say(this.w("stairs_sign", { where: this.side(st.side), dist: this.dist(st.approx_m), updown: this.w(up ? "up" : "down") }), now,
        { key: "stairs", landmark: { kind: "stairs", label: up ? "stairs up" : "stairs down", side: st.side } })];
    if (lf.seen && this.fresh("lift", now, 8))
      return [this.say(this.w("lift_seen", { where: this.side(lf.side), dist: this.dist(lf.approx_m), floor: g.floor }), now, { key: "lift" })];
    for (const s of obs.signs || [])
      if ((s.place === "stairs" || s.place === "lift") && s.arrow && this.fresh("sign:" + s.text.toLowerCase(), now, 15)) return [this.signInstruction(s, now)];
    if (this.fresh("need_floor", now, 15))
      return [this.say(this.w(up ? "go_up" : "go_down", { floor: g.floor }) + " " + this.w("keep_looking"), now, { key: "need_floor", progress: false })];
    return [];
  }

  signText(s) {
    const where = s.arrow ? this.w(`dir_${s.arrow}`) : this.side(s.side);
    return this.w("sign_says", { text: stripArrows(s.text).replace(/(\d)\s*[-–]\s*(\d)/g, "$1 to $2"), where });
  }
  signInstruction(s, now) {
    return this.say(this.signText(s), now, { direction: s.arrow === "ahead", key: "sign:" + s.text.toLowerCase(),
      landmark: { kind: "sign", label: s.text, side: s.side, arrow: s.arrow } });
  }

  placeRules(obs, now) {
    const place = this.goal.place;
    if (place === "stairs" && obs.stairs?.seen) return this.arrivePlace(obs.stairs.side, obs.stairs.approx_m, now);
    if (place === "lift" && obs.lift?.seen) return this.arrivePlace(obs.lift.side, obs.lift.approx_m, now);
    for (const s of obs.signs || []) {
      if (s.place !== place) continue;
      if (s.arrow) return this.fresh("sign:" + s.text.toLowerCase(), now, 15) ? [this.signInstruction(s, now)] : [];
      return this.arrivePlace(s.side, s.approx_m, now);
    }
    return [];
  }
  arrivePlace(side, dist, now) {
    const name = this.place(this.goal.place), text = this.w("arrived_place", { place: name[0].toUpperCase() + name.slice(1), side: this.side(side), dist: this.dist(dist) });
    if ((dist ?? 99) <= 3) { this.active = false; this.arrived = true; return [this.say(text, now, { vibrate: ARRIVE_VIBRATE, landmark: { kind: "place", label: this.goal.place, side } })]; }
    return this.fresh("place", now, 6) ? [this.say(text, now, { key: "place" })] : [];
  }

  corridorRules(target, now) {
    const same = this.seenRooms.filter(([ts, , , f]) => now - ts < 40 && (f == null || this.goal.floor == null || f === this.goal.floor)).map(([, n, s]) => [n, s]);
    if (!same.length) return [];
    const nums = same.map(([n]) => n), trend = numberTrend(nums);
    const [lastN, lastSide] = same[same.length - 1];
    if (trend !== 0) {
      const away = (trend > 0 && target < Math.min(...nums)) || (trend < 0 && target > Math.max(...nums));
      if (away) return this.fresh("wrong_way", now, 10) ? [this.say(this.w("door_wrong_way", { room: this.goal.room }), now, { key: "wrong_way" })] : [];
    }
    if (this.fresh(`pass:${lastN}`, now, 15)) {
      let text = this.w("door_passing", { seen: lastN, side: this.side(lastSide) });
      if (trend === 0) text = text.split(".")[0] + ".";          // one number only: no direction claim yet
      else { const ps = paritySide(same, target); if (ps && this.lang === "en") text += ` Room ${this.goal.room} should be ${this.side(ps)}.`; }
      return [this.say(text, now, { key: `pass:${lastN}`, direction: trend !== 0 })];
    }
    return [];
  }

  // Silence guard: call every ~0.5 s.
  tick(now) {
    if (!this.active || now - this.lastSpokenT < NAV_CFG.SILENCE_MAX_S) return [];
    if (now - this.lastProgressT > NAV_CFG.UNSURE_AFTER_S) {
      if (now - this.lastUnsureT > NAV_CFG.UNSURE_AFTER_S) { this.lastUnsureT = now; return [this.say(this.w("unsure"), now, { progress: false })]; }
      return [this.say(this.w("keep_looking"), now, { progress: false })];
    }
    if (this.lastDirection && now - this.lastProgressT < 15) return [this.say(this.w("keep_going"), now, { direction: true, progress: false })];
    return [this.say(this.w("keep_looking"), now, { progress: false })];
  }
}
