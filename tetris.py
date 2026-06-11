#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Terminal Tetris  —  외부 의존성 없이 터미널에서 즐기는 테트리스.

실행:   python tetris.py
테스트: python tetris.py --test   (게임 로직 자가 검증)

조작:
  ←/→        이동             ↓      소프트 드롭
  ↑ 또는 X   시계 회전        Z      반시계 회전
  Space      하드 드롭        C      홀드
  P          일시정지         Q/Esc  종료

난이도: 10줄마다 레벨 +1, 그리고 줄을 못 지워도 45초마다 레벨 +1 (더 높은 쪽 적용).
레벨이 오르면 낙하 속도와 점수 배율이 함께 오른다.
"""

import json
import os
import random
import shutil
import sys
import time
import unicodedata
from pathlib import Path

IS_WIN = os.name == "nt"
if IS_WIN:
    import ctypes
    import msvcrt
else:
    import select
    import termios
    import tty

# 콘솔이 cp949 등 레거시 코드페이지일 때도 유니코드 출력이 깨지지 않게 함
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ───────────────────────── 게임 상수 ─────────────────────────

W, H = 10, 20                  # 보드 크기 (가로 x 세로, 보이는 영역)
LOCK_DELAY = 0.5               # 바닥에 닿은 뒤 고정까지의 유예(초)
MAX_LOCK_RESETS = 15           # 이동/회전으로 고정을 미룰 수 있는 최대 횟수
MIN_GRAVITY = 0.03             # 중력 간격 하한(초)
LEVEL_UP_SECONDS = 45          # 줄을 못 지워도 이 시간마다 레벨 +1 (시간 난이도)
SCORE_FILE = Path(__file__).with_name("tetris_scores.json")

# 스폰 상태의 블록 모양 (박스 좌표, y는 아래 방향)
SHAPES = {
    "I": ([(0, 1), (1, 1), (2, 1), (3, 1)], 4),
    "J": ([(0, 0), (0, 1), (1, 1), (2, 1)], 3),
    "L": ([(2, 0), (0, 1), (1, 1), (2, 1)], 3),
    "O": ([(0, 0), (1, 0), (0, 1), (1, 1)], 2),
    "S": ([(1, 0), (2, 0), (0, 1), (1, 1)], 3),
    "T": ([(1, 0), (0, 1), (1, 1), (2, 1)], 3),
    "Z": ([(0, 0), (1, 0), (1, 1), (2, 1)], 3),
}

# 4가지 회전 상태를 미리 계산 (시계 방향, NxN 박스 안에서 (x,y) -> (N-1-y, x))
ROTATIONS = {}
for kind, (cells, box) in SHAPES.items():
    states = [sorted(cells)]
    for _ in range(3):
        cells = [(box - 1 - y, x) for x, y in cells]
        states.append(sorted(cells))
    ROTATIONS[kind] = states

# SRS 월킥 테이블 (화면 좌표계: y가 아래로 증가하므로 표준 표의 y 부호를 뒤집음)
KICKS_JLSTZ = {
    (0, 1): [(0, 0), (-1, 0), (-1, -1), (0, 2), (-1, 2)],
    (1, 0): [(0, 0), (1, 0), (1, 1), (0, -2), (1, -2)],
    (1, 2): [(0, 0), (1, 0), (1, 1), (0, -2), (1, -2)],
    (2, 1): [(0, 0), (-1, 0), (-1, -1), (0, 2), (-1, 2)],
    (2, 3): [(0, 0), (1, 0), (1, -1), (0, 2), (1, 2)],
    (3, 2): [(0, 0), (-1, 0), (-1, 1), (0, -2), (-1, -2)],
    (3, 0): [(0, 0), (-1, 0), (-1, 1), (0, -2), (-1, -2)],
    (0, 3): [(0, 0), (1, 0), (1, -1), (0, 2), (1, 2)],
}
KICKS_I = {
    (0, 1): [(0, 0), (-2, 0), (1, 0), (-2, 1), (1, -2)],
    (1, 0): [(0, 0), (2, 0), (-1, 0), (2, -1), (-1, 2)],
    (1, 2): [(0, 0), (-1, 0), (2, 0), (-1, -2), (2, 1)],
    (2, 1): [(0, 0), (1, 0), (-2, 0), (1, 2), (-2, -1)],
    (2, 3): [(0, 0), (2, 0), (-1, 0), (2, -1), (-1, 2)],
    (3, 2): [(0, 0), (-2, 0), (1, 0), (-2, 1), (1, -2)],
    (3, 0): [(0, 0), (1, 0), (-2, 0), (1, 2), (-2, -1)],
    (0, 3): [(0, 0), (-1, 0), (2, 0), (-1, -2), (2, 1)],
}

COLORS = {
    "I": (0, 230, 230),
    "O": (235, 220, 0),
    "T": (175, 70, 235),
    "S": (60, 220, 60),
    "Z": (235, 60, 60),
    "J": (60, 110, 255),
    "L": (255, 160, 0),
}

CLEAR_SCORES = {1: 100, 2: 300, 3: 500, 4: 800}
TSPIN_SCORES = {0: 400, 1: 800, 2: 1200, 3: 1600}
CLEAR_NAMES = {1: "SINGLE", 2: "DOUBLE", 3: "TRIPLE", 4: "TETRIS!"}

RESET = "\x1b[0m"
DIM = "\x1b[38;5;240m"
BOLD = "\x1b[1m"


def fg(rgb):
    return "\x1b[38;2;%d;%d;%dm" % rgb


def dim_rgb(rgb, k=0.45):
    return tuple(int(c * k) for c in rgb)


def disp_width(s):
    """터미널 표시 폭 (한글 등 전각 문자는 2칸)."""
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)


# ───────────────────────── 게임 로직 ─────────────────────────

class Game:
    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.board = [[None] * W for _ in range(H)]
        self.bag = []
        self.queue = [self._draw() for _ in range(5)]
        self.hold = None
        self.can_hold = True
        self.score = 0
        self.lines = 0
        self.time_level = 1        # 경과 시간에 따라 play()가 올려 줌
        self.combo = -1
        self.back_to_back = False
        self.pieces = 0
        self.game_over = False
        self.last_action_rotate = False
        self.message = ""          # "TETRIS!" 같은 점수 알림
        self.message_until = 0.0
        self.spawn_next()

    @property
    def level(self):
        """레벨 = max(줄 기반, 시간 기반). 점수 배율과 중력 속도에 모두 적용."""
        return max(self.lines // 10 + 1, self.time_level)

    # ── 가방(7-bag) ──
    def _draw(self):
        if not self.bag:
            self.bag = list("IJLOSTZ")
            self.rng.shuffle(self.bag)
        return self.bag.pop()

    # ── 스폰 ──
    def spawn_next(self, kind=None):
        if kind is None:
            kind = self.queue.pop(0)
            self.queue.append(self._draw())
        self.kind = kind
        self.rot = 0
        box = SHAPES[kind][1]
        self.x = (W - box) // 2
        self.y = -1                 # 아랫줄이 보드 맨 윗줄(0)에 걸치게 스폰
        self.last_action_rotate = False
        self.pieces += 1
        if self.collides(self.x, self.y, self.rot):
            self.game_over = True

    def cells(self, x=None, y=None, rot=None):
        x = self.x if x is None else x
        y = self.y if y is None else y
        rot = self.rot if rot is None else rot
        return [(x + cx, y + cy) for cx, cy in ROTATIONS[self.kind][rot]]

    def collides(self, x, y, rot):
        for cx, cy in self.cells(x, y, rot):
            if cx < 0 or cx >= W or cy >= H:
                return True
            if cy >= 0 and self.board[cy][cx] is not None:
                return True
        return False

    # ── 조작 ──
    def move(self, dx):
        if not self.collides(self.x + dx, self.y, self.rot):
            self.x += dx
            self.last_action_rotate = False
            return True
        return False

    def rotate(self, direction):
        """direction: +1 시계, -1 반시계. 성공 시 True."""
        new_rot = (self.rot + direction) % 4
        if self.kind == "O":
            self.rot = new_rot
            return True
        table = KICKS_I if self.kind == "I" else KICKS_JLSTZ
        for dx, dy in table[(self.rot, new_rot)]:
            if not self.collides(self.x + dx, self.y + dy, new_rot):
                self.x += dx
                self.y += dy
                self.rot = new_rot
                self.last_action_rotate = True
                return True
        return False

    def soft_drop(self):
        if not self.collides(self.x, self.y + 1, self.rot):
            self.y += 1
            self.score += 1
            self.last_action_rotate = False
            return True
        return False

    def ghost_y(self):
        y = self.y
        while not self.collides(self.x, y + 1, self.rot):
            y += 1
        return y

    def hard_drop(self):
        """바닥까지 즉시 낙하만 수행. 고정(lock)은 호출자 몫. 낙하 거리 반환."""
        dist = self.ghost_y() - self.y
        self.y += dist
        self.score += 2 * dist
        if dist > 0:
            self.last_action_rotate = False
        return dist

    def do_hold(self):
        if not self.can_hold:
            return False
        held = self.hold
        self.hold = self.kind
        self.pieces -= 1            # 스폰 카운트 보정 (같은 피스를 다시 세지 않음)
        self.spawn_next(held)       # held가 None이면 큐에서 꺼냄
        self.can_hold = False
        return True

    def fall(self):
        """중력 1칸. 내려갔으면 True."""
        if not self.collides(self.x, self.y + 1, self.rot):
            self.y += 1
            self.last_action_rotate = False
            return True
        return False

    def grounded(self):
        return self.collides(self.x, self.y + 1, self.rot)

    # ── T스핀(3코너 규칙) ──
    def _is_tspin(self):
        if self.kind != "T" or not self.last_action_rotate:
            return False
        filled = 0
        for cx, cy in ((0, 0), (2, 0), (0, 2), (2, 2)):
            x, y = self.x + cx, self.y + cy
            if x < 0 or x >= W or y >= H:
                filled += 1
            elif y >= 0 and self.board[y][x] is not None:
                filled += 1
        return filled >= 3

    # ── 고정 + 줄 삭제 + 점수 ──
    def lock(self, on_full=None):
        """현재 피스를 보드에 고정하고 삭제된 줄 번호 리스트를 반환.
        on_full(rows)는 줄이 실제로 지워지기 직전에 호출된다(연출용)."""
        tspin = self._is_tspin()
        above_top = True
        for cx, cy in self.cells():
            if cy >= 0:
                above_top = False
                self.board[cy][cx] = self.kind
        if above_top:                      # 전부 화면 위에서 고정 → 게임 오버
            self.game_over = True
            return []

        full = [y for y in range(H) if all(self.board[y])]
        n = len(full)
        if full and on_full:
            on_full(full)
        for y in full:
            del self.board[y]
            self.board.insert(0, [None] * W)

        # 점수 계산
        msg = ""
        if tspin:
            base = TSPIN_SCORES[n]
            msg = "T-SPIN" + (" " + CLEAR_NAMES.get(n, "") if n else "")
        elif n:
            base = CLEAR_SCORES[n]
            msg = CLEAR_NAMES[n]
        else:
            base = 0

        if base:
            difficult = tspin or n == 4
            if difficult and self.back_to_back and n > 0:
                base = base * 3 // 2
                msg = "B2B " + msg
            if n > 0:
                self.back_to_back = difficult
            self.score += base * self.level

        if n:
            self.combo += 1
            if self.combo > 0:
                self.score += 50 * self.combo * self.level
            self.lines += n
        else:
            self.combo = -1

        if msg:
            self.message = msg.strip()
            self.message_until = time.monotonic() + 2.0

        if not self.game_over:
            self.can_hold = True
            self.spawn_next()
        return full

    def gravity_interval(self):
        lv = min(self.level, 15)
        return max((0.8 - (lv - 1) * 0.007) ** (lv - 1), MIN_GRAVITY)


# ───────────────────────── 터미널 입출력 ─────────────────────────

class Terminal:
    """ANSI 화면 제어 + 비차단 키 입력 (Windows/POSIX 모두 지원)."""

    def __init__(self):
        self._entered = False
        self._posix_old = None

    def enter(self):
        # 이스케이프를 쓰기 전에 표시해 두어야 도중에 인터럽트가 와도 exit()가 복원한다
        self._entered = True
        if IS_WIN:
            k32 = ctypes.windll.kernel32
            h = k32.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if k32.GetConsoleMode(h, ctypes.byref(mode)):
                k32.SetConsoleMode(h, mode.value | 0x0004)  # VT 시퀀스 활성화
        else:
            self._posix_old = termios.tcgetattr(sys.stdin.fileno())
            tty.setcbreak(sys.stdin.fileno())
        sys.stdout.write("\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[2J")
        sys.stdout.flush()

    def exit(self):
        if not self._entered:
            return
        self._entered = False
        sys.stdout.write("\x1b[?7h\x1b[?25h\x1b[?1049l" + RESET)
        sys.stdout.flush()
        if not IS_WIN and self._posix_old is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._posix_old)

    def draw(self, lines):
        body = "\r\n".join(ln + "\x1b[K" for ln in lines)
        sys.stdout.write("\x1b[H" + body + "\x1b[J")
        sys.stdout.flush()

    # 표준 액션 이름으로 변환된 키 목록을 반환
    def read_keys(self):
        keys = []
        if IS_WIN:
            while msvcrt.kbhit():
                ch = msvcrt.getch()
                # narrow API(getch)에서는 특수키 접두 바이트(0xE0/0x00) 뒤의 스캔 코드가
                # kbhit()에 잡히므로 인쇄 문자 'à'(0xE0)와 안전하게 구분된다.
                # (getwch는 스캔 코드를 내부 와이드 버퍼에 숨겨 kbhit가 False가 됨)
                if ch in (b"\x00", b"\xe0") and msvcrt.kbhit():
                    code = msvcrt.getch()
                    keys.append({b"H": "up", b"P": "down", b"K": "left", b"M": "right"}.get(code))
                else:
                    keys.append(self._char_key(ch.decode("latin-1")))
        else:
            # 버퍼링되는 sys.stdin.read와 fd 단위 select를 섞으면 시퀀스가 유실되므로
            # os.read로 원시 바이트를 읽어 직접 파싱한다
            fd = sys.stdin.fileno()
            data = ""
            while select.select([fd], [], [], 0)[0]:
                chunk = os.read(fd, 64)
                if not chunk:
                    break
                data += chunk.decode("utf-8", "ignore")
            if data.endswith("\x1b") or data.endswith("\x1b["):
                if select.select([fd], [], [], 0.01)[0]:
                    data += os.read(fd, 16).decode("utf-8", "ignore")
            i = 0
            n = len(data)
            while i < n:
                ch = data[i]
                i += 1
                if ch != "\x1b":
                    keys.append(self._char_key(ch))
                    continue
                nxt = data[i:i + 1]
                if nxt == "[":
                    # CSI 시퀀스 전체를 소비: 파라미터(0x30-3F)·중간(0x20-2F) 바이트
                    # 뒤에 최종 바이트(0x40-7E) 하나가 온다
                    j = i + 1
                    while j < n and "\x30" <= data[j] <= "\x3f":
                        j += 1
                    while j < n and "\x20" <= data[j] <= "\x2f":
                        j += 1
                    final = data[j:j + 1]
                    i = j + 1 if j < n else n
                    if final in ("A", "B", "C", "D"):
                        keys.append({"A": "up", "B": "down", "C": "right", "D": "left"}[final])
                elif nxt == "O":
                    i += 2          # SS3 (F1-F4 등) — 무시
                elif nxt == "":
                    keys.append("quit")   # 진짜 단독 ESC만 종료로 처리
                # ESC+문자 조합(Alt+키)은 ESC만 버리고 뒤 문자는 일반 처리
        return [k for k in keys if k]

    @staticmethod
    def _char_key(ch):
        return {
            " ": "harddrop",
            "z": "ccw", "Z": "ccw",
            "x": "cw", "X": "cw",
            "c": "hold", "C": "hold",
            "p": "pause", "P": "pause",
            "q": "quit", "Q": "quit",
            "r": "restart", "R": "restart",
            "\x1b": "quit", "\x03": "quit",
        }.get(ch)


# ───────────────────────── 렌더링 ─────────────────────────

def mini_piece(kind):
    """NEXT/HOLD용 2줄짜리 미니 블록 그림."""
    if kind is None:
        return [" " * 10, " " * 10]
    cells = set(SHAPES[kind][0])
    width = max(x for x, _ in cells) + 1
    pad = " " * ((10 - width * 2) // 2)
    color = fg(COLORS[kind])
    rows = []
    for y in range(2):
        row = "".join("██" if (x, y) in cells else "  " for x in range(4))
        rows.append(pad + color + row.rstrip() + RESET)
    return rows


def center_overlay(text, inner=W * 2):
    w = disp_width(text)
    left = max((inner - w) // 2, 0)
    return " " * left + text + " " * max(inner - w - left, 0)


TITLE_COLORS = ["Z", "L", "O", "S", "I", "J", "T"]


def build_title():
    word = "T E T R I S"
    letters = word.split(" ")
    out = []
    for i, ch in enumerate(letters):
        out.append(fg(COLORS[TITLE_COLORS[i % 7]]) + BOLD + ch + RESET)
    return "   " + " ".join(out)


def build_frame(g, high, elapsed, paused=False, flash_rows=(), overlay=None):
    """전체 화면을 문자열 라인 리스트로 구성."""
    grid = [[("empty", None)] * W for _ in range(H)]
    for y in range(H):
        for x in range(W):
            if g.board[y][x]:
                grid[y][x] = ("block", g.board[y][x])

    if not g.game_over and not paused:
        gy = g.ghost_y()
        for cx, cy in g.cells(y=gy):
            if 0 <= cy < H and grid[cy][cx][0] == "empty":
                grid[cy][cx] = ("ghost", g.kind)
        for cx, cy in g.cells():
            if 0 <= cy < H:
                grid[cy][cx] = ("piece", g.kind)

    # 사이드 패널
    panel = []
    panel.append(BOLD + "NEXT" + RESET)
    for i in range(3):
        kind = g.queue[i] if i < len(g.queue) else None
        panel.extend(mini_piece(kind))
        panel.append("")
    panel.append(BOLD + "HOLD" + RESET)
    panel.extend(mini_piece(g.hold))
    panel.append(DIM + "─" * 12 + RESET)
    panel.append("SCORE %s" % format(g.score, ",").rjust(8))
    panel.append("BEST  %s" % format(max(high, g.score), ",").rjust(8))
    panel.append("LEVEL %s" % str(g.level).rjust(8))
    panel.append("LINES %s" % str(g.lines).rjust(8))
    mm, ss = divmod(int(elapsed), 60)
    panel.append("TIME  %s" % ("%02d:%02d" % (mm, ss)).rjust(8))
    if g.message and time.monotonic() < g.message_until:
        panel.append(fg((255, 215, 0)) + BOLD + g.message + RESET)
    while len(panel) < H:
        panel.append("")

    # 오버레이(일시정지 / 게임오버) 문구
    overlay_map = {}
    if overlay:
        start = (H - len(overlay)) // 2
        for i, text in enumerate(overlay):
            overlay_map[start + i] = text

    lines = ["", build_title(), "   " + DIM + "╭" + "─" * (W * 2) + "╮" + RESET]
    for y in range(H):
        if y in overlay_map:
            body = BOLD + center_overlay(overlay_map[y]) + RESET
        else:
            parts = []
            for x in range(W):
                state, kind = grid[y][x]
                if flash_rows and y in flash_rows:
                    parts.append("\x1b[97m██" + RESET)
                elif state == "empty":
                    parts.append("\x1b[38;5;236m ." + RESET)
                elif state == "ghost":
                    parts.append(fg(dim_rgb(COLORS[kind])) + "░░" + RESET)
                else:
                    parts.append(fg(COLORS[kind]) + "██" + RESET)
            body = "".join(parts)
        border = DIM + "│" + RESET
        lines.append("   " + border + body + border + "  " + panel[y])
    lines.append("   " + DIM + "╰" + "─" * (W * 2) + "╯" + RESET)
    lines.append("")
    lines.append(DIM + "   ←→ 이동  ↓ 드롭  ↑/X 회전  Z 역회전  Space 하드드롭" + RESET)
    lines.append(DIM + "   C 홀드  P 일시정지  Q 종료" + RESET)
    return lines


MIN_COLS, MIN_ROWS = 56, 27


def term_too_small():
    size = shutil.get_terminal_size()
    return size.columns < MIN_COLS or size.lines < MIN_ROWS


# ───────────────────────── 점수 저장 ─────────────────────────

def load_high():
    try:
        return int(json.loads(SCORE_FILE.read_text(encoding="utf-8"))["high"])
    except Exception:
        return 0


def save_high(score):
    try:
        SCORE_FILE.write_text(json.dumps({"high": score}), encoding="utf-8")
    except Exception:
        pass


# ───────────────────────── 메인 루프 ─────────────────────────

def play(term, high):
    """한 판 진행. 'quit' 또는 'restart'를 반환."""
    g = Game()
    start = time.monotonic()
    last_fall = time.monotonic()
    lock_start = None
    lock_resets = 0
    lowest_y = g.y
    shown_level = g.level
    paused = False
    pause_began = 0.0
    small_began = None
    end_time = None
    dirty = True
    last_draw = 0.0

    def settle_high():
        nonlocal high
        if g.score > high:
            high = g.score
            save_high(high)

    def do_lock():
        nonlocal lock_start, lock_resets, lowest_y, last_fall
        g.lock(on_full=lambda rows: flash_animation(
            term, g, high, time.monotonic() - start, rows))
        lock_start = None
        lock_resets = 0
        lowest_y = g.y
        last_fall = time.monotonic()
        if g.game_over:
            settle_high()

    while True:
        now = time.monotonic()

        if term_too_small():
            if small_began is None:
                small_began = now
            sys.stdout.write("\x1b[H\x1b[2J터미널 창이 너무 작습니다.\r\n"
                             "%d x %d 이상으로 키워주세요.\r\nQ: 종료" % (MIN_COLS, MIN_ROWS))
            sys.stdout.flush()
            if "quit" in term.read_keys():
                settle_high()
                return "quit", high
            time.sleep(0.2)
            dirty = True
            continue
        if small_began is not None:
            # 창 축소로 멈춰 있던 시간만큼 시계를 밀어 즉시 고정/중력 폭주를 막는다
            if not paused:        # 일시정지 중이었다면 해제 시점의 보정이 이미 포함함
                delta = now - small_began
                start += delta
                last_fall += delta
                if lock_start is not None:
                    lock_start += delta
                if end_time is not None:
                    end_time += delta
                g.message_until += delta
            small_began = None

        for key in term.read_keys():
            if g.game_over:
                if key == "quit":
                    settle_high()
                    return "quit", high
                if key == "restart":
                    settle_high()
                    return "restart", high
                continue
            if key == "quit":
                settle_high()
                return "quit", high
            if key == "pause":
                t = time.monotonic()   # 같은 배치의 연출로 now가 낡았을 수 있음
                paused = not paused
                if paused:
                    pause_began = t
                else:
                    # 타이머를 리셋하지 말고 정지한 시간만큼 밀어야
                    # P 연타로 락 딜레이를 무한 갱신하는 꼼수를 막는다
                    delta = t - pause_began
                    start += delta
                    last_fall += delta
                    if lock_start is not None:
                        lock_start += delta
                    g.message_until += delta
                dirty = True
                continue
            if paused:
                continue
            moved = False
            if key == "left":
                moved = g.move(-1)
            elif key == "right":
                moved = g.move(1)
            elif key == "down":
                if g.soft_drop():
                    last_fall = now
                    moved = True
            elif key == "cw" or key == "up":
                moved = g.rotate(1)
            elif key == "ccw":
                moved = g.rotate(-1)
            elif key == "harddrop":
                g.hard_drop()
                do_lock()
                dirty = True
            elif key == "hold":
                if g.do_hold():
                    lock_start = None
                    lock_resets = 0
                    lowest_y = g.y
                    last_fall = now
                    moved = True
            if moved:
                dirty = True
                # 이동/회전 후에도 바닥에 붙어 있을 때만 리셋을 소모하고,
                # 공중으로 떴다면 즉시 타이머를 해제한다 (같은 틱에 중력으로
                # 재착지해도 낡은 타이머가 남지 않도록)
                if lock_start is not None:
                    if g.grounded():
                        if lock_resets < MAX_LOCK_RESETS:
                            lock_start = now
                            lock_resets += 1
                    else:
                        lock_start = None

        # 줄삭제 연출 등으로 키 처리 중 시간이 흘렀을 수 있으니 재측정
        now = time.monotonic()

        if not paused and not g.game_over:
            # 시간 경과 난이도: 줄을 못 지워도 일정 시간마다 레벨이 오른다
            # (start는 일시정지/창축소 시간만큼 밀리므로 실제 플레이 시간 기준)
            g.time_level = int((now - start) // LEVEL_UP_SECONDS) + 1
            if g.level > shown_level:
                shown_level = g.level
                if now >= g.message_until:   # 줄삭제 알림이 떠 있으면 덮지 않음
                    g.message = "LEVEL %d!" % g.level
                    g.message_until = now + 2.0
                dirty = True

            # 중력
            if now - last_fall >= g.gravity_interval():
                if g.fall():
                    last_fall = now
                    dirty = True
                else:
                    last_fall = now

            # 새 최저점에 도달하면 이동 리셋 횟수를 충전 (가이드라인 규칙)
            if g.y > lowest_y:
                lowest_y = g.y
                lock_resets = 0

            # 고정 지연
            if g.grounded():
                if lock_start is None:
                    if lock_resets >= MAX_LOCK_RESETS:
                        do_lock()       # 리셋 소진 후 재착지는 즉시 고정
                        dirty = True
                    else:
                        lock_start = now
                elif now - lock_start >= LOCK_DELAY:
                    do_lock()
                    dirty = True
            else:
                lock_start = None

        if g.game_over:
            if end_time is None:
                end_time = now
            settle_high()

        if paused:
            elapsed = pause_began - start
        elif end_time is not None:
            elapsed = end_time - start
        else:
            elapsed = now - start
        overlay = None
        if paused:
            overlay = ["", " 일시정지 ", "", "P: 계속", ""]
        elif g.game_over:
            overlay = ["", " GAME OVER ", "", "SCORE  %s" % format(g.score, ","),
                       "", "R 재시작   Q 종료", ""]

        if dirty or now - last_draw > 0.25:
            term.draw(build_frame(g, high, elapsed, paused, overlay=overlay))
            last_draw = now
            dirty = False

        time.sleep(0.01)


def flash_animation(term, g, high, elapsed, rows):
    for on in (True, False, True, False):
        frame = build_frame(g, high, elapsed, flash_rows=rows if on else ())
        term.draw(frame)
        time.sleep(0.07)


def main():
    high = load_high()
    term = Terminal()
    try:
        term.enter()
        while True:
            result, high = play(term, high)
            if result == "quit":
                break
    except KeyboardInterrupt:
        pass
    finally:
        term.exit()
    print("최종 최고 점수: %s" % format(load_high(), ","))


# ───────────────────────── 자가 테스트 ─────────────────────────

def run_tests():
    failures = []

    def check(name, cond):
        if not cond:
            failures.append(name)
        print(("PASS" if cond else "FAIL") + "  " + name)

    # 7-bag: 처음 7개는 모두 다른 피스
    g = Game(rng=random.Random(42))
    first7 = [g.kind] + g.queue[:5] + [g._draw()]
    check("7-bag 첫 7개 중복 없음", len(set(first7)) == 7)

    # 회전 상태 개수와 셀 수
    for k in SHAPES:
        check("%s 회전 상태 4개" % k, len(ROTATIONS[k]) == 4)
        check("%s 각 상태 4셀" % k, all(len(s) == 4 for s in ROTATIONS[k]))

    # T 스폰 회전(시계) 결과 확인
    g = Game(rng=random.Random(1))
    g.kind, g.rot, g.x, g.y = "T", 0, 3, 5
    g.rotate(1)
    check("T 시계 회전 → R 상태", sorted(ROTATIONS["T"][1]) == sorted([(1, 0), (1, 1), (2, 1), (1, 2)]))

    # 벽에 붙은 I 피스 회전이 킥으로 성공해야 함
    g = Game(rng=random.Random(2))
    g.kind, g.rot, g.x, g.y = "I", 1, -2, 5   # 세로 I가 왼쪽 벽에 밀착
    ok = g.rotate(1)
    check("I 벽킥 회전 성공", ok and not g.collides(g.x, g.y, g.rot))

    # 줄 삭제와 점수
    g = Game(rng=random.Random(3))
    for x in range(W - 2):
        g.board[H - 1][x] = "J"
    g.kind, g.rot, g.x, g.y = "O", 0, W - 2 - 1, H - 3
    # O 피스를 오른쪽 끝에 떨어뜨려 마지막 줄 완성
    g.x = W - 2
    g.y = g.ghost_y()
    before = g.lines
    g.lock()
    check("줄 1개 삭제", g.lines == before + 1)
    check("싱글 점수 100", g.score >= 100)

    # 고스트는 빈 보드에서 바닥까지
    g = Game(rng=random.Random(4))
    g.kind, g.rot, g.x, g.y = "O", 0, 4, 0
    check("고스트 바닥 도달", g.ghost_y() == H - 2)

    # 하드드롭: 거리만큼 점수(+2/칸), 고정은 하지 않음
    g = Game(rng=random.Random(8))
    g.kind, g.rot, g.x, g.y = "O", 0, 4, 0
    s0 = g.score
    d = g.hard_drop()
    check("하드드롭 거리", d == H - 2)
    check("하드드롭 점수 +2/칸", g.score - s0 == 2 * d)
    check("하드드롭은 고정 안 함", g.board[H - 1][4] is None)

    # 벽 충돌
    g = Game(rng=random.Random(5))
    g.kind, g.rot, g.x, g.y = "O", 0, 0, 0
    check("왼쪽 벽 차단", not g.move(-1) or g.x >= 0)
    g.x = W - 2
    check("오른쪽 벽 차단", not g.move(1) or g.x <= W - 2)

    # 홀드: 두 번 연속 불가
    g = Game(rng=random.Random(6))
    check("첫 홀드 성공", g.do_hold())
    check("연속 홀드 불가", not g.do_hold())

    # 시간 기반 난이도: time_level이 레벨을 끌어올린다
    g = Game(rng=random.Random(9))
    check("초기 레벨 1", g.level == 1)
    g.time_level = 5
    check("시간 레벨 반영", g.level == 5)
    fast = g.gravity_interval()
    g.lines = 60
    check("줄 레벨이 더 높으면 우선", g.level == 7)
    check("레벨이 오르면 중력 가속", Game(rng=random.Random(10)).gravity_interval() > fast > g.gravity_interval())

    # 게임오버: 스폰 위치가 막히면 종료
    g = Game(rng=random.Random(7))
    for y in range(H):
        for x in range(W):
            g.board[y][x] = "J"
    g.spawn_next()
    check("스폰 충돌 시 게임오버", g.game_over)

    print()
    if failures:
        print("실패 %d건: %s" % (len(failures), ", ".join(failures)))
        sys.exit(1)
    print("모든 테스트 통과 ✔")


if __name__ == "__main__":
    if "--test" in sys.argv:
        run_tests()
    else:
        main()
