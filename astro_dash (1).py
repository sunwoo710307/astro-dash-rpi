import math
import random
import time
import board
import digitalio
from adafruit_rgb_display import st7789
from PIL import Image, ImageDraw, ImageFont

SCREEN_SIZE = 240
TARGET_FPS = 20
LOGIC_DT = 1.0 / 60.0
TOP_BAR = 28

MODE_MENU = 0
MODE_RUN = 1
MODE_INTERMISSION = 2
MODE_VICTORY = 3
MODE_DEFEAT = 4


def setup_display():
    pin_cs = digitalio.DigitalInOut(board.CE0)
    pin_dc = digitalio.DigitalInOut(board.D25)
    pin_rst = digitalio.DigitalInOut(board.D24)
    pin_bl = digitalio.DigitalInOut(board.D26)
    pin_bl.switch_to_output()
    pin_bl.value = True
    return st7789.ST7789(
        board.SPI(),
        width=SCREEN_SIZE,
        height=SCREEN_SIZE,
        rotation=0,
        x_offset=0,
        y_offset=80,
        cs=pin_cs,
        dc=pin_dc,
        rst=pin_rst,
        baudrate=24000000,
    )


def get_typeface(px):
    try:
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", px)
    except Exception:
        return ImageFont.load_default()


TF_SMALL = get_typeface(11)
TF_MED = get_typeface(15)
TF_BIG = get_typeface(22)


def put_center_label(ctx, top_y, label, typeface, tone):
    try:
        box = ctx.textbbox((0, 0), label, font=typeface)
        width_px = box[2] - box[0]
    except AttributeError:
        width_px = len(label) * 7
    ctx.text((int((SCREEN_SIZE - width_px) // 2), int(top_y)), label, font=typeface, fill=tone)


class InputKey:
    def __init__(self, gpio_pin, delay=0.22):
        pin_obj = digitalio.DigitalInOut(gpio_pin)
        pin_obj.direction = digitalio.Direction.INPUT
        pin_obj.pull = digitalio.Pull.UP
        self._pin = pin_obj
        self._delay = delay
        self._last = 0.0
        self._prev = False

    def held_down(self):
        return not self._pin.value

    def check_edge(self, ts):
        curr = not self._pin.value
        fired = False
        if not self._prev and curr and (ts - self._last >= self._delay):
            self._last = ts
            fired = True
        self._prev = curr
        return fired


LEVEL_DATA = (
    {
        "idx": 1,
        "title": "ORBIT ZONE",
        "sky": (8, 12, 30),
        "rock_fill": (165, 130, 100),
        "rock_edge": (225, 190, 155),
        "rock_v": (95, 132),
        "rock_drift": 0.0,
        "spawn_gap": 0.95,
        "duration": 13.0,
        "foe_title": "CRUMBLING PLANET",
        "foe_hp": 5,
        "foe_rad": 23,
        "foe_stop_x": 196.0,
        "foe_vy": 60.0,
        "foe_rate": 1.20,
        "shot_spd": 125.0,
        "drop_gap": 1.75,
    },
    {
        "idx": 2,
        "title": "SLIME NEBULA",
        "sky": (18, 12, 32),
        "rock_fill": (140, 195, 75),
        "rock_edge": (215, 255, 140),
        "rock_v": (118, 160),
        "rock_drift": 26.0,
        "spawn_gap": 0.80,
        "duration": 14.0,
        "foe_title": "SLIME ALIEN",
        "foe_hp": 6,
        "foe_rad": 18,
        "foe_stop_x": 198.0,
        "foe_vy": 88.0,
        "foe_rate": 1.15,
        "shot_spd": 138.0,
        "drop_gap": 1.60,
    },
    {
        "idx": 3,
        "title": "CHAOS DIMENSION",
        "sky": (28, 8, 22),
        "rock_fill": (215, 75, 105),
        "rock_edge": (255, 175, 210),
        "rock_v": (140, 185),
        "rock_drift": 44.0,
        "spawn_gap": 0.68,
        "duration": 15.0,
        "foe_title": "SHUMA-GORATH",
        "foe_hp": 10,
        "foe_rad": 30,
        "foe_stop_x": 186.0,
        "foe_vy": 82.0,
        "foe_rate": 1.10,
        "shot_spd": 130.0,
        "drop_gap": 1.35,
    },
)


class SpaceRunnerApp:
    def __init__(self, lcd_device):
        self.lcd = lcd_device
        self.canvas = Image.new("RGB", (SCREEN_SIZE, SCREEN_SIZE))
        self.painter = ImageDraw.Draw(self.canvas)
        self.keys = {
            "down": InputKey(board.D17, 0.15),
            "up": InputKey(board.D22, 0.15),
            "left": InputKey(board.D27, 0.15),
            "right": InputKey(board.D23, 0.15),
            "mid": InputKey(board.D4, 0.25),
            "guard": InputKey(board.D6, 0.30),
            "fire": InputKey(board.D5, 0.22),
        }
        self.bg_dots = []
        for _ in range(36):
            fast = random.random() < 0.5
            self.bg_dots.append([
                random.uniform(0, SCREEN_SIZE),
                random.uniform(TOP_BAR + 2, SCREEN_SIZE - 2),
                95.0 if fast else 40.0,
                2 if fast else 1,
                (235, 240, 255) if fast else (110, 120, 160),
            ])
        self.mode = MODE_MENU
        self.mode_elapsed = 0.0
        self.init_session(show_menu=True)

    def init_session(self, show_menu=False):
        self.cur_lvl = 0
        self.pts = 0
        self.life_cap = 5
        self.life = self.life_cap
        self.charge_cap = 5
        self.charge = 0
        self.ship_x = 34.0
        self.ship_y = (TOP_BAR + SCREEN_SIZE) * 0.5
        self.ship_v = 152.0
        self.barrier_left = 0.0
        self.grace_left = 0.0
        self.rocks = []
        self.orbs = []
        self.lasers = []
        self.enemy_shots = []
        self.sparks = []
        self.foe = None
        self.wave_elapsed = 0.0
        self.next_rock = 0.7
        self.next_orb = 0.9
        self.alert_left = 0.0
        self.clock_acc = 0.0
        self.mode = MODE_MENU if show_menu else MODE_RUN
        self.mode_elapsed = 0.0

    def advance_level(self):
        self.cur_lvl += 1
        self.life = self.life_cap
        self.rocks.clear()
        self.orbs.clear()
        self.lasers.clear()
        self.enemy_shots.clear()
        self.foe = None
        self.wave_elapsed = 0.0
        self.next_rock = 0.85
        self.next_orb = 1.0
        self.alert_left = 0.0
        self.mode = MODE_RUN
        self.mode_elapsed = 0.0

    def emit_sparks(self, cx, cy, col, qty=7):
        for _ in range(qty):
            theta = random.uniform(0.0, math.tau)
            vel = random.uniform(35.0, 115.0)
            self.sparks.append({
                "x": cx,
                "y": cy,
                "vx": math.cos(theta) * vel,
                "vy": math.sin(theta) * vel,
                "ttl": random.uniform(0.18, 0.40),
                "col": col,
            })

    def create_foe(self, spec):
        self.foe = {
            "x": float(SCREEN_SIZE + spec["foe_rad"] + 16),
            "stop_x": spec["foe_stop_x"],
            "y": (TOP_BAR + SCREEN_SIZE) * 0.5,
            "vy": spec["foe_vy"],
            "rad": spec["foe_rad"],
            "hp": spec["foe_hp"],
            "hp_max": spec["foe_hp"],
            "cd": 0.9,
            "seq": 0,
            "blink": 0.0,
            "arriving": True,
            "guard_left": 0.0,
            "guard_done": False,
        }

    def apply_hit(self):
        if self.grace_left > 0.0 or self.barrier_left > 0.0:
            return
        self.life -= 1
        self.grace_left = 1.05
        self.emit_sparks(self.ship_x, self.ship_y, (255, 80, 80), 10)
        if self.life <= 0:
            self.life = 0
            self.mode = MODE_DEFEAT
            self.mode_elapsed = 0.0

    def poll_any_trigger(self, ts):
        hit = False
        for k in self.keys.values():
            if k.check_edge(ts):
                hit = True
        return hit

    def step_world(self, dt, ts):
        self.clock_acc += dt
        self.mode_elapsed += dt

        parallax = 1.0 + (self.cur_lvl * 0.30 if self.mode == MODE_RUN else 0.0)
        for dot in self.bg_dots:
            dot[0] -= dot[2] * parallax * dt
            if dot[0] < 0.0:
                dot[0] = SCREEN_SIZE + 2.0
                dot[1] = random.uniform(TOP_BAR + 2, SCREEN_SIZE - 2)

        kept_sparks = []
        for sp in self.sparks:
            sp["ttl"] -= dt
            if sp["ttl"] <= 0.0:
                continue
            sp["x"] += sp["vx"] * dt
            sp["y"] += sp["vy"] * dt
            kept_sparks.append(sp)
        self.sparks = kept_sparks

        if self.mode == MODE_INTERMISSION:
            trig = self.poll_any_trigger(ts)
            if (self.mode_elapsed > 0.8 and trig) or self.mode_elapsed >= 2.5:
                self.advance_level()
            return

        if self.mode != MODE_RUN:
            trig = self.poll_any_trigger(ts)
            if trig and self.mode_elapsed > 0.6:
                self.init_session(show_menu=False)
            return

        spec = LEVEL_DATA[self.cur_lvl]

        if self.keys["down"].held_down():
            self.ship_y += self.ship_v * dt
        if self.keys["up"].held_down():
            self.ship_y -= self.ship_v * dt
        self.ship_y = min(SCREEN_SIZE - 14.0, max(TOP_BAR + 14.0, self.ship_y))

        if self.keys["guard"].check_edge(ts):
            if self.barrier_left <= 0.0 and self.charge > 0:
                self.charge -= 1
                self.barrier_left = 4.2

        if self.keys["fire"].check_edge(ts):
            if self.charge > 0:
                self.charge -= 1
                self.lasers.append({
                    "x": self.ship_x + 14.0,
                    "y": self.ship_y,
                    "vx": 275.0,
                })

        if self.grace_left > 0.0:
            self.grace_left = max(0.0, self.grace_left - dt)
        if self.barrier_left > 0.0:
            self.barrier_left = max(0.0, self.barrier_left - dt)

        self.next_orb -= dt
        if self.next_orb <= 0.0:
            self.orbs.append({
                "x": float(SCREEN_SIZE + 12),
                "y": random.uniform(TOP_BAR + 18, SCREEN_SIZE - 18),
                "vx": -78.0,
                "rad": 8,
            })
            self.next_orb = spec["drop_gap"] if self.foe is not None else 2.2

        if self.foe is not None:
            self.step_foe(dt, spec)
        elif self.alert_left > 0.0:
            self.alert_left -= dt
            if self.alert_left <= 0.0:
                self.create_foe(spec)
        else:
            self.wave_elapsed += dt
            self.next_rock -= dt
            if self.next_rock <= 0.0:
                rad = random.randint(9, 15)
                vx = -random.uniform(spec["rock_v"][0], spec["rock_v"][1])
                vy = random.uniform(-spec["rock_drift"], spec["rock_drift"])
                self.rocks.append({
                    "x": float(SCREEN_SIZE + rad + 4),
                    "y": random.uniform(TOP_BAR + rad + 6, SCREEN_SIZE - rad - 6),
                    "vx": vx,
                    "vy": vy,
                    "rad": rad,
                })
                self.next_rock = spec["spawn_gap"] * random.uniform(0.70, 1.15)
            if self.wave_elapsed >= spec["duration"]:
                self.alert_left = 1.8

        kept_orbs = []
        for ob in self.orbs:
            ob["x"] += ob["vx"] * dt
            if ob["x"] < -14.0:
                continue
            if abs(ob["y"] - self.ship_y) < 18.0 and abs(ob["x"] - self.ship_x) < 18.0:
                self.charge = min(self.charge_cap, self.charge + 1)
                self.pts += 25
                self.emit_sparks(ob["x"], ob["y"], (255, 225, 80), 6)
                continue
            kept_orbs.append(ob)
        self.orbs = kept_orbs

        kept_rocks = []
        for rk in self.rocks:
            rk["x"] += rk["vx"] * dt
            rk["y"] += rk["vy"] * dt
            if rk["y"] > SCREEN_SIZE - rk["rad"] - 2 or rk["y"] < TOP_BAR + rk["rad"] + 2:
                rk["vy"] = -rk["vy"]
            if rk["x"] < -rk["rad"] - 6:
                continue
            if abs(rk["y"] - self.ship_y) < (rk["rad"] + 8) and abs(rk["x"] - self.ship_x) < (rk["rad"] + 9):
                if self.barrier_left <= 0.0:
                    self.apply_hit()
                else:
                    self.emit_sparks(rk["x"], rk["y"], (80, 235, 255), 8)
                    self.pts += 30
                continue
            kept_rocks.append(rk)
        self.rocks = kept_rocks

        kept_eshots = []
        for es in self.enemy_shots:
            es["x"] += es["vx"] * dt
            es["y"] += es["vy"] * dt
            if es["y"] > SCREEN_SIZE + 14 or es["y"] < TOP_BAR - 6 or es["x"] < -14:
                continue
            if abs(es["y"] - self.ship_y) < (es["rad"] + 7) and abs(es["x"] - self.ship_x) < (es["rad"] + 7):
                if self.barrier_left <= 0.0:
                    self.apply_hit()
                else:
                    self.emit_sparks(es["x"], es["y"], (80, 235, 255), 5)
                continue
            kept_eshots.append(es)
        self.enemy_shots = kept_eshots

        kept_lasers = []
        for ls in self.lasers:
            ls["x"] += ls["vx"] * dt
            if ls["x"] > SCREEN_SIZE + 14:
                continue
            consumed = False
            if self.foe is not None and not self.foe["arriving"]:
                f = self.foe
                if abs(ls["y"] - f["y"]) < (f["rad"] + 8) and abs(ls["x"] - f["x"]) < (f["rad"] + 8):
                    consumed = True
                    if f["guard_left"] > 0.0:
                        self.emit_sparks(ls["x"], ls["y"], (225, 110, 255), 8)
                    else:
                        f["hp"] -= 1
                        f["blink"] = 0.12
                        self.pts += 40
                        self.emit_sparks(ls["x"], ls["y"], (255, 220, 100), 8)
                        if f["hp"] <= 0:
                            self.emit_sparks(f["x"], f["y"], (255, 140, 60), 24)
                            self.pts += 350 * (self.cur_lvl + 1)
                            self.foe = None
                            self.enemy_shots.clear()
                            self.mode = MODE_VICTORY if self.cur_lvl >= len(LEVEL_DATA) - 1 else MODE_INTERMISSION
                            self.mode_elapsed = 0.0
            if not consumed:
                for pos, rk in enumerate(self.rocks):
                    if abs(ls["y"] - rk["y"]) < (rk["rad"] + 6) and abs(ls["x"] - rk["x"]) < (rk["rad"] + 8):
                        self.emit_sparks(rk["x"], rk["y"], spec["rock_edge"], 9)
                        del self.rocks[pos]
                        self.pts += 50
                        consumed = True
                        break
            if not consumed:
                kept_lasers.append(ls)
        self.lasers = kept_lasers

    def step_foe(self, dt, spec):
        f = self.foe
        if f["blink"] > 0.0:
            f["blink"] = max(0.0, f["blink"] - dt)

        if f["arriving"]:
            f["x"] -= 68.0 * dt
            if f["x"] <= f["stop_x"]:
                f["x"] = f["stop_x"]
                f["arriving"] = False
            return

        if self.cur_lvl == 2:
            if f["guard_left"] > 0.0:
                f["guard_left"] = max(0.0, f["guard_left"] - dt)
            elif not f["guard_done"] and f["hp"] <= f["hp_max"] * 0.5:
                f["guard_left"] = 3.5
                f["guard_done"] = True
                f["cd"] = 0.30
                self.emit_sparks(f["x"], f["y"], (215, 90, 255), 16)

        spd_factor = 1.30 if f["guard_left"] > 0.0 else 1.0
        f["y"] += f["vy"] * spd_factor * dt
        low_y = TOP_BAR + f["rad"] + 12
        high_y = SCREEN_SIZE - f["rad"] - 6
        if f["y"] > high_y:
            f["y"] = high_y
            f["vy"] = -abs(f["vy"])
        elif f["y"] < low_y:
            f["y"] = low_y
            f["vy"] = abs(f["vy"])

        f["cd"] -= dt
        if f["cd"] > 0.0:
            return

        base_v = spec["shot_spd"]
        ox = f["x"] - f["rad"] + 2.0
        oy = f["y"]

        if self.cur_lvl == 2:
            dx = self.ship_x - ox
            dy = self.ship_y - oy
            dist = max(1.0, math.hypot(dx, dy))
            if f["guard_left"] > 0.0:
                if f["seq"] % 2 == 1:
                    aim = math.atan2(dy, dx)
                    for delta in (-0.24, 0.0, 0.24):
                        ang = aim + delta
                        v = base_v * 1.25
                        self.enemy_shots.append({
                            "x": ox, "y": oy,
                            "vx": math.cos(ang) * v,
                            "vy": math.sin(ang) * v,
                            "rad": 6, "tag": "beam",
                        })
                else:
                    for vy in (-82.0, -28.0, 28.0, 82.0):
                        self.enemy_shots.append({
                            "x": ox, "y": oy,
                            "vx": -base_v * 1.08, "vy": vy,
                            "rad": 6, "tag": "chaos",
                        })
                f["cd"] = spec["foe_rate"] * 0.78
            else:
                if f["seq"] % 2 == 1:
                    v = base_v * 1.20
                    self.enemy_shots.append({
                        "x": ox, "y": oy,
                        "vx": (dx / dist) * v,
                        "vy": (dy / dist) * v,
                        "rad": 6, "tag": "beam",
                    })
                else:
                    for vy in (-62.0, 0.0, 62.0):
                        self.enemy_shots.append({
                            "x": ox, "y": oy,
                            "vx": -base_v, "vy": vy,
                            "rad": 6, "tag": "chaos",
                        })
                f["cd"] = spec["foe_rate"]
            f["seq"] += 1
        elif self.cur_lvl == 1:
            spread = (-62.0, 0.0, 62.0) if f["seq"] % 2 == 1 else (-46.0, 46.0)
            for vy in spread:
                self.enemy_shots.append({
                    "x": ox, "y": oy + 3.0,
                    "vx": -base_v * random.uniform(0.92, 1.10),
                    "vy": vy,
                    "rad": 6, "tag": "goo",
                })
            f["seq"] += 1
            f["cd"] = spec["foe_rate"]
        else:
            cnt = 1 if f["seq"] % 2 == 1 else 2
            for _ in range(cnt):
                sy = oy + random.uniform(-f["rad"] + 4, f["rad"] - 4)
                self.enemy_shots.append({
                    "x": ox + random.uniform(-4, 6),
                    "y": sy,
                    "vx": -base_v * random.uniform(0.90, 1.25),
                    "vy": random.uniform(-28.0, 28.0),
                    "rad": random.randint(5, 8),
                    "tag": "chunk",
                })
            f["seq"] += 1
            f["cd"] = spec["foe_rate"]

    def paint_foe(self, ctx, f):
        cx, cy, rad = int(f["x"]), int(f["y"]), int(f["rad"])
        flashing = f["blink"] > 0.0

        if self.cur_lvl == 2:
            active_guard = f["guard_left"] > 0.0
            arm_main = (155, 70, 225) if active_guard else (42, 145, 95)
            arm_end = (230, 135, 255) if active_guard else (85, 205, 135)
            for idx in range(8):
                ang = (math.tau * idx / 8.0) + 0.25
                ca, sa = math.cos(ang), math.sin(ang)
                nx, ny = -sa, ca
                w1 = math.sin(self.clock_acc * 6.5 + idx * 1.1) * 5.0
                w2 = math.sin(self.clock_acc * 6.5 + idx * 1.1 + 1.4) * 9.0
                p0 = (int(cx + ca * (rad - 3)), int(cy + sa * (rad - 3)))
                p1 = (int(cx + ca * (rad + 10) + nx * w1), int(cy + sa * (rad + 10) + ny * w1))
                p2 = (int(cx + ca * (rad + 21) + nx * w2), int(cy + sa * (rad + 21) + ny * w2))
                ctx.line((p0[0], p0[1], p1[0], p1[1]), fill=arm_main, width=5)
                ctx.line((p1[0], p1[1], p2[0], p2[1]), fill=arm_end, width=3)
                ctx.ellipse((p2[0] - 2, p2[1] - 2, p2[0] + 2, p2[1] + 2), fill=arm_end)

            hull = (255, 240, 255) if flashing else ((95, 55, 145) if active_guard else (50, 165, 110))
            rim = (220, 120, 255) if active_guard else (25, 95, 65)
            ctx.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=hull, outline=rim)

            eye_bg = (245, 220, 255) if active_guard else (245, 245, 220)
            ctx.ellipse((cx - 19, cy - 14, cx + 11, cy + 14), fill=eye_bg, outline=(30, 55, 40))
            dy_eye = max(-4, min(4, int((self.ship_y - cy) * 0.06)))
            ix, iy = cx - 6, cy + dy_eye
            iris = (245, 45, 185) if active_guard else (225, 65, 45)
            ctx.ellipse((ix - 8, iy - 8, ix + 8, iy + 8), fill=iris)
            ctx.ellipse((ix - 2, iy - 7, ix + 2, iy + 7), fill=(10, 5, 15))
            ctx.ellipse((ix - 5, iy - 5, ix - 2, iy - 2), fill=(255, 255, 255))

            if active_guard:
                bump = 2 if int(self.clock_acc * 12) % 2 == 0 else 0
                gr = rad + 7 + bump
                ctx.ellipse((cx - gr, cy - gr, cx + gr, cy + gr), outline=(215, 90, 255), width=3)
                ctx.ellipse((cx - gr + 4, cy - gr + 4, cx + gr - 4, cy + gr - 4), outline=(140, 235, 255), width=1)
        elif self.cur_lvl == 1:
            sway = int(math.sin(self.clock_acc * 8.0) * 2)
            skin = (255, 255, 220) if flashing else (130, 210, 70)
            edge = (85, 155, 45)
            ctx.ellipse((cx - rad, cy - rad + 7, cx + rad, cy + rad), fill=skin, outline=edge)
            ctx.ellipse((cx - rad + 3, cy - rad + 1, cx + rad - 4, cy + rad - 5), fill=skin, outline=edge)
            l_eye = (cx - 9, cy - rad - 6 + sway)
            r_eye = (cx + 2, cy - rad - 8 - sway)
            ctx.line((cx - 6, cy - rad + 5, l_eye[0], l_eye[1]), fill=skin, width=3)
            ctx.line((cx + 2, cy - rad + 4, r_eye[0], r_eye[1]), fill=skin, width=3)
            for ex, ey in (l_eye, r_eye):
                ctx.ellipse((ex - 5, ey - 5, ex + 5, ey + 5), fill=(255, 255, 240), outline=(45, 70, 35))
                ctx.ellipse((ex - 3, ey - 2, ex, ey + 2), fill=(15, 20, 15))
            if not flashing:
                ctx.chord((cx - 13, cy - 1, cx + 2, cy + 11), 0, 180, fill=(225, 75, 110), outline=(120, 30, 50))
                ctx.rectangle((cx - 9, cy + 4, cx - 6, cy + 7), fill=(255, 255, 255))
        else:
            band = (230, 195, 130)
            ctx.arc((cx - rad - 10, cy - 10, cx + rad + 10, cy + 10), 170, 355, fill=band, width=2)
            hull = (255, 240, 210) if flashing else (175, 95, 65)
            ctx.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=hull, outline=(255, 190, 140))
            if not flashing:
                ctx.ellipse((cx - 12, cy - 11, cx - 3, cy - 2), fill=(130, 65, 45))
                ctx.ellipse((cx + 2, cy - 5, cx + 13, cy + 6), fill=(135, 70, 48))
                ctx.ellipse((cx - 8, cy + 6, cx + 1, cy + 15), fill=(125, 60, 42))
                ctx.line((cx - rad + 4, cy - 2, cx - 6, cy + 2, cx - 10, cy + 10), fill=(255, 150, 70), width=2)
            ctx.arc((cx - rad - 10, cy - 10, cx + rad + 10, cy + 10), 5, 175, fill=band, width=2)
            sat_ang = self.clock_acc * 3.5
            sx = int(cx + math.cos(sat_ang) * (rad + 7))
            sy = int(cy + math.sin(sat_ang) * (rad - 6))
            ctx.rectangle((sx - 2, sy - 2, sx + 2, sy + 2), fill=(215, 175, 135))

    def paint_foe_shot(self, ctx, es):
        px, py, rad = int(es["x"]), int(es["y"]), int(es["rad"])
        tag = es["tag"]
        if tag == "beam":
            mag = max(1.0, math.hypot(es["vx"], es["vy"]))
            ux, uy = es["vx"] / mag, es["vy"] / mag
            a_x, a_y = int(px - ux * 10), int(py - uy * 10)
            b_x, b_y = int(px + ux * 10), int(py + uy * 10)
            ctx.line((a_x, a_y, b_x, b_y), fill=(215, 45, 235), width=5)
            ctx.line((a_x, a_y, b_x, b_y), fill=(255, 215, 255), width=2)
        elif tag == "chaos":
            ctx.ellipse((px - rad - 1, py - rad - 1, px + rad + 1, py + rad + 1), fill=(155, 35, 215), outline=(245, 150, 255))
            ctx.ellipse((px - rad // 2, py - rad // 2, px + rad // 2, py + rad // 2), fill=(110, 255, 185))
        elif tag == "goo":
            ctx.ellipse((px - rad, py - rad + 1, px + rad, py + rad - 1), fill=(135, 235, 55), outline=(70, 150, 25))
            ctx.ellipse((px - rad // 2, py - rad + 2, px + 2, py), fill=(215, 255, 130))
            ctx.ellipse((px + rad - 1, py - 3, px + rad + 4, py + 2), fill=(150, 245, 70))
            ctx.rectangle((px + rad + 4, py + 1, px + rad + 6, py + 3), fill=(195, 255, 110))
        else:
            verts = [
                (px - rad, py - rad // 3),
                (px - rad // 4, py - rad),
                (px + rad, py - rad // 2),
                (px + rad - 1, py + rad // 2),
                (px, py + rad),
                (px - rad + 1, py + rad // 2),
            ]
            ctx.polygon(verts, fill=(175, 115, 80), outline=(245, 200, 150))
            ctx.line((px + rad, py, px + rad + 5, py), fill=(255, 145, 60), width=2)

    def draw_frame(self):
        ctx = self.painter
        spec = LEVEL_DATA[self.cur_lvl]
        backdrop = (8, 12, 30) if self.mode == MODE_MENU else spec["sky"]

        ctx.rectangle((0, 0, SCREEN_SIZE, SCREEN_SIZE), fill=backdrop)
        for dx, dy, _, sz, tone in self.bg_dots:
            ctx.rectangle((int(dx), int(dy), int(dx + sz), int(dy + sz)), fill=tone)

        if self.mode == MODE_MENU:
            put_center_label(ctx, 44, "ASTRO DASH", TF_BIG, (90, 235, 255))
            put_center_label(ctx, 74, "SPACE SURVIVAL", TF_SMALL, (190, 200, 230))
            mx, my = SCREEN_SIZE // 2, 124
            ctx.polygon([(mx + 18, my), (mx - 14, my - 11), (mx - 8, my), (mx - 14, my + 11)], fill=(70, 220, 255), outline=(255, 255, 255))
            ctx.ellipse((mx - 2, my - 4, mx + 6, my + 4), fill=(255, 240, 120))
            put_center_label(ctx, 158, "JOYSTICK: UP / DOWN", TF_SMALL, (200, 210, 225))
            put_center_label(ctx, 174, "BTN1: ATTACK  BTN2: SHIELD", TF_SMALL, (200, 210, 225))
            if int(self.clock_acc * 2.5) % 2 == 0:
                put_center_label(ctx, 204, "PRESS ANY BUTTON", TF_MED, (255, 230, 80))
            self.lcd.image(self.canvas)
            return

        ctx.rectangle((0, 0, SCREEN_SIZE, TOP_BAR), fill=(12, 16, 30))
        ctx.line((0, TOP_BAR, SCREEN_SIZE, TOP_BAR), fill=(70, 95, 140), width=1)
        ctx.text((6, 7), f"S{spec['idx']}", font=TF_SMALL, fill=(140, 225, 255))

        for slot in range(self.life_cap):
            lx = 32 + slot * 11
            tone = (245, 70, 85) if slot < self.life else (55, 45, 55)
            ctx.rectangle((lx, 8, lx + 8, 18), fill=tone)

        ctx.text((94, 7), "E", font=TF_SMALL, fill=(255, 220, 80))
        for slot in range(self.charge_cap):
            ex = 106 + slot * 10
            tone = (255, 220, 60) if slot < self.charge else (55, 55, 45)
            ctx.rectangle((ex, 8, ex + 7, 18), fill=tone)

        ctx.text((166, 7), f"{self.pts:05d}", font=TF_SMALL, fill=(240, 245, 255))

        if self.foe is not None:
            pct = max(0.0, self.foe["hp"] / self.foe["hp_max"])
            guarded = self.foe["guard_left"] > 0.0
            edge_c = (225, 120, 255) if guarded else (220, 100, 120)
            fill_c = (195, 75, 255) if guarded else (255, 65, 90)
            ctx.rectangle((20, TOP_BAR + 4, SCREEN_SIZE - 20, TOP_BAR + 11), fill=(45, 18, 35), outline=edge_c)
            fill_w = int((SCREEN_SIZE - 42) * pct)
            if fill_w > 0:
                ctx.rectangle((21, TOP_BAR + 5, 21 + fill_w, TOP_BAR + 10), fill=fill_c)
            if guarded and int(self.clock_acc * 8) % 2 == 0:
                put_center_label(ctx, TOP_BAR + 13, "BOSS SHIELD!", TF_SMALL, (235, 150, 255))
        elif self.mode == MODE_RUN:
            ratio = min(1.0, self.wave_elapsed / spec["duration"])
            ctx.rectangle((0, SCREEN_SIZE - 3, int(SCREEN_SIZE * ratio), SCREEN_SIZE), fill=(70, 220, 255))

        beat = 1 if int(self.clock_acc * 6) % 2 == 0 else 0
        for ob in self.orbs:
            ox, oy, r = int(ob["x"]), int(ob["y"]), ob["rad"] + beat
            ctx.polygon([(ox, oy - r), (ox + r, oy), (ox, oy + r), (ox - r, oy)], fill=(255, 215, 50), outline=(255, 255, 220))

        for rk in self.rocks:
            rx, ry, r = int(rk["x"]), int(rk["y"]), int(rk["rad"])
            poly = [
                (rx - r, ry - r // 3),
                (rx - r // 3, ry - r),
                (rx + r // 2, ry - r),
                (rx + r, ry - r // 4),
                (rx + r, ry + r // 2),
                (rx + r // 3, ry + r),
                (rx - r // 2, ry + r),
                (rx - r, ry + r // 3),
            ]
            ctx.polygon(poly, fill=spec["rock_fill"], outline=spec["rock_edge"])

        if self.foe is not None:
            self.paint_foe(ctx, self.foe)

        for es in self.enemy_shots:
            self.paint_foe_shot(ctx, es)

        for ls in self.lasers:
            lx, ly = int(ls["x"]), int(ls["y"])
            ctx.rectangle((lx - 9, ly - 3, lx + 9, ly + 3), fill=(80, 235, 255))
            ctx.rectangle((lx - 6, ly - 1, lx + 8, ly + 1), fill=(255, 255, 255))

        hide_ship = self.grace_left > 0.0 and (int(self.clock_acc * 16) % 2 == 0)
        if not hide_ship:
            sx, sy = int(self.ship_x), int(self.ship_y)
            jet = 15 if int(self.clock_acc * 20) % 2 == 0 else 11
            ctx.polygon([(sx - 9, sy - 4), (sx - 9 - jet, sy), (sx - 9, sy + 4)], fill=(255, 160, 40))
            ctx.polygon([(sx + 13, sy), (sx - 10, sy - 9), (sx - 6, sy), (sx - 10, sy + 9)], fill=(70, 220, 255), outline=(255, 255, 255))
            ctx.ellipse((sx - 1, sy - 3, sx + 5, sy + 3), fill=(255, 245, 140))
            if self.barrier_left > 0.0:
                ctx.ellipse((sx - 16, sy - 15, sx + 17, sy + 15), outline=(100, 245, 255), width=2)

        for sp in self.sparks:
            px, py = int(sp["x"]), int(sp["y"])
            ctx.rectangle((px - 2, py - 2, px + 2, py + 2), fill=sp["col"])

        if self.alert_left > 0.0 and self.mode == MODE_RUN:
            if int(self.clock_acc * 8) % 2 == 0:
                ctx.rectangle((18, 98, SCREEN_SIZE - 18, 146), fill=(90, 15, 25), outline=(255, 80, 80), width=2)
                put_center_label(ctx, 105, "WARNING!", TF_MED, (255, 230, 80))
                put_center_label(ctx, 125, spec["foe_title"], TF_SMALL, (255, 255, 255))

        if self.mode == MODE_DEFEAT:
            ctx.rectangle((16, 68, SCREEN_SIZE - 16, 178), fill=(42, 12, 18), outline=(255, 80, 95), width=2)
            put_center_label(ctx, 80, "GAME OVER", TF_BIG, (255, 90, 105))
            put_center_label(ctx, 114, f"STAGE {spec['idx']}  SCORE {self.pts}", TF_SMALL, (255, 225, 150))
            put_center_label(ctx, 146, "PRESS ANY BUTTON", TF_SMALL, (230, 210, 210))
        elif self.mode == MODE_VICTORY:
            ctx.rectangle((14, 68, SCREEN_SIZE - 14, 178), fill=(15, 36, 30), outline=(90, 255, 170), width=2)
            put_center_label(ctx, 80, "GAME CLEAR!", TF_BIG, (100, 255, 170))
            put_center_label(ctx, 114, f"SCORE: {self.pts}", TF_MED, (255, 235, 110))
            put_center_label(ctx, 146, "PRESS ANY BUTTON", TF_SMALL, (220, 240, 230))
        elif self.mode == MODE_INTERMISSION:
            ctx.rectangle((20, 82, SCREEN_SIZE - 20, 160), fill=(15, 28, 52), outline=(90, 235, 255), width=2)
            put_center_label(ctx, 94, "NEXT STAGE!", TF_BIG, (90, 235, 255))
            put_center_label(ctx, 126, f"STAGE {self.cur_lvl + 2} READY", TF_SMALL, (255, 230, 100))

        self.lcd.image(self.canvas)


def run_app():
    lcd = setup_display()
    app = SpaceRunnerApp(lcd)
    last_ts = time.monotonic()
    lag = 0.0
    print("Astro Dash started. Press Ctrl+C to stop.")
    try:
        while True:
            cur_ts = time.monotonic()
            lag += cur_ts - last_ts
            last_ts = cur_ts
            if lag > 0.25:
                lag = 0.0
            while lag >= LOGIC_DT:
                app.step_world(LOGIC_DT, cur_ts)
                lag -= LOGIC_DT
            app.draw_frame()
            remain = (1.0 / TARGET_FPS) - (time.monotonic() - cur_ts)
            if remain > 0.0:
                time.sleep(remain)
    except KeyboardInterrupt:
        lcd.image(Image.new("RGB", (SCREEN_SIZE, SCREEN_SIZE), (0, 0, 0)))
        print("\nStopped.")


if __name__ == "__main__":
    run_app()
