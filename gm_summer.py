"""Summer League (Las Vegas style): a few games in July for rookies, young players and invites.

Settings: the league's row on the competitions tab (kind "showcase", the top league's leagueID). No row = no Summer League.
  start (Jul 10), gamesPerTeam (5), gameEvery (2 = every other day), firstYear/everyYears (when it's held),
  maxExperience (2: seasons in the league, counting last one), rosterSize/maxRoster/minRoster (12/13/10),
  sophomoreTop (7), thirdYearTop (10), starGames ("80:2; 76:3"), scoutingPerGame (10%),
  publicScoutingPerGame (3%), importance (0), countsFor (nothing).

Rosters (built the morning it starts, about 12 a team):
  rookies (draft picks, signed or not; not ones stashed overseas)
  second-year guys who aren't rotation regulars yet (outside the team's top 7)
  third-year guys only if they're still fringe (two-way, camp deal, or outside the top 10)
  two-way and Exhibit 10 guys
  then invites from free agency (young guys nobody has signed: undrafted, overseas, cut), best first, each team taking
  turns, until everyone has 12; a team still short fills to 10 with its youngest players outside its top 8
Top prospects don't play all of it: a guy his team rates 80+ plays 2 games, 76+ plays 3, the rest play them all.

The games use the real game engine but count for nothing real: no standings, no season stats, no injuries, no wear.
Their stats show on the Stats screen until opening night (then they're forgotten). What it does:
  your scouting: +10% knowledge a game for your guys who've never played in the NBA (see gm_scouting.py)
  the league's scouting: everyone watches, so each game also tightens the public range of an unknown guy by 3%
  (AI teams can spot a breakout too)
Your roster is picked for you. Going day by day, the calendar stops on the first day so you can look it over and swap
players; simming past it just uses the picks.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

import csv as _csv_mod

from game_common import *


def LR_top():
    """The top league's id (leagues tab, leagueType "top")."""
    import league_rules
    return league_rules.top_league()

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too

SUMMER = dict(
    start=(7, 10), games=5, max_exp=2,   # leagues tab overrides these
    roster=12, max_roster=13,
    min_roster=10,         # short on young guys and invites: the team fills to this from its queue (summer_queue)
    sophomore_top=7,       # a second-year guy plays unless he's in his team's top 7
    third_year_top=10,     # a third-year guy plays only if he's outside the top 10 (or on a two-way / camp deal)
    star_games=[(80, 2), (76, 3)],      # top prospects (as their team rates them) play this many games
    learn=0.10,            # your scouting per game played
    public=0.03,           # the league's scouting per game played
    every=2,               # a game every other day
    importance=0,          # nothing on the line
    first_year=0, every_years=1,
)


def _pct(v):
    v = str(v).strip()
    return float(v[:-1]) / 100 if v.endswith("%") else float(v)


def _load_settings():
    """The league's Summer League row on the competitions tab (kind "showcase"). No row = no Summer League."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "competitions.csv")
    rows = list(_csv_mod.DictReader(open(path, newline="", encoding="utf-8"))) if os.path.exists(path) else []
    r = next((r for r in rows if (r.get("kind") or "").strip() == "showcase"
              and str(r.get("leagueID") or "").strip() == str(LR_top())), None)
    SUMMER["on"] = r is not None
    if r is None:
        return
    try:
        d = datetime.datetime.strptime((r.get("start") or "").strip(), "%b %d")
        SUMMER["start"] = (d.month, d.day)
    except ValueError:
        pass
    for key, col, conv in (("games", "gamesPerTeam", int), ("every", "gameEvery", int), ("max_exp", "maxExperience", int),
                           ("roster", "rosterSize", int), ("max_roster", "maxRoster", int), ("min_roster", "minRoster", int),
                           ("sophomore_top", "sophomoreTop", int), ("third_year_top", "thirdYearTop", int),
                           ("first_year", "firstYear", int), ("every_years", "everyYears", int),
                           ("learn", "scoutingPerGame", _pct), ("public", "publicScoutingPerGame", _pct),
                           ("importance", "importance", int)):
        try:
            if (r.get(col) or "").strip():
                SUMMER[key] = conv(float(r[col]) if conv is int else r[col])
        except ValueError:
            pass
    stars = []
    for part in (r.get("starGames") or "").split(";"):      # "80:2; 76:3" = rated 80+ plays 2 games, 76+ plays 3
        try:
            floor, n = part.split(":")
            stars.append((float(floor), int(float(n))))
        except ValueError:
            continue
    if stars:
        SUMMER["star_games"] = sorted(stars, reverse=True)


def summer_year(year):
    """Is there a Summer League this year (competitions tab: firstYear, everyYears)?"""
    if not SUMMER.get("on", True):
        return False
    first, every = SUMMER.get("first_year", 0), max(1, SUMMER.get("every_years", 1))
    return year >= first and (year - first) % every == 0


_load_settings()


class _SummerView:
    """The league as the game engine sees it during Summer League: summer rosters, no head coaches."""

    def __init__(self, league, rosters):
        self._league, self._rosters, self.coaches = league, rosters, {}

    def team(self, tid):
        return list(self._rosters.get(tid, ()))

    def __getattr__(self, name):
        return getattr(self._league, name)


class SummerMixin:
    def summer(self):
        """This summer's Summer League (None before it's built)."""
        sl = self.__dict__.get("_summer")
        if sl and sl["year"] != self.summer_start().year:
            return None
        if sl and (self.today.month, self.today.day) >= (OPENING_NIGHT.month, OPENING_NIGHT.day):
            return None        # it's over (its stats stay on the Stats screen until the next one)
        return sl

    def summer_start(self):
        year = self.today.year
        return datetime.date(year, *SUMMER["start"])

    def summer_game_day(self, day):
        """Is there Summer League on this day (calendar)?"""
        if not summer_year(day.year):
            return False
        start = datetime.date(day.year, *SUMMER["start"])
        n = (day - start).days
        return 0 <= n < SUMMER["games"] * SUMMER["every"] and n % SUMMER["every"] == 0

    # ----- rosters -----
    def summer_candidates(self, tid):
        """His team's players who'd play in Summer League, most likely first."""
        team = sorted(self.league.team(tid), key=lambda p: -p.overall)
        rank = {p.id: i for i, p in enumerate(team)}
        out = []
        busy = self.olympians()          # Olympians skip Summer League
        for p in team + self.rights_of(tid):
            if p.injured or p.info.get("retired") or self.stashed(p) or p.id in busy:
                continue
            c = C.contract(p)
            exp = self.experience(p)
            fringe = c.two_way or c.camp
            if exp > SUMMER["max_exp"] + (1 if fringe else 0):
                continue
            if exp == 1 and rank.get(p.id, 99) < SUMMER["sophomore_top"] and not fringe:
                continue          # a second-year regular: he's done with Summer League
            if exp >= 2 and rank.get(p.id, 99) < SUMMER["third_year_top"] and not fringe:
                continue
            out.append((exp, 0 if fringe else 1, p))
        out.sort(key=lambda x: (x[0], x[1]))
        return [p for _, _, p in out][:SUMMER["max_roster"]]

    def build_summer(self):
        """The morning it starts: every team's roster, then invites, then the schedule."""
        rng = random.Random(hash((self.today.year, 71)))
        rosters = {t: self.summer_candidates(t) for t in self.teams}
        used = {p.id for r in rosters.values() for p in r}
        busy = self.olympians()
        pool = [p for p in self.league.players if C.is_free_agent(p, self.teams) and not p.injured and p.id not in busy
                and not p.info.get("retired") and self.experience(p) <= SUMMER["max_exp"] + 1 and p.id not in used]
        while True:
            short = [t for t in self.teams if len(rosters[t]) < SUMMER["roster"]]
            if not short or not pool:
                break
            for t in sorted(short, key=lambda t: len(rosters[t])):
                if not pool:
                    break
                p = max(pool, key=lambda q: self.player_value(q, t))
                pool.remove(p)
                rosters[t].append(p)
        for t in self.teams:
            self.summer_fill(rosters, t, SUMMER["min_roster"])
        # schedule: every other day, random opponents, no rematches if it can be helped
        games, met = [], set()
        for n in range(SUMMER["games"]):
            day = self.summer_start() + datetime.timedelta(days=n * SUMMER["every"])
            left = list(self.teams)
            rng.shuffle(left)
            while len(left) >= 2:
                a = left.pop()
                b = next((x for x in left if (min(a, x), max(a, x)) not in met), left[0])
                left.remove(b)
                met.add((min(a, b), max(a, b)))
                games.append(dict(date=day, home=a, away=b, score=None, result=None, summer=True))
        self._summer = dict(year=self.today.year, rosters=rosters, games=games, played={}, reviewed=False)
        return self._summer

    def summer_fill(self, rosters, tid, size):
        """Short on bodies: next guy in the queue suits up. His own bench guys (youngest first),
        then the best free agents left, then his rotation guys as a last resort."""
        roster = rosters[tid]
        taken = {p.id for r in rosters.values() for p in r}
        team = [p for p in self.league.team(tid) if not p.injured and p.id not in taken]
        top8 = {p.id for p in sorted(self.league.team(tid), key=lambda p: -p.overall)[:8]}
        busy = self.olympians()
        fas = [p for p in self.league.players if C.is_free_agent(p, self.teams) and not p.injured and p.id not in taken
               and p.id not in busy and not p.info.get("retired")]
        queue = (sorted((p for p in team if p.id not in top8), key=lambda p: (self.experience(p), -p.overall))
                 + sorted(fas, key=lambda p: -self.player_value(p, tid))
                 + sorted((p for p in team if p.id in top8), key=lambda p: p.overall))
        while len([p for p in roster if not p.injured]) < size and queue:
            roster.append(queue.pop(0))

    def summer_cap(self, p, tid):
        """How many games his team lets him play (top prospects get a short look)."""
        seen = p.overall if self.known(p, tid) else self.scout_mid(p, tid)
        return next((n for floor, n in SUMMER["star_games"] if seen >= floor), SUMMER["games"])

    # ----- the days -----
    def summer_needs_review(self):
        """Going day by day: stop on the first day so you can look over your roster."""
        sl = self.summer()
        return (self.today == self.summer_start() and summer_year(self.today.year) and self.team is not None
                and not (sl and sl["reviewed"]))

    def open_summer(self):
        if not self.summer():
            self.build_summer()
        self.screen = "summer"

    def summer_ready(self):
        sl = self.summer() or self.build_summer()
        sl["reviewed"] = True
        self.screen = "calendar"

    def summer_day(self):
        """End of the day: today's Summer League games."""
        sl = self.summer()
        if sl is None:
            if self.today != self.summer_start() or (self.team is None and self.__dict__.get("national") is None) \
                    or not summer_year(self.today.year):
                return
            sl = self.build_summer()
        todays = [g for g in sl["games"] if g["date"] == self.today and g["score"] is None]
        if not todays:
            return
        view = _SummerView(self.league, sl["rosters"])
        for g in todays:
            for tid in (g["home"], g["away"]):       # a roster ran thin: next in the queue
                self.summer_fill(sl["rosters"], tid, sim.ROSTER["min_dressed"])
            rest = set()
            for tid in (g["home"], g["away"]):
                healthy = [p for p in sl["rosters"][tid] if not p.injured]
                done = [p for p in healthy if sl["played"].get(p.id, 0) >= self.summer_cap(p, tid)]
                # short-handed: just enough of the shut-down guys suit up again (the lesser prospects first)
                need = sim.ROSTER["min_dressed"] - (len(healthy) - len(done))
                done.sort(key=lambda p: self.seen_ovr(p))
                rest |= {p.id for p in done[max(0, need):]}
            try:
                res = sim.Game(view, g["home"], g["away"], rest=rest, importance={g["home"]: SUMMER["importance"], g["away"]: SUMMER["importance"]},
                               edge=0.0).play()      # all in Vegas: neutral
            except ValueError:       # still can't field 8 healthy bodies: the game's called off
                continue
            g["score"] = (res.home.score, res.away.score)
            g["result"] = res
            played_nba = self.played_ids()
            for side in (res.home, res.away):
                for pid, b in side.box.items():
                    if b.sec <= 0:
                        continue
                    sl["played"][pid] = sl["played"].get(pid, 0) + 1
                    if pid in played_nba:
                        continue
                    p = self.player_by_id(pid)
                    pub = self.__dict__.setdefault("_public_know", {})
                    pub[pid] = min(1.0, pub.get(pid, 0.0) + SUMMER["public"])
                    if p.team == self.team or (p.info.get("rightsTeam") or "") == str(self.team) or side.id == self.team:
                        self.learn(p, SUMMER["learn"])
        if all(g["score"] for g in sl["games"]):
            self.summer_wrap(sl)

    def summer_wrap(self, sl):
        """Last day: the standout and the champion in the news."""
        rec = {t: self.comp_totals(sl["games"], t) for t in self.teams}    # totals, games, pf, pa, w, l
        champ = max(self.teams, key=lambda t: (rec[t][4], rec[t][2] - rec[t][3]))
        best, best_ppg = None, 0
        for t in self.teams:
            for pid, tot in rec[t][0].items():
                if tot["gp"] >= 3 and tot["pts"] / tot["gp"] > best_ppg:
                    best, best_ppg = (pid, t), tot["pts"] / tot["gp"]
        msg = f"Summer League: {abbr(champ)} finished {rec[champ][4]}-{rec[champ][5]}, best in Vegas"
        if best:
            p = self.player_by_id(best[0])
            msg += f". Standout: {p.name} ({abbr(best[1])}), {best_ppg:.1f} points a game"
        self.transactions.append((self.today, msg))
        self.notice = (msg, self.today + datetime.timedelta(days=1))

    # ----- your roster: the Summer League screen -----
    def summer_swap(self, p):
        """Add him to your summer roster or take him off (12-13 players)."""
        sl = self.summer()
        mine = sl["rosters"][self.team]
        if p in mine:
            if len(mine) > sim.ROSTER["min_dressed"] + 2:
                mine.remove(p)
        elif len(mine) < SUMMER["max_roster"]:
            for t, r in sl["rosters"].items():      # an invite on another team's roster comes to yours
                if p in r and t != self.team:
                    r.remove(p)
            mine.append(p)

    def draw_summer(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        sl = self.summer() or self.build_summer()
        color = team_color(self.team)
        text(s, f"Summer League {sl['year']}", 32, 80, 30, TEXT, bold=True)
        done = all(g["score"] for g in sl["games"])
        totals, _, _, _, w, l = self.comp_totals(sl["games"], self.team)
        sub = f"Las Vegas, starts {self.summer_start().strftime('%b')} {self.summer_start().day}   ·   {SUMMER['games']} games"
        if w + l:
            sub += f"   ·   {w}-{l}"
        text(s, sub, 32, 120, 16, SOFT)
        label = "Back" if sl["reviewed"] or done else "Looks good, start it"
        self.button(s, mouse, (W - 32 - 240, 80, 240, 44), label, self.summer_ready, color, color, WHITE, 16, 8)
        # your roster
        mine = sl["rosters"][self.team]
        box = pygame.Rect(32, 156, (W - 64 - 24) // 2, H - 156 - 24)
        pygame.draw.rect(s, CARD, box, border_radius=12)
        text(s, f"YOUR ROSTER ({len(mine)})", box.x + 24, box.y + 18, 16, TEXT, bold=True)
        text(s, "Click a player to take him off", box.x + 230, box.y + 20, 13, SOFT)
        y = box.y + 56
        for p in sorted(mine, key=lambda q: -self.seen_ovr(q)):
            if y + 30 > box.bottom - 8:
                break
            row = pygame.Rect(box.x + 12, y, box.width - 24, 30)
            if row.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
            if not done and not any(g["score"] for g in sl["games"]):
                self.buttons.append((row, lambda pl=p: self.summer_swap(pl)))
            exp = self.experience(p)
            tag = "Rookie" if exp == 0 else f"Year {exp + 1}"
            if p.team != self.team:
                tag = "Draft rights" if (p.info.get("rightsTeam") or "") == str(self.team) else "Invite"
            text(s, p.name, box.x + 24, y, 16, TEXT, bold=True, h=30)
            text(s, tag, box.x + 300, y, 14, SOFT, h=30)
            t = totals.get(p.id)
            if t and t["gp"]:
                text(s, f"{t['gp']} gp, {t['pts'] / t['gp']:.1f} pts", box.right - 110, y, 14, SOFT, align="right", h=30)
            cap = self.summer_cap(p, self.team)
            if cap < SUMMER["games"]:
                text(s, f"{cap} games", box.right - 200, y, 13, OTHER_MONTH, align="right", h=30)
            text(s, self.shown_ovr(p), box.right - 24, y, 16, rating_color(self.seen_ovr(p)), bold=True, align="right", h=30)
            y += 30
        # right: invites you could add, then results
        right = pygame.Rect(box.right + 24, 156, box.width, H - 156 - 24)
        pygame.draw.rect(s, CARD, right, border_radius=12)
        y = right.y + 18
        if not any(g["score"] for g in sl["games"]):
            text(s, "FREE AGENTS YOU COULD INVITE", right.x + 24, y, 16, TEXT, bold=True)
            y += 38
            taken_mine = {p.id for p in mine}
            pool = [p for p in self.league.players if C.is_free_agent(p, self.teams) and not p.injured
                    and not p.info.get("retired") and self.experience(p) <= SUMMER["max_exp"] + 1 and p.id not in taken_mine]
            for p in sorted(pool, key=lambda q: -self.seen_ovr(q))[:18]:
                row = pygame.Rect(right.x + 12, y, right.width - 24, 30)
                if row.collidepoint(mouse):
                    pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
                self.buttons.append((row, lambda pl=p: self.summer_swap(pl)))
                on = next((abbr(t) for t, r in sl["rosters"].items() if p in r), None)
                text(s, p.name, right.x + 24, y, 16, TEXT, h=30)
                text(s, f"with {on}" if on else "available", right.x + 300, y, 13, SOFT, h=30)
                text(s, self.shown_ovr(p), right.right - 24, y, 16, rating_color(self.seen_ovr(p)), bold=True, align="right", h=30)
                y += 30
            return
        text(s, "YOUR GAMES", right.x + 24, y, 16, TEXT, bold=True)
        y += 38
        view = _SummerView(self.league, sl["rosters"])
        for g in sl["games"]:
            if self.team not in (g["home"], g["away"]):
                continue
            other = g["away"] if g["home"] == self.team else g["home"]
            row = pygame.Rect(right.x + 12, y, right.width - 24, 34)
            line = f"{g['date'].strftime('%b')} {g['date'].day}   vs {abbr(other)}"
            if g["score"]:
                hs, as_ = g["score"]
                mine_pts, their = (hs, as_) if g["home"] == self.team else (as_, hs)
                if row.collidepoint(mouse):
                    pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
                self.buttons.append((row, lambda gg=g: self.open_summer_game(gg, view)))
                line += f"   {'W' if mine_pts > their else 'L'} {mine_pts}-{their}   (box score)"
            text(s, line, right.x + 24, y, 16, TEXT, h=34)
            y += 34

    def open_summer_game(self, g, view):
        self.open = g
        self.box = BoxScore(view, g["result"])
        self.screen = "game"
