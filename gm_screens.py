"""Screens: calendar, game and box score, coaching, team select and team bar, stats, news, player page.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *
from gm_olympics import NATIONS, NATION_BY_TID, is_nation, comp_name, comp_short, comp_callup
from gm_save import list_saves, WEB
import gm_faces as F

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too


class ScreensMixin:
    # ----- game screen -----
    def game_view(self, g):
        if g.get("stage"):
            return self.olympic_view()
        return self.allstar_view() if g.get("allstar") else self.league

    def open_game(self, g):
        self.open = g
        self.box = BoxScore(self.game_view(g), g["result"]) if g["result"] else None
        self.screen = "game"

    def sim_open_game(self):
        g = self.open
        if g["score"] is None and g["date"] == self.today:
            self.play(g)
            self.box = BoxScore(self.game_view(g), g["result"])

    def back_to_calendar(self):
        self.screen = "calendar"
        self.open = None
        self.box = None

    def team_record(self, tid):
        w = l = 0
        for g in self.schedule:
            if g["score"] and tid in (g["home"], g["away"]) and not g.get("playoff"):
                hs, as_ = g["score"]
                won = (hs > as_) == (g["home"] == tid)
                w, l = (w + 1, l) if won else (w, l + 1)
        return w, l

    def projected_five(self, tid):
        """Who starts: your plan for your team, the coach's usual lineup logic for everyone else."""
        if is_nation(tid):
            if tid == self.__dict__.get("national") and self.__dict__.get("plan"):
                self.sync_plan()
                by_id = {p.id: p for p in self.coaching_roster()}
                return [by_id[pid] for pid in self.plan["starters"] if pid in by_id]
            view = self.olympic_view()
            coach = view.coaches.get(tid)
            dressed, _ = sim.Game.dress(view, tid, coach)
            return sim.Side(tid, dressed, random.Random(0), coach).lineup
        if tid == self.team:
            by_id = {p.id: p for p in self.league.team(tid)}
            return [by_id[pid] for pid in self.plan["starters"]]
        coach = self.league.coaches.get(tid)
        dressed, _ = sim.Game.dress(self.league, tid, coach)
        return sim.Side(tid, dressed, random.Random(0), coach).lineup

    # ----- coaching -----
    def default_plan(self):
        """Start from what your head coach would do: his five, his bench order, his styles."""
        nat = self.__dict__.get("national")
        coach = self.national_coach(nat) if nat is not None else self.league.coaches.get(self.team)
        healthy = [p for p in self.coaching_roster() if not p.injured]
        side = sim.Side(nat if nat is not None else self.team, healthy, random.Random(0), coach)
        starters = side.lineup
        bench = sorted((p for p in healthy if p not in starters), key=lambda p: -(p.overall + side.coach_bonus[p.id]))
        return dict(starters=[p.id for p in starters], bench=[p.id for p in bench],
                    offense=side.coach.offense, defense=side.coach.defense)

    def open_coaching(self):
        self.screen = "coaching"
        self.picked = None

    def reset_plan(self):
        self.plan = self.default_plan()
        self.picked = None

    def pick_player(self, where, i):
        """Click one player, then another: they swap (starter <-> starter, starter <-> bench, bench order)."""
        if self.picked is None:
            self.picked = (where, i)
            return
        a, b = self.picked, (where, i)
        self.picked = None
        if a == b:
            return
        la, lb = self.plan[a[0]], self.plan[b[0]]
        la[a[1]], lb[b[1]] = lb[b[1]], la[a[1]]

    def toggle_rest(self, pid):
        rest = self.plan.setdefault("rest", [])
        if pid in rest:
            rest.remove(pid)
        else:
            rest.append(pid)

    def draw_coaching(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        nat = self.__dict__.get("national")
        if nat is not None and not self.__dict__.get("plan"):
            self.plan = self.default_plan()
        self.sync_plan()
        by_id = {p.id: p for p in self.coaching_roster()}
        color = team_color(self.team if nat is None else nat)

        # ----- lineup (left) -----
        panel = pygame.Rect(32, 84, 1000, 800)
        pygame.draw.rect(s, CARD, panel, border_radius=12)
        text(s, "LINEUP", panel.x + 24, panel.y + 18, 20, TEXT, bold=True)
        text(s, "Click two players to swap them", panel.x + 130, panel.y + 21, 15, SOFT)
        self.button(s, mouse, (panel.right - 24 - 170, panel.y + 12, 170, 34), "Reset to coach's", self.reset_plan,
                    HEADER_BG, LINE, TEXT, 14)
        if nat is None:          # club only: the coach market and your owner
            self.button(s, mouse, (panel.right - 24 - 170 - 12 - 150, panel.y + 12, 150, 34), "Coach market", self.open_coach_market,
                        HEADER_BG, LINE, TEXT, 14)
            self.button(s, mouse, (panel.right - 24 - 170 - 12 - 150 - 12 - 110, panel.y + 12, 110, 34), "Owner", self.open_owner,
                        HEADER_BG, LINE, TEXT, 14)

        row_h = 29
        y = panel.y + 60
        cols = dict(slot=panel.x + 24, name=panel.x + 80, pos=panel.x + 400, fit=panel.x + 560, cond=panel.x + 760,
                    rest=panel.x + 800, ovr=panel.right - 24)
        resting = set(self.plan.setdefault("rest", []))

        def header(label, yy):
            text(s, label, cols["slot"], yy, 13, SOFT, bold=True)
            text(s, "POSITIONS", cols["pos"], yy, 13, SOFT, bold=True)
            if label == "STARTERS":
                text(s, "FIT", cols["fit"], yy, 13, SOFT, bold=True)
            text(s, "COND", cols["cond"], yy, 13, SOFT, bold=True, align="right")
            text(s, "OVR", cols["ovr"], yy, 13, SOFT, bold=True, align="right")

        def row(where, i, p, label, yy, dim=False):
            rect = pygame.Rect(panel.x + 12, yy, panel.width - 24, row_h - 2)
            picked = self.picked == (where, i)
            if picked:
                pygame.draw.rect(s, color, rect, border_radius=6)
            elif rect.collidepoint(mouse) and not dim:
                pygame.draw.rect(s, HOVER_BG, rect, border_radius=6)
            fg = WHITE if picked else (OTHER_MONTH if dim else TEXT)
            text(s, label, cols["slot"], yy, 15, WHITE if picked else SOFT, bold=True, h=row_h - 2)
            text(s, p.name, cols["name"], yy, 17, fg, bold=True, h=row_h - 2)
            spots = sim.position_list(p)
            text(s, " ".join(spots), cols["pos"], yy, 15, WHITE if picked else SOFT, h=row_h - 2)
            text(s, self.shown_ovr(p), cols["ovr"], yy, 17 if self.known(p) else 14, fg, bold=True, align="right", h=row_h - 2)
            cond = self.condition(p)
            cc = WHITE if picked else (WIN if cond >= 90 else (hex_color("E0A100") if cond >= 80 else LOSS))
            text(s, f"{cond:.0f}%", cols["cond"], yy, 15, cc, bold=True, align="right", h=row_h - 2)
            # rest toggle: he sits the next game (one game at a time)
            on = p.id in resting
            rr = pygame.Rect(cols["rest"], yy + 3, 76, row_h - 8)
            pygame.draw.rect(s, LOSS if on else (HOVER_BG if rr.collidepoint(mouse) else HEADER_BG), rr, border_radius=5)
            text(s, "RESTING" if on else "Rest", rr.centerx, yy, 12, WHITE if on else SOFT, bold=True, align="center", h=row_h - 2)
            self.buttons.append((rr, lambda pid=p.id: self.toggle_rest(pid)))
            if not dim:
                self.buttons.append((rect, lambda w=where, k=i: self.pick_player(w, k)))
            return rect

        header("STARTERS", y)
        y += 22
        for i, pid in enumerate(self.plan["starters"]):
            p = by_id[pid]
            slot = ("PG", "SG", "SF", "PF", "C")[i]
            row("starters", i, p, slot, y)
            comfort = p.comfort[sim.SLOTS[i]]
            fit_color = WIN if comfort >= 80 else (hex_color("E0A100") if comfort >= 50 else LOSS)
            fit_txt = "Natural" if comfort >= 80 else ("OK" if comfort >= 50 else "Out of position")
            if p.injured and self.picked != ("starters", i):      # hurt: the coach plays someone else until he's back
                text(s, "OUT", cols["fit"], y, 15, LOSS, bold=True, h=row_h - 2)
            elif self.picked != ("starters", i):
                pygame.draw.circle(s, fit_color, (cols["fit"] + 6, y + (row_h - 2) // 2), 6)
                text(s, fit_txt, cols["fit"] + 20, y, 15, SOFT, h=row_h - 2)
            y += row_h
        y += 10
        header("BENCH", y)
        y += 22
        dressed = sim.ROSTER["max_dressed"] - 5
        n = 0          # injured guys aren't listed here (they're under OUT below), so count only the healthy ones
        for i, pid in enumerate(self.plan["bench"]):
            if by_id[pid].injured:
                continue
            if n == dressed:
                pygame.draw.line(s, LINE, (panel.x + 24, y + 4), (panel.right - 24, y + 4))
                text(s, "INACTIVE (only 15 dress)", cols["slot"], y + 8, 13, SOFT, bold=True)
                y += 30
            n += 1
            row("bench", i, by_id[pid], str(n), y)
            y += row_h
        for p in self.coaching_roster():
            if p.injured:
                text(s, "OUT", cols["slot"], y, 15, LOSS, bold=True, h=row_h - 2)
                text(s, f"{p.name}  ({p.injury})", cols["name"], y, 17, OTHER_MONTH, bold=True, h=row_h - 2)
                y += row_h

        # ----- styles (right) -----
        for title, key, menu, top in (("OFFENSE", "offense", OFFENSE_MENU, 84), ("DEFENSE", "defense", DEFENSE_MENU, 484)):
            box = pygame.Rect(1056, top, W - 32 - 1056, 384)
            pygame.draw.rect(s, CARD, box, border_radius=12)
            text(s, title, box.x + 24, box.y + 18, 20, TEXT, bold=True)
            for j, (k, name, desc) in enumerate(menu):
                rect = pygame.Rect(box.x + 12, box.y + 58 + j * 52, box.width - 24, 48)
                chosen = self.plan[key] == k
                if chosen:
                    pygame.draw.rect(s, color, rect, border_radius=8)
                elif rect.collidepoint(mouse):
                    pygame.draw.rect(s, HOVER_BG, rect, border_radius=8)
                text(s, name, rect.x + 14, rect.y + 4, 17, WHITE if chosen else TEXT, bold=True)
                text(s, desc, rect.x + 14, rect.y + 26, 13, WHITE if chosen else SOFT)
                self.buttons.append((rect, lambda kk=key, v=k: self.plan.__setitem__(kk, v)))

    def draw_game(self, s, mouse):
        g = self.open
        day = g["date"]
        played = g["score"] is not None
        status = "FINAL" if played else ("TODAY" if day == self.today else "UPCOMING")
        s.fill(PAGE_BG)
        pygame.draw.rect(s, TOP_BAR, (0, 0, W, 64))
        # same spot as the "Next day" button on the calendar, so you can keep clicking in one place
        self.button(s, mouse, (W - 32 - 190, 12, 190, 40), "Calendar  >", self.back_to_calendar, ACCENT, ACCENT_HOVER, size=16)
        date_txt = day.strftime("%A, %B %d, %Y").replace(" 0", " ")
        text(s, f"{date_txt}   {status}", W // 2, 0, 18, LIGHT, bold=True, align="center", h=64)

        if played and self.box:
            # same box score as the box score program: scoreboard, team tabs, play-by-play
            self.box.buttons = []
            self.box.draw_board(s)
            self.box.draw_tabs(s, mouse)
            self.box.draw_body(s)
            self.buttons += self.box.buttons
            return
        self.draw_preview(s, mouse, g, day == self.today)

    def draw_preview(self, s, mouse, g, game_day):
        away, home = g["away"], g["home"]
        # matchup card
        card = pygame.Rect(32, 88, W - 64, 200)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        for tid, left in ((away, True), (home, False)):
            color = team_color(tid)
            bx = card.x + 28 if left else card.right - 28 - 10
            pygame.draw.rect(s, color, (bx, card.y + 40, 10, 120))
            nx = card.x + 60 if left else card.right - 60
            align = "left" if left else "right"
            text(s, sim.TEAM_NAMES[tid], nx, card.y + 46, 40, TEXT, bold=True, align=align)
            w, l = self.olympic_record(tid) if is_nation(tid) else self.team_record(tid)
            hc = self.national_coach(tid) if is_nation(tid) else None
            coach = hc.name if hc is not None else self.league_coach(tid)
            text(s, f"{w}-{l}  ·  {coach}", nx, card.y + 104, 18, SOFT, align=align)
            text(s, "AWAY" if left else "HOME", nx, card.y + 136, 14, SOFT, bold=True, align=align)
        text(s, "@", card.centerx, card.y, 48, LIGHT, bold=True, align="center", h=card.height)

        # projected starters side by side
        col_w = (W - 64 - 24) // 2
        for i, tid in enumerate((away, home)):
            box = pygame.Rect(32 + i * (col_w + 24), 308, col_w, 420)
            pygame.draw.rect(s, CARD, box, border_radius=12)
            pygame.draw.rect(s, team_color(tid), (box.x + 24, box.y + 26, 6, 24))
            text(s, f"{abbr(tid)}  PROJECTED STARTERS", box.x + 40, box.y + 24, 18, TEXT, bold=True)
            for j, (pos, p) in enumerate(zip(("PG", "SG", "SF", "PF", "C"), self.projected_five(tid))):
                y = box.y + 76 + j * 64
                pygame.draw.line(s, LINE, (box.x + 24, y - 10), (box.right - 24, y - 10))
                text(s, pos, box.x + 24, y, 18, SOFT, bold=True, h=44)
                text(s, p.name, box.x + 90, y, 22, TEXT, bold=True, h=44)
                text(s, self.shown_ovr(p), box.right - 24, y, 22, team_color(tid), bold=True, align="right", h=44)

        # sim button: red on game day, grayed out before it
        btn = pygame.Rect(W // 2 - 160, 752, 320, 64)
        if game_day:
            self.button(s, mouse, btn, "SIM GAME", self.sim_open_game, ACCENT, ACCENT_HOVER, size=24, radius=10)
        else:
            pygame.draw.rect(s, LINE, btn, border_radius=10)
            text(s, "SIM GAME", btn.centerx, btn.y, 24, OTHER_MONTH, bold=True, align="center", h=btn.height)
            days = (g["date"] - self.today).days
            text(s, f"Game day in {days} day{'s' if days != 1 else ''}", W // 2, btn.bottom + 14, 16, SOFT, align="center")

    def change_month(self, step):
        y, m = self.month
        m += step
        if m < 1:
            y, m = y - 1, 12
        elif m > 12:
            y, m = y + 1, 1
        self.month = (y, m)

    def go_today(self):
        self.month = (self.today.year, self.today.month)

    def team_dropdown(self, s, mouse, rect, current, teams, pick, key):
        """A team picker: shows the current team, click it to open the list (works for any number of teams)."""
        rect = pygame.Rect(rect)
        is_open = getattr(self, "dropdown", None) == key
        color = team_color(current)
        self.button(s, mouse, rect, "", lambda: setattr(self, "dropdown", None if self._dd_was == key else key),
                    color, color, WHITE, 16, 8)
        text(s, sim.TEAM_NAMES[current], rect.x + 18, rect.y, 17, WHITE, bold=True, h=rect.height)
        cx, cy = rect.right - 22, rect.centery
        tri = [(cx - 6, cy + 3), (cx + 6, cy + 3), (cx, cy - 4)] if is_open else [(cx - 6, cy - 3), (cx + 6, cy - 3), (cx, cy + 4)]
        pygame.draw.polygon(s, WHITE, tri)
        if not is_open:
            return
        row_h, gap = 40, 4
        top = rect.bottom + 6
        per_col = max(1, (H - top - 24) // (row_h + gap))
        cols = (len(teams) + per_col - 1) // per_col
        rows = min(len(teams), per_col)
        box = pygame.Rect(rect.x, top, cols * (rect.width + gap) + 12 - gap, rows * (row_h + gap) + 12 - gap)
        if box.right > W - 16:
            box.x = W - 16 - box.width

        self._dd_box = box

        def draw_list():
            mouse = self._real_mouse
            pygame.draw.rect(s, LINE, (box.x - 2, box.y, box.width + 4, box.height + 4), border_radius=12)
            pygame.draw.rect(s, CARD, box, border_radius=10)
            self.buttons.append((box, lambda: setattr(self, "dropdown", key)))   # clicks between rows keep it open
            for i, t in enumerate(teams):
                r = pygame.Rect(box.x + 6 + (i // per_col) * (rect.width + gap), box.y + 6 + (i % per_col) * (row_h + gap),
                                rect.width, row_h)
                on = t == current
                self.button(s, mouse, r, "", lambda tt=t: pick(tt), team_color(t) if on else HEADER_BG,
                            team_color(t) if on else LINE, WHITE, 15, 6)
                if not on:
                    pygame.draw.rect(s, team_color(t), (r.x, r.y, 6, r.height), border_top_left_radius=6, border_bottom_left_radius=6)
                text(s, sim.TEAM_NAMES[t], r.x + 18, r.y, 16, WHITE if on else TEXT, bold=True, h=r.height)
                text(s, abbr(t), r.right - 14, r.y, 13, WHITE if on else SOFT, bold=True, align="right", h=r.height)
        self.overlays.append(draw_list)

    # ----- team select -----
    def select_leagues(self):
        """(key, label) for the league picker: each league, then International (national teams)."""
        top = sim.top_league()
        out = [(top, self.league_name(top))] + [(lid, self.league_name(lid)) for lid in self.other_leagues()]
        if NATIONS:
            out.append(("INT", "International"))
        return out

    def select_group_of(self, tid):
        """A team's group for the picker: its conference, or a country's continent (nations tab)."""
        if is_nation(tid):
            return (NATION_BY_TID[tid].get("continent") or "").strip() or None
        return sim.team_conference(tid)

    def select_groups(self, league):
        """(key, label) for the group picker: All, then the league's conferences (or continents), in order."""
        out, seen = [("ALL", "All")], set()
        for t in self.select_teams(league, "ALL"):
            gp = self.select_group_of(t)
            if gp is not None and gp not in seen:
                seen.add(gp)
                out.append((gp, gp if league == "INT" else self.conf_name(gp)))
        out[1:] = sorted(out[1:], key=lambda o: o[1] if league == "INT"
                         else float(sim.CONFERENCES.get(o[0], {}).get("order") or 99))
        return out

    def select_teams(self, league, group=None):
        group = getattr(self, "select_group", "ALL") if group is None else group
        if league == "INT":
            teams = [r["tid"] for r in self.ranked_nations()]
        elif league != sim.top_league():
            teams = sorted(self.clubs.get(league, []), key=lambda t: sim.TEAM_NAMES.get(t, ""))
        else:
            teams = sorted(self.teams, key=lambda t: (sim.TEAM_NAMES[t], sim.TEAMS.get(t, {}).get("teamName", "")))
        picked = [t for t in teams if group == "ALL" or self.select_group_of(t) == group]
        return picked or teams

    def set_select_league(self, league):
        self.select_league = league
        self.select_group = "ALL"
        self.select_tid = self.select_teams(league)[0]

    def set_select_group(self, group):
        self.select_group = group
        self.select_tid = self.select_teams(getattr(self, "select_league", None) or sim.top_league())[0]

    def squad(self, tid):
        """A team's players: an NBA roster, or a country's national team as it would be picked today."""
        return self.national_pool(tid, healthy=False) if is_nation(tid) else list(self.league.team(tid))

    def draw_select(self, s, mouse):
        """Pick a league (or International), then a team from it, see its card and roster, then start."""
        s.fill(PAGE_BG)
        pygame.draw.rect(s, TOP_BAR, (0, 0, W, 64))
        text(s, "HOOPS SIM", 32, 0, 22, WHITE, bold=True, h=64)
        saves = list_saves()
        if saves:
            self.choice_dropdown(s, mouse, (W - 32 - 340, 12, 340, 40), None, [(d, d.replace("_", "  ")) for d in saves[:10]],
                                 self.load_save, "loadsave", placeholder="Load a save")
        league = getattr(self, "select_league", None) or sim.top_league()
        nation = league == "INT"
        text(s, "Choose your team", W // 2, 96, 40, TEXT, bold=True, align="center")
        text(s, "You'll coach your country: its roster is picked from its best players." if nation
             else "You'll coach this club: lineups and minutes. Its parent club decides who's on the roster." if league != sim.top_league()
             else "You'll run this franchise for the season.", W // 2, 148, 20, SOFT, align="center")
        teams = self.select_teams(league)
        tid = getattr(self, "select_tid", None)
        if tid not in teams:
            tid = self.select_tid = teams[0]
        color = team_color(tid)

        # left: the team's card; right: its roster and setup
        card = pygame.Rect(W // 2 - 620, 270, 360, 470)
        self.team_card(s, mouse, card, tid, clickable=False)
        panel = pygame.Rect(card.right + 32, 270, W // 2 + 620 - card.right - 32, 470)
        pygame.draw.rect(s, CARD, panel, border_radius=14)
        full = f"{sim.TEAM_NAMES[tid]} {sim.TEAMS.get(tid, {}).get('teamName', '')}".strip()
        text(s, full, panel.x + 28, panel.y + 18, 28, TEXT, bold=True)
        if nation:
            r = NATION_BY_TID[tid]
            nxt = self.next_event()
            event = "-"
            if nxt:
                c, yr, start = nxt
                event = f"{yr} {comp_name(c)}, {start.strftime('%b')} {start.day}" + (
                    "" if self.in_field(tid, yr, c) else " (not in the field yet)")
            info = [("FIBA RANK", f"#{self.fiba_rank(tid)}  ({self.fiba_points()[r['nation']]:.0f} pts)"),
                    ("PLAYER POOL", f"{len(self.nation_players(tid))} in the NBA"),
                    ("NEXT EVENT", event)]
        else:
            coach = getattr(self.league, "coaches", {}).get(tid)
            off = dict((k, lbl) for k, lbl, _ in OFFENSE_MENU).get(coach.offense, "Dynamic") if coach else "Dynamic"
            dfn = dict((k, lbl) for k, lbl, _ in DEFENSE_MENU).get(coach.defense, "Dynamic") if coach else "Dynamic"
            conf, div = sim.team_conference(tid), sim.team_division(tid)
            where = " · ".join(x for x in (self.conf_name(conf, True) if conf is not None else "",
                                           (sim.DIVISIONS.get(div, {}).get("name") or "") + " Division" if div is not None else "") if x)
            info = [("COACH", self.league_coach(tid)), ("STYLE", f"{off} / {dfn}"),
                    ("DIRECTION", (sim.TEAMS.get(tid, {}).get("teamDirection") or "-").strip().title() or "-")]
            if where:
                info.insert(0, ("LEAGUE", where))
        y = panel.y + 66
        for label, val in info:
            text(s, label, panel.x + 28, y, 13, SOFT, bold=True, h=26)
            text(s, val, panel.x + 150, y, 17, TEXT, h=26)
            y += 28
        # roster, best first
        y += 10
        cols = [("POS", 120), ("AGE", 70), ("OVR", 70)]
        if nation:
            cols.insert(0, ("TEAM", 80))
        name_w = panel.width - 56 - sum(w for _, w in cols)
        pygame.draw.rect(s, HEADER_BG, (panel.x, y, panel.width, 30))
        text(s, "NATIONAL TEAM" if nation else "ROSTER", panel.x + 28, y, 13, TEXT, bold=True, h=30)
        cx = panel.x + 28 + name_w
        for label, cw in cols:
            cx += cw
            text(s, label, cx - 8, y, 13, TEXT, bold=True, align="right", h=30)
        y += 30
        players = sorted((p for p in self.squad(tid) if not getattr(p, "placeholder", False)),   # no walk-ons or fill-ins
                         key=lambda p: -self.seen_ovr(p))
        row_h = 26
        fit_rows = max(1, (panel.bottom - 12 - y) // row_h)
        if not players:
            text(s, "Nobody from here in the league yet: the team would be filled from its own league.",
                 panel.x + 28, y + 8, 15, SOFT)
        for p in players[:fit_rows]:
            spots = "/".join(sim.position_list(p)) or "-"
            text(s, p.name, panel.x + 28, y, 16, TEXT, h=row_h)
            age = self.age(p)
            vals = [spots, age if age is not None else "-", self.shown_ovr(p)]
            if nation:
                vals.insert(0, abbr(p.team) if p.team in self.teams or p.team in C.OTHER_CLUBS else "FA")
            cx = panel.x + 28 + name_w
            for (label, cw), v in zip(cols, vals):
                cx += cw
                text(s, v, cx - 8, y, 16, rating_color(self.seen_ovr(p)) if label == "OVR" else TEXT, bold=label == "OVR", align="right", h=row_h)
            y += row_h
        if len(players) > fit_rows:
            text(s, f"+{len(players) - fit_rows} more", panel.right - 28, panel.bottom - 30, 14, SOFT, align="right")

        # start button under the panels
        self.button(s, mouse, (W // 2 - 220, card.bottom + 28, 440, 56),
                    f"Coach {sim.TEAM_NAMES[tid]}" if nation else f"Start as the {full}", lambda: self.pick_team(tid),
                    color, color, WHITE, 20, 10)
        # the dropdowns last so their lists draw over everything
        groups = self.select_groups(league)
        if getattr(self, "select_group", None) not in dict(groups):
            self.select_group = "ALL"
        text(s, "LEAGUE", W // 2 - 620, 196, 14, SOFT, bold=True, h=52)
        text(s, "CONTINENT" if nation else "GROUP", W // 2 - 270, 196, 14, SOFT, bold=True, h=52)
        text(s, "TEAM", W // 2 + 90, 196, 14, SOFT, bold=True, h=52)
        self.team_dropdown(s, mouse, (W // 2 + 150, 196, 470, 52), tid, teams, lambda t: setattr(self, "select_tid", t), "select")
        self.choice_dropdown(s, mouse, (W // 2 - 170, 196, 230, 52), self.select_group, groups, self.set_select_group,
                             "selectgroup")
        self.choice_dropdown(s, mouse, (W // 2 - 540, 196, 240, 52), league, self.select_leagues(), self.set_select_league,
                             "selectleague")

    def team_card(self, s, mouse, rect, tid, compact=False, clickable=True):
        hover = clickable and rect.collidepoint(mouse)
        color = team_color(tid)
        # layout: (band height, abbr size, name y, coach y, rating y, line y, top label y, first player y, player step)
        L = (120, 56, 140, 178, 206, 248, 262, 290, 28) if not compact else (64, 38, 76, 108, 130, 164, 174, 196, 24)
        band, asize, ny, cy, ry, ly, ty, py, step = L
        # card with a lift on hover
        if hover:
            pygame.draw.rect(s, LINE, rect.move(0, 4), border_radius=14)
        pygame.draw.rect(s, CARD, rect, border_radius=14)
        pygame.draw.rect(s, color, (rect.x, rect.y, rect.width, band), border_top_left_radius=14, border_top_right_radius=14)
        text(s, abbr(tid), rect.centerx, rect.y, asize, WHITE, bold=True, align="center", h=band)

        players = sorted(self.squad(tid), key=lambda p: -p.overall)
        if is_nation(tid):
            line = "GM: You" if self.__dict__.get("national") == tid else \
                f"FIBA rank #{self.fiba_rank(tid)}"
        else:
            line = f"Coach: {self.league_coach(tid)}"
        text(s, sim.TEAM_NAMES[tid], rect.x + 20, rect.y + ny, 26 if not compact else 22, TEXT, bold=True)
        text(s, line, rect.x + 20, rect.y + cy, 16 if not compact else 14, SOFT)

        top8 = players[:8]
        team_ovr = round(sum(p.overall for p in top8) / max(len(top8), 1))
        text(s, "TEAM RATING", rect.x + 20, rect.y + ry + 8, 14, SOFT, bold=True)
        text(s, team_ovr, rect.right - 20, rect.y + ry, 28 if not compact else 24, color, bold=True, align="right")
        pygame.draw.line(s, LINE, (rect.x + 20, rect.y + ly), (rect.right - 20, rect.y + ly))

        text(s, "TOP PLAYERS", rect.x + 20, rect.y + ty, 14 if not compact else 12, SOFT, bold=True)
        fs = 17 if not compact else 15
        for j, p in enumerate(players[:4]):
            y = rect.y + py + j * step
            if y + step > rect.bottom:
                break
            name, f = p.name, font(fs)
            room = max(40, font(fs, True).size(self.shown_ovr(p))[0] + 12)
            while f.size(name)[0] > rect.width - 40 - room and len(name) > 4:   # leave room for the rating
                name = name[:-2].rstrip(" -.") + "."
            text(s, name, rect.x + 20, y, fs, TEXT)
            text(s, self.shown_ovr(p), rect.right - 20, y, fs, TEXT, bold=True, align="right")

        if hover:
            pygame.draw.rect(s, color, rect, width=3, border_radius=14)
        if clickable:
            self.buttons.append((rect, lambda t=tid: self.pick_team(t)))

    def national_record(self):
        """Your national team's record in this year's Olympics (0-0 between tournaments)."""
        nat = self.__dict__.get("national")
        o = self.olympics()
        w = l = 0
        for g in (o or {}).get("games") or ():
            if g.get("score") and nat in (g["home"], g["away"]):
                hs, as_ = g["score"]
                mine, theirs = (hs, as_) if g["home"] == nat else (as_, hs)
                w, l = (w + 1, l) if mine > theirs else (w, l + 1)
        return w, l

    def draw_national(self, s, mouse):
        """Your national team: its card, the team as it would be picked today, and what's next."""
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        nat = self.national
        card = pygame.Rect(32, 84, 360, 470)
        self.team_card(s, mouse, card, nat, clickable=False)
        panel = pygame.Rect(card.right + 32, 84, W - card.right - 64, H - 84 - 24)
        pygame.draw.rect(s, CARD, panel, border_radius=14)
        text(s, f"{sim.TEAM_NAMES[nat]} national team", panel.x + 28, panel.y + 18, 28, TEXT, bold=True)
        nxt = self.next_event()
        if nxt:
            c, yr, start = nxt
            cu = comp_callup(c, yr)
            where = "in the field" if self.in_field(nat, yr, c) else "not in the field yet (host + best FIBA ranks)"
            line = (f"Next: {yr} {comp_name(c)}, {start.strftime('%b')} {start.day}, {where}. "
                    f"Call-up day {cu.strftime('%b')} {cu.day}.")
        else:
            line = "No international events on the calendar."
        text(s, line, panel.x + 28, panel.y + 62, 17, SOFT)
        hc = self.national_coach(nat)
        if hc is not None:
            job = (f"also {abbr(hc.team)} head coach" if hc.team in self.teams and self.league.coaches.get(hc.team) is hc
                   else f"{abbr(hc.team)} staff" if hc.team else "domestic coach" if getattr(hc, "placeholder", False) else "out of work")
            hline = f"Head coach: {hc.name} ({job})"
        else:
            hline = "Head coach: called up on each event's call-up day, with the roster"
        text(s, hline, panel.x + 28, panel.y + 84, 16, SOFT)
        y = panel.y + 112
        cols = [("TEAM", 90), ("POS", 120), ("AGE", 70), ("OVR", 70)]
        name_w = panel.width - 56 - sum(w for _, w in cols)
        team = self.national_pool(nat)
        no_ids = {p.id for p in self.declines(nat, 99)}
        rest = [p for p in sorted(self.nation_players(nat), key=lambda p: -p.overall) if p not in team and p.id not in no_ids][:8]
        no = self.declines(nat, 6)
        for title, group in (("THE TEAM AS IT WOULD BE PICKED TODAY", team), ("NEXT IN LINE", rest), ("WOULD SAY NO", no)):
            if not group:
                continue
            pygame.draw.rect(s, HEADER_BG, (panel.x, y, panel.width, 30))
            text(s, title, panel.x + 28, y, 13, TEXT, bold=True, h=30)
            cx = panel.x + 28 + name_w
            for label, cw in cols:
                cx += cw
                text(s, label, cx - 8, y, 13, TEXT, bold=True, align="right", h=30)
            y += 30
            for p in group:
                if y + 26 > panel.bottom - 8:
                    break
                rr = pygame.Rect(panel.x + 20, y, name_w, 26)
                if rr.collidepoint(mouse):
                    pygame.draw.rect(s, HOVER_BG, rr, border_radius=4)
                self.buttons.append((rr, lambda pl=p: self.open_player(pl)))
                text(s, p.name, panel.x + 28, y, 16, TEXT, h=26)
                age = self.age(p)
                vals = [abbr(p.team) if p.team in self.teams or p.team in C.OTHER_CLUBS else "FA", "/".join(sim.position_list(p)) or "-",
                        age if age is not None else "-", self.shown_ovr(p)]
                cx = panel.x + 28 + name_w
                for (label, cw), v in zip(cols, vals):
                    cx += cw
                    text(s, v, cx - 8, y, 16, rating_color(self.seen_ovr(p)) if label == "OVR" else TEXT,
                         bold=label == "OVR", align="right", h=26)
                y += 26
            y += 14
        if not team:
            text(s, "Nobody from here plays in the league: the team would be filled from its own league.",
                 panel.x + 28, y + 8, 16, SOFT)

    def league_coach(self, tid):
        coach = getattr(self.league, "coaches", {}).get(tid)
        return coach.name if coach else "Default coach"

    # every tab a league can have: name in the leagues tab's screens column -> (label, screen, open it)
    def tab_kinds(self):
        return {"calendar": ("Calendar", "calendar", self.back_to_calendar),
                "team": ("Team", "team", self.open_team),
                "coaching": ("Coaching", "coaching", self.open_coaching),
                "staff": ("Staff", "staff", self.open_staff),
                "scouting": ("Scouting", "scouting", self.open_scouting),
                "recruitment": ("Recruitment", "scouting", self.open_scouting),
                "standings": ("Standings", "standings", self.open_standings),
                "stats": ("Stats", "stats", self.open_stats),
                "contracts": ("Contracts", "contracts", self.open_contracts),
                "freeagents": ("Free agents", "freeagents", self.open_free_agents),
                "portal": ("Portal", "portal", self.open_portal),
                "trades": ("Trades", "trades", self.open_trades),
                "draft": ("Draft", "draft", self.open_draft),
                "news": ("News", "news", self.open_news)}

    def league_tabs(self, lid):
        """The top bar's tabs for a league: its screens column on the leagues tab ("calendar; team; ..." in the
        order they show). Blank: all of them (a college gets recruitment and portal, everyone else scouting and
        free agents)."""
        import league_rules as LR
        kinds = self.tab_kinds()
        row = LR.load()[0].get(lid) or {}
        names = [x.strip().lower().replace(" ", "") for x in (row.get("screens") or "").replace(",", ";").split(";")]
        names = [x for x in names if x in kinds]
        if not names:
            college = DR.outside_kind(lid) == "college"
            names = ["calendar", "team", "coaching", "staff", "recruitment" if college else "scouting", "standings",
                     "stats", "contracts", "portal" if college else "freeagents", "trades", "draft", "news"]
        return tuple(kinds[x] for x in names)

    def draw_team_bar(self, s, mouse):
        """Top bar on your team's screens: team, record, date, Coaching, Play game / Next day."""
        pygame.draw.rect(s, TOP_BAR, (0, 0, W, 64))
        nat = self.__dict__.get("national")
        who = self.team if nat is None else nat
        pygame.draw.rect(s, team_color(who), (32, 18, 8, 28))
        x = 52 + text(s, sim.TEAM_NAMES[who], 52, 0, 22, WHITE, bold=True, h=64) + 16
        w, l = self.record() if nat is None else self.national_record()
        x += text(s, f"{w}-{l}", x, 0, 20, LIGHT, h=64) + 24
        text(s, self.today.strftime("%a, %b %d, %Y").replace(" 0", " "), x, 0, 18, LIGHT, h=64)

        # screens: Calendar / Coaching / Stats (the one you're on is lit in your team color)
        color = team_color(who)
        tabs = self.league_tabs(self.user_league())
        if nat is not None:          # national team job: no club screens
            tabs = tuple(t for t in tabs if t[1] in ("calendar", "team", "coaching", "standings", "stats", "news"))
            tabs = tabs[:3] + (("Staff", "natstaff", self.open_national_staff),) + tabs[3:]
            if self.olympics():
                tabs += ((comp_short(self.event_comp()), "olympics", self.open_olympics),)
        bw, gap = (82, 6) if len(tabs) <= 10 else (74, 6) if len(tabs) <= 11 else (68, 5)
        widths = [bw + (20 if len(t[0]) >= 11 else 0) for t in tabs]       # a long name (Recruitment) gets room
        bx = W - 32 - 190 - 24 - sum(widths) - (len(tabs) - 1) * gap
        offers = sum(1 for o in self.trade_offers() if o["expires"] >= self.today) if nat is None and self.gm_mode() else 0
        for (label, screen, action), bw in zip(tabs, widths):
            on = self.screen == screen
            bg, hv, fg = (color, color, WHITE) if on else (BUTTON, BUTTON_HOVER, WHITE)
            if screen == "trades" and offers:     # teams have called: yellow, with how many offers are waiting
                label = f"Trades ({offers})"
                if not on:
                    bg, hv, fg = OFFER_YELLOW, OFFER_YELLOW_HOVER, TEXT
            self.button(s, mouse, (bx, 12, bw, 40), label, action, bg, hv, fg, size=14 if bw > 70 else 13)
            bx += bw + gap
        mine = self.my_game_today()
        label = "Play game  >" if mine and mine["score"] is None else "Next day  >"
        if self.gl_draft_waiting():
            label = "G League Draft  >"
        if self.draft_night_today():
            label = "Draft night  >"
        self.button(s, mouse, (W - 32 - 190, 12, 190, 40), label, self.continue_day, ACCENT, ACCENT_HOVER, size=16)

    # ----- stats -----
    def open_stats(self):
        self.screen = "stats"
        self.stats_comp = None          # opens on whatever's going on (or just finished)
        if self.stats_team is None:
            self.stats_team = self.team

    def stats_comps(self):
        """Competitions the stats screen can show. Each one's latest edition stays until the next one is played."""
        played = lambda gs: any(g.get("score") for g in gs)
        past = self.past_seasons[-1]["schedule"] if self.past_seasons else []
        season_label = lambda gs: (lambda y: f"{y}-{str(y + 1)[2:]}")(C.season_of(gs[0]["date"])) if gs else ""
        out = []
        for key, name, po in (("reg", "Regular Season", False), ("po", "Playoffs", True)):
            gs = [g for g in self.schedule if bool(g.get("playoff")) == po]
            now = played(gs) or (not po and not past)
            if not now:
                gs = [g for g in past if bool(g.get("playoff")) == po]
            if key == "reg" or played(gs):
                out.append(dict(key=key, label=f"{season_label(gs)} {name}".strip(), games=gs, teams=self.teams,
                                roster=(lambda t: self.league.team(t)) if now else (lambda t: [])))
        sl = self.__dict__.get("_summer")
        if sl and played(sl["games"]):
            out.append(dict(key="sl", label=f"{sl['year']} Summer League", games=sl["games"], teams=self.teams,
                            roster=lambda t, r=sl["rosters"]: r.get(t, [])))
        o = self.__dict__.get("_olympics")
        if o and played(o["games"]):
            out.append(dict(key="oly", label=f"{o['year']} {comp_name(self.event_comp(o))}", games=o["games"], teams=list(o["rosters"]),
                            roster=lambda t, r=o["rosters"]: r.get(t, [])))
        for c in out:
            c.setdefault("league", 1 if c["key"] != "oly" else 0)
        for lid in self.other_leagues():          # the G League (and other leagues): this season, else last season
            st = self.other_season(lid)
            if not any(g["score"] for g in st["games"]):
                st = (self.__dict__.get("other_past", {}).get(lid) or [st])[-1]
            roster = (lambda t: self.league.team(t)) if st is self.other_season(lid) else (lambda t: [])
            lab = season_label(st["games"])
            for comp, name in (("reg", "Regular Season"), ("opener", st.get("opener") or ""), ("playoff", "Playoffs")):
                gs = [g for g in st["games"] if g["comp"] == comp]
                if gs and (comp == "reg" or played(gs)):
                    out.append(dict(key=f"L{lid}{comp}", label=f"{lab} {name}".strip(), games=gs, league=lid,
                                    teams=sorted(self.clubs.get(lid, [])), roster=roster))
        for c in out:
            c["last"] = max((g["date"] for g in c["games"] if g.get("score")), default=datetime.date.min)
        return out

    def comp_totals(self, games_list, tid):
        """Player totals, games, points for/against and record for one team in one competition."""
        totals, games, pf, pa, w, l = {}, 0, 0, 0, 0, 0
        for g in games_list:
            res = g.get("result")
            if not res or tid not in (g["home"], g["away"]):
                continue
            side = res.home if res.home.id == tid else res.away
            other = res.away if side is res.home else res.home
            games += 1
            pf += side.score
            pa += other.score
            w, l = (w + 1, l) if side.score > other.score else (w, l + 1)
            for pid, b in side.box.items():
                t = totals.setdefault(pid, dict.fromkeys(
                    ["gp", "sec", "pts", "fg", "fga", "tp", "tpa", "ft", "fta", "orb", "drb", "ast", "stl", "blk", "tov", "pf", "gs"], 0))
                if b.sec > 0:
                    t["gp"] += 1
                for k in t:
                    if k != "gp":
                        t[k] += getattr(b, k)
        return totals, games, pf, pa, w, l

    def player_totals(self, games_list):
        """Every player's totals in these games, all his teams together (traded mid-season: one line).
        Returns ({pid: totals}, {pid: [team ids in the order he played for them]})."""
        totals, teams = {}, {}
        for g in sorted((g for g in games_list if g.get("result")), key=lambda g: g["date"]):
            res = g["result"]
            for side in (res.home, res.away):
                for pid, b in side.box.items():
                    t = totals.setdefault(pid, dict.fromkeys(
                        ["gp", "sec", "pts", "fg", "fga", "tp", "tpa", "ft", "fta", "orb", "drb", "ast", "stl", "blk", "tov", "pf", "gs"], 0))
                    if b.sec > 0:
                        t["gp"] += 1
                        tl = teams.setdefault(pid, [])
                        if not tl or tl[-1] != side.id:
                            tl.append(side.id)
                    for k in t:
                        if k != "gp":
                            t[k] += getattr(b, k)
        return totals, teams

    def teams_label(self, team_ids):
        """'PHI-CHA' for a player who played for both this season (in order)."""
        out = []
        for t in team_ids:
            if t not in out:
                out.append(t)
        return "-".join(abbr(t) for t in out)

    def choice_dropdown(self, s, mouse, rect, current, options, pick, key, placeholder=""):
        """A plain picker: (value, label) options, click to open."""
        rect = pygame.Rect(rect)
        is_open = getattr(self, "dropdown", None) == key
        self.button(s, mouse, rect, "", lambda: setattr(self, "dropdown", None if self._dd_was == key else key),
                    HEADER_BG, LINE, TEXT, 16, 8)
        text(s, dict(options).get(current, placeholder), rect.x + 18, rect.y, 17, TEXT, bold=True, h=rect.height)
        cx, cy = rect.right - 22, rect.centery
        tri = [(cx - 6, cy + 3), (cx + 6, cy + 3), (cx, cy - 4)] if is_open else [(cx - 6, cy - 3), (cx + 6, cy - 3), (cx, cy + 4)]
        pygame.draw.polygon(s, TEXT, tri)
        if not is_open:
            return
        row_h, gap = 40, 4
        box = pygame.Rect(rect.x, rect.bottom + 6, rect.width + 12, len(options) * (row_h + gap) + 12 - gap)
        self._dd_box = box

        def draw_list():
            mouse = self._real_mouse
            pygame.draw.rect(s, LINE, (box.x - 2, box.y, box.width + 4, box.height + 4), border_radius=12)
            pygame.draw.rect(s, CARD, box, border_radius=10)
            self.buttons.append((box, lambda: setattr(self, "dropdown", key)))
            for i, (v, label) in enumerate(options):
                r = pygame.Rect(box.x + 6, box.y + 6 + i * (row_h + gap), rect.width, row_h)
                on = v == current
                self.button(s, mouse, r, "", lambda vv=v: pick(vv), ACCENT if on else HEADER_BG, ACCENT_HOVER if on else LINE, WHITE, 15, 6)
                text(s, label, r.x + 18, r.y, 16, WHITE if on else TEXT, bold=True, h=r.height)
        self.overlays.append(draw_list)

    def draft_text(self, p):
        """Players tab draftYear / draftRound / draftPick (overall) / draftTeam: "2018 R1 #3 ATL", or Undrafted.
        draftTeam is the team that made the pick (an abbreviation from the sheet, a team id for picks made in-game)."""
        info = p.info
        year = (info.get("draftYear") or "").strip()
        if info.get("contractType") == "recruit":
            return "-"
        if not year:
            return f"{p.draft_year} prospect" if getattr(p, "draft_year", None) and info.get("contractType") == "draftProspect" else "Undrafted"
        rnd, pick = (info.get("draftRound") or "").strip(), (info.get("draftPick") or "").strip()
        if not rnd or not pick:          # went through a draft without being picked (his class year is kept)
            return "Undrafted"
        return f"{year} R{rnd} #{pick}"

    def season_totals(self, tid, playoffs=False):
        """This season's player totals, games and points for/against (playoffs=True for playoff games only)."""
        return self.comp_totals([g for g in self.schedule if bool(g.get("playoff")) == playoffs], tid)[:4]

    def draw_stats(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        comps = self.stats_comps()
        mine = [c for c in comps if c["league"] == self.user_league()] or comps
        comp = next((c for c in comps if c["key"] == getattr(self, "stats_comp", None)), None) \
            or max(mine, key=lambda c: c["last"])           # default: whatever's going on in your league, or just finished
        self.stats_comp = comp["key"]
        tid = self.stats_team
        if tid not in comp["teams"]:          # Olympics: your guy's country, else the top-ranked one
            mine = [t for t in comp["teams"] if any(p.team == self.team for p in comp["roster"](t))
                    or (self.team is not None and self.affiliate_of(t) == self.team)]
            tid = self.stats_team = mine[0] if mine else (self.team if self.team in comp["teams"] else comp["teams"][0])
        color = team_color(tid)

        def pick_comp(k):
            self.stats_comp = k

        def pick_league(lid):        # the league's latest competition
            mine = [c for c in comps if c["league"] == lid]
            if mine:
                self.stats_comp = max(mine, key=lambda c: c["last"])["key"]
        leagues = []
        for c in comps:
            if c["league"] not in [k for k, _ in leagues]:
                leagues.append((c["league"], self.league_name(c["league"]) if c["league"] else "International"))
        text(s, "League:", 32, 84, 16, SOFT, bold=True, h=44)
        self.choice_dropdown(s, mouse, (110, 84, 200, 44), comp["league"], leagues, pick_league, "stats_league")
        text(s, "Competition:", 330, 84, 16, SOFT, bold=True, h=44)
        self.choice_dropdown(s, mouse, (450, 84, 300, 44), comp["key"],
                             [(c["key"], c["label"]) for c in comps if c["league"] == comp["league"]], pick_comp, "stats_comp")
        text(s, "Team:", 770, 84, 16, SOFT, bold=True, h=44)
        self.team_dropdown(s, mouse, (838, 84, 260, 44), tid, comp["teams"], lambda tt: setattr(self, "stats_team", tt), "stats")

        totals, games, pf, pa, w, l = self.comp_totals(comp["games"], tid)
        team_only = dict(totals)              # just his games for this team (for the team row)
        card = pygame.Rect(32, 144, W - 64, H - 144 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, color, (card.x + 24, card.y + 22, 8, 32))
        text(s, sim.TEAM_NAMES[tid] + "  ·  " + comp["label"], card.x + 44, card.y + 18, 28, TEXT, bold=True)
        summary = f"{w}-{l}"
        if games:
            summary += f"   ·   {pf / games:.1f} PPG   ·   {pa / games:.1f} opp PPG"
        text(s, summary, card.right - 24, card.y + 26, 18, SOFT, align="right")

        # same columns as the player page's career table (basketball-reference's per game)
        # makes, TS%, ORB / DRB and fouls are tracked too: add them back to cols and line() to show them
        cols = [("GP", 56), ("GS", 56), ("MIN", 70), ("PTS", 70), ("FGA", 70), ("FG%", 76), ("3PA", 70), ("3P%", 76), ("FTA", 70),
                ("FT%", 76), ("TRB", 70), ("AST", 70), ("STL", 66), ("BLK", 66), ("TOV", 66)]
        name_w = card.width - 48 - sum(w for _, w in cols)
        y = card.y + 76
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 34))
        text(s, "PLAYER   (per game)", card.x + 24, y, 14, TEXT, bold=True, h=34)
        cx = card.x + 24 + name_w
        for label, cw in cols:
            cx += cw
            text(s, label, cx - 8, y, 14, TEXT, bold=True, align="right", h=34)
        y += 34

        # the roster, plus anyone whose last team in this competition was them (released, or a past season);
        # traded away mid-season: he shows on his new team, with his stats from both teams together
        all_totals, played_for = self.player_totals(comp["games"])
        players = list(comp["roster"](tid))
        have = {p.id for p in players}
        by_id = {p.id: p for p in self.league.players}
        players = [p for p in players if not played_for.get(p.id) or played_for[p.id][-1] == tid
                   or p.team == tid or tid not in self.teams]
        players += [by_id[pid] for pid in totals if pid not in have and pid in by_id and played_for.get(pid, [tid])[-1] == tid]
        moved = {pid: self.teams_label(tl) for pid, tl in played_for.items() if len(set(tl)) > 1}
        totals = {pid: all_totals.get(pid, t) for pid, t in totals.items()}
        totals.update({p.id: all_totals[p.id] for p in players if p.id in all_totals})
        def ppg(p):
            t = totals.get(p.id)
            return t["pts"] / t["gp"] if t and t["gp"] else 0.0
        has_games = lambda p: bool(totals.get(p.id) and totals[p.id]["gp"])
        players.sort(key=lambda p: (not has_games(p), -ppg(p), -p.overall))   # played first, by points
        pct = lambda m, a: f"{100 * m / a:.1f}" if a else "-"

        def line(t, g):
            """Per game values for the columns, from box totals over g games."""
            per = lambda k: f"{t.get(k, 0) / g:.1f}"
            return [f"{t['sec'] / 60 / g:.1f}", per("pts"), per("fga"), pct(t["fg"], t["fga"]),
                    per("tpa"), pct(t["tp"], t["tpa"]), per("fta"), pct(t["ft"], t["fta"]),
                    f"{(t['orb'] + t['drb']) / g:.1f}", per("ast"), per("stl"), per("blk"), per("tov")]
        row_h = 26
        team_row = games and team_only
        bottom = card.bottom - 8 - (row_h + 6 if team_row else 0)
        for p in players:
            if y + row_h > bottom:
                break
            t = totals.get(p.id)
            gp = t["gp"] if t else 0
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            name_rect = pygame.Rect(card.x + 16, y, name_w, row_h)
            if name_rect.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, name_rect, border_radius=4)
            nw = text(s, p.name, card.x + 24, y, 16, TEXT if gp else OTHER_MONTH, bold=True, h=row_h)
            if p.id in moved:            # traded this season: whose games these are
                text(s, moved[p.id], card.x + 24 + nw + 10, y, 13, SOFT, bold=True, h=row_h)
            if not getattr(p, "placeholder", False):          # Olympic placeholders have no player page
                self.buttons.append((name_rect, lambda pl=p: self.open_player(pl)))
            if gp:
                vals = [gp, t.get("gs", 0)] + line(t, gp)
            else:
                vals = [0] + ["-"] * (len(cols) - 1)
            cx = card.x + 24 + name_w
            for (label, cw), v in zip(cols, vals):
                cx += cw
                text(s, v, cx - 8, y, 15, TEXT if gp else OTHER_MONTH, bold=label == "PTS" and gp, align="right", h=row_h)
            y += row_h
        if team_row:                 # the whole team, per game (every player's games for this team added up)
            t = {k: sum(x.get(k, 0) or 0 for x in team_only.values()) for k in
                 ["sec", "pts", "fg", "fga", "tp", "tpa", "ft", "fta", "orb", "drb", "ast", "stl", "blk", "tov", "pf"]}
            t["pts"] = pf                  # the real score (same thing, unless a box is missing)
            y = min(y, bottom) + 6
            pygame.draw.line(s, LINE, (card.x + 16, y - 3), (card.right - 16, y - 3), 2)
            text(s, "Team", card.x + 24, y, 16, TEXT, bold=True, h=row_h)
            cx = card.x + 24 + name_w
            for (label, cw), v in zip(cols, [games, ""] + line(t, games)):
                cx += cw
                text(s, v, cx - 8, y, 15, TEXT, bold=True, align="right", h=row_h)
        if not games:
            text(s, "No games played yet.", card.centerx, card.bottom - 60, 18, SOFT, align="center")

    # ----- free agents -----
    # ----- news -----
    NEWS_KINDS = (("all", "All"), ("trade", "Trades"), ("signing", "Signings"), ("direction", "Team direction"),
                  ("draft", "Draft"), ("award", "Awards"), ("jersey", "Jerseys"), ("coach", "Coaches"), ("other", "Other"))

    NEWS_COLORS = {"trade": "2B7BD6", "signing": "1E9E4A", "direction": "D98A00", "draft": "7B3FC4", "award": "B8860B", "coach": "8E44AD", "jersey": "C0392B", "other": "6C6D6F"}

    def news_kind(self, item):
        if len(item) > 2:
            return item[2]
        return "other" if "retire" in item[1] else "signing"

    def open_news(self):
        self.screen = "news"
        self.news_scroll = 0

    def scroll_news(self, rows):
        self.news_scroll = max(0, min(getattr(self, "news_scroll", 0) + rows,
                                      getattr(self, "news_count", 0) - getattr(self, "news_rows", 1)))

    def set_news_filter(self, k):
        self.news_filter = k
        self.news_scroll = 0

    def draw_news(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        kind = getattr(self, "news_filter", "all")
        for i, (key, label) in enumerate(self.NEWS_KINDS):
            on = kind == key
            self.button(s, mouse, (32 + i * 170, 84, 160, 40), label, lambda k=key: self.set_news_filter(k),
                        BUTTON if on else HEADER_BG, BUTTON_HOVER if on else LINE, WHITE if on else TEXT, 16, 8)
        card = pygame.Rect(32, 136, W - 64, H - 136 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        text(s, "Around the league", card.x + 28, card.y + 18, 28, TEXT, bold=True)
        mine_lg = self.user_league()
        items = [x for x in reversed(self.transactions) if (kind == "all" or self.news_kind(x) == kind)
                 and mine_lg in self.news_leagues(x)]          # only news from your league
        mine = sim.TEAM_NAMES.get(self.team, "")
        y = card.y + 70
        row_h = 34
        self.news_rows = max(1, (card.bottom - 12 - y) // row_h)
        self.news_count = len(items)
        first = max(0, min(getattr(self, "news_scroll", 0), len(items) - self.news_rows))
        if not items:
            text(s, "Nothing yet.", card.x + 28, y + 8, 18, SOFT)
        for item in items[first:first + self.news_rows]:
            day, msg = item[0], item[1]
            k = self.news_kind(item)
            text(s, f"{day.strftime('%b')} {day.day}, {day.year}", card.x + 28, y, 15, SOFT, h=row_h)
            tag = dict(self.NEWS_KINDS).get(k, "Other")
            tag = {"Trades": "TRADE", "Signings": "SIGNING", "Team direction": "DIRECTION", "Draft": "DRAFT"}.get(tag, tag.upper())
            pill = pygame.Rect(card.x + 160, y + 6, 100, row_h - 12)
            pygame.draw.rect(s, hex_color(self.NEWS_COLORS.get(k, "6C6D6F")), pill, border_radius=5)
            text(s, tag, pill.centerx, y, 12, WHITE, bold=True, align="center", h=row_h)
            involved = abbr(self.team) in msg.replace(",", " ").split()
            text(s, msg, card.x + 280, y, 16, TEXT, bold=involved, h=row_h)
            pygame.draw.line(s, LINE, (card.x + 20, y + row_h - 1), (card.right - 20, y + row_h - 1))
            y += row_h

    def news_leagues(self, item):
        """Which leagues a news item is about: G League if it names a G League club or the G League, NBA if it
        names an NBA team (an assignment is both). Anything else (awards, coaches, retirements) is NBA news."""
        cache = self.__dict__.setdefault("_news_lg", {})
        key = (item[0], item[1])
        got = cache.get(key)
        if got is None:
            msg = item[1]
            words = set(msg.replace(",", " ").replace("(", " ").replace(")", " ").split())
            got = set()
            for lid in self.other_leagues():
                clubs = self.clubs.get(lid, [])
                if self.league_name(lid) in msg or any(abbr(c) in words or self.club_name(c) in msg for c in clubs):
                    got.add(lid)
            nba = any(abbr(t) in words for t in self.teams)
            if nba or not got:
                got.add(1)
            cache[key] = got
        return got

    # ----- player page -----
    def open_player(self, p):
        if getattr(p, "placeholder", False):      # placeholders (Olympics, the G League) have no player page
            return
        self.player = p
        self.back_from_player = self.screen
        self.screen = "player"

    def pre_draft(self, p):
        """A generated draft prospect who hasn't joined the league yet (no team, can't be signed)."""
        return p.info.get("contractType") in ("draftProspect", "recruit") and p not in self.league.players

    def close_player(self):
        self.screen = self.back_from_player or "calendar"

    def contract_text(self, p):
        if p.info.get("contractType") == "recruit":
            return "High school"
        if p.info.get("retired"):
            return f"Retired {datetime.date.fromisoformat(p.info['retired']).strftime('%b %Y')}"
        if p.info.get("retiring"):
            return "Retiring July 1"
        if C.is_free_agent(p, self.teams):
            return "Free agent"
        if C.gleague_signable(p):
            return "G League deal"
        c = C.contract(p)
        if c.type in ("nil", "scholarship", "walkOn", "college"):     # college: NIL deal, scholarship or walk-on
            if c.type == "walkOn":
                return C.TYPE_NAMES.get("walkOn", "Walk-on")
            nil = c.salary(self.season_index()) if c.type == "nil" else 0
            return f"NIL {C.money(nil, True)}" if nil else C.TYPE_NAMES.get("scholarship", "Scholarship")
        if c.two_way:
            return f"Two-way thru {C.season_label(self.two_way_through(p))}"
        first = self.season_index()
        left = [c.salary(i) for i in range(first, c.years)]
        if not left:
            return "-"
        opt = c.option_in(c.years - 1)
        tag = "  (PO)" if opt == "player" else "  (TO)" if opt == "team" else ""
        return f"{C.money(left[0], True)} thru {C.season_label(c.last_season())}{tag}"

    def draw_player(self, s, mouse):
        p = self.player
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        color = team_color(p.team) if p.team in sim.TEAM_NAMES else hex_color("555555")
        self.button(s, mouse, (32, 80, 120, 36), "<  Back", self.close_player, HEADER_BG, LINE, TEXT, 15)
        view = getattr(self, "player_view", "ratings")
        for i, (key, label) in enumerate((("ratings", "Ratings"), ("dev", "Development"), ("career", "Career"),
                                          ("rel", "Relationships"))):
            on = view == key
            self.button(s, mouse, (168 + i * 148, 80, 140, 36), label, lambda k=key: setattr(self, "player_view", k),
                        BUTTON if on else HEADER_BG, BUTTON_HOVER if on else LINE, WHITE if on else TEXT, 15)
        self.look_button(s, mouse, p, (168 + 4 * 148 + 8, 80, 130, 36))      # his face (gm_faces)
        prospect = self.pre_draft(p)           # a draft prospect who isn't in the league yet: nobody can sign him
        self.scout_button(s, mouse, p, (W - 32 - 240 - 16 - 180, 80, 180, 36))
        if prospect and getattr(p, "recruit_year", None) and self.recruiting_live() and p.__dict__.get("commit") is None:
            self.button(s, mouse, (W - 32 - 240, 80, 240, 36), "Offer letter", lambda: self.open_offer(p),
                        team_color(self.team), team_color(self.team), WHITE, 15)
        if not prospect:
            self.assign_button(s, mouse, p, (W - 32 - 240, 80, 240, 36))
            self.ten_day_button(s, mouse, p, (W - 32 - 240, 80, 240, 36))

        # ----- header: who he is -----
        head = pygame.Rect(32, 128, W - 64, 168)
        pygame.draw.rect(s, CARD, head, border_radius=12)
        pygame.draw.rect(s, color, (head.x, head.y, 12, head.height), border_top_left_radius=12, border_bottom_left_radius=12)
        num = f"#{p.number}  " if p.number else ""
        fw = F.draw_face(s, p, head.x + 32, head.y + 14, 2)      # his face (gm_faces), if he has a look set
        nx = head.x + 40 + (fw + 8 if fw else 0)
        text(s, f"{num}{p.name}", nx, head.y + 22, 40, TEXT, bold=True)
        spots = sim.position_list(p)
        team = sim.TEAM_NAMES.get(p.team, "Free agent")
        if p.__dict__.get("assigned"):
            team += f" (on assignment: {self.club_name(p.assigned)})"
        elif p.team in C.OTHER_CLUBS:
            team = self.club_name(p.team)
        elif prospect and getattr(p, "recruit_year", None):      # a high school recruit
            team = (f"Class of {p.recruit_year} recruit  #{p.recruit_rank}  {p.stars}-star  ({p.recruit_grade})"
                    f"  ·  {p.info.get('hometown', '')}"
                    + (f"  ·  committed to {self.commit_name(p)}" if self.commit_name(p) else
                       f"  ·  committing soon ({self.committing_soon(p).strftime('%b')} {self.committing_soon(p).day})"
                       if self.committing_soon(p) else ""))
        elif prospect:
            col = getattr(p, "college", None) or {}
            team = f"{p.draft_year} draft prospect" + (f" ({col.get('school') or col.get('level')})" if col else "")
        status = (f"Healthy, {self.condition(p):.0f}% condition" if not p.injured else f"Out ({p.injury})")
        if self.suspension_left(p):
            why = (p.info.get("suspension") or "").strip()
            status = f"Suspended {self.suspension_left(p)} more game{'s' if self.suspension_left(p) != 1 else ''}" \
                + (f" ({why})" if why else "") + "   ·   " + status
        text(s, f"{team}   ·   {' / '.join(spots)}   ·   {status}", nx, head.y + 76, 18,
             LOSS if p.injured else SOFT)

        info = p.info
        born = f"{info.get('birthMonth')}/{info.get('birthDay')}/{info.get('birthYear')}"
        exp = self.experience_now(p)         # years in the league he's in now
        def feet(inches):
            n = int(round(inches))
            return f"{n // 12}'{n % 12}"
        grew = self.dev.height_change(p) if self.dev else 0
        height = feet(self.dev.shown_height(p) if self.dev else p.height_in) + (f"  (+{grew} in)" if grew >= 1 else "")
        wing = self.dev.shown_wingspan(p) if self.dev else p.wing_in
        weight = round(p.s("weight") / 0.4)
        facts = [("AGE", self.age(p) if self.age(p) is not None else "-"), ("BORN", born),
                 ("NATIONALITY", info.get("nationality") or info.get("country") or "-"), ("HEIGHT", height),
                 ("WINGSPAN", feet(wing)), ("WEIGHT", f"{weight} lb"),
                 ("EXPERIENCE", self.experience_text(p)),
                 ("DRAFT", self.draft_text(p)),
                 ("CONTRACT", self.contract_text(p))]
        fx = head.x + 40
        for label, val in facts:
            text(s, label, fx, head.y + 112, 12, SOFT, bold=True)
            fx += max(text(s, val, fx, head.y + 128, 18, TEXT, bold=True), 90) + 40
        if prospect:
            pass
        elif C.can_sign(p, self.teams):          # a free agent, or a G League player (any NBA team can call him up)
            self.talk_button(s, mouse, p, (head.right - 150 - 200, head.y + 56, 180, 40))
            if self.rfa_team(p):
                text(s, f"Restricted: {abbr(self.rfa_team(p))} can match (QO {C.money(self.qualifying_offer(p), True)})",
                     head.right - 170, head.y + 8, 13, SOFT, bold=True, align="right")
        elif p.team == self.team and self.ext_kind(p):
            self.extension_button(s, mouse, p, (head.right - 150 - 200, head.y + 40, 180, 40))
        elif self.rfa_team(p) and C.is_free_agent(p, self.teams):
            pass
        else:
            note = self.extension_note(p)
            if note:
                text(s, clip(note, 13, 520, True), head.right - 170, head.y + 8, 13, SOFT, bold=True, align="right")
        # overall badge
        badge = pygame.Rect(head.right - 150, head.y + 30, 110, 110)
        pygame.draw.rect(s, color, badge, border_radius=16)
        if self.known(p):
            text(s, round(p.overall), badge.centerx, badge.y + 12, 48, WHITE, bold=True, align="center")
            text(s, "OVERALL", badge.centerx, badge.y + 74, 13, WHITE, bold=True, align="center")
        else:          # hasn't played in your league (and isn't yours): no number yet
            text(s, self.shown_ovr(p), badge.centerx, badge.y + 22, 30, WHITE, bold=True, align="center")
            text(s, "OVERALL", badge.centerx, badge.y + 74, 13, WHITE, bold=True, align="center")
            text(s, self.scout_label(p), badge.x - 16, badge.y + 82, 15, color, bold=True, align="right")

        # ----- season averages -----
        strip = pygame.Rect(32, 308, W - 64, 82)
        pygame.draw.rect(s, CARD, strip, border_radius=12)
        lid = self.league_now(p)            # his league's games (college, G League, ...), not just the NBA's
        games = self.schedule if lid == sim.top_league() else self.other_season(lid).get("games", [])
        totals, played_for = self.player_totals([g for g in games if not g.get("playoff") and g.get("comp") != "playoff"])
        t = totals.get(p.id)
        moved = self.teams_label(played_for.get(p.id, [])) if len(set(played_for.get(p.id, []))) > 1 else ""
        gp = t["gp"] if t else 0
        pct = lambda m, a: f"{100 * m / a:.1f}" if a else "-"
        avg = lambda k: f"{t[k] / gp:.1f}" if gp else "-"
        items = [("GP", gp), ("MIN", f"{t['sec'] / 60 / gp:.1f}" if gp else "-"), ("PTS", avg("pts")),
                 ("REB", f"{(t['orb'] + t['drb']) / gp:.1f}" if gp else "-"), ("AST", avg("ast")), ("STL", avg("stl")),
                 ("BLK", avg("blk")), ("TO", avg("tov")), ("FG%", pct(t["fg"], t["fga"]) if t else "-"),
                 ("3P%", pct(t["tp"], t["tpa"]) if t else "-"), ("FT%", pct(t["ft"], t["fta"]) if t else "-")]
        where = "" if lid == sim.top_league() else self.league_name(lid)
        text(s, "THIS SEASON" + (f"  {moved}" if moved else ""), strip.x + 24, strip.y + (14 if where else 0), 14, SOFT,
             bold=True, h=strip.height if not where else 20)
        if where:
            text(s, where, strip.x + 24, strip.y + 40, 13, SOFT, h=20)
        cw = (strip.width - 200) / len(items)
        for i, (label, val) in enumerate(items):
            cx = int(strip.x + 180 + cw * i + cw / 2)
            text(s, label, cx, strip.y + 14, 13, SOFT, bold=True, align="center")
            text(s, val, cx, strip.y + 36, 24, TEXT, bold=True, align="center")

        if view == "dev":
            self.draw_development(s, p, pygame.Rect(32, 402, W - 64, H - 402 - 16))
            return
        if view == "career":
            self.draw_career(s, p, pygame.Rect(32, 402, W - 64, H - 402 - 16))
            return
        if view == "rel":
            self.draw_relations(s, mouse, p, pygame.Rect(32, 402, W - 64, H - 402 - 16))     # gm_dynamics
            return
        # ----- ratings: green high, black middle, red low -----
        unknown = not self.known(p)        # never played in the NBA: scouts can't tell you his numbers
        if unknown and self.team is not None:      # your scouts' report instead, fuller the more they've seen
            self.draw_scout_report(s, p, pygame.Rect(32, 402, W - 64, H - 402 - 16))
            return
        col_w = (W - 64 - 3 * 16) // 4
        for c, groups in enumerate(RATING_COLUMNS):
            box = pygame.Rect(32 + c * (col_w + 16), 402, col_w, H - 402 - 16)
            pygame.draw.rect(s, CARD, box, border_radius=12)
            y = box.y + 14
            for title, stats in groups:
                text(s, title, box.x + 20, y, 14, SOFT, bold=True)
                y += 26
                for key, label in stats:
                    v = p.s(key)
                    text(s, label, box.x + 20, y, 16, TEXT, h=24)
                    if unknown and key not in ("height", "wingspan", "weight"):
                        text(s, "?", box.right - 20, y, 17, OTHER_MONTH, bold=True, align="right", h=24)
                        y += 24
                        continue
                    text(s, round(v), box.right - 20, y, 17, rating_color(v), bold=True, align="right", h=24)
                    if (key in PHYSICAL or key in SHOOTING or key in PASSING or key in MENTALS or key in DEFENSE or key in OTHER or key == "confidence") and self.dev:
                        # whole points only: the shown rating now vs the shown rating when the save started
                        d = round(v) - round(v - self.dev.change(p, key))
                        if d:
                            text(s, f"{'+' if d > 0 else ''}{d}", box.right - 64, y, 13, WIN if d > 0 else LOSS,
                                 bold=True, align="right", h=24)
                    y += 24
                y += 10

    def draw_development(self, s, p, box):
        """Why he's gone up or down: each season and each summer, with the biggest reasons."""
        pygame.draw.rect(s, CARD, box, border_radius=12)
        dv = self.dev
        x, y = box.x + 24, box.y + 16
        word = D.ethic_label(p)
        text(s, "WHAT DRIVES HIS DEVELOPMENT", x, y, 14, SOFT, bold=True)
        y += 26
        if not self.known(p):
            text(s, "Scouts can't tell yet. Bring him to camp or wait until he plays in the NBA.", x, y, 16, SOFT)
            return
        bits = [f"{word} (focus {p.s('focus'):.0f}, dedication {p.s('dedication'):.0f}, passion {p.s('passion'):.0f})",
                f"Hustle {p.s('hustle'):.0f} (defense)", f"Basketball IQ {p.s('basketballIQ'):.0f} (passing)",
                f"Confidence {p.s('confidence'):.0f}"]
        text(s, "   ·   ".join(bits), x, y, 16, TEXT)
        y += 40
        text(s, "HOW IT'S GONE", x, y, 14, SOFT, bold=True)
        y += 28
        reports = list(reversed(dv.reports.get(p.id, []))) if dv else []
        if not reports:
            text(s, "Nothing yet: his first report comes at the end of this season.", x, y, 16, SOFT)
            return
        for r in reports:
            if y + 30 > box.bottom:
                break
            text(s, r["label"], x, y, 17, TEXT, bold=True, h=30)
            ch = r["change"]
            text(s, f"{ch:+.1f}", x + 260, y, 18, WIN if ch > 0.2 else LOSS if ch < -0.2 else SOFT, bold=True, h=30)
            rx = x + 340
            for why in r["reasons"] or ["Nothing stood out"]:
                good = why.startswith("+")
                rx += text(s, why[2:] if why[:2] in ("+ ", "- ") else why, rx, y, 16,
                           WIN if good else LOSS if why.startswith("-") else SOFT, h=30) + 32
            pygame.draw.line(s, LINE, (box.x + 16, y + 34), (box.right - 16, y + 34))
            y += 40

    # ----- calendar -----
    def draw_calendar(self, s, mouse):
        s.fill(CARD)
        color = team_color(self.team)

        self.draw_team_bar(s, mouse)

        # month title, Apple style: bold month, regular year
        y, m = self.month
        tx = 40
        tx += text(s, calendar.month_name[m], tx, 84, 54, TEXT, bold=True)
        text(s, f" {y}", tx, 84, 54, TEXT)

        # roster deadline reminder / news
        msg, warn = None, False
        if self.notice and self.notice[1] == self.today:
            msg = self.notice[0]
        elif self.big_rosters() and self.over_limit(self.team):
            std, two = self.roster_counts(self.team)
            msg = (f"Roster deadline {ROSTER_DEADLINE.strftime('%b')} {ROSTER_DEADLINE.day}: you have {std} standard / {two} two-way, "
                   f"the limit is {STANDARD_MAX} / {TWO_WAY_MAX}. Release players on the Contracts screen.")
            warn = True
        elif self.my_options_due():
            due = self.my_options_due()
            dl = min(C.option_deadline(C.contract(p)) for p in due)
            msg = (f"Team option{'s' if len(due) > 1 else ''} due {dl.strftime('%b')} {dl.day}: "
                   f"{', '.join(p.name for p in due)}. Pick up or decline on the Contracts screen.")
        elif self.my_qos_due():
            due = self.my_qos_due()
            msg = (f"Qualifying offers due {C.OPTION_DAY[0]}/{C.OPTION_DAY[1]}: {', '.join(p.name for p in due)}. "
                   "Tender or decline on the Contracts screen, or they're unrestricted free agents.")
        elif self.my_rookie_extensions_due():
            due = self.my_rookie_extensions_due()
            dl = self.rookie_deadline()
            msg = (f"Rookie extension deadline {dl.strftime('%b')} {dl.day}: {', '.join(p.name for p in due)}. "
                   "Offer one on his player page, or he's a free agent next summer.")
        # summer events get a button next to the month arrows while they're on
        extra = [] if WEB else [("Save", self.save_game)]       # the whole league as sheet tabs (saves/), see gm_save; none in the browser
        if self.olympics() and self.__dict__.get("national") is not None:   # club saves: Standings / Stats only
            extra.append((comp_short(self.event_comp()), self.open_olympics))
        if self.summer():
            extra.append(("Summer League", self.open_summer))
        ex = W - 40 - 250 - 12
        for label, action in extra:
            ex -= 160
            self.button(s, mouse, (ex, 94, 150, 40), label, action, team_color(self.team), team_color(self.team), WHITE, 15, 8)
        if msg:
            box = pygame.Rect(470, 94, W - 40 - 250 - 20 - 470 - 160 * len(extra), 40)
            pygame.draw.rect(s, hex_color("FDECEA") if warn else HEADER_BG, box, border_radius=8)
            f = font(14, True)
            while f.size(msg)[0] > box.width - 24 and len(msg) > 10:
                msg = msg[:-4] + "..."
            text(s, msg, box.x + 12, box.y, 14, LOSS if warn else TEXT, bold=True, h=box.height)

        # < Today >
        bx, by, bh = W - 40 - 250, 92, 44
        self.button(s, mouse, (bx, by, 50, bh), "<", lambda: self.change_month(-1), CARD, HEADER_BG, TEXT, 22, 10)
        self.button(s, mouse, (bx + 58, by, 134, bh), "Today", self.go_today, CARD, HEADER_BG, TEXT, 18, 10)
        self.button(s, mouse, (bx + 200, by, 50, bh), ">", lambda: self.change_month(1), CARD, HEADER_BG, TEXT, 22, 10)
        for r in ((bx, by, 50, bh), (bx + 58, by, 134, bh), (bx + 200, by, 50, bh)):
            pygame.draw.rect(s, LINE, r, width=1, border_radius=10)

        # weekday header
        grid_x, grid_w = 0, W
        col_w = grid_w / 7
        head_y = 168
        for i, name in enumerate(["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]):
            weekend = i in (0, 6)
            text(s, name, int(grid_x + (i + 1) * col_w) - 20, head_y, 22, SOFT if weekend else TEXT, align="right")
        top = head_y + 40
        pygame.draw.line(s, LINE, (0, top), (W, top), 2)

        # day grid (weeks start on Sunday, like the reference)
        weeks = calendar.Calendar(firstweekday=6).monthdatescalendar(y, m)
        row_h = (H - top) / len(weeks)
        cells = []
        for r, week in enumerate(weeks):
            for c, day in enumerate(week):
                x = int(grid_x + c * col_w)
                yy = int(top + r * row_h)
                cells.append((pygame.Rect(x, yy, int((c + 1) * col_w) - x, int(top + (r + 1) * row_h) - yy), c, day))

        # backgrounds first, then the grid lines on top, then the day numbers
        for cell, c, day in cells:
            weekend = c in (0, 6)
            bg = HOVER_BG if cell.collidepoint(mouse) else (
                FA_BG if self.fa_rush(day) else (WEEKEND_BG if weekend else CARD))
            pygame.draw.rect(s, bg, cell)
        for c in range(1, 7):
            x = int(grid_x + c * col_w)
            pygame.draw.line(s, GRID, (x, top), (x, H))
        for r in range(1, len(weeks)):
            yy = int(top + r * row_h)
            pygame.draw.line(s, GRID, (0, yy), (W, yy))

        sim_buttons = []
        for cell, c, day in cells:
            weekend = c in (0, 6)
            in_month = day.month == m
            label = f"{calendar.month_abbr[day.month]} 1" if day.day == 1 else str(day.day)
            nx, ny = cell.right - 20, cell.y + 12
            if day == self.today:
                w = max(46, font(26, True).size(label)[0] + 22)
                pygame.draw.rect(s, TODAY_RED, (nx - w + 8, ny - 4, w, 46), border_radius=23)
                text(s, label, nx - w // 2 + 8, ny - 4, 26, WHITE, bold=True, align="center", h=46)
            else:
                num_color = TEXT if in_month and not weekend else (SOFT if in_month else OTHER_MONTH)
                text(s, label, nx, ny, 26, num_color, bold=day.day == 1 and in_month, align="right")
            self.draw_day_games(s, cell, day, in_month)
            # league dates (trade deadline, cut day) as a tag at the bottom of the day
            for label, color in self.calendar_events(day):
                tag = pygame.Rect(cell.x + 8, cell.bottom - 30, cell.width - 16, 24)
                if "Draft: round" in label:          # draft nights: click for who went that night
                    rnd = 1 if label.endswith("1") else 2
                    self.buttons.append((tag, lambda y=C.season_of(day) + 1, k=rnd: self.open_draft_day(y, k)))
                    if tag.collidepoint(mouse):
                        color = tuple(min(255, c + 30) for c in color)
                pygame.draw.rect(s, color, tag, border_radius=5)
                text(s, label, tag.centerx, tag.y, 13, WHITE, bold=True, align="center", h=tag.height)
            # click a future day to pick it, then "Sim to here"
            if day > self.today:
                if day == self.sim_target:
                    pygame.draw.rect(s, ACCENT, cell, width=3)
                    btn = pygame.Rect(cell.x + 8, cell.bottom - 30 - (30 if self.calendar_events(day) else 0), cell.width - 16, 26)
                    hover = btn.collidepoint(mouse)
                    pygame.draw.rect(s, ACCENT_HOVER if hover else ACCENT, btn, border_radius=6)
                    text(s, "Sim to here  >", btn.centerx, btn.y, 14, WHITE, bold=True, align="center", h=btn.height)
                    sim_buttons.append((btn, lambda d=day: self.sim_to(d)))
                else:
                    sim_buttons.append((cell, lambda d=day: setattr(self, "sim_target", d)))
        # day clicks go last so game chips and buttons inside a day still win
        self.buttons.extend(b for b in sim_buttons if b[0].height < 100)
        self.buttons.extend(b for b in sim_buttons if b[0].height >= 100)

    def draw_day_games(self, s, cell, day, in_month):
        """Your game as a colored chip, other games as small gray lines underneath."""
        games = self.calendar_games(day)
        y = cell.y + 62
        stars = [g for g in games if g.get("allstar")]
        mine = [g for g in games if self.team in (g["home"], g["away"])]
        others = [g for g in games if g not in mine and g not in stars]
        for g in stars:          # the All-Star Game: a gold chip anyone can open once it's played
            label = "All-Star Game"
            if g["score"]:
                hs, as_ = g["score"]
                label = f"{abbr(g['away'])} {as_}-{hs} {abbr(g['home'])}"
                chip = pygame.Rect(cell.x + 8, y, cell.width - 16, 30)
                self.buttons.append((chip, lambda game=g: self.open_game(game)))
            chip = pygame.Rect(cell.x + 8, y, cell.width - 16, 30)
            gold = hex_color("B8860B")
            pygame.draw.rect(s, tuple(min(255, c + (255 - c) * 80 // 100) for c in gold), chip, border_radius=6)
            pygame.draw.rect(s, gold, (chip.x, chip.y, 5, chip.height), border_radius=3)
            text(s, label, chip.x + 14, chip.y, 16, TEXT if in_month else OTHER_MONTH, bold=True, h=chip.height)
            y += 36
        for g in mine:
            home = g["home"] == self.team
            opp = g["away"] if home else g["home"]
            tag = ("Play-In " if g.get("playin") else f"G{g['number']} " if g.get("playoff") and g.get("number") else
                   "PO " if g.get("comp") == "playoff" else "TOT " if g.get("comp") == "opener" else
                   "CT " if g.get("ctour") else "")
            label = tag + ("vs " if home else "@ ") + abbr(opp)
            color = team_color(opp)
            if g["score"]:
                hs, as_ = g["score"]
                me, them = (hs, as_) if home else (as_, hs)
                won = me > them
                label = f"{'W' if won else 'L'} {me}-{them}  " + tag + f"{'vs' if home else '@'} {abbr(opp)}"
                color = WIN if won else LOSS
            chip = pygame.Rect(cell.x + 8, y, cell.width - 16, 30)
            self.buttons.append((chip, lambda game=g: self.open_game(game)))
            light = tuple(min(255, c + (255 - c) * 82 // 100) for c in color)
            pygame.draw.rect(s, light, chip, border_radius=6)
            pygame.draw.rect(s, color, (chip.x, chip.y, 5, chip.height), border_radius=3)
            text(s, label, chip.x + 14, chip.y, 16, TEXT if in_month else OTHER_MONTH, bold=True, h=chip.height)
            y += 36
        fit = max(0, (cell.bottom - y - 4) // 24)      # how many gray lines fit in the cell
        if len(others) > fit:
            others, extra = others[:max(0, fit - 1)], len(others) - max(0, fit - 1)
        else:
            extra = 0
        for g in others:
            label = f"{abbr(g['away'])} @ {abbr(g['home'])}"
            if g["score"]:
                hs, as_ = g["score"]
                label += f"  {as_}-{hs}"
            text(s, label, cell.x + 14, y + 4, 14, SOFT if in_month else OTHER_MONTH)
            y += 24
        if extra and fit:
            text(s, f"+{extra} more", cell.x + 14, y + 4, 14, SOFT if in_month else OTHER_MONTH)
            y += 24
        # your injured players: the day each one is back
        for pid, back in self.out.items():
            if back == day:
                p = self.player_by_id(pid)
                if p.team == self.team and y + 22 < cell.bottom:
                    text(s, f"{last_name(p.name)} back", cell.x + 14, y + 4, 14, WIN if in_month else OTHER_MONTH, bold=True)
                    y += 22
