import time
import random
import math
import board
import digitalio
from PIL import Image, ImageDraw, ImageFont
from adafruit_rgb_display import st7789

# ==========================================
# 1. 디스플레이 및 하드웨어 입력 초기화
# ==========================================
W = H = 240
FPS = 20
STEP = 1.0 / 60.0  # 로직 60Hz 고정, 화면 20fps 렌더링
HUD_H = 28

cs = digitalio.DigitalInOut(board.CE0)
dc = digitalio.DigitalInOut(board.D25)
rst = digitalio.DigitalInOut(board.D24)

bl = digitalio.DigitalInOut(board.D26)
bl.switch_to_output()
bl.value = True

spi = board.SPI()
disp = st7789.ST7789(
    spi, width=W, height=H, rotation=0,
    x_offset=0, y_offset=80,
    cs=cs, dc=dc, rst=rst, baudrate=24000000
)


def make_input(pin):
    d = digitalio.DigitalInOut(pin)
    d.direction = digitalio.Direction.INPUT
    d.pull = digitalio.Pull.UP
    return d


class DebouncedButton:
    """물리 스위치 바운싱 방지용 디바운싱 + 에지 감지 클래스"""
    def __init__(self, pin, cooldown=0.22):
        self.io = make_input(pin)
        self.cooldown = cooldown
        self.last_trigger = 0.0
        self.was_pressed = False

    def is_held(self):
        return not self.io.value

    def just_pressed(self, now):
        pressed = not self.io.value
        triggered = False
        if pressed and not self.was_pressed:
            if now - self.last_trigger >= self.cooldown:
                triggered = True
                self.last_trigger = now
        self.was_pressed = pressed
        return triggered


# 조이스틱 핀 (상하 방향 보정 적용 완료)
BTN_UP = DebouncedButton(board.D22, cooldown=0.15)
BTN_DOWN = DebouncedButton(board.D17, cooldown=0.15)
BTN_LEFT = DebouncedButton(board.D27, cooldown=0.15)
BTN_RIGHT = DebouncedButton(board.D23, cooldown=0.15)
BTN_CENTER = DebouncedButton(board.D4, cooldown=0.25)

# 오른쪽 2개 버튼 (공격 / 방어막)
BTN_ATTACK = DebouncedButton(board.D5, cooldown=0.22)
BTN_SHIELD = DebouncedButton(board.D6, cooldown=0.30)

ALL_BUTTONS = [
    BTN_UP, BTN_DOWN, BTN_LEFT, BTN_RIGHT,
    BTN_CENTER, BTN_ATTACK, BTN_SHIELD
]


# ==========================================
# 2. 폰트 및 그리기 보조 함수
# ==========================================
def load_font(size):
    try:
        return ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size
        )
    except Exception:
        return ImageFont.load_default()


FONT_SM = load_font(11)
FONT_MD = load_font(15)
FONT_LG = load_font(22)


def draw_centered_text(draw, y, text, font, fill):
    try:
        bbox = draw.textbbox((0, 0), text, font=font)
        tw = bbox[2] - bbox[0]
    except AttributeError:
        tw = len(text) * 7
    draw.text((int((W - tw) // 2), int(y)), text, font=font, fill=fill)


# ==========================================
# 3. 스테이지 설정 (난이도 상향 + 개성별 보스)
# ==========================================
STAGES = [
    {
        "num": 1,
        "name": "ORBIT ZONE",
        "bg": (8, 12, 30),
        "obs_color": (165, 130, 100),
        "obs_outline": (225, 190, 155),
        "obs_speed": (95, 132),
        "obs_vy": 0.0,
        "obs_interval": 0.84,
        "wave_time": 13.0,
        "boss_name": "CRUMBLING PLANET",
        "boss_hp": 6,
        "boss_r": 23,
        "boss_target_x": 196.0,
        "boss_vy": 60,
        "boss_fire": 1.05,
        "boss_bullet_spd": 125,
        "boss_item_cd": 1.75,
    },
    {
        "num": 2,
        "name": "SLIME NEBULA",
        "bg": (18, 12, 32),
        "obs_color": (140, 195, 75),
        "obs_outline": (215, 255, 140),
        "obs_speed": (118, 160),
        "obs_vy": 26.0,
        "obs_interval": 0.68,
        "wave_time": 14.0,
        "boss_name": "SLIME ALIEN",
        "boss_hp": 8,
        "boss_r": 18,
        "boss_target_x": 198.0,
        "boss_vy": 88,
        "boss_fire": 0.96,
        "boss_bullet_spd": 138,
        "boss_item_cd": 1.60,
    },
    {
        "num": 3,
        "name": "CHAOS DIMENSION",
        "bg": (28, 8, 22),
        "obs_color": (215, 75, 105),
        "obs_outline": (255, 175, 210),
        "obs_speed": (140, 185),
        "obs_vy": 44.0,
        "obs_interval": 0.56,
        "wave_time": 15.0,
        "boss_name": "SHUMA-GORATH",
        "boss_hp": 14,
        "boss_r": 30,
        "boss_target_x": 186.0,
        "boss_vy": 82,
        "boss_fire": 0.92,
        "boss_bullet_spd": 150,
        "boss_item_cd": 1.35,
    },
]


# ==========================================
# 4. 게임 상태 관리
# ==========================================
class AstroDashGame:
    def __init__(self):
        self.img = Image.new("RGB", (W, H))
        self.draw = ImageDraw.Draw(self.img)

        # 패럴랙스 배경 별 (우 -> 좌 스크롤)
        self.stars = []
        for _ in range(36):
            layer = random.choice([1, 2])
            self.stars.append([
                random.uniform(0, W),
                random.uniform(HUD_H + 2, H - 2),
                40.0 if layer == 1 else 95.0,
                1 if layer == 1 else 2,
                (110, 120, 160) if layer == 1 else (235, 240, 255),
            ])

        self.state = "TITLE"
        self.state_timer = 0.0
        self.reset_game(keep_title=True)

    def reset_game(self, keep_title=False):
        self.stage_idx = 0
        self.score = 0
        self.max_hp = 5
        self.hp = self.max_hp
        self.max_energy = 5
        self.energy = 0

        self.px = 34.0
        self.py = (HUD_H + H) / 2.0
        self.p_speed = 152.0  # 높아진 난이도에 맞춰 반응성 향상
        self.shield_timer = 0.0
        self.invincible_timer = 0.0

        self.obstacles = []
        self.items = []
        self.player_shots = []
        self.boss_shots = []
        self.particles = []
        self.boss = None

        self.stage_timer = 0.0
        self.obs_spawn_cd = 0.7
        self.item_spawn_cd = 0.9
        self.warning_timer = 0.0
        self.anim_tick = 0.0

        self.state = "TITLE" if keep_title else "PLAYING"
        self.state_timer = 0.0

    def start_next_stage(self):
        self.stage_idx += 1
        self.hp = min(self.max_hp, self.hp + 1)
        self.obstacles.clear()
        self.items.clear()
        self.player_shots.clear()
        self.boss_shots.clear()
        self.boss = None
        self.stage_timer = 0.0
        self.obs_spawn_cd = 0.85
        self.item_spawn_cd = 1.0
        self.warning_timer = 0.0
        self.state = "PLAYING"
        self.state_timer = 0.0

    def spawn_particles(self, x, y, color, count=7):
        for _ in range(count):
            ang = random.uniform(0, math.pi * 2)
            spd = random.uniform(35, 115)
            self.particles.append({
                "x": x, "y": y,
                "vx": math.cos(ang) * spd,
                "vy": math.sin(ang) * spd,
                "life": random.uniform(0.18, 0.40),
                "color": color,
            })

    def spawn_boss(self, cfg):
        self.boss = {
            "x": float(W + cfg["boss_r"] + 16),
            "target_x": cfg["boss_target_x"],
            "y": (HUD_H + H) / 2.0,
            "vy": float(cfg["boss_vy"]),
            "r": cfg["boss_r"],
            "hp": cfg["boss_hp"],
            "max_hp": cfg["boss_hp"],
            "fire_cd": 0.9,
            "pattern_toggle": 0,
            "hit_flash": 0.0,
            "entering": True,
            # 3단계 슈마고라스 전용 방어막 상태
            "shield_timer": 0.0,
            "shield_cd": 0.0,
            "shield_triggered": False,
        }

    def damage_player(self):
        if self.shield_timer > 0 or self.invincible_timer > 0:
            return
        self.hp -= 1
        self.invincible_timer = 1.05
        self.spawn_particles(self.px, self.py, (255, 80, 80), 10)
        if self.hp <= 0:
            self.hp = 0
            self.state = "GAME_OVER"
            self.state_timer = 0.0

    def any_button_triggered(self, now):
        triggered = False
        for b in ALL_BUTTONS:
            if b.just_pressed(now):
                triggered = True
        return triggered

    # --------------------------------------
    # 로직 업데이트 (60Hz)
    # --------------------------------------
    def update(self, dt, now):
        self.anim_tick += dt
        self.state_timer += dt

        # 배경 별 스크롤
        speed_mult = 1.0 + (self.stage_idx * 0.30 if self.state == "PLAYING" else 0.0)
        for s in self.stars:
            s[0] -= s[2] * speed_mult * dt
            if s[0] < 0:
                s[0] = W + 2
                s[1] = random.uniform(HUD_H + 2, H - 2)

        # 파티클 업데이트 및 만료 객체 즉시 해제
        for p in self.particles:
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            p["life"] -= dt
        self.particles = [p for p in self.particles if p["life"] > 0]

        if self.state in ("TITLE", "GAME_OVER", "CLEAR"):
            pressed = self.any_button_triggered(now)
            if self.state_timer > 0.6 and pressed:
                self.reset_game(keep_title=False)
            return

        if self.state == "NEXT_STAGE":
            pressed = self.any_button_triggered(now)
            if self.state_timer >= 2.5 or (self.state_timer > 0.8 and pressed):
                self.start_next_stage()
            return

        cfg = STAGES[self.stage_idx]

        # 1) 플레이어 상하 이동
        if BTN_UP.is_held():
            self.py -= self.p_speed * dt
        if BTN_DOWN.is_held():
            self.py += self.p_speed * dt
        self.py = max(HUD_H + 14, min(H - 14, self.py))

        # 2) 공격 / 방어막 버튼 입력 (디바운싱 적용)
        if BTN_ATTACK.just_pressed(now):
            if self.energy > 0:
                self.energy -= 1
                self.player_shots.append({
                    "x": self.px + 14,
                    "y": self.py,
                    "vx": 275.0,
                })

        if BTN_SHIELD.just_pressed(now):
            if self.energy > 0 and self.shield_timer <= 0:
                self.energy -= 1
                self.shield_timer = 3.2

        if self.shield_timer > 0:
            self.shield_timer = max(0.0, self.shield_timer - dt)
        if self.invincible_timer > 0:
            self.invincible_timer = max(0.0, self.invincible_timer - dt)

        # 3) 일반 장애물 웨이브 및 보스 등장
        if self.boss is None:
            if self.warning_timer > 0:
                self.warning_timer -= dt
                if self.warning_timer <= 0:
                    self.spawn_boss(cfg)
            else:
                self.stage_timer += dt
                self.obs_spawn_cd -= dt
                if self.obs_spawn_cd <= 0:
                    r = random.randint(9, 15)
                    spd = random.uniform(*cfg["obs_speed"])
                    vy = random.uniform(-cfg["obs_vy"], cfg["obs_vy"])
                    self.obstacles.append({
                        "x": float(W + r + 4),
                        "y": random.uniform(HUD_H + r + 6, H - r - 6),
                        "vx": -spd,
                        "vy": vy,
                        "r": r,
                    })
                    self.obs_spawn_cd = cfg["obs_interval"] * random.uniform(0.70, 1.15)

                if self.stage_timer >= cfg["wave_time"]:
                    self.warning_timer = 1.8

        # 4) 아이템 생성
        self.item_spawn_cd -= dt
        if self.item_spawn_cd <= 0:
            self.items.append({
                "x": float(W + 12),
                "y": random.uniform(HUD_H + 18, H - 18),
                "vx": -78.0,
                "r": 8,
            })
            self.item_spawn_cd = cfg["boss_item_cd"] if self.boss else 2.2

        # 5) 장애물 이동 및 충돌 체크
        alive_obs = []
        for o in self.obstacles:
            o["x"] += o["vx"] * dt
            o["y"] += o["vy"] * dt
            if o["y"] < HUD_H + o["r"] + 2 or o["y"] > H - o["r"] - 2:
                o["vy"] = -o["vy"]
            if o["x"] < -o["r"] - 6:
                continue

            if abs(o["x"] - self.px) < (o["r"] + 9) and abs(o["y"] - self.py) < (o["r"] + 8):
                if self.shield_timer > 0:
                    self.spawn_particles(o["x"], o["y"], (80, 235, 255), 8)
                    self.score += 30
                else:
                    self.damage_player()
                continue
            alive_obs.append(o)
        self.obstacles = alive_obs

        # 6) 아이템 이동 및 획득 체크
        alive_items = []
        for it in self.items:
            it["x"] += it["vx"] * dt
            if it["x"] < -14:
                continue
            if abs(it["x"] - self.px) < 18 and abs(it["y"] - self.py) < 18:
                self.energy = min(self.max_energy, self.energy + 1)
                self.score += 25
                self.spawn_particles(it["x"], it["y"], (255, 225, 80), 6)
                continue
            alive_items.append(it)
        self.items = alive_items

        # 7) 보스 AI, 방어막 기믹 및 고유 공격 패턴
        if self.boss is not None:
            b = self.boss
            if b["hit_flash"] > 0:
                b["hit_flash"] = max(0.0, b["hit_flash"] - dt)

            if b["entering"]:
                b["x"] -= 68.0 * dt
                if b["x"] <= b["target_x"]:
                    b["x"] = b["target_x"]
                    b["entering"] = False
            else:
                # 3단계 슈마고라스: 체력 절반 이하 시 방어막 발동 및 타이머 관리
                if self.stage_idx == 2:
                    if b["shield_timer"] > 0:
                        b["shield_timer"] = max(0.0, b["shield_timer"] - dt)
                        if b["shield_timer"] == 0:
                            b["shield_cd"] = 10.0  # 방어막 종료 후 10초 뒤 재발동 가능
                    else:
                        if b["shield_cd"] > 0:
                            b["shield_cd"] = max(0.0, b["shield_cd"] - dt)
                        if b["hp"] <= b["max_hp"] * 0.5 and (not b["shield_triggered"] or b["shield_cd"] <= 0):
                            b["shield_timer"] = 5.0
                            b["shield_triggered"] = True
                            b["fire_cd"] = 0.25  # 방어막 전개 직후 즉시 맹공
                            self.spawn_particles(b["x"], b["y"], (215, 90, 255), 16)

                # 보스 상하 이동 (방어막 전개 중 속도 증가)
                move_mult = 1.30 if b["shield_timer"] > 0 else 1.0
                b["y"] += b["vy"] * move_mult * dt
                min_y = HUD_H + b["r"] + 12
                max_y = H - b["r"] - 6
                if b["y"] < min_y:
                    b["y"] = min_y
                    b["vy"] = abs(b["vy"])
                elif b["y"] > max_y:
                    b["y"] = max_y
                    b["vy"] = -abs(b["vy"])

                # 보스 공격 발사
                b["fire_cd"] -= dt
                if b["fire_cd"] <= 0:
                    spd = cfg["boss_bullet_spd"]
                    bx, by = b["x"] - b["r"] + 2, b["y"]

                    if self.stage_idx == 0:
                        # 1단계 행성 보스: 표면 여러 지점에서 떨어져 나오는 암석 파편
                        chunks = 2 if b["pattern_toggle"] % 2 == 0 else 1
                        for _ in range(chunks):
                            sy = by + random.uniform(-b["r"] + 4, b["r"] - 4)
                            self.boss_shots.append({
                                "x": bx + random.uniform(-4, 6),
                                "y": sy,
                                "vx": -spd * random.uniform(0.90, 1.25),
                                "vy": random.uniform(-28.0, 28.0),
                                "r": random.randint(5, 8),
                                "kind": "debris",
                            })
                        b["pattern_toggle"] += 1
                        b["fire_cd"] = cfg["boss_fire"]

                    elif self.stage_idx == 1:
                        # 2단계 미니 외계인(워메몬 느낌): 연두색 외계 오물 2~3갈래 발사
                        if b["pattern_toggle"] % 2 == 0:
                            angles = (-46.0, 46.0)
                        else:
                            angles = (-62.0, 0.0, 62.0)
                        for vy in angles:
                            self.boss_shots.append({
                                "x": bx,
                                "y": by + 3,
                                "vx": -spd * random.uniform(0.92, 1.10),
                                "vy": vy,
                                "r": 6,
                                "kind": "sludge",
                            })
                        b["pattern_toggle"] += 1
                        b["fire_cd"] = cfg["boss_fire"]

                    else:
                        # 3단계 슈마고라스: 차원 마력탄 + 외눈 아이빔 (방어막 중 대폭 강화)
                        dx = self.px - bx
                        dy = self.py - by
                        dist = max(1.0, math.hypot(dx, dy))

                        if b["shield_timer"] > 0:
                            # 방어막 광폭화 패턴: 4갈래 마력탄 <-> 3연발 확산 아이빔
                            if b["pattern_toggle"] % 2 == 0:
                                for vy in (-82.0, -28.0, 28.0, 82.0):
                                    self.boss_shots.append({
                                        "x": bx, "y": by,
                                        "vx": -spd * 1.12, "vy": vy,
                                        "r": 6, "kind": "eldritch_orb",
                                    })
                            else:
                                base_ang = math.atan2(dy, dx)
                                for offset in (-0.24, 0.0, 0.24):
                                    ang = base_ang + offset
                                    bspd = spd * 1.32
                                    self.boss_shots.append({
                                        "x": bx, "y": by,
                                        "vx": math.cos(ang) * bspd,
                                        "vy": math.sin(ang) * bspd,
                                        "r": 6, "kind": "eye_beam",
                                    })
                            b["fire_cd"] = cfg["boss_fire"] * 0.56
                        else:
                            # 기본 패턴: 3갈래 마력탄 <-> 고속 조준 아이빔
                            if b["pattern_toggle"] % 2 == 0:
                                for vy in (-62.0, 0.0, 62.0):
                                    self.boss_shots.append({
                                        "x": bx, "y": by,
                                        "vx": -spd, "vy": vy,
                                        "r": 6, "kind": "eldritch_orb",
                                    })
                            else:
                                bspd = spd * 1.25
                                self.boss_shots.append({
                                    "x": bx, "y": by,
                                    "vx": (dx / dist) * bspd,
                                    "vy": (dy / dist) * bspd,
                                    "r": 6, "kind": "eye_beam",
                                })
                            b["fire_cd"] = cfg["boss_fire"]
                        b["pattern_toggle"] += 1

        # 8) 보스 투사체 이동 및 충돌 체크 (화면 밖 즉시 제거)
        alive_bshots = []
        for bs in self.boss_shots:
            bs["x"] += bs["vx"] * dt
            bs["y"] += bs["vy"] * dt
            if bs["x"] < -14 or bs["y"] < HUD_H - 6 or bs["y"] > H + 14:
                continue
            if abs(bs["x"] - self.px) < (bs["r"] + 7) and abs(bs["y"] - self.py) < (bs["r"] + 7):
                if self.shield_timer > 0:
                    self.spawn_particles(bs["x"], bs["y"], (80, 235, 255), 5)
                else:
                    self.damage_player()
                continue
            alive_bshots.append(bs)
        self.boss_shots = alive_bshots

        # 9) 플레이어 공격 투사체 이동 및 적중 처리
        alive_pshots = []
        for ps in self.player_shots:
            ps["x"] += ps["vx"] * dt
            if ps["x"] > W + 14:
                continue

            hit = False
            # 일반 장애물 파괴
            for i, o in enumerate(self.obstacles):
                if abs(ps["x"] - o["x"]) < (o["r"] + 8) and abs(ps["y"] - o["y"]) < (o["r"] + 6):
                    self.spawn_particles(o["x"], o["y"], cfg["obs_outline"], 9)
                    self.obstacles.pop(i)
                    self.score += 50
                    hit = True
                    break

            # 보스 타격 (3단계 방어막 상태면 피해 무효화)
            if not hit and self.boss is not None and not self.boss["entering"]:
                b = self.boss
                if abs(ps["x"] - b["x"]) < (b["r"] + 8) and abs(ps["y"] - b["y"]) < (b["r"] + 8):
                    hit = True
                    if b["shield_timer"] > 0:
                        self.spawn_particles(ps["x"], ps["y"], (225, 110, 255), 8)
                    else:
                        b["hp"] -= 1
                        b["hit_flash"] = 0.12
                        self.score += 40
                        self.spawn_particles(ps["x"], ps["y"], (255, 220, 100), 8)
                        if b["hp"] <= 0:
                            self.spawn_particles(b["x"], b["y"], (255, 140, 60), 24)
                            self.score += 350 * (self.stage_idx + 1)
                            self.boss = None
                            self.boss_shots.clear()
                            if self.stage_idx < len(STAGES) - 1:
                                self.state = "NEXT_STAGE"
                            else:
                                self.state = "CLEAR"
                            self.state_timer = 0.0

            if not hit:
                alive_pshots.append(ps)
        self.player_shots = alive_pshots

    # --------------------------------------
    # 보스별 전용 그리기 함수
    # --------------------------------------
    def draw_boss(self, d, b):
        bx, by, br = int(b["x"]), int(b["y"]), int(b["r"])
        flash = b["hit_flash"] > 0

        if self.stage_idx == 0:
            # 1단계: 파편이 떨어져 나오는 거대 행성
            ring_col = (230, 195, 130)
            d.arc((bx - br - 10, by - 10, bx + br + 10, by + 10), 170, 355, fill=ring_col, width=2)

            body = (255, 240, 210) if flash else (175, 95, 65)
            outline = (255, 190, 140)
            d.ellipse((bx - br, by - br, bx + br, by + br), fill=body, outline=outline)

            if not flash:
                # 행성 크레이터 및 균열
                d.ellipse((bx - 12, by - 11, bx - 3, by - 2), fill=(130, 65, 45))
                d.ellipse((bx + 2, by - 5, bx + 13, by + 6), fill=(135, 70, 48))
                d.ellipse((bx - 8, by + 6, bx + 1, by + 15), fill=(125, 60, 42))
                d.line((bx - br + 4, by - 2, bx - 6, by + 2, bx - 10, by + 10), fill=(255, 150, 70), width=2)

            # 앞쪽 행성 고리 및 떠다니는 작은 파편
            d.arc((bx - br - 10, by - 10, bx + br + 10, by + 10), 5, 175, fill=ring_col, width=2)
            orb_ang = self.anim_tick * 3.5
            px1 = int(bx + math.cos(orb_ang) * (br + 7))
            py1 = int(by + math.sin(orb_ang) * (br - 6))
            d.rectangle((px1 - 2, py1 - 2, px1 + 2, py1 + 2), fill=(215, 175, 135))

        elif self.stage_idx == 1:
            # 2단계: 워메몬 스타일 미니 외계인
            wobble = int(math.sin(self.anim_tick * 8.0) * 2)
            body = (255, 255, 220) if flash else (130, 210, 70)
            dark = (85, 155, 45)

            # 말랑한 민달팽이형 몸통
            d.ellipse((bx - br, by - br + 7, bx + br, by + br), fill=body, outline=dark)
            d.ellipse((bx - br + 3, by - br + 1, bx + br - 4, by + br - 5), fill=body, outline=dark)

            # 위로 튀어나온 두 눈 줄기 + 큰 눈알
            e1x, e1y = bx - 9, by - br - 6 + wobble
            e2x, e2y = bx + 2, by - br - 8 - wobble
            d.line((bx - 6, by - br + 5, e1x, e1y), fill=body, width=3)
            d.line((bx + 2, by - br + 4, e2x, e2y), fill=body, width=3)

            for ex, ey in ((e1x, e1y), (e2x, e2y)):
                d.ellipse((ex - 5, ey - 5, ex + 5, ey + 5), fill=(255, 255, 240), outline=(45, 70, 35))
                d.ellipse((ex - 3, ey - 2, ex, ey + 2), fill=(15, 20, 15))

            # 큼직한 분홍 입
            if not flash:
                d.chord((bx - 13, by - 1, bx + 2, by + 11), 0, 180, fill=(225, 75, 110), outline=(120, 30, 50))
                d.rectangle((bx - 9, by + 4, bx - 6, by + 7), fill=(255, 255, 255))

        else:
            # 3단계: 슈마고라스 (촉수 + 거대 외눈 + 반피 방어막)
            shielded = b["shield_timer"] > 0

            # 꿈틀거리는 촉수 8개
            t_col = (155, 70, 225) if shielded else (42, 145, 95)
            t_tip = (230, 135, 255) if shielded else (85, 205, 135)
            for i in range(8):
                ang = (math.pi * 2.0 * i / 8.0) + 0.25
                ca, sa = math.cos(ang), math.sin(ang)
                px_perp, py_perp = -sa, ca
                wave1 = math.sin(self.anim_tick * 6.5 + i * 1.1) * 5.0
                wave2 = math.sin(self.anim_tick * 6.5 + i * 1.1 + 1.4) * 9.0

                x0 = int(bx + ca * (br - 3))
                y0 = int(by + sa * (br - 3))
                x1 = int(bx + ca * (br + 10) + px_perp * wave1)
                y1 = int(by + sa * (br + 10) + py_perp * wave1)
                x2 = int(bx + ca * (br + 21) + px_perp * wave2)
                y2 = int(by + sa * (br + 21) + py_perp * wave2)

                d.line((x0, y0, x1, y1), fill=t_col, width=5)
                d.line((x1, y1, x2, y2), fill=t_tip, width=3)
                d.ellipse((x2 - 2, y2 - 2, x2 + 2, y2 + 2), fill=t_tip)

            # 거대 원형 몸체
            body = (255, 240, 255) if flash else ((95, 55, 145) if shielded else (50, 165, 110))
            outline = (220, 120, 255) if shielded else (25, 95, 65)
            d.ellipse((bx - br, by - br, bx + br, by + br), fill=body, outline=outline)

            # 중앙 거대 외눈 (플레이어 Y 좌표를 살짝 따라감)
            sclera = (245, 220, 255) if shielded else (245, 245, 220)
            d.ellipse((bx - 19, by - 14, bx + 11, by + 14), fill=sclera, outline=(30, 55, 40))

            look_y = max(-4, min(4, int((self.py - by) * 0.06)))
            iris_x, iris_y = bx - 6, by + look_y
            iris_col = (245, 45, 185) if shielded else (225, 65, 45)
            d.ellipse((iris_x - 8, iris_y - 8, iris_x + 8, iris_y + 8), fill=iris_col)
            # 세로로 찢어진 검은 동공
            d.ellipse((iris_x - 2, iris_y - 7, iris_x + 2, iris_y + 7), fill=(10, 5, 15))
            d.ellipse((iris_x - 5, iris_y - 5, iris_x - 2, iris_y - 2), fill=(255, 255, 255))

            # 반피 이하 마력 방어막 이펙트
            if shielded:
                pulse = 2 if int(self.anim_tick * 12) % 2 == 0 else 0
                sr = br + 7 + pulse
                d.ellipse((bx - sr, by - sr, bx + sr, by + sr), outline=(215, 90, 255), width=3)
                d.ellipse((bx - sr + 4, by - sr + 4, bx + sr - 4, by + sr - 4), outline=(140, 235, 255), width=1)

    def draw_boss_shot(self, d, bs):
        x, y, r = int(bs["x"]), int(bs["y"]), int(bs["r"])
        kind = bs.get("kind", "debris")

        if kind == "debris":
            # 1단계: 행성에서 떨어져 나오는 거친 암석 파편
            pts = [
                (x - r, y - r // 3), (x - r // 4, y - r),
                (x + r, y - r // 2), (x + r - 1, y + r // 2),
                (x, y + r), (x - r + 1, y + r // 2),
            ]
            d.polygon(pts, fill=(175, 115, 80), outline=(245, 200, 150))
            # 파편 뒤쪽 마찰 불꽃 꼬리
            d.line((x + r, y, x + r + 5, y), fill=(255, 145, 60), width=2)

        elif kind == "sludge":
            # 2단계: 연두색 외계 오물 방울 그래픽
            d.ellipse((x - r, y - r + 1, x + r, y + r - 1), fill=(135, 235, 55), outline=(70, 150, 25))
            d.ellipse((x - r // 2, y - r + 2, x + 2, y), fill=(215, 255, 130))
            # 뒤로 흘러내리는 작은 오물 방울
            d.ellipse((x + r - 1, y - 3, x + r + 4, y + 2), fill=(150, 245, 70))
            d.rectangle((x + r + 4, y + 1, x + r + 6, y + 3), fill=(195, 255, 110))

        elif kind == "eldritch_orb":
            # 3단계 슈마고라스: 차원 마력 구체
            d.ellipse((x - r - 1, y - r - 1, x + r + 1, y + r + 1), fill=(155, 35, 215), outline=(245, 150, 255))
            d.ellipse((x - r // 2, y - r // 2, x + r // 2, y + r // 2), fill=(110, 255, 185))

        elif kind == "eye_beam":
            # 3단계 슈마고라스: 고속 마력 아이빔 레이저
            spd = max(1.0, math.hypot(bs["vx"], bs["vy"]))
            ux, uy = bs["vx"] / spd, bs["vy"] / spd
            x1, y1 = int(x - ux * 10), int(y - uy * 10)
            x2, y2 = int(x + ux * 10), int(y + uy * 10)
            d.line((x1, y1, x2, y2), fill=(215, 45, 235), width=5)
            d.line((x1, y1, x2, y2), fill=(255, 215, 255), width=2)

    # --------------------------------------
    # 화면 렌더링 (20fps)
    # --------------------------------------
    def render(self):
        d = self.draw
        cfg = STAGES[self.stage_idx]
        bg = (8, 12, 30) if self.state == "TITLE" else cfg["bg"]

        # 배경 및 별
        d.rectangle((0, 0, W, H), fill=bg)
        for sx, sy, _, sz, col in self.stars:
            d.rectangle((int(sx), int(sy), int(sx + sz), int(sy + sz)), fill=col)

        # 타이틀 화면
        if self.state == "TITLE":
            draw_centered_text(d, 44, "ASTRO DASH", FONT_LG, (90, 235, 255))
            draw_centered_text(d, 74, "SPACE SURVIVAL", FONT_SM, (190, 200, 230))
            cx, cy = W // 2, 124
            d.polygon([(cx + 18, cy), (cx - 14, cy - 11), (cx - 8, cy), (cx - 14, cy + 11)],
                      fill=(70, 220, 255), outline=(255, 255, 255))
            d.ellipse((cx - 2, cy - 4, cx + 6, cy + 4), fill=(255, 240, 120))
            draw_centered_text(d, 158, "JOYSTICK: UP / DOWN", FONT_SM, (200, 210, 225))
            draw_centered_text(d, 174, "BTN1: ATTACK  BTN2: SHIELD", FONT_SM, (200, 210, 225))
            if int(self.anim_tick * 2.5) % 2 == 0:
                draw_centered_text(d, 204, "PRESS ANY BUTTON", FONT_MD, (255, 230, 80))
            disp.image(self.img)
            return

        # 상단 HUD 바
        d.rectangle((0, 0, W, HUD_H), fill=(12, 16, 30))
        d.line((0, HUD_H, W, HUD_H), fill=(70, 95, 140), width=1)
        d.text((6, 7), f"S{cfg['num']}", font=FONT_SM, fill=(140, 225, 255))

        # 체력(HP) 게이지
        for i in range(self.max_hp):
            hx = 32 + i * 11
            col = (245, 70, 85) if i < self.hp else (55, 45, 55)
            d.rectangle((hx, 8, hx + 8, 18), fill=col)

        # 아이템 에너지(EN) 게이지
        d.text((94, 7), "E", font=FONT_SM, fill=(255, 220, 80))
        for i in range(self.max_energy):
            ex = 106 + i * 10
            col = (255, 220, 60) if i < self.energy else (55, 55, 45)
            d.rectangle((ex, 8, ex + 7, 18), fill=col)

        # 점수
        d.text((166, 7), f"{self.score:05d}", font=FONT_SM, fill=(240, 245, 255))

        # 보스 체력바 (방어막 중 보라색 경고 표시)
        if self.boss is not None:
            ratio = max(0.0, self.boss["hp"] / self.boss["max_hp"])
            shielded = self.boss["shield_timer"] > 0
            bar_outline = (225, 120, 255) if shielded else (220, 100, 120)
            bar_fill = (195, 75, 255) if shielded else (255, 65, 90)
            d.rectangle((20, HUD_H + 4, W - 20, HUD_H + 11), fill=(45, 18, 35), outline=bar_outline)
            bar_w = int((W - 42) * ratio)
            if bar_w > 0:
                d.rectangle((21, HUD_H + 5, 21 + bar_w, HUD_H + 10), fill=bar_fill)
            if shielded and int(self.anim_tick * 8) % 2 == 0:
                draw_centered_text(d, HUD_H + 13, "BOSS SHIELD!", FONT_SM, (235, 150, 255))
        elif self.state == "PLAYING":
            prog = min(1.0, self.stage_timer / cfg["wave_time"])
            d.rectangle((0, H - 3, int(W * prog), H), fill=(70, 220, 255))

        # 아이템(에너지 오브)
        pulse = 1 if int(self.anim_tick * 6) % 2 == 0 else 0
        for it in self.items:
            ix, iy, r = int(it["x"]), int(it["y"]), it["r"] + pulse
            d.polygon(
                [(ix, iy - r), (ix + r, iy), (ix, iy + r), (ix - r, iy)],
                fill=(255, 215, 50), outline=(255, 255, 220)
            )

        # 일반 장애물
        for o in self.obstacles:
            ox, oy, r = int(o["x"]), int(o["y"]), int(o["r"])
            pts = [
                (ox - r, oy - r // 3), (ox - r // 3, oy - r),
                (ox + r // 2, oy - r), (ox + r, oy - r // 4),
                (ox + r, oy + r // 2), (ox + r // 3, oy + r),
                (ox - r // 2, oy + r), (ox - r, oy + r // 3),
            ]
            d.polygon(pts, fill=cfg["obs_color"], outline=cfg["obs_outline"])

        # 보스 및 보스 투사체
        if self.boss is not None:
            self.draw_boss(d, self.boss)

        for bs in self.boss_shots:
            self.draw_boss_shot(d, bs)

        # 플레이어 공격 투사체
        for ps in self.player_shots:
            x, y = int(ps["x"]), int(ps["y"])
            d.rectangle((x - 9, y - 3, x + 9, y + 3), fill=(80, 235, 255))
            d.rectangle((x - 6, y - 1, x + 8, y + 1), fill=(255, 255, 255))

        # 플레이어 우주선
        blink_skip = (self.invincible_timer > 0 and int(self.anim_tick * 16) % 2 == 0)
        if not blink_skip:
            px, py = int(self.px), int(self.py)
            flame = 15 if int(self.anim_tick * 20) % 2 == 0 else 11
            d.polygon([(px - 9, py - 4), (px - 9 - flame, py), (px - 9, py + 4)], fill=(255, 160, 40))
            d.polygon(
                [(px + 13, py), (px - 10, py - 9), (px - 6, py), (px - 10, py + 9)],
                fill=(70, 220, 255), outline=(255, 255, 255)
            )
            d.ellipse((px - 1, py - 3, px + 5, py + 3), fill=(255, 245, 140))

            if self.shield_timer > 0:
                d.ellipse((px - 16, py - 15, px + 17, py + 15), outline=(100, 245, 255), width=2)

        # 폭발 파티클
        for p in self.particles:
            px, py = int(p["x"]), int(p["y"])
            d.rectangle((px - 2, py - 2, px + 2, py + 2), fill=p["color"])

        # 보스 등장 경고
        if self.state == "PLAYING" and self.warning_timer > 0:
            if int(self.anim_tick * 8) % 2 == 0:
                d.rectangle((18, 98, W - 18, 146), fill=(90, 15, 25), outline=(255, 80, 80), width=2)
                draw_centered_text(d, 105, "WARNING!", FONT_MD, (255, 230, 80))
                draw_centered_text(d, 125, cfg["boss_name"], FONT_SM, (255, 255, 255))

        # 스테이지 전환 / 엔딩 오버레이
        if self.state == "NEXT_STAGE":
            d.rectangle((20, 82, W - 20, 160), fill=(15, 28, 52), outline=(90, 235, 255), width=2)
            draw_centered_text(d, 94, "NEXT STAGE!", FONT_LG, (90, 235, 255))
            draw_centered_text(d, 126, f"STAGE {self.stage_idx + 2} READY", FONT_SM, (255, 230, 100))

        elif self.state == "CLEAR":
            d.rectangle((14, 68, W - 14, 178), fill=(15, 36, 30), outline=(90, 255, 170), width=2)
            draw_centered_text(d, 80, "GAME CLEAR!", FONT_LG, (100, 255, 170))
            draw_centered_text(d, 114, f"SCORE: {self.score}", FONT_MD, (255, 235, 110))
            draw_centered_text(d, 146, "PRESS ANY BUTTON", FONT_SM, (220, 240, 230))

        elif self.state == "GAME_OVER":
            d.rectangle((16, 68, W - 16, 178), fill=(42, 12, 18), outline=(255, 80, 95), width=2)
            draw_centered_text(d, 80, "GAME OVER", FONT_LG, (255, 90, 105))
            draw_centered_text(d, 114, f"STAGE {cfg['num']}  SCORE {self.score}", FONT_SM, (255, 225, 150))
            draw_centered_text(d, 146, "PRESS ANY BUTTON", FONT_SM, (230, 210, 210))

        disp.image(self.img)


# ==========================================
# 5. 메인 게임 루프 실행
# ==========================================
def main():
    game = AstroDashGame()
    prev = time.monotonic()
    acc = 0.0

    print("Astro Dash 실행 중... 종료하려면 터미널에서 Ctrl+C 를 누르세요.")
    try:
        while True:
            now = time.monotonic()
            acc += now - prev
            prev = now
            if acc > 0.25:
                acc = 0.0

            while acc >= STEP:
                game.update(STEP, now)
                acc -= STEP

            game.render()

            sleep_time = (1.0 / FPS) - (time.monotonic() - now)
            if sleep_time > 0:
                time.sleep(sleep_time)
    except KeyboardInterrupt:
        disp.image(Image.new("RGB", (W, H), (0, 0, 0)))
        print("\nAstro Dash를 정상 종료했습니다.")


if __name__ == "__main__":
    main()