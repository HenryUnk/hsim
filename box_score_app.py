"""
Box score screen for the basketball sim, ESPN style, in a Pygame window.

Run it from VS Code (or a terminal) in the hoops_sim folder:
  python3 box_score_app.py

Top bar: pick the away and home teams with the arrows, then SIM GAME.
Tabs: each team's box score and the play-by-play. Scroll with the mouse wheel.
The window fits your screen; drag its edge to resize, press F for full screen, Esc to quit.
"""

import os
import sys

import pygame

import game_sim as sim

W, H = 1600, 900
FPS = 60

# ----- look ----------------------------------------------------------------
def hex_color(h):
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

PAGE_BG = hex_color("F4F4F4")
CARD = hex_color("FFFFFF")
HEADER_BG = hex_color("EDEEF0")
LINE = hex_color("DCDDDF")
TEXT = hex_color("121213")
SOFT = hex_color("6C6D6F")
TOP_BAR = hex_color("1D1E1F")
BUTTON = hex_color("2B2C2D")
BUTTON_HOVER = hex_color("444546")
ACCENT = hex_color("D00000")
ACCENT_HOVER = hex_color("F01A1A")
WHITE = (255, 255, 255)
LIGHT = hex_color("A5A6A7")
SCORED_BG = hex_color("FAFAFA")

NO_COLOR = hex_color("555555")   # a team with no primaryColor on the sheet

# box score columns: label, width
COLS = [("MIN", 60), ("PTS", 60), ("FG", 80), ("3PT", 80), ("FT", 80), ("REB", 60), ("AST", 60), ("TO", 60),
        ("STL", 60), ("BLK", 60), ("OREB", 70), ("DREB", 70), ("PF", 55), ("+/-", 65)]
NAME_W = 330
ROW_H = 40

TOP_H = 64
BOARD_H = 140
TABS_H = 56
BODY = pygame.Rect(32, TOP_H + BOARD_H + TABS_H + 12, W - 64, H - (TOP_H + BOARD_H + TABS_H + 12) - 16)

# stretch the stat columns so the table fills the card
_scale = (BODY.width - 48 - NAME_W) / sum(w for _, w in COLS)
COLS = [(label, int(w * _scale)) for label, w in COLS]


def team_color(tid, which="primaryColor"):
    """Team color from the teams sheet (primaryColor / secondaryColor, like #CE1141)."""
    h = (sim.TEAMS.get(tid, {}).get(which) or "").strip().lstrip("#")
    try:
        return hex_color(h) if len(h) == 6 else NO_COLOR
    except ValueError:
        return NO_COLOR


def abbr(tid):
    """Team abbreviation from the teams sheet (abbreviation column), else the city's first 3 letters."""
    a = (sim.TEAMS.get(tid, {}).get("abbreviation") or "").strip()
    return a or sim.TEAM_NAMES.get(tid, f"T{tid}")[:3].upper()


# ----- fonts ---------------------------------------------------------------
_fonts = {}


def font(size, bold=False):
    key = (size, bold)
    if key not in _fonts:
        _fonts[key] = pygame.font.SysFont("arial,helvetica,helveticaneue,liberationsans,segoeui", size, bold=bold)
    return _fonts[key]


def text(surface, s, x, y, size=18, color=TEXT, bold=False, align="left", h=None):
    """Draw text. align: left / right / center (x is that edge or the middle). If h is given, centers vertically in it."""
    img = font(size, bold).render(str(s), True, color)
    if align == "right":
        x -= img.get_width()
    elif align == "center":
        x -= img.get_width() // 2
    if h is not None:
        y += (h - img.get_height()) // 2
    surface.blit(img, (x, y))
    return img.get_width()


# ----- the app -------------------------------------------------------------
class App:
    def __init__(self, league=None, game=None):
        """On its own it loads the league and sims a game. The season screen passes in
        its league and an already played game to just show that box score."""
        here = os.path.dirname(os.path.abspath(__file__))
        self.league = league or sim.League(os.path.join(here, "data", "players.csv"),
                                           os.path.join(here, "data", "statImpact.csv"))
        self.teams = sorted({p.team for p in self.league.players if p.team in sim.TEAM_NAMES})
        self.away_id = 2 if 2 in self.teams else self.teams[0]
        self.home_id = 1 if 1 in self.teams else next(t for t in self.teams if t != self.away_id)
        self.game = None
        self.message = ""
        self.tab = "away"
        self.scroll = 0
        self.rows = []
        self.buttons = []     # (rect, callback), rebuilt every frame
        if game is not None:
            self.game = game
            self.away_id, self.home_id = game.away.id, game.home.id
            self.build_rows()
        else:
            self.sim_game()

    # ----- actions -----
    def sim_game(self):
        try:
            self.game = sim.Game(self.league, self.home_id, self.away_id).play()
            self.message = ""
        except ValueError as e:     # e.g. a team without 8 healthy players
            self.game = None
            self.message = str(e)
        self.tab = "away"
        self.build_rows()

    def cycle(self, away, step):
        cur = self.away_id if away else self.home_id
        other = self.home_id if away else self.away_id
        i = self.teams.index(cur)
        while True:
            i = (i + step) % len(self.teams)
            if self.teams[i] != other:
                break
        if away:
            self.away_id = self.teams[i]
        else:
            self.home_id = self.teams[i]

    def set_tab(self, tab):
        self.tab = tab
        self.build_rows()

    # ----- rows for the scrolling body -----
    def build_rows(self):
        self.scroll = 0
        self.rows = []
        if not self.game:
            return
        if self.tab == "pbp":
            self.build_pbp()
        else:
            self.build_box(self.game.away if self.tab == "away" else self.game.home)

    def build_box(self, side):
        rows = self.rows
        starters = list(side.starters)
        bench = sorted((p for p in side.roster if p not in starters), key=lambda p: -side.box[p.id].sec)
        rows.append(("title", 60, side))
        rows.append(("section", ROW_H, "STARTERS"))
        rows += [("player", ROW_H, side, p) for p in starters]
        rows.append(("section", ROW_H, "BENCH"))
        rows += [("player", ROW_H, side, p) for p in bench]
        rows += [("note", ROW_H, p.name, "INACTIVE") for p in getattr(side, "inactive", [])]
        rows += [("note", ROW_H, p.name, f"OUT ({p.injury.upper()})") for p in getattr(side, "out", [])]
        rows += [("note", ROW_H, p.name, "REST") for p in getattr(side, "rested", [])]
        rows.append(("totals", ROW_H, side))
        rows.append(("pcts", 32, side))
        for pid, days in side.hurt.items():
            name = next(p.name for p in side.roster if p.id == pid)
            rows.append(("info", ROW_H, f"Injured: {name}, out {days} day{'s' if days > 1 else ''}", ACCENT))
        rows.append(("info", ROW_H, f"Fast break points: {side.fbp}", SOFT))

    def build_pbp(self):
        last_q = 0
        for entry in self.game.log:
            q = entry[0]
            if q != last_q:
                self.rows.append(("period", ROW_H, q))
                last_q = q
            self.rows.append(("play", 34, entry))

    # ----- drawing -----
    def draw(self, screen, mouse):
        self.buttons = []
        screen.fill(PAGE_BG)
        self.draw_top(screen, mouse)
        if self.game:
            self.draw_board(screen)
            self.draw_tabs(screen, mouse)
            self.draw_body(screen)
        else:
            pygame.draw.rect(screen, CARD, (0, TOP_H, W, BOARD_H))
            text(screen, self.message or "Pick two teams and press SIM GAME.", W // 2, TOP_H, 24, SOFT,
                 align="center", h=BOARD_H)

    def button(self, screen, mouse, rect, label, callback, bg=BUTTON, hover=BUTTON_HOVER, fg=WHITE, size=18):
        rect = pygame.Rect(rect)
        pygame.draw.rect(screen, hover if rect.collidepoint(mouse) else bg, rect, border_radius=4)
        text(screen, label, rect.centerx, rect.y, size, fg, bold=True, align="center", h=rect.height)
        self.buttons.append((rect, callback))

    def draw_top(self, screen, mouse):
        pygame.draw.rect(screen, TOP_BAR, (0, 0, W, TOP_H))
        y, bh = 10, TOP_H - 20
        x = 32
        text(screen, "AWAY", x, 0, 16, LIGHT, h=TOP_H)
        x += 64
        self.button(screen, mouse, (x, y, 40, bh), "<", lambda: self.cycle(True, -1))
        x += 44
        text(screen, sim.TEAM_NAMES[self.away_id], x + 120, 0, 22, WHITE, bold=True, align="center", h=TOP_H)
        x += 240
        self.button(screen, mouse, (x, y, 40, bh), ">", lambda: self.cycle(True, 1))
        x += 64
        text(screen, "@", x + 10, 0, 22, LIGHT, align="center", h=TOP_H)
        x += 44
        text(screen, "HOME", x, 0, 16, LIGHT, h=TOP_H)
        x += 64
        self.button(screen, mouse, (x, y, 40, bh), "<", lambda: self.cycle(False, -1))
        x += 44
        text(screen, sim.TEAM_NAMES[self.home_id], x + 120, 0, 22, WHITE, bold=True, align="center", h=TOP_H)
        x += 240
        self.button(screen, mouse, (x, y, 40, bh), ">", lambda: self.cycle(False, 1))
        self.button(screen, mouse, (W - 32 - 190, y, 190, bh), "SIM GAME", self.sim_game, ACCENT, ACCENT_HOVER)

    def period_scores(self):
        """Points each team scored in each period, from the 'End of ...' log lines."""
        out, la, lh = [], 0, 0
        for q, t, side, txt, pts, a, h in self.game.log:
            if side is None and txt.startswith("End of"):
                out.append((a - la, h - lh))
                la, lh = a, h
        return out

    def draw_board(self, screen):
        g = self.game
        top = TOP_H
        pygame.draw.rect(screen, CARD, (0, top, W, BOARD_H))
        away_won = g.away.score > g.home.score
        for side, left, won in ((g.away, True, away_won), (g.home, False, not away_won)):
            bar_x = 32 if left else W - 32 - 8
            pygame.draw.rect(screen, team_color(side.id), (bar_x, top + 30, 8, BOARD_H - 60))
            name_x = 56 if left else W - 56
            align = "left" if left else "right"
            text(screen, side.name, name_x, top + 34, 32, TEXT, bold=True, align=align)
            text(screen, side.coach.name, name_x, top + 80, 16, SOFT, align=align)
            score_x = 540 if left else W - 540
            text(screen, side.score, score_x, top, 60, TEXT if won else SOFT, bold=True,
                 align="right" if left else "left", h=BOARD_H)

        # linescore in the middle
        periods = self.period_scores()
        P = getattr(g, "periods", 4)
        labels = [str(q) if q <= P else ("OT" if q == P + 1 else f"{q - P}OT") for q in range(1, len(periods) + 1)] + ["T"]
        col = 48
        width = 70 + col * len(labels)
        x0 = W // 2 - width // 2
        y0 = top + 26
        final = "FINAL" if g.quarter <= P else "FINAL/" + ("OT" if g.quarter == P + 1 else f"{g.quarter - P}OT")
        text(screen, final, W // 2, top + 6, 15, SOFT, bold=True, align="center")
        for i, lab in enumerate(labels):
            text(screen, lab, x0 + 70 + col * i + col // 2, y0, 16, SOFT, align="center")
        for r, side in enumerate((g.away, g.home)):
            y = y0 + 34 + r * 34
            text(screen, abbr(side.id), x0, y, 18, TEXT, bold=True)
            for i, pts in enumerate(periods):
                text(screen, pts[r], x0 + 70 + col * i + col // 2, y, 18, TEXT, align="center")
            text(screen, side.score, x0 + 70 + col * len(periods) + col // 2, y, 18, TEXT, bold=True, align="center")

    def draw_tabs(self, screen, mouse):
        g = self.game
        top = TOP_H + BOARD_H
        pygame.draw.rect(screen, CARD, (0, top, W, TABS_H))
        pygame.draw.line(screen, LINE, (0, top), (W, top))
        x = 32
        for key, label, color in (("away", g.away.name, team_color(g.away.id)),
                                  ("home", g.home.name, team_color(g.home.id)),
                                  ("pbp", "Play-by-Play", TEXT)):
            active = self.tab == key
            self.button(screen, mouse, (x, top + 8, 230, TABS_H - 16), label, lambda k=key: self.set_tab(k),
                        bg=color if active else HEADER_BG, hover=color if active else LINE,
                        fg=WHITE if active else TEXT, size=17)
            x += 240

    def content_height(self):
        return sum(r[1] for r in self.rows)

    def scroll_by(self, dy):
        max_scroll = max(0, self.content_height() - BODY.height)
        self.scroll = max(0, min(max_scroll, self.scroll + dy))

    def draw_body(self, screen):
        pygame.draw.rect(screen, CARD, BODY)
        screen.set_clip(BODY)
        y = BODY.y - self.scroll
        for row in self.rows:
            h = row[1]
            if y + h >= BODY.y and y <= BODY.bottom:
                self.draw_row(screen, row, y)
            y += h
        screen.set_clip(None)

        # scrollbar
        total = self.content_height()
        if total > BODY.height:
            bar_h = max(40, BODY.height * BODY.height // total)
            bar_y = BODY.y + (BODY.height - bar_h) * self.scroll // (total - BODY.height)
            pygame.draw.rect(screen, LINE, (BODY.right - 8, bar_y, 6, bar_h), border_radius=3)

    def draw_row(self, screen, row, y):
        kind, h = row[0], row[1]
        x0 = BODY.x + 24
        rect = pygame.Rect(BODY.x, y, BODY.width, h)
        bg = HEADER_BG if kind in ("section", "totals", "pcts", "period") else CARD
        if kind == "play" and row[2][4]:
            bg = SCORED_BG
        pygame.draw.rect(screen, bg, rect)
        if kind not in ("pcts",):
            pygame.draw.line(screen, LINE, (rect.x, rect.bottom - 1), (rect.right, rect.bottom - 1))

        if kind == "title":
            side = row[2]
            pygame.draw.rect(screen, team_color(side.id), (x0, y + 14, 8, h - 28))
            text(screen, side.name, x0 + 22, y, 24, TEXT, bold=True, h=h)
        elif kind == "section":
            text(screen, row[2], x0, y, 16, TEXT, bold=True, h=h)
            self.draw_cells(screen, y, h, [c[0] for c in COLS], 16, TEXT, True)
        elif kind == "player":
            side, p = row[2], row[3]
            w = text(screen, p.name, x0, y, 18, TEXT, bold=True, h=h)
            if p.number:
                text(screen, f"#{p.number}", x0 + w + 8, y, 16, SOFT, h=h)
            b = side.box[p.id]
            if b.sec < 1:
                self.draw_span(screen, y, h, "DNP-COACH'S DECISION")
            else:
                vals = [round(b.sec / 60), b.pts, f"{b.fg}-{b.fga}", f"{b.tp}-{b.tpa}", f"{b.ft}-{b.fta}",
                        b.orb + b.drb, b.ast, b.tov, b.stl, b.blk, b.orb, b.drb, b.pf, f"{b.pm:+d}" if b.pm else "0"]
                self.draw_cells(screen, y, h, vals, 18, TEXT, False)
        elif kind == "note":
            text(screen, row[2], x0, y, 18, SOFT, bold=True, h=h)
            self.draw_span(screen, y, h, row[3])
        elif kind == "totals":
            side = row[2]
            t = self.team_totals(side)
            text(screen, "TEAM", x0, y, 18, TEXT, bold=True, h=h)
            vals = ["", side.score, f"{t['fg']}-{t['fga']}", f"{t['tp']}-{t['tpa']}", f"{t['ft']}-{t['fta']}",
                    t["orb"] + t["drb"], t["ast"], t["tov"], t["stl"], t["blk"], t["orb"], t["drb"], t["pf"], ""]
            self.draw_cells(screen, y, h, vals, 18, TEXT, True)
        elif kind == "pcts":
            t = self.team_totals(row[2])
            pct = lambda m, a: f"{round(100 * m / a)}%" if a else "-"
            vals = ["", "", pct(t["fg"], t["fga"]), pct(t["tp"], t["tpa"]), pct(t["ft"], t["fta"])] + [""] * 9
            self.draw_cells(screen, y, h, vals, 16, SOFT, False)
        elif kind == "info":
            text(screen, row[2], x0, y, 17, row[3], h=h)
        elif kind == "period":
            text(screen, sim.period_long(row[2], getattr(self.game, "periods", 4)).upper(), x0, y, 16, TEXT, bold=True, h=h)
            g = self.game
            text(screen, abbr(g.away.id), BODY.right - 24 - 70, y, 16, TEXT, bold=True, align="right", h=h)
            text(screen, abbr(g.home.id), BODY.right - 24, y, 16, TEXT, bold=True, align="right", h=h)
        elif kind == "play":
            q, t, side, txt, pts, a, hs = row[2]
            g = self.game
            text(screen, sim.clock(t), x0, y, 16, SOFT, h=h)
            if side is not None:
                text(screen, abbr(side.id), x0 + 90, y, 15, team_color(side.id), bold=True, h=h)
            text(screen, txt, x0 + 160, y, 17, SOFT if side is None else TEXT, bold=bool(pts), h=h)
            text(screen, a, BODY.right - 24 - 70, y, 17, TEXT, bold=bool(pts) and side is g.away, align="right", h=h)
            text(screen, hs, BODY.right - 24, y, 17, TEXT, bold=bool(pts) and side is g.home, align="right", h=h)

    def draw_cells(self, screen, y, h, values, size, color, bold):
        """Stat columns, right-aligned like ESPN."""
        x = BODY.x + 24 + NAME_W
        for (label, w), v in zip(COLS, values):
            x += w
            text(screen, v, x - 8, y, size, color, bold=bold, align="right", h=h)

    def draw_span(self, screen, y, h, s):
        x = BODY.x + 24 + NAME_W
        width = sum(w for _, w in COLS)
        text(screen, s, x + width // 2, y, 16, SOFT, align="center", h=h)

    @staticmethod
    def team_totals(side):
        t = dict.fromkeys(["fg", "fga", "tp", "tpa", "ft", "fta", "orb", "drb", "ast", "stl", "blk", "tov", "pf"], 0)
        for b in side.box.values():
            for k in t:
                t[k] += getattr(b, k)
        return t

    # ----- input -----
    def handle(self, event, pos):
        """pos: the mouse position on the 1600x900 canvas (already scaled from the window)."""
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for rect, callback in self.buttons:
                if rect.collidepoint(pos):
                    callback()
                    return
        elif event.type == pygame.MOUSEWHEEL:
            self.scroll_by(-event.y * 60)
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_DOWN:
                self.scroll_by(60)
            elif event.key == pygame.K_UP:
                self.scroll_by(-60)
            elif event.key == pygame.K_PAGEDOWN:
                self.scroll_by(BODY.height - 60)
            elif event.key == pygame.K_PAGEUP:
                self.scroll_by(-(BODY.height - 60))
            elif event.key == pygame.K_SPACE:
                self.sim_game()


def fit(window_size):
    """Where the 1600x900 canvas goes in the window: scaled to fit, centered, bars on the sides if needed."""
    ww, wh = window_size
    scale = min(ww / W, wh / H)
    w, h = int(W * scale), int(H * scale)
    return pygame.Rect((ww - w) // 2, (wh - h) // 2, w, h), scale


def to_canvas(pos, area, scale):
    """Window mouse position -> canvas position."""
    return (int((pos[0] - area.x) / scale), int((pos[1] - area.y) / scale))


def main():
    pygame.init()
    # start at 90% of the screen, keeping the 16:9 shape; drag the window edge to resize, F for full screen
    try:
        desk_w, desk_h = pygame.display.get_desktop_sizes()[0]
    except (AttributeError, IndexError):
        info = pygame.display.Info()
        desk_w, desk_h = info.current_w, info.current_h
    start_scale = min(desk_w * 0.9 / W, desk_h * 0.9 / H)
    window = pygame.display.set_mode((int(W * start_scale), int(H * start_scale)), pygame.RESIZABLE)
    pygame.display.set_caption("Hoops Sim: Box Score")
    canvas = pygame.Surface((W, H))
    clock = pygame.time.Clock()
    app = App()
    fullscreen = False
    running = True
    while running:
        area, scale = fit(window.get_size())
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_f:
                fullscreen = not fullscreen
                if fullscreen:
                    window = pygame.display.set_mode((desk_w, desk_h), pygame.FULLSCREEN)
                else:
                    window = pygame.display.set_mode((int(W * start_scale), int(H * start_scale)), pygame.RESIZABLE)
            elif event.type == pygame.VIDEORESIZE and not fullscreen:
                window = pygame.display.set_mode(event.size, pygame.RESIZABLE)
            else:
                app.handle(event, to_canvas(pygame.mouse.get_pos(), area, scale))
        app.draw(canvas, to_canvas(pygame.mouse.get_pos(), area, scale))
        window.fill((0, 0, 0))
        window.blit(pygame.transform.smoothscale(canvas, area.size), area.topleft)
        pygame.display.flip()
        clock.tick(FPS)
    pygame.quit()
    sys.exit()


if __name__ == "__main__":
    main()
