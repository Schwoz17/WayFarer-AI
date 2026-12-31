// Tests for reading signs / room numbers, the navigator, commands, phone position and the find guide.
import test from "node:test";
import assert from "node:assert/strict";
import { parseRoomNumbers, parseRoomRange, parseFloorText, detectArrow, placeFromText, estimateDistanceM, groupLines, observationFromOcr, Confirmer } from "../js/signs.js";
import { dbBoxes, ctcDecode } from "../js/ocr.js";
import { Navigator, roomNumber, floorOfRoom, sameRoom, numberTrend, paritySide, NAV_CFG } from "../js/navigator.js";
import { parseIntent, wordsToDigits, parseRoom, parseFloor } from "../js/intent.js";
import { classifyPose, classifyLight, frameStats, PostureMonitor } from "../js/posture.js";
import { locate, beepFor, FindGuide, STRIPS } from "../js/find.js";
import { findText, t } from "../js/phrases.js";

// ---------- signs ----------
test("room numbers from signs and door plates", () => {
  assert.deepEqual(parseRoomNumbers("Room 204"), ["204"]);
  assert.deepEqual(parseRoomNumbers("204"), ["204"]);
  assert.deepEqual(parseRoomNumbers("RM. B12"), ["B12"]);
  assert.deepEqual(parseRoomNumbers("LT 1"), ["1"]);
  assert.deepEqual(parseRoomNumbers("Rooms 200-220"), []);
  assert.deepEqual(parseRoomNumbers("Welcome"), []);
});
test("room ranges, floors, arrows, places", () => {
  assert.deepEqual(parseRoomRange("Rooms 200 to 220 →"), [200, 220]);
  assert.equal(parseRoomRange("Open 0800-1700"), null);
  assert.equal(parseFloorText("2nd floor"), 2); assert.equal(parseFloorText("Level 3"), 3);
  assert.equal(detectArrow("Exit →"), "right"); assert.equal(detectArrow("↑ Library"), "ahead"); assert.equal(detectArrow("Toilets left"), "left");
  assert.equal(placeFromText("EMERGENCY EXIT"), "exit"); assert.equal(placeFromText("Gents"), "toilet"); assert.equal(placeFromText("Lift"), "lift");
});
test("distance from text height goes down as text grows", () => {
  assert.ok(estimateDistanceM(0.02) > estimateDistanceM(0.05)); assert.equal(estimateDistanceM(0), 10);
});
test("stacked sign lines join; door numbers never join", () => {
  const b = groupLines([{ text: "Rooms 200-220", box: [100, 100, 300, 130] }, { text: "→", box: [120, 135, 200, 165] }, { text: "204", box: [400, 100, 460, 130] }]);
  assert.equal(b.length, 2); assert.ok(b.some((x) => x.text === "Rooms 200-220 →"));
});
test("observation: door plates become doors, signs keep arrows and places", () => {
  const o = observationFromOcr([{ text: "204", box: [500, 200, 560, 230], conf: 0.9 }, { text: "EXIT ←", box: [100, 50, 220, 90], conf: 0.9 },
    { text: "blurry", box: [0, 0, 10, 10], conf: 0.2 }], 640, 480);
  assert.deepEqual(o.doors.map((d) => [d.label, d.side]), [["204", "right"]]);
  assert.equal(o.signs[0].place, "exit"); assert.equal(o.signs[0].arrow, "left"); assert.equal(o.signs.length, 1);
});
test("misreads are held back until confirmed in 2 of 3 reads (or read very confidently)", () => {
  const c = new Confirmer(), door = (label, conf = 0.8) => ({ doors: [{ label, side: "right", conf }], signs: [] });
  assert.deepEqual(c.push(door("284")).doors, []);
  assert.deepEqual(c.push(door("204")).doors, []);
  assert.deepEqual(c.push(door("204")).doors.map((d) => d.label), ["204"]);
  assert.deepEqual(c.push(door("205", 0.97)).doors.map((d) => d.label), ["205"]);
});

// ---------- OCR post-processing ----------
test("DB boxes: one blob of text becomes one (grown) box; faint noise is ignored", () => {
  const w = 64, h = 32, p = new Float32Array(w * h);
  for (let y = 10; y < 18; y++) for (let x = 8; x < 40; x++) p[y * w + x] = 0.9;
  p[2 * w + 60] = 0.4;                                    // single faint pixel
  const b = dbBoxes(p, w, h);
  assert.equal(b.length, 1); assert.ok(b[0].box[0] < 8 && b[0].box[2] > 40 && b[0].box[1] < 10 && b[0].box[3] > 18);
});
test("CTC decoding collapses repeats and drops blanks", () => {
  const dict = ["0", "1", "2", "3", "4", "R", "o", "m"], C = dict.length + 1;
  const seq = [6, 6, 0, 7, 0, 7, 8, 0, 3, 1, 0, 5];         // R R _ o _ o m _ 2 0 _ 4
  const logits = new Float32Array(seq.length * C); seq.forEach((c, i) => { logits[i * C + c] = 0.95; });
  const r = ctcDecode(logits, seq.length, C, dict);
  assert.equal(r.text, "Room204"); assert.ok(r.conf > 0.9);
});

// ---------- navigator ----------
test("room helpers", () => {
  assert.equal(roomNumber("2.04"), 204); assert.equal(floorOfRoom("204"), 2); assert.equal(floorOfRoom("12"), null);
  assert.ok(sameRoom("b 204", "B204")); assert.equal(numberTrend([201, 203, 205]), 1); assert.equal(numberTrend([210, 208]), -1); assert.equal(numberTrend([201]), 0);
  assert.equal(paritySide([[202, "left"], [206, "left"], [203, "right"]], 204), "left");
});
const doors = (...ds) => ({ doors: ds.map(([label, side, m]) => ({ label, side, approx_m: m })), signs: [], stairs: {}, lift: {} });
test("navigator: walk the corridor, pass doors, arrive at 204", () => {
  const nav = new Navigator("en"); nav.currentFloor = 2;
  assert.match(nav.start({ room: "204" }, 0)[0].say, /going to room 204/);
  assert.match(nav.update(doors(["201", "left", 3]), 2)[0].say, /^Room 201 on your left\.$/);   // one number: no direction claim
  assert.match(nav.update(doors(["202", "right", 3]), 4)[0].say, /Keep going straight/);
  assert.match(nav.update(doors(["204", "right", 5]), 6)[0].say, /next door on your right, about 5 metres/);
  const arrive = nav.update(doors(["204", "right", 1.5]), 8);
  assert.match(arrive[0].say, /You're at room 204/); assert.ok(arrive[0].vibrate); assert.ok(nav.arrived && !nav.active);
});
test("navigator: numbers going away -> stop and turn around", () => {
  const nav = new Navigator("en"); nav.currentFloor = 2; nav.start({ room: "204" }, 0);
  nav.update(doors(["210", "left", 3]), 1);
  const out = nav.update(doors(["212", "left", 3]), 3);            // two rising numbers, target below them
  assert.ok(out.some((o) => /going away from 204.*turn around/.test(o.say)));
  assert.deepEqual(nav.update(doors(["214", "left", 3]), 5), []);   // not repeated within 10 s
});
test("navigator: wrong floor is detected from door numbers", () => {
  const nav = new Navigator("en"); nav.start({ room: "204" }, 0);
  nav.update(doors(["105", "left", 3]), 1);
  const out = nav.update(doors(["107", "left", 3]), 3);
  assert.ok(out.some((o) => /floor 1 rooms. Room 204 is on floor 2/.test(o.say)));
});
test("navigator: a sign with a room range is followed", () => {
  const nav = new Navigator("en"); nav.currentFloor = 2; nav.start({ room: "204" }, 0);
  const out = nav.update({ doors: [], signs: [{ text: "Rooms 200-220 →", rooms: [200, 220], arrow: "right", side: "centre" }], stairs: {}, lift: {} }, 2);
  assert.match(out[0].say, /Sign: Rooms 200 to 220, to the right/);
});
test("navigator: never silent more than 5 s, and asks to stop when lost (never guesses)", () => {
  const nav = new Navigator("en"); nav.currentFloor = 2; nav.start({ room: "204" }, 0);
  assert.deepEqual(nav.tick(4), []);
  assert.match(nav.tick(5.1)[0].say, /Keep walking slowly/);
  const late = nav.tick(16.5);
  assert.match(late[0].say, /not sure which way.*stop/);
  assert.ok(!/left|right/.test(late[0].say));
});
test("navigator: place goal from an exit sign", () => {
  const nav = new Navigator("en"); nav.start({ place: "exit" }, 0);
  const out = nav.update({ doors: [], signs: [{ text: "EXIT", place: "exit", side: "left", approx_m: 2 }], stairs: {}, lift: {} }, 2);
  assert.match(out[0].say, /^Exit: on your left, about 2 metres\.$/); assert.ok(nav.arrived);
});
test("navigator speaks French", () => {
  const nav = new Navigator("fr"); assert.match(nav.start({ room: "204" }, 0)[0].say, /direction salle 204/);
});

// ---------- commands ----------
test("spoken numbers become digits", () => {
  assert.equal(wordsToDigits("room two oh four"), "room 204");
  assert.equal(wordsToDigits("two hundred and four"), "204");
  assert.equal(wordsToDigits("room twenty one"), "room 21");
  assert.equal(parseRoom("take me to room B twelve"), "B12");
  assert.equal(parseFloor("go to the second floor"), 2);
});
test("intents", () => {
  assert.deepEqual(parseIntent("Take me to room 204"), { intent: "go_to", room: "204" });
  assert.deepEqual(parseIntent("take me to room two oh four"), { intent: "go_to", room: "204" });
  assert.deepEqual(parseIntent("find the door"), { intent: "find", target: "door" });
  assert.deepEqual(parseIntent("Where is the exit?"), { intent: "go_to", place: "exit" });
  assert.deepEqual(parseIntent("find the exit"), { intent: "find", target: "exit" });
  assert.deepEqual(parseIntent("find somewhere to sit"), { intent: "find", target: "chair" });
  assert.deepEqual(parseIntent("stop"), { intent: "stop" });
  assert.equal(parseIntent("what's ahead").intent, "describe");
  assert.equal(parseIntent("read the signs").intent, "read_signs");
  assert.equal(parseIntent("I like turtles").intent, "unknown");
  assert.equal(parseIntent("please don't stop telling me about the signs on the left wall").intent === "stop", false);
});

// ---------- phone position and light ----------
test("pose from the orientation sensor", () => {
  assert.equal(classifyPose(80, 0), "ok"); assert.equal(classifyPose(20, 0), "down"); assert.equal(classifyPose(140, 5), "up");
  assert.equal(classifyPose(85, 50), "sideways"); assert.equal(classifyPose(null, 0), "unknown");
});
test("pose warning only after 1.5 s, repeated at most every 10 s, then 'that's better'", () => {
  const m = new PostureMonitor();
  assert.deepEqual(m.updatePose(20, 0, 0), []);
  assert.deepEqual(m.updatePose(20, 0, 1.0), []);
  assert.deepEqual(m.updatePose(20, 0, 1.6).map((o) => o.key), ["pose_down"]);
  assert.deepEqual(m.updatePose(20, 0, 5), []);
  assert.deepEqual(m.updatePose(80, 0, 6), []);
  assert.deepEqual(m.updatePose(80, 0, 7).map((o) => o.key), ["pose_ok"]);
});
test("light: dark switches the torch on once; covered camera is an alert", () => {
  const dark = { mean: 25, std: 15 }, black = { mean: 3, std: 1 };
  assert.equal(classifyLight(dark), "dark"); assert.equal(classifyLight(black), "covered"); assert.equal(classifyLight({ mean: 120, std: 40 }), "ok");
  const m = new PostureMonitor();
  assert.equal(m.updateLight(dark, 0, "off").torchOn, false);
  const r = m.updateLight(dark, 2.5, "off"); assert.equal(r.torchOn, true);
  assert.equal(m.updateLight(dark, 5, "on").torchOn, false);
  const m2 = new PostureMonitor(); m2.updateLight(black, 0, "off");
  assert.equal(m2.updateLight(black, 2.5, "off").say[0].key, "cam_covered");
  const px = new Uint8ClampedArray([255, 255, 255, 255, 0, 0, 0, 255]); assert.ok(Math.abs(frameStats(px).mean - 127.5) < 0.1);
});

// ---------- find guide ----------
test("locate: detector box, naming strips, and signs", () => {
  const c = locate("chair", { dets: [{ cls: "chair", box: [500, 100, 620, 400], score: 0.8 }], w: 640, h: 480 });
  assert.ok(c.bearing > 0.5 && c.source === "detector");
  const strips = STRIPS.map((_, i) => (i === 0 ? [{ key: "door", p: 0.7 }] : [{ key: "floor", p: 0.8 }]));
  const d = locate("door", { strips }); assert.ok(d.bearing < -0.6 && d.source === "naming");
  const e = locate("exit", { signs: [{ text: "EXIT", place: "exit", side: "right", approx_m: 6 }] }); assert.equal(e.bearing, 0.6);
  assert.equal(locate("door", { strips: STRIPS.map(() => [{ key: "floor", p: 0.9 }]) }), null);
});
test("beeps: faster and higher when facing the target, panned to its side", () => {
  const a = beepFor(0), b = beepFor(-0.8);
  assert.ok(a.intervalMs < b.intervalMs && a.freq > b.freq); assert.equal(b.pan, -0.8);
});
test("find guide: seen twice, beeps, arrives; says when it can't see it", () => {
  const g = new FindGuide("door");
  assert.equal(g.update({ bearing: -0.6, near: false, source: "naming" }, 0).beep, null);
  const r = g.update({ bearing: -0.6, near: false, source: "naming" }, 0.25);
  assert.deepEqual(r.say.map((o) => [o.key, o.vars.side]), [["find_seen", "left"]]); assert.ok(r.beep);
  assert.ok(g.update({ bearing: 0.1, near: false }, 0.5).beep.intervalMs < 300);
  const done = g.update({ bearing: 0.05, near: true }, 0.75); assert.ok(done.done && done.say[0].key === "find_arrived");
  const g2 = new FindGuide("exit");
  assert.deepEqual(g2.update(null, 0).say, []);
  assert.equal(g2.update(null, 4.1).say[0].key, "find_none");
});
test("find phrases", () => {
  assert.equal(findText({ key: "find_seen", vars: { side: "right" } }, "door"), "Door on your right.");
  assert.equal(findText({ key: "find_arrived" }, "exit"), "Exit right in front of you.");
  assert.match(findText({ key: "find_start" }, "chair"), /^Looking for chair\./);
  assert.match(t("pose_down", "ha"), /Kyamarar/);
});
