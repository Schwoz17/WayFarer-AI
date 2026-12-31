// Phone position and light. Pure logic (unit-tested); the app feeds it sensor and frame readings.
//
// DeviceOrientation beta: 0 = lying flat screen up (back camera at the floor), 90 = upright
// (camera facing forward), above 90 = leaning back (camera towards the ceiling). gamma = sideways tilt.
// A chest mount should sit a little below upright, so the camera sees the floor a few steps ahead.

export const POSTURE = {
  DOWN_BETA: 50,        // below this, the camera mostly sees the floor right at the feet
  UP_BETA: 120,         // above this, it sees the ceiling
  SIDE_GAMMA: 35,       // more sideways tilt than this skews left/right
  HOLD_S: 1.5,          // a bad position must last this long before we say anything
  REPEAT_S: 10,
  DARK: 40,             // mean brightness (0-255) below this = too dark to read signs
  BLACK: 12,            // very dark AND flat = camera covered or in a pocket
  FLAT_STD: 6,
};

export function classifyPose(beta, gamma, o = POSTURE) {
  if (beta == null || gamma == null) return "unknown";
  if (Math.abs(gamma) > o.SIDE_GAMMA && beta > 30) return "sideways";
  if (beta < o.DOWN_BETA) return "down";
  if (beta > o.UP_BETA) return "up";
  return "ok";
}

export function frameStats(rgba) {     // small RGBA frame -> {mean, std} of brightness
  let s = 0, s2 = 0; const n = rgba.length / 4;
  for (let i = 0; i < rgba.length; i += 4) { const y = 0.299 * rgba[i] + 0.587 * rgba[i + 1] + 0.114 * rgba[i + 2]; s += y; s2 += y * y; }
  const mean = s / n; return { mean, std: Math.sqrt(Math.max(0, s2 / n - mean * mean)) };
}
export function classifyLight({ mean, std }, o = POSTURE) {
  if (mean < o.BLACK && std < o.FLAT_STD) return "covered";
  if (mean < o.DARK) return "dark";
  return "ok";
}

// Turns readings into at most one spoken warning at a time, after HOLD_S, repeated every REPEAT_S.
// Output: [{key: "pose_down" | "pose_up" | "pose_sideways" | "pose_ok" | "cam_covered" | "torch_on" | "dark_no_torch", prio}]
export class PostureMonitor {
  constructor(o = POSTURE) { this.o = o; this.pose = "ok"; this.since = 0; this.saidAt = -1e9; this.warned = false; this.light = "ok"; this.lightSince = 0; this.lightSaid = -1e9; this.torchAsked = false; }

  updatePose(beta, gamma, t) {
    const p = classifyPose(beta, gamma, this.o);
    if (p === "unknown") return [];
    if (p !== this.pose) { this.pose = p; this.since = t; }
    if (p === "ok") {
      if (this.warned && t - this.since >= 0.8) { this.warned = false; return [{ key: "pose_ok", prio: "guide" }]; }
      return [];
    }
    if (t - this.since >= this.o.HOLD_S && t - this.saidAt >= this.o.REPEAT_S) {
      this.saidAt = t; this.warned = true;
      return [{ key: `pose_${p}`, prio: "guide" }];
    }
    return [];
  }

  // torch: "unsupported" | "off" | "on". Returns warnings and whether to switch the torch on.
  updateLight(stats, t, torch) {
    const l = classifyLight(stats, this.o);
    if (l !== this.light) { this.light = l; this.lightSince = t; }
    const out = { say: [], torchOn: false };
    if (l === "ok" || t - this.lightSince < 2) return out;
    if (l === "covered" && t - this.lightSaid >= this.o.REPEAT_S) { this.lightSaid = t; out.say.push({ key: "cam_covered", prio: "alert" }); return out; }
    if (l === "dark") {
      if (torch === "off" && !this.torchAsked) { this.torchAsked = true; out.torchOn = true; out.say.push({ key: "torch_on", prio: "guide" }); }
      else if (torch === "unsupported" && t - this.lightSaid >= 60) { this.lightSaid = t; out.say.push({ key: "dark_no_torch", prio: "guide" }); }
    }
    return out;
  }
}
