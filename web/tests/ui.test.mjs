// Tests for settings and radar placement (the drawing itself is checked in the browser runs).
import test from "node:test";
import assert from "node:assert/strict";
import { loadSettings, saveSettings, applySettings, DEFAULT_SETTINGS, TEXT_SCALE } from "../js/settings.js";
import { placeDet, sideAngle, HFOV_DEG } from "../js/radar.js";
import { t } from "../js/phrases.js";

const mem = () => { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v) }; };

test("settings: defaults, save and load, bad data falls back", () => {
  const s = mem();
  assert.deepEqual(loadSettings(s), DEFAULT_SETTINGS);
  saveSettings({ ...DEFAULT_SETTINGS, theme: "light", speechRate: 1.25 }, s);
  assert.equal(loadSettings(s).theme, "light");
  s.setItem("wf_settings", "{not json"); assert.deepEqual(loadSettings(s), DEFAULT_SETTINGS);
});
test("settings: applied to the page and the voice", () => {
  const props = {}, root = { dataset: {}, style: { setProperty: (k, v) => { props[k] = v; } } }, player = {};
  applySettings({ ...DEFAULT_SETTINGS, textSize: "XL", theme: "white", speechRate: 0.8, vibrationOnly: true }, { root, player });
  assert.equal(root.dataset.theme, "white"); assert.equal(props["--text-scale"], String(TEXT_SCALE.XL));
  assert.equal(player.rateScale, 0.8); assert.equal(player.vibrationOnly, true); assert.equal(player.muteTones, true);
  applySettings({ ...DEFAULT_SETTINGS, theme: "neon", speechRate: 9 }, { root, player });
  assert.equal(root.dataset.theme, "yellow"); assert.equal(player.rateScale, 1); assert.equal(player.muteTones, false);
});
test("radar: left things are drawn left, near things are drawn close", () => {
  const W = 640, H = 480;
  const left = placeDet({ box: [0, 200, 100, 300] }, W, H), right = placeDet({ box: [540, 200, 640, 300] }, W, H);
  assert.ok(left.angle < -30 && right.angle > 30 && Math.abs(left.angle) <= HFOV_DEG / 2);
  const far = placeDet({ box: [300, 200, 340, 240] }, W, H), near = placeDet({ box: [200, 50, 440, 470] }, W, H);
  assert.ok(near.r < far.r && near.r >= 0.18 && far.r <= 0.9);
  assert.equal(sideAngle("centre"), 0); assert.ok(sideAngle("left") < 0 && sideAngle("right") > 0);
});
test("onboarding and mode phrases exist (English, French) and fall back", () => {
  for (const k of ["ob_welcome", "ob_lang", "ob_mount", "ob_mount_ok", "ob_sound", "ob_tour", "ob_done", "mode_watching", "mode_navigating", "mode_finding", "mode_lost"]) {
    assert.ok(t(k, "en") && t(k, "en") !== k, k); assert.ok(t(k, "fr") && t(k, "fr") !== k, k);
  }
  assert.equal(t("mode_navigating", "en", { room: "204" }), "Going to room 204");
  assert.equal(t("ob_lang", "ha"), t("ob_lang", "en"));
});
