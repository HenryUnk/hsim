"""Team screen: what makes a team good, ranked against the league from the players' ratings (each healthy
player's category percentile, weighted by the minutes his spot in the top ten plays; a category with teamTop
counts only its best N at it, e.g. rim protection = the two best rim protectors; Depth is the overall of guys 6-10), and what each player brings, from his ratings and size. (The stat side below is kept for players'
Impact number.)

Categories come from the teamCategories tab: a team formula (teamScore, ranked high or low is better: teamBetter)
and a player formula (playerScore, higher is always better). Everything is from this regular season's box scores
(last season's until the first game), so it gets more accurate as the season goes. No ratings, no blending: a guy
who hasn't played yet shows "-". Player numbers are league percentiles (1-99) among players with MIN_MINUTES or
more, so 80 means better than 80% of the league at it.

Team formula stats (season totals): poss (FGA + 0.44*FTA - ORB + TOV), fgm fga tpm tpa ftm fta orb drb reb ast tov
stl blk pts, opp_pts opp_reb, rim_fga rim_fg (opponents' shots at the rim and makes, from the primary defenders),
def_fga def_fg (all defended shots), away_fga away_fg (defended shots away from the rim, primary defender), bench_pm bench_min (+/- and minutes of players who didn't start), games.
Player formula stats: the same for him (min instead of games, pm his +/-), created (plays he ran himself: drives,
isolations, post-ups), catch (catch-and-shoot shots), astd (his makes that were assisted), putbacks (putbacks he made), team_pm team_min (his team's margin and minutes in his games, for on/off), ts (true shooting), lg_rim lg_away lg_3p lg_ts (league FG% at
the rim / away from it, 3P% and true shooting, for "above average").
Player formulas measure how well and what kind, not how much: percentages and shot selection, so a bench shooter
and a starter are judged the same way. Small samples get a few league-average tries added in the formula (the
"+ 10" parts), and playerNeeds sets the minimum (e.g. fga >= 20) before a player gets a number at all.

Players: if a category has a playerRatings formula, his number comes from that instead (any players tab rating
column, plus height, wingspan and weight in inches / lbs), as a percentile among everyone on an NBA roster. It's
there from day one and moves with him. A guy you haven't seen play (scouting range only) shows "-". Categories
without one (Depth / Impact) keep the playerScore stat formula."""
import ast as _ast
import bisect
import csv as _csv_mod
import os

from game_common import *
import awards as _aw

MIN_MINUTES = 60          # a player needs this many minutes to get a number (and count in the league percentiles)
GOOD_PCT, BAD_PCT = 70, 30
DEPTH_AT = 70             # position comfort needed to count at a spot
ROTATION = (34, 33, 32, 31, 30, 24, 20, 16, 12, 8)   # minutes for the best ten (by overall), for team ranks
_NAMES = {"poss", "fgm", "fga", "tpm", "tpa", "ftm", "fta", "orb", "drb", "reb", "ast", "tov", "stl", "blk", "pts",
          "opp_pts", "opp_reb", "rim_fga", "rim_fg", "def_fga", "def_fg", "away_fga", "away_fg", "bench_pm", "bench_min", "games",
          "min", "pm", "team_pm", "team_min", "astd", "putbacks", "created", "catch", "ts", "lg_rim", "lg_away", "lg_3p", "lg_ts"}


def _rating_names():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "players.csv")
    with open(path, newline="", encoding="utf-8") as f:
        return set(next(_csv_mod.reader(f))) | {"height", "wingspan", "weight"}


_RATINGS = _rating_names()


def _formula(text, names=_NAMES):
    tree = _ast.parse(text.strip(), mode="eval")
    for node in _ast.walk(tree):
        if not isinstance(node, _aw._OK) or (isinstance(node, _ast.Name) and node.id not in names | set(_aw.FUNCS)):
            raise ValueError(f"teamCategories: can't use {getattr(node, 'id', type(node).__name__)} in: {text}")
    return compile(tree, "<category>", "eval")


def _run(code, stats):
    try:
        return eval(code, {"__builtins__": {}, **_aw.FUNCS}, stats)
    except ZeroDivisionError:
        return None


def _needs(text):
    """'fga >= 20; min >= 100' -> [(stat, minimum)]"""
    out = []
    for part in (text or "").split(";"):
        bits = part.replace(">=", " ").split()
        if len(bits) == 2 and bits[0] in _NAMES:
            out.append((bits[0], float(bits[1])))
    return out


def _load():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "teamCategories.csv")
    out = []
    if os.path.exists(path):
        for r in _csv_mod.DictReader(open(path, newline="", encoding="utf-8")):
            if (r.get("categoryID") or "").strip():
                out.append(dict(id=r["categoryID"].strip(), name=r["categoryName"].strip(),
                                team=_formula(r["teamScore"]), high=(r.get("teamBetter") or "high").strip() != "low",
                                player=_formula(r["playerScore"]),
                                rating=_formula(r["playerRatings"], _RATINGS) if (r.get("playerRatings") or "").strip() else None,
                                short=(r.get("shortName") or r["categoryID"]).strip().upper(),
                                top=int(float(r["teamTop"])) if (r.get("teamTop") or "").strip() else None,
                                needs=_needs(r.get("playerNeeds"))))
    return out


CATEGORIES = _load()
_KEYS = ["fg", "fga", "tp", "tpa", "ft", "fta", "orb", "drb", "ast", "stl", "blk", "tov", "pts", "pm",
         "dfga", "dfg", "rfga", "rfg", "afga", "afg", "astd", "pbm"]

# stat ranks: (label, per-game value from comp totals, higher is better?)
TEAM_STATS = [
    ("Points", lambda t, g, pf, pa: pf / g, True),
    ("Opp points", lambda t, g, pf, pa: pa / g, False),
    ("FG%", lambda t, g, pf, pa: 100 * t["fg"] / max(1, t["fga"]), True),
    ("3PM", lambda t, g, pf, pa: t["tp"] / g, True),
    ("3P%", lambda t, g, pf, pa: 100 * t["tp"] / max(1, t["tpa"]), True),
    ("Rebounds", lambda t, g, pf, pa: (t["orb"] + t["drb"]) / g, True),
    ("Assists", lambda t, g, pf, pa: t["ast"] / g, True),
    ("Turnovers", lambda t, g, pf, pa: t["tov"] / g, False),
]


def _vars(t):
    """Box totals -> formula names."""
    return dict(fgm=t["fg"], fga=t["fga"], tpm=t["tp"], tpa=t["tpa"], ftm=t["ft"], fta=t["fta"], orb=t["orb"],
                drb=t["drb"], reb=t["orb"] + t["drb"], ast=t["ast"], tov=t["tov"], stl=t["stl"], blk=t["blk"],
                pts=t["pts"], pm=t["pm"], def_fga=t["dfga"], def_fg=t["dfg"], rim_fga=t["rfga"], rim_fg=t["rfg"],
                away_fga=t["afga"], away_fg=t["afg"], astd=t["astd"], putbacks=t["pbm"],
                poss=t["fga"] + 0.44 * t["fta"] - t["orb"] + t["tov"])


def _percentiles(raw, cats):
    """{pid: {cat: value}} -> {pid: {cat: 1-99 league percentile}} (ties get the middle rank)."""
    dist = {c["id"]: sorted(r[c["id"]] for r in raw.values() if r.get(c["id"]) is not None) for c in cats}
    return {pid: {k: (max(1, min(99, round(50 * (bisect.bisect_left(dist[k], x) + bisect.bisect_right(dist[k], x)) / max(1, len(dist[k])))))
                      if x is not None else None) for k, x in r.items()} for pid, r in raw.items()}


class TeamMixin:
    def open_team(self):
        self.screen = "team"
        if getattr(self, "team_view", None) is None:
            self.team_view = self.team

    # ----- numbers -----
    def league_teams(self, lid):
        """The teams in league lid (the NBA's, or a club league's)."""
        return list(self.teams) if lid == sim.top_league() else sorted(self.clubs.get(lid, []))

    def reg_comp(self, lid):
        """League lid's regular season for stats (this season's, last season's until a game is played), or None."""
        key = "reg" if lid == sim.top_league() else f"L{lid}reg"
        return next((c for c in self.stats_comps() if c["key"] == key), None)

    def category_data(self, lid=None):
        """League lid's regular season (last season's until a game is played): every team's category values and
        every player's category percentiles, against that league. Rebuilt when another game is played."""
        lid = sim.top_league() if lid is None else lid
        comp = self.reg_comp(lid)
        played = [g for g in comp["games"] if g.get("result")] if comp else []
        key = (lid, comp["label"] if comp else "", len(played))
        cache = self.__dict__.get("_cat")
        if not isinstance(cache, dict):
            cache = self._cat = {}
        if lid in cache and cache[lid][0] == key:
            return cache[lid][1]
        teams = {t: dict.fromkeys(_KEYS + ["games", "opp_pts", "opp_reb", "bench_pm", "bench_sec"], 0) for t in self.league_teams(lid)}
        players = {}
        for g in played:
            res = g["result"]
            for side, other in ((res.home, res.away), (res.away, res.home)):
                if side.id not in teams:
                    continue
                t = teams[side.id]
                t["games"] += 1
                t["opp_pts"] += other.score
                t["opp_reb"] += sum(b.orb + b.drb for b in other.box.values())
                for pid, b in side.box.items():
                    if b.sec <= 0:
                        continue
                    pl = players.setdefault(pid, dict.fromkeys(_KEYS + ["sec", "created", "catch", "team_pm", "team_min"], 0))
                    pl["team_pm"] += side.score - other.score        # his team's margin in his games (on/off)
                    pl["team_min"] += 48
                    for k in _KEYS:
                        t[k] += getattr(b, k, 0)
                        pl[k] += getattr(b, k, 0)
                    pl["sec"] += b.sec
                    pl["created"] += b.reps.get("create", 0) + b.reps.get("post", 0)
                    pl["catch"] += b.reps.get("catch", 0)
                    if not b.gs:
                        t["bench_pm"] += b.pm
                        t["bench_sec"] += b.sec
        rfga = sum(t["rfga"] for t in teams.values())
        lg_rim = sum(t["rfg"] for t in teams.values()) / rfga if rfga else 0.6
        afga = sum(t["afga"] for t in teams.values())
        lg_away = sum(t["afg"] for t in teams.values()) / afga if afga else 0.4
        tpa = sum(t["tpa"] for t in teams.values())
        lg_3p = sum(t["tp"] for t in teams.values()) / tpa if tpa else 0.36
        tsa = sum(t["fga"] + 0.44 * t["fta"] for t in teams.values())
        lg_ts = sum(t["pts"] for t in teams.values()) / (2 * tsa) if tsa else 0.57
        team_vals = {}
        for tid, t in teams.items():
            if not t["games"]:
                continue
            v = _vars(t)
            v.update(games=t["games"], opp_pts=t["opp_pts"], opp_reb=t["opp_reb"], bench_pm=t["bench_pm"],
                     bench_min=t["bench_sec"] / 60)
            team_vals[tid] = {c["id"]: _run(c["team"], v) for c in CATEGORIES}
        raw = {}
        for pid, pl in players.items():
            if pl["sec"] / 60 < MIN_MINUTES:
                continue
            v = _vars(pl)
            tsa = pl["fga"] + 0.44 * pl["fta"]
            v.update(min=pl["sec"] / 60, created=pl["created"], catch=pl["catch"], team_pm=pl["team_pm"],
                     team_min=pl["team_min"], ts=pl["pts"] / (2 * tsa) if tsa else 0.0,
                     lg_rim=lg_rim, lg_away=lg_away, lg_3p=lg_3p, lg_ts=lg_ts)
            raw[pid] = {c["id"]: (_run(c["player"], v) if all(v[k] >= n for k, n in c["needs"]) else None)
                        for c in CATEGORIES}
        pct = _percentiles(raw, CATEGORIES)
        cache[lid] = (key, dict(label=comp["label"] if comp else "", teams=team_vals, players=pct))
        return cache[lid][1]

    def rating_data(self, lid=None):
        """Every player in league lid (default the NBA): his percentile (1-99) among that league's players in each
        category that has a playerRatings formula."""
        lid = sim.top_league() if lid is None else lid
        key = (lid, self.today, sim.Player.roster_version)
        cache = self.__dict__.get("_rate")
        if not isinstance(cache, dict):
            cache = self._rate = {}
        if lid in cache and cache[lid][0] == key:
            return cache[lid][1]
        cats = [c for c in CATEGORIES if c["rating"]]
        members = set(self.league_teams(lid))
        raw = {}
        for p in self.league.players:
            if p.team not in members:
                continue
            v = dict(p.stats, height=p.height_in, wingspan=p.wing_in, weight=p.stats.get("weight", 0) / 0.4)
            raw[p.id] = {c["id"]: _run(c["rating"], v) for c in cats}
        cache[lid] = (key, _percentiles(raw, cats))
        return cache[lid][1]

    def player_categories(self, p):
        """{category id: percentile or None} as shown for this player: ratings where the category has them
        (only once you can see his real ratings), otherwise this season's stats."""
        lid = sim.team_league(p.team) or sim.top_league()       # against his own league
        if lid != sim.top_league() and p.team not in self.clubs.get(lid, []):
            lid = sim.top_league()
        stats = self.category_data(lid)["players"].get(p.id, {})
        rated = self.rating_data(lid).get(p.id, {}) if self.known(p) else {}
        return {c["id"]: rated.get(c["id"]) if c["rating"] else stats.get(c["id"]) for c in CATEGORIES}

    def team_rating_data(self, lid=None):
        """Every NBA team's category values from its players' ratings: each healthy player's percentile in the
        category (rating_data), weighted by the minutes his spot on the roster plays (best overall first:
        ROTATION). Depth: the overall of guys 6-10, weighted the same way. Higher is better for all of them."""
        lid = sim.top_league() if lid is None else lid
        key = (lid, self.today, sim.Player.roster_version)
        cache = self.__dict__.get("_team_rate")
        if not isinstance(cache, dict):
            cache = self._team_rate = {}
        if lid in cache and cache[lid][0] == key:
            return cache[lid][1]
        rated = self.rating_data(lid)
        out = {}
        for tid in self.league_teams(lid):
            guys = sorted((p for p in self.league.team(tid) if not p.injured), key=lambda p: -p.overall)[:len(ROTATION)]
            if len(guys) < 5:
                continue
            w = ROTATION[:len(guys)]
            vals = {}
            for c in CATEGORIES:
                if c["rating"]:
                    pairs = [(wt, rated.get(p.id, {}).get(c["id"])) for wt, p in zip(w, guys)]
                    pairs = [(wt, v) for wt, v in pairs if v is not None]
                    if c["top"]:        # teamTop: only his best N at it count (rim protection: the bigs)
                        pairs = sorted(pairs, key=lambda x: -x[1])[:c["top"]]
                    vals[c["id"]] = sum(wt * v for wt, v in pairs) / sum(wt for wt, _ in pairs) if pairs else None
                else:
                    bench = list(zip(w, guys))[5:]
                    vals[c["id"]] = sum(wt * p.overall for wt, p in bench) / sum(wt for wt, _ in bench) if bench else None
            out[tid] = vals
        cache[lid] = (key, out)
        return out

    def team_categories(self, tid):
        """[(category, rank 1-N in its league or None)], from the players' ratings (team_rating_data)."""
        tv = self.team_rating_data(sim.team_league(tid) or sim.top_league())
        out = []
        for c in CATEGORIES:
            mine = tv.get(tid, {}).get(c["id"])
            if mine is None:
                out.append((c, None))
                continue
            others = [v[c["id"]] for v in tv.values() if v.get(c["id"]) is not None]
            out.append((c, 1 + sum(o > mine for o in others)))
        return out

    def stat_ranks(self, tid):
        """[(label, value, rank)] for this season's regular season (last season's until a game is played)."""
        lid = sim.team_league(tid) or sim.top_league()
        comp = self.reg_comp(lid)
        if comp is None:
            return "", []
        played = sum(1 for g in comp["games"] if g.get("score"))
        key = (lid, comp["label"], played)
        if getattr(self, "_stat_rank_key", None) != key:
            per = {}
            for t in self.league_teams(lid):
                totals, games, pf, pa, _, _ = self.comp_totals(comp["games"], t)
                if not games:
                    continue
                sums = dict.fromkeys(["fg", "fga", "tp", "tpa", "orb", "drb", "ast", "tov"], 0)
                for row in totals.values():
                    for k in sums:
                        sums[k] += row[k]
                per[t] = [f(sums, games, pf, pa) for _, f, _ in TEAM_STATS]
            self._stat_ranks, self._stat_rank_key = (comp["label"], per), key
        label, per = self._stat_ranks
        if tid not in per:
            return label, []
        out = []
        for i, (name, _, up) in enumerate(TEAM_STATS):
            v = per[tid][i]
            better = sum((o[i] > v) if up else (o[i] < v) for o in per.values())
            out.append((name, v, 1 + better))
        return label, out

    def depth_chart(self, tid):
        """[(PG, [starter, then backups])...]: everyone listed once. The five starters are the coach's (your
        plan's for your team), each at the spot he starts at. The bench goes in the coach's order (yours for
        your team), each at the spot he can play (comfort DEPTH_AT+) that has the fewest guys so far, his
        most comfortable one on a tie. Injured guys go last."""
        plan = self.plan if tid == self.team and self.plan else None
        key = (tid, self.today, sim.Player.roster_version, repr(plan))
        got = self.__dict__.get("_depth")
        if got and got[0] == key:
            return got[1]
        roster = self.league.team(tid)
        by_id = {p.id: p for p in roster}
        if plan:
            starters = [by_id.get(pid) for pid in plan.get("starters", [])][:5]
            bench = [by_id[pid] for pid in plan.get("bench", []) if pid in by_id]
        else:
            healthy = [p for p in roster if not p.injured]
            starters, bench = [], []
            if len(healthy) >= 5:
                side = sim.Side(tid, healthy, random.Random(0), self.league.coaches.get(tid))
                starters = list(side.lineup)
                bench = sorted((p for p in healthy if p not in starters), key=lambda p: -(p.overall + side.coach_bonus[p.id]))
        chart = {slot: [] for slot in sim.SLOTS}
        for slot, p in zip(sim.SLOTS, starters):
            if p is not None:
                chart[slot].append(p)
        placed = set(id(p) for p in starters + bench)
        rest = sorted((p for p in roster if id(p) not in placed), key=lambda p: (p.injured, -p.overall))
        for p in bench + rest:
            spots = [sl for sl in sim.SLOTS if p.comfort[sl] >= DEPTH_AT] or [max(sim.SLOTS, key=lambda sl: p.comfort[sl])]
            chart[min(spots, key=lambda sl: (len(chart[sl]), -p.comfort[sl]))].append(p)
        out = [(lab, chart[slot]) for slot, lab in zip(sim.SLOTS, sim.SLOT_LABELS)]
        self._depth = (key, out)
        return out

    # ----- the screen -----
    def draw_team(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        # League, then a team in it (you start on yours)
        opts = self.standings_league_options()
        TOP = sim.top_league()
        tid = getattr(self, "team_view", None)
        lg = sim.team_league(tid) if tid is not None else None
        if lg not in dict(opts):
            tid = self.team_view = self.team if self.team is not None else self.teams[0]
        lg = sim.team_league(tid) or TOP
        teams = self.teams if lg == TOP else sorted(self.clubs.get(lg, []), key=lambda t: sim.TEAM_NAMES.get(t, ""))
        if tid not in teams:
            tid = self.team_view = teams[0]

        def pick_league(k):
            ts = self.teams if k == TOP else sorted(self.clubs.get(k, []), key=lambda t: sim.TEAM_NAMES.get(t, ""))
            mine = self.team if self.team in ts else (self.affiliate(self.team) if k != TOP and self.team in self.teams
                                                       else self.affiliate_of(self.team) if k == TOP else None)
            self.team_view = mine if mine in ts else ts[0]
        color = team_color(tid)
        text(s, "League:", 32, 84, 16, SOFT, bold=True, h=44)
        text(s, "Team:", 332, 84, 16, SOFT, bold=True, h=44)
        mode = self.__dict__.get("team_mode", "roster")
        bx = 650
        for label, key in (("Roster", "roster"), ("Dynamics", "dynamics")):
            r = pygame.Rect(bx, 88, 104, 36)
            on = mode == key
            pygame.draw.rect(s, color if on else (BUTTON_HOVER if r.collidepoint(mouse) else BUTTON), r, border_radius=8)
            text(s, label, r.centerx, r.y, 15, WHITE, bold=True, align="center", h=r.height)
            self.buttons.append((r, lambda k=key: setattr(self, "team_mode", k)))
            bx += 112
        help_x = bx + 12
        help_t = ("Vets: top 25% in years. Kids: youngest 25%. Arrows: kid learns from vets within 10 passion. Ring colors: friend groups. Hover for details."
                  if mode == "dynamics" else
                  "Team ranks: from the rotation's ratings (Depth: guys 6-10). Players: league percentiles from ratings and size "
                  "(80 = better than 80% of the league), Impact from stats. - = not known yet.")
        for i, ln in enumerate(wrap(help_t, 13, W - 32 - help_x)[:2]):
            text(s, ln, help_x, 86 + i * 20, 13, SOFT, h=20)
        self.team_dropdown(s, mouse, (390, 84, 240, 44), tid, teams, lambda t: setattr(self, "team_view", t), "team_view")
        self.choice_dropdown(s, mouse, (110, 84, 200, 44), lg, opts, pick_league, "team_league")
        if mode == "dynamics":
            self.draw_dynamics(s, mouse, tid)
            return

        # --- roster by category ---
        card = pygame.Rect(32, 144, 1000, H - 144 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, color, (card.x + 24, card.y + 22, 8, 32))
        text(s, sim.TEAM_NAMES[tid], card.x + 44, card.y + 18, 28, TEXT, bold=True)
        nums = sorted(self.retired_numbers(tid), key=lambda n: (len(n), n))
        if nums:
            text(s, "Retired: " + ", ".join(nums), card.right - 24, card.y + 22, 14, SOFT, align="right", h=28)
        name_w, pos_w, ovr_w = 220, 60, 64
        cw = (card.width - 24 - name_w - pos_w - ovr_w - 16) // max(1, len(CATEGORIES))
        y = card.y + 76
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 34))
        text(s, "PLAYER", card.x + 24, y, 14, TEXT, bold=True, h=34)
        x0 = card.x + 24 + name_w
        text(s, "POS", x0 + pos_w - 8, y, 14, TEXT, bold=True, align="right", h=34)
        text(s, "OVR", x0 + pos_w + ovr_w - 8, y, 14, TEXT, bold=True, align="right", h=34)
        for i, c in enumerate(CATEGORIES):
            text(s, c["short"], x0 + pos_w + ovr_w + (i + 1) * cw - 8, y, 12, TEXT, bold=True, align="right", h=34)
        y += 34
        row_h = 30
        for p in sorted(self.league.team(tid), key=lambda q: -self.seen_ovr(q)):
            if y + row_h > card.bottom - 8:
                break
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            name_rect = pygame.Rect(card.x + 16, y, name_w, row_h)
            if name_rect.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, name_rect, border_radius=4)
            self.buttons.append((name_rect, lambda pl=p: self.open_player(pl)))
            mine = self.player_categories(p)
            text(s, p.name, card.x + 24, y, 16, TEXT, bold=True, h=row_h)
            text(s, (sim.position_list(p, 0) or ["-"])[0], x0 + pos_w - 8, y, 15, SOFT, align="right", h=row_h)
            text(s, self.shown_ovr(p), x0 + pos_w + ovr_w - 8, y, 15, TEXT, bold=True, align="right", h=row_h)
            for i, c in enumerate(CATEGORIES):
                v = mine.get(c["id"])
                col = OTHER_MONTH if v is None else WIN if v >= GOOD_PCT else LOSS if v < BAD_PCT else TEXT
                text(s, "-" if v is None else str(v), x0 + pos_w + ovr_w + (i + 1) * cw - 8, y, 15, col,
                     bold=v is not None, align="right", h=row_h)
            y += row_h

        # --- right side: profile, depth, stats ---
        side = pygame.Rect(card.right + 24, 144, W - 32 - card.right - 24, H - 144 - 24)
        pygame.draw.rect(s, CARD, side, border_radius=12)
        x, y = side.x + 24, side.y + 18
        text(s, "WHAT MAKES TEAMS GOOD  (league rank)", x, y, 14, SOFT, bold=True)
        y += 30
        cats = self.team_categories(tid)
        n_lg = max(1, len(self.league_teams(sim.team_league(tid) or sim.top_league())))
        good, bad = max(1, round(n_lg / 3)), n_lg - max(1, round(n_lg / 3))
        bar_x, bar_w = x + 150, side.width - 24 - 150 - 70
        for c, r in cats:
            col = SOFT if r is None else WIN if r <= good else LOSS if r > bad else TEXT
            text(s, c["name"], x, y, 15, TEXT, bold=True, h=26)
            pygame.draw.rect(s, HEADER_BG, (bar_x, y + 8, bar_w, 10), border_radius=5)
            if r is not None:
                n = n_lg
                pygame.draw.rect(s, col if col != TEXT else SOFT, (bar_x, y + 8, max(4, bar_w * (n + 1 - r) / n), 10), border_radius=5)
            text(s, "-" if r is None else sim.ordinal(r), side.right - 24, y, 15, col, bold=True, align="right", h=26)
            y += 28
        ranked = sorted((cr for cr in cats if cr[1] is not None), key=lambda cr: cr[1])
        if ranked:
            y += 4
            text(s, "Best at: " + ", ".join(c["name"] for c, _ in ranked[:2]), x, y, 14, WIN, bold=True)
            text(s, "Needs: " + ", ".join(c["name"] for c, _ in ranked[-2:][::-1]), x, y + 20, 14, LOSS, bold=True)
        y += 56

        text(s, "DEPTH CHART", x, y, 14, SOFT, bold=True)
        y += 26
        for lab, guys in self.depth_chart(tid):
            thin = len(guys) < 2
            text(s, lab, x, y, 15, LOSS if thin else TEXT, bold=True, h=26)
            names = ",  ".join(f"{q.last} {self.shown_ovr(q)}" for q in guys[:3]) or "nobody"
            if len(guys) > 3:
                names += f"  +{len(guys) - 3}"
            text(s, names + ("   (thin)" if thin else ""), x + 44, y, 14, LOSS if thin else TEXT, h=26)
            y += 26
        y += 14

        label, stats = self.stat_ranks(tid)
        text(s, f"STAT RANKS  ({label})", x, y, 14, SOFT, bold=True)
        y += 26
        if not stats:
            text(s, "No games played yet.", x, y, 15, SOFT)
            return
        half = (side.width - 48) // 2
        for i, (name, v, r) in enumerate(stats):
            cx = x + (i % 2) * half
            cy = y + (i // 2) * 26
            col = WIN if r <= good else LOSS if r > bad else TEXT
            text(s, name, cx, cy, 14, TEXT, h=26)
            text(s, f"{v:.1f}  {sim.ordinal(r)}", cx + half - 16, cy, 14, col, bold=True, align="right", h=26)
