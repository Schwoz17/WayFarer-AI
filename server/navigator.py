"""Navigator agent: goal chain, rules first, language model only when rules can't decide.

Holds the goal chain (e.g. floor:2 -> room:204), the current sub-goal, what the
current floor seems to be, and the room numbers seen recently. Each slow-loop
observation goes through `update()`, which returns instructions to speak and
landmarks to log for the return trip. `tick()` is the silence guard: while
navigating it never stays quiet for more than SILENCE_MAX_S.

Everything here is pure logic (no models, no I/O) and unit-tested.

Safety: it never guesses a direction. A direction is only given when a sign, a
room-number trend, stairs or a door supports it; otherwise it asks the user to
stop and turn slowly. The LLM fallback can only pick from a fixed menu of
actions, and 'stop_and_scan' is the default.
"""
from __future__ import annotations

import json
import re
from collections import deque
from dataclasses import dataclass, field

from . import config
from .i18n import place_word, side_words, t

ARRIVE_VIBRATE = [120, 60, 120, 60, 400]


# --------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------
def room_number(label: str | None) -> int | None:
    """'204' -> 204, '2.04' -> 204, 'B204' -> 204, 'LT1' -> 1."""
    if not label:
        return None
    digits = re.findall(r"\d+", str(label))
    return int("".join(digits)) if digits else None


def floor_of_room(label: str | None) -> int | None:
    """Usual numbering: 204 -> floor 2, 1204 -> floor 12, 012/12 -> unknown."""
    n = room_number(label)
    if n is None:
        return None
    digits = "".join(re.findall(r"\d+", str(label)))
    if len(digits) < 3 or digits.startswith("0"):
        return None
    return n // 100


def same_room(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    na, nb = re.sub(r"[\s.\-]", "", a.upper()), re.sub(r"[\s.\-]", "", b.upper())
    return na == nb


def dist_words(m: float | None, lang: str = "en") -> str:
    if m is None:
        return ""
    if lang[:2] == "fr":
        return ", tout près" if m <= 1.2 else f", à environ {int(round(m))} mètres"
    return ", very close" if m <= 1.2 else f", about {int(round(m))} metres"


def number_trend(numbers: list[int]) -> int:
    """+1 if room numbers are increasing as we walk, -1 if decreasing, 0 if unclear."""
    distinct = [n for i, n in enumerate(numbers) if i == 0 or n != numbers[i - 1]]
    if len(distinct) < 2:
        return 0
    ups = sum(1 for a, b in zip(distinct, distinct[1:]) if b > a)
    downs = sum(1 for a, b in zip(distinct, distinct[1:]) if b < a)
    if ups > downs:
        return 1
    if downs > ups:
        return -1
    return 0


def parity_side(doors: list[tuple[int, str]], target: int) -> str | None:
    """Doors with the same odd/even parity as the target are usually on the same side."""
    sides = [s for n, s in doors if n % 2 == target % 2 and s in ("left", "right")]
    if len(sides) >= 2 and len(set(sides[-3:])) == 1:
        return sides[-1]
    return None


LLM_ACTIONS = ("continue_straight", "turn_around", "stop_and_scan", "find_stairs", "find_lift")


def build_llm_prompt(state: dict, recent: list[dict]) -> str:
    return (
        "You help a blind person find a room inside a building. The rules could not decide the next step. "
        f"Goal: {state['goal']}. Current floor: {state.get('current_floor')}. "
        f"Recent observations (signs, doors, stairs): {json.dumps(recent, ensure_ascii=False)[:1500]}. "
        f"Choose ONE action from {list(LLM_ACTIONS)}. Only choose a direction if the observations clearly "
        'support it; otherwise choose "stop_and_scan". Return ONLY JSON: {"action": ..., "reason": short}.')


def parse_llm_choice(reply: dict | None) -> str:
    action = (reply or {}).get("action") if isinstance(reply, dict) else None
    return action if action in LLM_ACTIONS else "stop_and_scan"


# --------------------------------------------------------------------------
# Navigator
# --------------------------------------------------------------------------
@dataclass
class Goal:
    room: str | None = None
    floor: int | None = None
    place: str | None = None

    def chain(self) -> list[str]:
        out = []
        if self.floor is not None:
            out.append(f"floor:{self.floor}")
        if self.room:
            out.append(f"room:{self.room}")
        if self.place:
            out.append(f"place:{self.place}")
        return out


@dataclass
class Navigator:
    lang: str = "en"
    current_floor: int | None = None
    active: bool = False
    arrived: bool = False
    goal: Goal = field(default_factory=Goal)
    last_instruction: str = ""
    last_direction: bool = False           # did the last instruction carry a supported direction?
    last_spoken_t: float = 0.0
    last_progress_t: float = 0.0
    last_unsure_t: float = -1e9
    spoken_keys: dict = field(default_factory=dict)
    seen_rooms: deque = field(default_factory=lambda: deque(maxlen=12))    # (t, number, side, floor)
    recent_obs: deque = field(default_factory=lambda: deque(maxlen=6))
    llm_pending: bool = False
    floor_change_t: float = -1e9           # when we last sent the user to stairs / a lift

    # ---- control ---------------------------------------------------------
    def start(self, intent: dict, now: float) -> list[dict]:
        room = intent.get("room")
        floor = intent.get("floor")
        if room and floor is None:
            floor = floor_of_room(room)
        self.goal = Goal(room=room, floor=floor, place=intent.get("place"))
        self.active, self.arrived = True, False
        self.seen_rooms.clear()
        self.recent_obs.clear()
        self.spoken_keys.clear()
        self.last_progress_t = now
        self.last_unsure_t = now
        L = self.lang
        if room:
            lines = [t("nav_start_room", L, room=room)]
            if floor is not None and floor != self.current_floor:
                lines.append(t("nav_floor_hint", L, room=room, floor=floor))
                self.spoken_keys["need_floor"] = now
        elif floor is not None:
            lines = [t("nav_start_floor", L, floor=floor)]
        else:
            lines = [t("nav_start_place", L, place=place_word(self.goal.place or "", L))]
        return [self._say(" ".join(lines), now, direction=False)]

    def stop(self) -> None:
        self.active = False

    def resume(self, now: float) -> list[dict]:
        if not self.goal.chain() or self.arrived:
            return []
        self.active = True
        self.last_progress_t = now
        return [self._say(t("resumed", self.lang), now, direction=False)]

    def set_floor(self, floor: int) -> None:
        self.current_floor = floor

    @property
    def subgoal_index(self) -> int:
        if self.goal.floor is not None and self.current_floor != self.goal.floor:
            return 0
        return len(self.goal.chain()) - 1 if self.goal.chain() else 0

    def needs_floor_change(self) -> bool:
        return (self.goal.floor is not None and self.current_floor is not None
                and self.current_floor != self.goal.floor)

    def state(self) -> dict:
        return {"goal": self.goal.chain(), "subgoal_index": self.subgoal_index,
                "current_floor": self.current_floor, "last_instruction": self.last_instruction,
                "user_lang": self.lang, "active": self.active, "arrived": self.arrived}

    def where(self) -> str:
        L = self.lang
        parts = []
        if self.current_floor is not None:
            parts.append(("Nous sommes à l'étage {f}." if L == "fr" else "We seem to be on floor {f}.")
                         .format(f=self.current_floor))
        if self.active and self.goal.room:
            parts.append(("Direction salle {r}." if L == "fr" else "Going to room {r}.").format(r=self.goal.room))
        if self.last_instruction:
            parts.append(self.last_instruction)
        return " ".join(parts) or t("where_none", L)

    # ---- output helpers --------------------------------------------------
    def _say(self, text: str, now: float, direction: bool = False, key: str | None = None,
             landmark: dict | None = None, vibrate: list | None = None, progress: bool = True) -> dict:
        self.last_instruction = text
        self.last_direction = direction
        self.last_spoken_t = now
        if key:
            self.spoken_keys[key] = now
        if progress:
            self.last_progress_t = now
        out = {"say": text}
        if landmark:
            out["landmark"] = landmark
        if vibrate:
            out["vibrate"] = vibrate
        return out

    def _fresh(self, key: str, now: float, every: float = config.REPEAT_MIN_S) -> bool:
        return now - self.spoken_keys.get(key, -1e9) >= every

    def note_spoken(self, now: float) -> None:
        """Any speech (alerts, answers) resets the silence guard."""
        self.last_spoken_t = max(self.last_spoken_t, now)

    # ---- the rules -------------------------------------------------------
    def update(self, obs: dict, now: float) -> list[dict]:
        """One observation in, zero or more instructions out (most important first, at most 2)."""
        if not self.active:
            return []
        self.recent_obs.append({k: obs.get(k) for k in ("signs", "doors", "stairs", "lift")})
        L = self.lang
        out: list[dict] = []
        g = self.goal
        target_n = room_number(g.room)

        # Record door numbers and infer the current floor from them (2 agreeing sightings).
        for d in obs.get("doors", []):
            n = room_number(d.get("label"))
            if n is not None:
                self.seen_rooms.append((now, n, d.get("side"), floor_of_room(d["label"])))
        self._infer_floor(now, out)

        # 1. The target door itself.
        if g.room:
            for d in obs.get("doors", []):
                if same_room(d.get("label"), g.room):
                    side = side_words(d.get("side"), L)
                    if (d.get("approx_m") or 99) <= config.ARRIVE_M:
                        self.active, self.arrived = False, True
                        out.append(self._say(t("arrived_room", L, room=g.room, side=side), now,
                                             landmark={"kind": "door", "label": f"room {g.room}",
                                                       "side": d.get("side")}, vibrate=ARRIVE_VIBRATE))
                        return out
                    if self._fresh(f"target:{g.room}", now, 4.0):
                        out.append(self._say(t("door_target", L, room=g.room, side=side,
                                               dist=dist_words(d.get("approx_m"), L)), now, key=f"target:{g.room}",
                                             direction=True))
                    return out[:2]

        # 2. A place goal (toilets, exit, lift, stairs, reception, entrance).
        if g.place:
            r = self._place_rules(obs, now)
            if r:
                return (out + r)[:2]

        # 3. Floor change needed: stairs / lift / signs to them.
        if self.needs_floor_change() or (g.floor is not None and self.current_floor is None
                                         and self._sign_says_other_floor(obs)):
            r = self._floor_rules(obs, now)
            if r:
                return (out + r)[:2]

        # 4. Signs with a room range that contains the target.
        if target_n is not None:
            for s in obs.get("signs", []):
                rng = s.get("rooms")
                if rng and rng[0] <= target_n <= rng[1] and self._fresh("sign:" + s["text"].lower(), now, 20):
                    out.append(self._sign_instruction(s, now))
                    return out[:2]

        # 5. Room numbers on this floor: which way are they going?
        if target_n is not None and obs.get("doors") and not self.needs_floor_change():
            r = self._corridor_rules(target_n, obs, now)
            if r:
                return (out + r)[:2]

        # 6. Nothing decided. After a while, stop and scan (never guess a direction).
        if not out and now - self.last_progress_t > config.UNSURE_AFTER_S and now - self.last_unsure_t > config.UNSURE_AFTER_S:
            self.last_unsure_t = now
            self.llm_pending = True
            out.append(self._say(t("unsure", L), now, direction=False, progress=False))
        return out[:2]

    def _infer_floor(self, now: float, out: list) -> None:
        recent = [(n, f) for (ts, n, _s, f) in self.seen_rooms if now - ts < 30 and f is not None]
        if not recent:
            return
        f1 = recent[-1][1]
        # Two agreeing door numbers, or one that matches the floor we just sent the user to.
        just_climbed = now - self.floor_change_t < 90 and f1 == self.goal.floor
        agree = len(recent) >= 2 and recent[-2][1] == f1
        if (agree or just_climbed) and f1 != self.current_floor:
            prev = self.current_floor
            self.current_floor = f1
            if self.goal.floor is not None and f1 == self.goal.floor and self.goal.room:
                out.append(self._say(t("on_floor", self.lang, floor=f1, room=self.goal.room), now, direction=False))
            elif self.goal.floor is not None and f1 != self.goal.floor and self.goal.room and prev != f1:
                out.append(self._say(t("door_wrong_floor", self.lang, here=f1, room=self.goal.room,
                                       floor=self.goal.floor), now, direction=False))

    def _sign_says_other_floor(self, obs: dict) -> bool:
        tn = room_number(self.goal.room)
        for s in obs.get("signs", []):
            if s.get("arrow") in ("up", "down"):
                rng = s.get("rooms")
                if not rng or (tn is not None and rng[0] <= tn <= rng[1]):
                    return True
        return False

    def _floor_rules(self, obs: dict, now: float) -> list[dict]:
        L, g = self.lang, self.goal
        up = self.current_floor is None or (g.floor or 0) > self.current_floor
        st = obs.get("stairs") or {}
        if (st.get("seen") or (obs.get("lift") or {}).get("seen")) and self.needs_floor_change():
            self.floor_change_t = now
        if st.get("seen") and self._fresh("stairs", now, 8):
            action = t("stairs_up" if up else "stairs_down", L)
            where = side_words(st.get("side"), L)
            return [self._say(t("stairs_seen", L, where=where, dist=dist_words(st.get("approx_m"), L), action=action),
                              now, key="stairs", landmark={"kind": "stairs", "label": "stairs up" if up else "stairs down",
                                                           "side": st.get("side"), "direction": "up" if up else "down"})]
        lf = obs.get("lift") or {}
        if lf.get("seen") and self._fresh("lift", now, 8):
            return [self._say(t("lift_seen", L, where=side_words(lf.get("side"), L), dist=dist_words(lf.get("approx_m"), L),
                                floor=g.floor), now, key="lift",
                              landmark={"kind": "lift", "label": "lift", "side": lf.get("side")})]
        for s in obs.get("signs", []):
            if s.get("place") in ("stairs", "lift") and s.get("arrow") and self._fresh("sign:" + s["text"].lower(), now, 15):
                return [self._sign_instruction(s, now)]
        for s in obs.get("signs", []):
            tn = room_number(g.room)
            rng = s.get("rooms")
            if rng and tn is not None and rng[0] <= tn <= rng[1] and self._fresh("sign:" + s["text"].lower(), now, 20):
                return [self._sign_instruction(s, now)]
        if self.needs_floor_change() and self._fresh("need_floor", now, 15):
            key = "go_up" if up else "go_down"
            return [self._say(t(key, L, floor=g.floor) + " " + t("keep_looking", L), now, key="need_floor",
                              direction=False, progress=False)]
        return []

    def _sign_instruction(self, s: dict, now: float) -> dict:
        L, g = self.lang, self.goal
        from .slow_loop import sign_sentence      # local import keeps this module model-free
        text = sign_sentence(s, L)
        extra = ""
        if s.get("floor") is not None and g.floor is not None and s.get("floor") == g.floor \
                and self.current_floor is not None and self.current_floor != g.floor:
            extra = " " + t("go_up" if g.floor > self.current_floor else "go_down", L, floor=g.floor)
        elif s.get("floor") is not None and self.current_floor is None and g.floor is not None:
            extra = " " + t("nav_floor_hint", L, room=g.room or "", floor=s["floor"])
        # Only "straight ahead" lets the silence guard say "keep going straight" later.
        return self._say(text + extra, now, direction=s.get("arrow") == "ahead", key="sign:" + s["text"].lower(),
                         landmark={"kind": "sign", "label": s["text"], "side": s.get("side"),
                                   "arrow": s.get("arrow")})

    def _place_rules(self, obs: dict, now: float) -> list[dict]:
        place = self.goal.place
        if place == "stairs" and (obs.get("stairs") or {}).get("seen"):
            st = obs["stairs"]
            return self._arrive_place(st.get("side"), st.get("approx_m"), now)
        if place == "lift" and (obs.get("lift") or {}).get("seen"):
            lf = obs["lift"]
            return self._arrive_place(lf.get("side"), lf.get("approx_m"), now)
        for s in obs.get("signs", []):
            if s.get("place") != place:
                continue
            if s.get("arrow") in ("left", "right", "ahead", "up", "down"):
                if self._fresh("sign:" + s["text"].lower(), now, 15):
                    return [self._sign_instruction(s, now)]
                return []
            return self._arrive_place(s.get("side"), s.get("approx_m"), now)
        return []

    def _arrive_place(self, side, dist, now: float) -> list[dict]:
        L, place = self.lang, self.goal.place
        if (dist or 99) <= 3.0:
            self.active, self.arrived = False, True
            return [self._say(t("arrived_place", L, place=place_word(place, L).capitalize(),
                                side=side_words(side, L), dist=dist_words(dist, L)), now,
                              landmark={"kind": "place", "label": place, "side": side}, vibrate=ARRIVE_VIBRATE)]
        if self._fresh("place", now, 6):
            return [self._say(t("arrived_place", L, place=place_word(place, L).capitalize(), side=side_words(side, L),
                                dist=dist_words(dist, L)), now, key="place")]
        return []

    def _corridor_rules(self, target_n: int, obs: dict, now: float) -> list[dict]:
        L = self.lang
        same_floor = [(n, s) for (ts, n, s, f) in self.seen_rooms
                      if now - ts < 40 and (f is None or self.goal.floor is None or f == self.goal.floor)]
        if not same_floor:
            return []
        nums = [n for n, _ in same_floor]
        trend = number_trend(nums)
        last_n, last_side = same_floor[-1]
        side_txt = side_words(last_side, L)
        if trend != 0:
            going_away = (trend > 0 and target_n < min(nums)) or (trend < 0 and target_n > max(nums))
            if going_away:
                if self._fresh("wrong_way", now, 10):
                    return [self._say(t("door_wrong_way", L, room=self.goal.room), now, key="wrong_way",
                                      direction=False, landmark=None)]
                return []
        if self._fresh(f"pass:{last_n}", now, 15):
            text = t("door_passing", L, seen=last_n, side=side_txt)
            if trend == 0:     # one number only: no direction claim yet
                text = text.split(".")[0] + "."
                ps = None
            else:
                ps = parity_side(same_floor, target_n)
            if ps and trend != 0:
                text += " " + ("La salle {r} devrait être {s}." if L == "fr" else "Room {r} should be {s}.").format(
                    r=self.goal.room, s=side_words(ps, L))
            return [self._say(text, now, key=f"pass:{last_n}", direction=trend != 0)]
        return []

    # ---- silence guard ---------------------------------------------------
    def tick(self, now: float) -> list[dict]:
        """Call every ~0.5 s. Never silent for more than SILENCE_MAX_S while navigating."""
        if not self.active or now - self.last_spoken_t < config.SILENCE_MAX_S:
            return []
        L = self.lang
        if now - self.last_progress_t > config.UNSURE_AFTER_S:
            if now - self.last_unsure_t > config.UNSURE_AFTER_S:
                self.last_unsure_t = now
                self.llm_pending = True
                return [self._say(t("unsure", L), now, direction=False, progress=False)]
            return [self._say(t("keep_looking", L), now, direction=False, progress=False)]
        if self.last_direction and now - self.last_progress_t < 15:
            return [self._say(t("keep_going", L), now, direction=True, progress=False)]
        return [self._say(t("keep_looking", L), now, direction=False, progress=False)]

    # ---- LLM fallback ----------------------------------------------------
    def wants_llm(self) -> bool:
        return self.active and self.llm_pending

    def llm_prompt(self) -> str:
        self.llm_pending = False
        return build_llm_prompt({"goal": self.goal.chain(), "current_floor": self.current_floor},
                                list(self.recent_obs))

    def apply_llm_choice(self, reply: dict | None, now: float) -> list[dict]:
        """Turn the model's menu choice into words. Only evidence-free choices become 'stop and scan'."""
        action = parse_llm_choice(reply)
        L = self.lang
        if action == "continue_straight":
            return [self._say(t("keep_going", L), now, progress=False)]
        if action == "turn_around":
            return [self._say(t("door_wrong_way", L, room=self.goal.room or "").split(".")[-2].strip() + "."
                              if self.goal.room else t("unsure", L), now, direction=False, progress=False)]
        if action == "find_stairs":
            return [self._say(t("change_floor", L) + " " + t("keep_looking", L), now, direction=False, progress=False)]
        if action == "find_lift":
            return [self._say(t("change_floor", L) + " " + t("keep_looking", L), now, direction=False, progress=False)]
        return [self._say(t("unsure", L), now, direction=False, progress=False)]


if __name__ == "__main__":
    from .slow_loop import SlowLoop
    nav = Navigator(current_floor=1)
    now = 0.0
    for o in nav.start({"intent": "go_to", "room": "204"}, now):
        print(f"{now:5.1f}  {o['say']}")
    loop = SlowLoop(demo=True)
    for i in range(14):
        now += 2.5
        obs = loop.observe(b"", "en")
        for o in nav.update(obs, now) + nav.tick(now):
            print(f"{now:5.1f}  {o['say']}" + (f"   [landmark: {o['landmark']['label']}]" if o.get("landmark") else ""))
        if nav.arrived:
            break
    print(json.dumps(nav.state()))
