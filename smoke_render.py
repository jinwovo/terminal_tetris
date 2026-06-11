# 렌더링 헤드리스 스모크 테스트 (개발용): 프레임 구성 예외/정렬 검사
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import tetris
from tetris import Game, build_frame, H, MIN_COLS

ansi = re.compile("\x1b\\[[0-9;]*[A-Za-z]")


def plain(ln):
    return ansi.sub("", ln)


g = Game()
f1 = build_frame(g, 1234, 75.0)

g.hold = "T"
g.message = "B2B TETRIS!"
g.message_until = 10 ** 9
for x in range(7):
    g.board[H - 1][x] = "J"
f2 = build_frame(g, 1234, 75.0)

f3 = build_frame(g, 0, 3.0, paused=True, overlay=["", " 일시정지 ", "", "P: 계속", ""])

g2 = Game()
g2.game_over = True
f4 = build_frame(g2, 99999, 600.0,
                 overlay=["", " GAME OVER ", "", "SCORE  123,456", "", "R 재시작   Q 종료", ""])
f5 = build_frame(g, 0, 0.0, flash_rows=[H - 1])

bad = 0
for name, f in [("normal", f1), ("busy", f2), ("paused", f3), ("gameover", f4), ("flash", f5)]:
    ws = [tetris.disp_width(plain(ln)) for ln in f]
    # 보드 행: 오른쪽 테두리(두 번째 │)까지의 표시 폭이 정확히 25칸이어야 함
    for i, ln in enumerate(f[3:3 + H]):
        p = plain(ln)
        second = p.find("│", p.find("│") + 1)
        if second < 0:
            bad += 1
            print("  !! %s row %d: 테두리 없음 %r" % (name, i, p))
            continue
        w = tetris.disp_width(p[: second + 1])
        if w != 25:
            bad += 1
            print("  !! %s row %d: 테두리까지 폭 %d != 25 %r" % (name, i, w, p[: second + 1]))
    if max(ws) > MIN_COLS:
        bad += 1
        print("  !! %s 최장 라인 %d > MIN_COLS %d" % (name, max(ws), MIN_COLS))
    print("%-9s lines=%d max_width=%d" % (name, len(f), max(ws)))

print("BAD=%d" % bad)
sys.exit(1 if bad else 0)
