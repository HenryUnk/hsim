"""Who you can see: a player's overall shows once he's played in your league (the NBA if you run an NBA team, the
G League if you coach there) or while he's on your team (your roster, your draft rights, an assignment to your
club). Everyone else shows a scouted range ("70-78") until then. Once he's played in your league, he's known for good.

The range: a random width between scoutRangeMin and scoutRangeMax (leagues tab), with his real overall at a random
spot inside it. Rolled once per player and kept, so it doesn't jump around.

Narrowing it: every player has a knowledge meter for your team (0 to 1). The range is its full width times
(1 - knowledge), shrinking around the same spot, so it closes in on his real overall. At 1 he's known.

Your watch list (Scouting tab, or Scout him on a player): as many guys as you want. Every minute a guy on it plays
adds scoutPerMinute x speed x workload. No minutes, no scouting.
  speed    = your scouting score in his area / scoutStaffBase (1 = normal). His area: international talent if he's
             from outside your league's country, local talent if he plays college, pro talent otherwise.
  workload = 1 while the list fits your capacity, capacity / list size past it.
  capacity = (scouts you've hired + 1 for you) x scoutLoad. Open jobs don't count.

The player page: a guy you don't know yet shows your scouts' report instead of his ratings. The more he's been
scouted, the more it says: 1 strength and concern at first, up to scoutReportTags; skill grades (GRADE_GROUPS, against players at his position
in your own league; plus Upside: points still
to come, value.upside - overall, on scoutUpsideCuts) always; the scout's take once he's scoutGradesAt scouted. Known: the ratings.

AI teams see everyone's real overall (no fog for them, for now).

Simple on purpose: scouting ranges, staff learning and Summer League scouting can come back later.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too

UNKNOWN = "?"
# SCOUT (ranges, load, per minute, staff base) lives in game_common, so the sheet can set it at startup


class ScoutingMixin:
    def played_ids(self):
        """Ids of everyone who has played in the NBA (built once, then every game adds to it)."""
        ids = self.__dict__.get("_played_ids")
        if ids is None:
            ids = set()
            for p in self.league.players:
                if self.experience(p) > 0 or (p.info.get("careerStats") or "").strip():
                    ids.add(p.id)
            for g in self.schedule:
                res = g["result"]
                if res:
                    for side in (res.home, res.away):
                        ids |= {pid for pid, b in side.box.items() if b.sec > 0}
            self._played_ids = ids
        return ids

    def note_played(self, result):
        """After an NBA game: everyone who got in has now played in the NBA."""
        ids = self.played_ids()
        for side in (result.home, result.away):
            ids |= {pid for pid, b in side.box.items() if b.sec > 0}

    def league_played_ids(self, lid):
        """Ids of everyone who has played in league lid (the NBA's list, or every G League game this save has)."""
        if lid in (None, 1):
            return self.played_ids()
        cache = self.__dict__.setdefault("_league_played", {})
        ids = cache.get(lid)
        if ids is None:
            ids = set()
            for st in list(self.__dict__.get("other_past", {}).get(lid, [])) + [self.__dict__.get("other", {}).get(lid)]:
                for g in (st["games"] if st else []):
                    res = g.get("result")
                    if res:
                        for side in (res.home, res.away):
                            ids |= {pid for pid, b in side.box.items() if b.sec > 0}
            cache[lid] = ids
        return ids

    def note_played_in(self, lid, result):
        """After a game in another league: everyone who got in has played in it."""
        ids = self.league_played_ids(lid)
        for side in (result.home, result.away):
            ids |= {pid for pid, b in side.box.items() if b.sec > 0}

    def known(self, p, viewer=None):
        """Does team `viewer` (default: you) see his overall? AI teams always do."""
        viewer = self.team if viewer is None else viewer
        if viewer is None or viewer != self.team:
            return True
        if p.team == self.team or p.__dict__.get("assigned") == self.team \
                or (p.info.get("rightsTeam") or "") == str(self.team):
            return True
        return p.id in self.league_played_ids(self.user_league()) \
            or self.__dict__.get("scout_know", {}).get(p.id, 0.0) >= 1

    def scout_range(self, p):
        """(low, high) your scouts give him. Width and where his real overall sits are rolled once and kept."""
        rolls = self.__dict__.setdefault("scout_ranges", {})
        r = rolls.get(p.id)
        if r is None:
            lo_w, hi_w = sorted((SCOUT["range_min"], SCOUT["range_max"]))
            r = rolls[p.id] = (random.uniform(lo_w, hi_w), random.random())
        width, spot = r
        width *= 1 - self.knowledge(p)          # scouting him narrows it around the same spot
        lo = round(p.overall - spot * width)
        return lo, min(100, lo + round(width))         # nobody's past 100: top guys just get a tighter range

    def knowledge(self, p):
        return 1.0 if self.known(p) else self.__dict__.get("scout_know", {}).get(p.id, 0.0)

    # ----- who your scouts look at (leagues tab scouts: "players" = players in other leagues, "recruits" = the
    # high school class; a college's scouts do recruits) -----
    def scout_pool(self):
        import league_rules as LR
        return (LR.load()[0].get(self.user_league(), {}).get("scouts") or "players").strip().lower()

    def can_scout(self, p):
        return self.is_recruit(p) == (self.scout_pool() == "recruits")

    def scout_week(self):
        """Mondays: watched recruits (no games to see) get scoutPerWeek x speed x workload."""
        if self.team is None or self.today.weekday() != 0:
            return
        _, cl = self.recruit_class()
        on = set(self.scout_list())
        if not on or not cl:
            return
        know = self.__dict__.setdefault("scout_know", {})
        load = self.scout_workload()
        for p in cl:
            if p.id in on:
                know[p.id] = min(1.0, know.get(p.id, 0.0) + SCOUT["per_week"] * self.scout_speed(p) * load)

    # ----- the start of a save -----
    def seed_scouting(self, tid=None):
        """Your scouts have been at it before the save starts: the prospects ranked nearest your projected pick
        (scoutStartDraft) go on your watch list, each already scouted for scoutStartShare of the minutes he's played."""
        tid = self.team if tid is None else tid
        if tid is None:
            return
        lst = self.scout_list()
        if self.scout_pool() == "recruits":            # a college: the recruits it has the best shot at
            _, cl = self.recruit_class()
            best = sorted(cl, key=lambda p: -self.interest(p, tid, self.recruit_value(p)))
            know = self.__dict__.setdefault("scout_know", {})
            for p in best[:int(SCOUT["start_draft"])]:
                if p.id not in lst:
                    lst.append(p.id)
                know[p.id] = max(know.get(p.id, 0.0), SCOUT["start_share"])
            return
        picked = []
        year = self.draft_year()
        cls = [p for p in self.draft_classes.get(year, []) if not self.known(p)]
        if cls and SCOUT["start_draft"] > 0:
            try:
                dist = (self.slot_dist(year).get(tid) or [])[:len(self.teams)]     # his own first-rounder
                total = sum(dist)
                slot = sum((i + 1) * c for i, c in enumerate(dist)) / total if total else len(self.teams) / 2
            except Exception:
                slot = len(self.teams) / 2
            near = sorted(cls, key=lambda p: (abs(p.rank - slot), p.rank))
            picked += near[:int(SCOUT["start_draft"])]
        know = self.__dict__.setdefault("scout_know", {})
        now = self.all_season_rows() if picked else {}
        for p in picked:
            if p.id not in lst:
                lst.append(p.id)
            know[p.id] = min(1.0, know.get(p.id, 0.0)
                             + self.minutes_seen(p, now) * SCOUT["per_minute"] * SCOUT["start_share"] * self.scout_speed(p))

    def minutes_seen(self, p, now):
        """Minutes he's played that scouts could have caught before the save: this season so far, plus last season
        (the sheet's careerStats; a college guy without them: his minutes per game now x his team's season, if he
        was in the league last year)."""
        this = sum((r.get("mp") or 0) * (r.get("gp") or 0) for r in now.get(p.id, []))
        rows = [r for r in self.career_of(p) if r.get("gp")]
        if rows:
            return this + (rows[-1].get("mp") or 0) * rows[-1]["gp"]
        lid = sim.team_league(p.team)
        if lid is None or self.experience(p, lid) <= 0:
            return this              # a first-year guy: nothing from last year
        gp = sum((r.get("gp") or 0) for r in now.get(p.id, []))
        mpg = this / gp if gp else 0.0
        try:
            games = sum(1 for g in self.other_season(lid).get("games", []) if p.team in (g["home"], g["away"]))
        except Exception:
            games = 0
        return this + mpg * games

    # ----- the watch list -----
    def scout_list(self):
        """Your watch list: player ids, in the order you added them."""
        return self.__dict__.setdefault("scout_watch_list", [])

    def watching(self, p):
        return p.id in self.scout_list()

    def toggle_watch(self, p):
        """On the list / off it. What you've learned about him stays either way."""
        lst = self.scout_list()
        if p.id in lst:
            lst.remove(p.id)
        else:
            lst.append(p.id)

    def scouts_hired(self):
        """Real people in your scouting department (open jobs don't count)."""
        return sum(1 for c in self.league.scout_staff(self.team) if not getattr(c, "placeholder", False))

    def scout_capacity(self):
        """Guys your department can follow at full speed: (scouts hired + you) x scoutLoad."""
        return (self.scouts_hired() + 1) * SCOUT["load"]

    def scout_workload(self):
        """1 while your list fits your capacity, capacity / list size past it."""
        n = len(self.scout_list())
        cap = self.scout_capacity()
        return 1.0 if n <= cap else cap / n

    def scout_watch(self, lid, result):
        """After a game: every guy on your list who got in is scouted by the minute."""
        lst = self.scout_list()
        if not lst or self.team is None:
            return
        on = set(lst)
        know = self.__dict__.setdefault("scout_know", {})
        load = self.scout_workload()
        for side in (result.home, result.away):
            for p in side.roster:
                b = side.box.get(p.id)
                if p.id not in on or b is None or b.sec <= 0:
                    continue
                know[p.id] = min(1.0, know.get(p.id, 0.0) + b.sec / 60 * SCOUT["per_minute"] * self.scout_speed(p) * load)

    def scout_area(self, p):
        """Which of your scouts read him: intlTalent (from outside your league's country), localTalent (college),
        proTalent (everyone else)."""
        nat, home = (p.info.get("nationality") or "").strip(), sim.league_nation(self.user_league())
        if nat and home and nat != home:
            return "intlTalent"
        if DR.outside_kind(sim.team_league(p.team)) == "college":
            return "localTalent"
        return "proTalent"

    def scout_speed(self, p):
        """How fast your department scouts him: its score in his area / scoutStaffBase (1 = normal)."""
        return self.scout_score(self.team, self.scout_area(p)) / max(1e-9, SCOUT["staff_base"])

    def learn(self, p, amount):
        """(Scouting ranges are off for now: nothing to learn.)"""

    def scouting_day(self):
        """(Scouting ranges are off for now.)"""

    def scout_mid(self, p, viewer=-1):
        """What another team thinks his overall is: the real one (AI teams see through the fog for now)."""
        return p.overall

    def scout_label(self, p):
        return "Scouted range"

    def shown_ovr(self, p, viewer=None):
        """His overall as you see it: the number, or your scouts' range ("70-78")."""
        if self.known(p, viewer):
            return str(round(p.overall))
        lo, hi = self.scout_range(p)
        return f"{lo}-{hi}" if hi > lo else str(lo)

    def seen_ovr(self, p):
        """A number for colors and sorting: his overall, or the middle of your scouts' range."""
        if self.known(p):
            return p.overall
        lo, hi = self.scout_range(p)
        return (lo + hi) / 2

    # ----- the Scouting tab -----
    def open_scouting(self):
        self.screen = "scouting"

    def scout_button(self, s, mouse, p, rect):
        """Player page / draft panel: add him to your watch list (or take him off). Only for guys you don't know yet."""
        if self.team is None or self.known(p) or getattr(p, "placeholder", False) or not self.can_scout(p):
            return
        on = self.watching(p)
        c = team_color(self.team)
        self.button(s, mouse, rect, "Stop scouting" if on else "Scout him", lambda: self.toggle_watch(p),
                    c if on else BUTTON, c if on else BUTTON_HOVER, WHITE, 15)

    def scroll_scouting(self, rows):
        self.scout_scroll = max(0, min(getattr(self, "scout_scroll", 0) + rows,
                                       len(self.scout_list()) - getattr(self, "scout_rows", 1)))

    def draw_scouting(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        color = team_color(self.team)
        by_id = {p.id: p for p in self.league.players}
        by_id.update({p.id: p for p in self.recruit_class()[1]})       # recruits aren't in the league yet
        lst = self.scout_list()
        for pid in [pid for pid in lst if pid not in by_id]:      # retired / gone: off the list
            lst.remove(pid)
        load = self.scout_workload()

        # ----- the watch list (a college: or the top 100 recruits) -----
        card = pygame.Rect(32, 84, 1060, H - 84 - 24)
        college = DR.outside_kind(self.user_league()) == "college"
        view = self.__dict__.get("scout_view", "list") if college else "list"
        wide = view in ("recruits", "commits")        # whole-page views
        if view == "recruits":                  # the whole page: the board has a lot of columns
            self.draw_recruits(s, mouse, pygame.Rect(32, 84, W - 64, H - 84 - 24))
        elif view == "commits":
            self.draw_commits(s, mouse, pygame.Rect(32, 84, W - 64, H - 84 - 24))
        else:
            self._draw_watch_list(s, mouse, card, color, by_id, lst, count=not college)
        if college:                       # a college: switch between your watch list, the top 100 and commits
            views = (("list", "Watch list"), ("recruits", "Top 100 recruits"), ("commits", "Commits"))
            for i, (key, label) in enumerate(views):
                on = view == key
                right = (W - 32) if wide else card.right
                self.button(s, mouse, (right - 24 - len(views) * 178 + 8 + i * 178, card.y + 18, 170, 36), label,
                            lambda k=key: setattr(self, "scout_view", k), color if on else BUTTON,
                            color if on else BUTTON_HOVER, WHITE, 14)
        if not wide:
            self._draw_scout_dept(s, mouse, card, color, lst, load)

    def _draw_watch_list(self, s, mouse, card, color, by_id, lst, count=True):
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, color, (card.x + 24, card.y + 22, 8, 32))
        text(s, "Watch list", card.x + 44, card.y + 18, 26, TEXT, bold=True)
        if count:
            text(s, f"{len(lst)} player{'s' if len(lst) != 1 else ''}", card.right - 24, card.y + 24, 15, SOFT, align="right")
        cols = (("PLAYER", 24), ("TEAM", 290), ("POS", 560), ("MIN", 650), ("RANGE", 760), ("SCOUTED", 870))
        y = card.y + 72
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 32))
        for label, dx in cols:
            text(s, label, card.x + dx, y, 13, TEXT, bold=True, h=32)
        y += 32
        row_h = 40
        self.scout_rows = max(1, (card.bottom - 12 - y) // row_h)
        self.scout_scroll = max(0, min(getattr(self, "scout_scroll", 0), len(lst) - self.scout_rows))
        if not lst:
            text(s, "Nobody yet. Hit Scout him on a player's page or a recruit to start watching him." if self.scout_pool() == "recruits"
                 else "Nobody yet. Hit Scout him on a player's page or a draft prospect to start watching him.",
                 card.x + 24, y + 16, 15, SOFT)
        season = self.all_season_rows() if lst else {}
        for pid in lst[self.scout_scroll:self.scout_scroll + self.scout_rows]:
            p = by_id[pid]
            row = pygame.Rect(card.x + 12, y, card.width - 24, row_h)
            if row.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
            nr = pygame.Rect(card.x + 24, y, min(250, font(16, True).size(p.name)[0]), row_h)
            text(s, clip(p.name, 16, 250, True), nr.x, y, 16, ACCENT if nr.collidepoint(mouse) else TEXT, bold=True, h=row_h)
            self.buttons.append((nr, lambda pl=p: self.open_player(pl)))
            if self.is_recruit(p):
                where = f"#{p.recruit_rank} recruit, {p.info.get('hometown', '')}"
            else:
                where = self.club_name(p.team) if p.team in sim.TEAM_NAMES else "Free agent"
            text(s, clip(where, 15, 260), card.x + 290, y, 15, TEXT, h=row_h)
            text(s, " / ".join(sim.position_list(p)), card.x + 560, y, 15, TEXT, h=row_h)
            t = season.get(p.id, [])
            mins = sum((r.get("mp") or 0) * (r.get("gp") or 0) for r in t)
            text(s, "-" if self.is_recruit(p) else f"{mins:.0f}", card.x + 650, y, 15, TEXT, h=row_h)
            text(s, self.shown_ovr(p), card.x + 760, y, 15, TEXT, bold=True, h=row_h)
            k = self.knowledge(p)
            bar = pygame.Rect(card.x + 870, y + 15, 90, 10)
            pygame.draw.rect(s, HEADER_BG, bar, border_radius=5)
            pygame.draw.rect(s, color, (bar.x, bar.y, int(bar.width * k), bar.height), border_radius=5)
            text(s, f"{k * 100:.0f}%", bar.right + 8, y, 13, SOFT, h=row_h)
            if not self.known(p):
                self.button(s, mouse, (card.right - 48, y + 8, 24, 24), "x", lambda pl=p: self.toggle_watch(pl),
                            BUTTON, BUTTON_HOVER, WHITE, 13, 12)
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            y += row_h

    def _draw_scout_dept(self, s, mouse, card, color, lst, load):
        # ----- your department -----
        side = pygame.Rect(card.right + 24, 84, W - 32 - card.right - 24, H - 84 - 24)
        pygame.draw.rect(s, CARD, side, border_radius=12)
        x = side.x + 24
        text(s, "Your scouts", x, side.y + 18, 22, TEXT, bold=True)
        hired, cap = self.scouts_hired(), self.scout_capacity()
        y = side.y + 66
        for label, val in (("SCOUTS HIRED", f"{hired}"), ("FULL-SPEED CAPACITY", f"{cap:.0f} players"),
                           ("WORKLOAD", f"{len(lst)} of {cap:.0f}")):
            text(s, label, x, y, 12, SOFT, bold=True)
            text(s, val, x, y + 16, 22, TEXT, bold=True)
            y += 58
        text(s, "SPEED PER PLAYER", x, y, 12, SOFT, bold=True)
        text(s, f"{load * 100:.0f}%", x, y + 16, 22, WIN if load >= 1 else LOSS, bold=True)
        y += 70
        text(s, "QUALITY (vs normal)", x, y, 12, SOFT, bold=True)
        y += 20
        for area, label in (("localTalent", "College"), ("proTalent", "Pro"), ("intlTalent", "International")):
            sp = self.scout_score(self.team, area) / max(1e-9, SCOUT["staff_base"])
            text(s, label, x, y, 16, TEXT, h=30)
            text(s, f"{sp:.2f}x", side.right - 24, y, 18, WIN if sp >= 1 else LOSS, bold=True, align="right", h=30)
            y += 32
        y += 16
        first = ("Recruits get scouted every week." if self.scout_pool() == "recruits"
                 else "Guys get scouted by the minutes they play.")
        for line in (first, "More scouts: a longer list at full speed.",
                     "Better scouts (talent evaluation): faster.", "Hire them on the Staff tab."):
            text(s, line, x, y, 14, SOFT)
            y += 22

    # ----- the scout report (player page) -----
    GRADE_GROUPS = [        # skill grades on a scouted player's page: (label, ratings averaged)
        ("Shooting", ("threeShooting", "midrangeShooting", "shootingOffDribble", "freeThrow")),
        ("Handle", ("ballHandling", "shiftiness")),
        ("Playmaking", ("courtVision", "passAbility")),
        ("Rebounding", ("reboundIQ", "reboundHustle")),
        ("Defense", ("onBallDefense", "offBallDefense", "stealAbility", "blockAbility", "defensePositioning")),
        ("Athleticism", ("speed", "acceleration", "verticalJump", "strength")),
    ]
    GRADE_WORDS = ((1.0, "Elite"), (0.4, "Above average"), (-0.4, "Average"), (-1.0, "Below average"))
    GRADE_COLORS = {"Elite": hex_color("0F6B32"), "Above average": hex_color("2E9E4F"), "Average": hex_color("7A7B7E"),
                    "Below average": hex_color("D0302F"), "Weak": hex_color("8E1418")}     # dark red, red, grey, green, dark green

    def _sticks(self):
        """Averages by position: the report tags use the NBA's (draft.position_sticks), the skill grades your own
        league's (the league you coach in). Once a day."""
        mine = self.user_league()                # grades are against your own league (a college team: college players)
        cache = self.__dict__.get("_scout_sticks")
        if cache and cache[0] == (self.today, mine):
            return cache[1], cache[2]
        pros = [q for q in self.league.players if sim.team_league(q.team) == mine
                and not getattr(q, "placeholder", False)]
        if len(pros) < 20:                        # too few real players to judge by: the top league's
            pros = [q for q in self.league.players if sim.team_league(q.team) == sim.top_league()]
        groups = {}
        for slot in sim.SLOTS:
            mates = [q for q in pros if DR.main_slot(q) == slot] or pros
            groups[slot] = {}
            for title, stats in self.GRADE_GROUPS:
                vals = [sum(q.s(k) for k in stats) / len(stats) for q in mates]
                m = sum(vals) / len(vals)
                groups[slot][title] = (m, (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5 or 1.0)
        sticks = DR.position_sticks(self.league)
        self._scout_sticks = ((self.today, mine), sticks, groups)
        return sticks, groups

    def scout_tags(self, p):
        """(strengths, concerns): a draft prospect's report as written, anyone else's from the same tags (against
        NBA players at his position)."""
        if getattr(p, "report", None):
            return p.report
        stick = self._sticks()[0][DR.main_slot(p)]
        z = lambda lbl, fn: (fn(p) - stick[lbl][0]) / stick[lbl][1]
        fair = lambda lbl: not (lbl in DR.BIG_ONLY and not DR._big(p))
        pros = sorted(((z(l, fn), l) for l, fn in DR.STRENGTHS if fair(l)), reverse=True)
        cons = sorted((z(l, fn), l) for l, fn in DR.WEAKNESSES if fair(l))
        good = [l for v, l in pros if v >= DR.REPORT["strong"]] or [l for v, l in pros[:1]]
        bad = [l for v, l in cons if v <= DR.REPORT["weak"]] or [l for v, l in cons[:1]]
        return good, bad

    def draw_scout_report(self, s, p, box):
        k = self.knowledge(p)
        color = team_color(self.team)
        n = 1 + int(k * (max(1, SCOUT["report_tags"]) - 1) + 1e-9)          # more looks, more detail
        graded = k >= SCOUT["grades_at"]
        half = (box.width - 16) // 2
        left = pygame.Rect(box.x, box.y, half, box.height)
        right = pygame.Rect(box.x + half + 16, box.y, box.width - half - 16, box.height)
        for r in (left, right):
            pygame.draw.rect(s, CARD, r, border_radius=12)

        # ----- left: the report -----
        x, y = left.x + 24, left.y + 18
        text(s, "SCOUTING REPORT", x, y, 14, SOFT, bold=True)
        text(s, f"{self.shown_ovr(p)} overall", left.right - 24, y - 2, 18, TEXT, bold=True, align="right")
        y += 30
        bar = pygame.Rect(x, y, left.width - 48, 10)
        pygame.draw.rect(s, HEADER_BG, bar, border_radius=5)
        pygame.draw.rect(s, color, (bar.x, bar.y, int(bar.width * k), bar.height), border_radius=5)
        y += 16
        on = self.watching(p)
        note = (f"{k * 100:.0f}% scouted" + ("  ·  on your watch list" if on else "  ·  not on your watch list"))
        text(s, note, x, y, 13, SOFT)
        y += 34
        pros, cons = self.scout_tags(p)
        col = (left.width - 48) // 2
        text(s, "Strengths", x, y, 16, WIN, bold=True)
        text(s, "Concerns", x + col, y, 16, LOSS, bold=True)
        y += 26
        pros, cons = list(pros)[:n], list(cons)[:n]
        for i in range(max(len(pros), len(cons))):
            if i < len(pros):
                pygame.draw.circle(s, WIN, (x + 5, y + 11), 3)
                text(s, clip(pros[i], 15, col - 24), x + 16, y, 15, TEXT, h=22)
            if i < len(cons):
                pygame.draw.circle(s, LOSS, (x + col + 5, y + 11), 3)
                text(s, clip(cons[i], 15, col - 24), x + col + 16, y, 15, TEXT, h=22)
            y += 24
        y += 18
        take = getattr(p, "take", "")
        if graded and take:
            text(s, "Scout's take", x, y, 16, TEXT, bold=True)
            y += 24
            for line in wrap(take, 14, left.width - 48):
                if y + 19 > left.bottom - 12:
                    break
                text(s, line, x, y, 14, TEXT, h=19)
                y += 19
        elif k < 1:
            text(s, "More looks at him fill in the report." if on else "Put him on your watch list to learn more.",
                 x, y, 14, SOFT)

        # ----- right: skill grades -----
        x, y = right.x + 24, right.y + 18
        text(s, "SKILL GRADES", x, y, 14, SOFT, bold=True)
        y += 36
        groups = self._sticks()[1][DR.main_slot(p)]
        for title, stats in self.GRADE_GROUPS + [("Upside", None)]:
            text(s, title, x, y, 16, TEXT, h=30)
            if stats is None:               # Upside: how much better he can get (value.upside - his overall), scoutUpsideCuts
                v = V.upside(p, self.exact_age(p) or 25) - p.overall
                word = next((w for cut, (_, w) in zip(SCOUT["upside_cuts"], self.GRADE_WORDS) if v >= cut), "Weak")
            else:                           # scouts always know the general shape of his game
                m, sd = groups[title]
                zv = (sum(p.s(k2) for k2 in stats) / len(stats) - m) / sd
                word = next((w for cut, w in self.GRADE_WORDS if zv >= cut), "Weak")
            text(s, word, right.right - 24, y, 16, self.GRADE_COLORS[word], bold=True, align="right", h=30)
            pygame.draw.line(s, LINE, (x, y + 31), (right.right - 24, y + 31))
            y += 34
