"""College conferences: the schedule (non-conference in Nov-Dec, conference play Jan-Mar), conference standings,
the weekly Top 25 poll and conference tournaments.

Sheet:
  conferences tab (one row per conference):
    conferenceGames   conference games a team plays (Big Ten 20). A conference too small to play that many fills
                      the rest with games against other schools in the same stretch.
    conferenceStart   when conference play starts ("Dec 30"; blank: the leagues tab's conferenceStart)
    tourneyName       "Big Ten Tournament" (blank: name + " Tournament")
    tourneyTeams      how many make the tournament (blank: everyone)
    tourneyFormat     how many teams start in each round, first round first. "6,5,4" (Big Ten/ACC, 15 teams):
                      seeds 10-15 play round 1, seeds 5-9 join in round 2, the top 4 in the quarterfinals.
                      "8,4,4" (Big 12/SEC, 16 teams), "6,5" (Big East, 11). Blank: everyone starts in round 1.
    tourneyStart      first day ("Mar 10"), one round a day after that
    tourneySite       where it's played (shown on the bracket)
  leagues tab (the college row):
    conferenceStart   default start of conference play ("Dec 30")
    conferenceGames   default conference games for a conference that doesn't say (18)
    scheduleSpread    non-conference games vary by up to this many either way (1)
    pollSize          teams ranked in the poll (25)
    pollStart         the preseason poll ("Oct 27"); a new poll every pollDay after it until the tournament
    pollDay           weekday of the weekly poll ("Mon")
    pollPriorGames    the preseason view (roster strength) counts like this many games early on (8)
    pollPriorScale    points of rating per point of roster overall over the average (1.5)
    pollWinWeight     points of rating a 1.000 record is worth over .500, x2 (20: +10)
    pollMarginCap     a game's margin counts up to this many points (25)
    playoffTeams      the national tournament's field (68). More than there are schools: everyone.
    selectWinWeight, selectConfWeight, selectMarginWeight: the selection score (below)

The national tournament (March Madness):
  Who's in: every conference's champion (its tournament winner; no tournament: its regular season leader), then
  the best of the rest by selection score, up to playoffTeams.
  Selection score = selectWinWeight x win % (0-100) + selectConfWeight x conference strength (its schools'
  non-conference win %, over .500, x100) + selectMarginWeight x average margin (each game capped at pollMarginCap).
  Seeds: the same score ranks the field 1 to 68. Four regions of 16 on an S-curve (the 1 seeds are the top 4, the
  2 seeds the next 4...). The extra teams over 64 (or 32, 16...) are the First Four: the bottom 8 play in for the
  last 4 spots. A fixed bracket from there (1 v 16, 8 v 9...), winners stay in their slot. The Final Four: the
  region with the top overall seed plays the one with the 4th, the 2nd plays the 3rd.
"""
import datetime
import random

from game_common import *
import league_rules as LR


def _int(v, default=0):
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return default


def _float(v, default=0.0):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return default


def conf_row(cid):
    return sim.CONFERENCES.get(cid) or {}


def conf_name(cid):
    return (conf_row(cid).get("name") or "Independent").strip() if cid is not None else "Independent"


def tourney_name(cid):
    return (conf_row(cid).get("tourneyName") or "").strip() or f"{conf_name(cid)} Tournament"


def _fit_format(fmt, n):
    """Entrants per round (first round first) that add up to n: trimmed or grown in the first round."""
    fmt = [x for x in fmt if x > 0] or [n]
    diff = sum(fmt) - n
    while diff > 0 and fmt:
        cut = min(diff, fmt[0])
        fmt[0] -= cut
        diff -= cut
        if fmt[0] == 0:
            fmt.pop(0)
    if diff < 0:
        fmt[0] += -diff
    return fmt or [n]


def pair_rounds(need, conf_of, rng, played, avoid_conf=True):
    """Rounds of (home, away) until nobody who still needs games can find an opponent who does. Opponents from
    another conference first, then the ones they've played least."""
    need = dict(need)
    rounds = []
    while True:
        left = [t for t, k in need.items() if k > 0]
        if len(left) < 2:
            break
        rng.shuffle(left)
        left.sort(key=lambda t: -need[t])
        free = set(left)
        rnd = []
        for t in left:
            if t not in free:
                continue
            opts = [u for u in left if u in free and u != t]
            if not opts:
                continue
            u = min(opts, key=lambda u: ((100 if avoid_conf and conf_of(t) is not None and conf_of(t) == conf_of(u) else 0)
                                         + 10 * played.get(frozenset((t, u)), 0) - need[u] + rng.random()))
            free.discard(t)
            free.discard(u)
            need[t] -= 1
            need[u] -= 1
            played[frozenset((t, u))] = played.get(frozenset((t, u)), 0) + 1
            rnd.append((t, u) if rng.random() < 0.5 else (u, t))
        if not rnd:
            break
        rounds.append(rnd)
    return rounds


class ConferenceMixin:
    """Conferences for college leagues (leagueType college)."""

    # ----- settings -----
    def college_row(self, lid):
        return LR.load()[0].get(lid, {})

    def league_conferences(self, lid, min_teams=1):
        """{conference id: [teams]} for a league's clubs (None: no conference)."""
        out = {}
        for t in sorted(self.clubs.get(lid, [])):
            out.setdefault(sim.team_conference(t), []).append(t)
        return {c: ts for c, ts in out.items() if len(ts) >= min_teams}

    def is_college(self, lid):
        return lid in self.college_leagues()

    # ----- schedule -----
    def college_games(self, lid, row, season, opening, end):
        """The season's games for a college league: non-conference from opening night, conference play from
        conferenceStart to the end of the regular season."""
        teams = sorted(self.clubs.get(lid, []))
        rng = random.Random(hash(("college schedule", lid, season)))
        when = lambda v: LR.on(LR._md(v), season) if LR._md(v) else None
        total = _int(row.get("gamesPerTeam"), 31)
        spread = _int(row.get("scheduleSpread"), 1)
        default_cg = _int(row.get("conferenceGames"), 18)
        default_start = when(row.get("conferenceStart")) or LR.on((12, 30), season)
        conf_of = sim.team_conference
        confs = self.league_conferences(lid)
        games, busy, played = [], set(), {}

        def place(rounds, first, last, conf):
            span = max(1, (last - first).days + 1)
            for i, rnd in enumerate(rounds):
                aim = first + datetime.timedelta(days=int(i * span / max(1, len(rounds))))
                for home, away in rnd:
                    day = aim
                    while (home, day) in busy or (away, day) in busy:     # one game a day
                        day += datetime.timedelta(days=1)
                    if day > last:
                        day = aim
                        while (home, day) in busy or (away, day) in busy:
                            day -= datetime.timedelta(days=1)
                    busy.add((home, day))
                    busy.add((away, day))
                    games.append(dict(date=day, home=home, away=away, score=None, result=None, league=lid, comp="reg",
                                      conf=conf))

        target, have, starts = {}, {t: 0 for t in teams}, {}
        conf_rounds = []
        for cid, ts in confs.items():
            c = conf_row(cid)
            cg = _int(c.get("conferenceGames"), default_cg)
            start = when(c.get("conferenceStart")) or default_start
            for t in ts:
                target[t], starts[t] = cg, start
            if cid is None or len(ts) < 2:
                continue
            order = list(ts)
            rng.shuffle(order)
            from gm_gleague import round_robin_rounds
            rr = round_robin_rounds(order, min(cg, 2 * (len(ts) - 1)))
            for rnd in rr:
                for h, a in rnd:
                    have[h] += 1
                    have[a] += 1
                    played[frozenset((h, a))] = played.get(frozenset((h, a)), 0) + 1
            conf_rounds.append((rr, start))
        first_conf = default_start          # non-conference until the league's conferenceStart
        # non-conference: what's left of the season, give or take
        early = {t: max(0, total - target.get(t, default_cg) + rng.randint(-spread, spread)) for t in teams}
        place(pair_rounds(early, conf_of, rng, played), opening, first_conf - datetime.timedelta(days=1), False)
        for rr, start in conf_rounds:
            place(rr, start, end, True)
        # a conference too small for a full conference schedule: other schools in the same stretch
        fill = {t: max(0, target.get(t, default_cg) - have[t]) for t in teams}
        place(pair_rounds(fill, conf_of, rng, played), first_conf, end, False)
        games.sort(key=lambda g: g["date"])
        return games

    # ----- conference standings -----
    def conf_table(self, lid, cid, st=None):
        """Rows for a conference: conference record first (cw, cl), then overall (w, l)."""
        st = st or self.__dict__.get("other", {}).get(lid)
        teams = [t for t in self.clubs.get(lid, []) if sim.team_conference(t) == cid]
        rows = {t: dict(team=t, w=0, l=0, cw=0, cl=0, pf=0, pa=0, res=[]) for t in teams}
        for g in (st["games"] if st else []):
            if g["score"] is None or g.get("comp") != "reg":
                continue
            for t, us, them in ((g["home"], 0, 1), (g["away"], 1, 0)):
                r = rows.get(t)
                if r is None:
                    continue
                won = g["score"][us] > g["score"][them]
                r["w" if won else "l"] += 1
                r["pf"] += g["score"][us]
                r["pa"] += g["score"][them]
                r["res"].append(won)
                if g.get("conf"):
                    r["cw" if won else "cl"] += 1
        out = list(rows.values())
        for r in out:
            n, cn = r["w"] + r["l"], r["cw"] + r["cl"]
            r["gp"], r["pct"] = n, (r["w"] / n if n else 0.0)
            r["cgp"], r["cpct"] = cn, (r["cw"] / cn if cn else 0.0)
            k = 0
            while k < len(r["res"]) and r["res"][-k - 1] == r["res"][-1]:
                k += 1
            r["strk"] = (("W" if r["res"][-1] else "L") + str(k)) if r["res"] else ""
        rng = random.Random(hash(("conf ties", lid, cid, st["season"] if st else 0)))
        coin = {r["team"]: rng.random() for r in out}
        out.sort(key=lambda r: (-r["cpct"], -(r["cw"] - r["cl"]), -r["pct"], -(r["pf"] - r["pa"]), coin[r["team"]]))
        return out

    # ----- Top 25 -----
    def poll_days(self, lid, st):
        row = self.college_row(lid)
        start = LR.on(LR._md(row.get("pollStart")) or (10, 27), st["season"])
        wd = (row.get("pollDay") or "Mon").strip().lower()[:3]
        names = [d[:3] for d in LR.WEEKDAYS]
        wd = names.index(wd) if wd in names else 0
        out, day = [start], start + datetime.timedelta(days=1)
        last = st.get("playoffs_start") or LR.on((3, 17), st["season"])
        while day <= last:
            if day.weekday() == wd:
                out.append(day)
            day += datetime.timedelta(days=1)
        return out

    def team_strength(self, t):
        ovr = sorted((p.overall for p in self.league.team(t)), reverse=True)[:8]
        return sum(ovr) / len(ovr) if ovr else 55.0

    def poll_ranking(self, lid, st, asof):
        """Every college team, best first, as of the day: results before it (a margin-and-schedule rating, blended
        with how good the roster looks while there aren't many games yet), plus credit for winning."""
        row = self.college_row(lid)
        P = _float(row.get("pollPriorGames"), 8)
        scale = _float(row.get("pollPriorScale"), 1.5)
        winw = _float(row.get("pollWinWeight"), 20)
        cap = _float(row.get("pollMarginCap"), 25)
        teams = sorted(self.clubs.get(lid, []))
        strength = {t: self.team_strength(t) for t in teams}
        avg = sum(strength.values()) / max(1, len(teams))
        prior = {t: (strength[t] - avg) * scale for t in teams}
        res = {t: [] for t in teams}
        for g in st["games"]:
            if g["score"] is None or g["date"] >= asof or g["home"] not in res or g["away"] not in res:
                continue
            m = max(-cap, min(cap, g["score"][0] - g["score"][1]))
            res[g["home"]].append((g["away"], m))
            res[g["away"]].append((g["home"], -m))
        r = {t: 0.0 for t in teams}
        for _ in range(30):
            new = {t: (sum(m + r[o] for o, m in res[t]) / len(res[t])) if res[t] else 0.0 for t in teams}
            mean = sum(new.values()) / max(1, len(new))
            r = {t: v - mean for t, v in new.items()}
        score = {}
        for t in teams:
            gp = len(res[t])
            w = sum(1 for _, m in res[t] if m > 0)
            score[t] = (prior[t] * P + r[t] * gp) / (P + gp) + (winw * (w / gp - 0.5) if gp else 0.0)
        return sorted(teams, key=lambda t: -score[t]), score

    def poll_update(self, lid, st, day):
        """On a poll day: this week's poll (kept, so last week's ranks are there to compare)."""
        if day in self.poll_days(lid, st) and day not in st.setdefault("polls", {}):
            order, _ = self.poll_ranking(lid, st, day)
            st["polls"][day] = order

    def current_poll(self, lid, st):
        """(this week's date, order, last week's order)."""
        days = [d for d in self.poll_days(lid, st) if d <= self.today] or self.poll_days(lid, st)[:1]
        polls = st.setdefault("polls", {})
        for d in days[-2:]:
            if d not in polls:
                polls[d] = self.poll_ranking(lid, st, d)[0]
        now = days[-1]
        prev = polls.get(days[-2]) if len(days) > 1 else None
        return now, polls[now], prev

    def poll_rank(self, lid, t):
        """His school's rank in this week's poll, or None."""
        st = self.__dict__.get("other", {}).get(lid)
        if not st:
            return None
        _, order, _ = self.current_poll(lid, st)
        n = _int(self.college_row(lid).get("pollSize"), 25)
        return order.index(t) + 1 if t in order[:n] else None

    # ----- conference tournaments -----
    def reg_done(self, st):
        reg = [g for g in st["games"] if g["comp"] == "reg" and not g.get("ctour")]
        return bool(reg) and all(g["score"] for g in reg)

    def start_conf_tourneys(self, st, day):
        lid = st["league"]
        st["ctour"] = {}
        for cid, ts in self.league_conferences(lid, 2).items():
            if cid is None:
                continue
            c = conf_row(cid)
            n = min(_int(c.get("tourneyTeams"), len(ts)) or len(ts), len(ts))
            if n < 2:
                continue
            seeds = [r["team"] for r in self.conf_table(lid, cid, st)][:n]
            fmt = _fit_format([_int(x) for x in str(c.get("tourneyFormat") or "").split(",") if x.strip()], n)
            entrants, k = [], n
            for size in fmt:                    # round 1 gets the lowest seeds
                entrants.append(seeds[k - size:k])
                k -= size
            start = LR.on(LR._md(c.get("tourneyStart")), st["season"]) if LR._md(c.get("tourneyStart")) else None
            start = max(start or day + datetime.timedelta(days=2), day + datetime.timedelta(days=1))
            t = dict(cid=cid, seeds=seeds, entrants=entrants, round=0, start=start, rounds=[], byes=[], champion=None,
                     site=(c.get("tourneySite") or "").strip())
            st["ctour"][cid] = t
            self.conf_round(st, t, [], start)

    def conf_round(self, st, t, winners, day):
        """Lay out a tournament round: this round's new entrants plus last round's winners, best seed vs worst."""
        r = t["round"]
        present = (t["entrants"][r] if r < len(t["entrants"]) else []) + winners
        present.sort(key=lambda x: t["seeds"].index(x))
        bye = []
        if len(present) % 2:
            bye = [present.pop(0)]          # an odd number: the top seed waits for the next round
        games = []
        n = len(present)
        for i in range(n // 2):
            hi, lo = present[i], present[n - 1 - i]
            g = dict(date=day, home=hi, away=lo, score=None, result=None, league=st["league"], comp="reg",
                     ctour=t["cid"], round=r, conf=False)
            games.append(g)
            st["games"].append(g)
        t["rounds"].append(games)
        t["byes"].append(bye)

    def advance_conf_tourneys(self, st, day):
        lid = st["league"]
        for t in (st.get("ctour") or {}).values():
            if t["champion"] is not None:
                continue
            games = t["rounds"][-1]
            if any(g["score"] is None for g in games):
                continue
            winners = [g["home"] if g["score"][0] > g["score"][1] else g["away"] for g in games] + t["byes"][-1]
            more = t["round"] + 1 < len(t["entrants"])
            if len(winners) == 1 and not more:
                t["champion"] = winners[0]
                st.setdefault("conf_champs", {})[t["cid"]] = winners[0]
                f = games[-1] if games else None
                loser = (f["away"] if f["home"] == winners[0] else f["home"]) if f else None
                self.transactions.append((day, f"{season_label(st['season'])} {tourney_name(t['cid'])} champions: "
                                          f"{self.club_name(winners[0])}" + (f" (over {abbr(loser)})" if loser else ""),
                                          "award"))
                continue
            t["round"] += 1
            self.conf_round(st, t, winners, max(day + datetime.timedelta(days=1),
                                                 t["start"] + datetime.timedelta(days=t["round"])))

    def conf_tourneys_done(self, st):
        return st.get("ctour") is not None and all(t["champion"] is not None for t in st["ctour"].values())

    def conference_day(self, st, day):
        """A college league's day, after its games: the poll, and the conference tournaments."""
        self.poll_update(st["league"], st, day)
        if st.get("ctour") is None and self.reg_done(st) and st.get("playoffs") is None:
            self.start_conf_tourneys(st, day)
        if st.get("ctour"):
            self.advance_conf_tourneys(st, day)

    # ----- screens -----
    def college_comps(self):
        return [("poll", "Top 25"), ("conf", "Conference standings"), ("ctour", "Conference tournaments"),
                ("reg", "Overall"), ("playoffs", "Playoffs"), ("awards", "Award race")]

    def conf_picker(self, s, mouse, lg):
        confs = [c for c in sorted(self.league_conferences(lg), key=lambda c: _int(conf_row(c).get("order"), 99))
                 if c is not None]
        if not confs:
            return None
        cur = getattr(self, "standings_conf", None)
        if cur not in confs:
            mine = sim.team_conference(self.team) if self.team in self.clubs.get(lg, []) else None
            cur = self.standings_conf = mine if mine in confs else confs[0]
        text(s, "Conference:", 790, 84, 16, SOFT, bold=True, h=40)
        self.choice_dropdown(s, mouse, (900, 84, 220, 40), cur, [(c, conf_name(c)) for c in confs],
                             lambda k: setattr(self, "standings_conf", k), "st_conf")
        return cur

    def draw_poll(self, s, card, lg, st):
        day, order, prev = self.current_poll(lg, st)
        n = _int(self.college_row(lg).get("pollSize"), 25)
        top = order[:n]
        label = "Preseason poll" if day == self.poll_days(lg, st)[0] else f"Week of {day.strftime('%b')} {day.day}"
        text(s, f"{season_label(st['season'])}   ·   {label}", card.right - 28, card.y + 26, 18, SOFT, align="right")
        rows = {r["team"]: r for r in self.other_table(lg, "reg", st)}
        cols = [("REC", 110), ("CONF", 150), ("LAST", 90), ("CHANGE", 100)]
        y = card.y + 80
        avail = card.bottom - y - 38 - 16
        row_h = max(20, min(44, avail // max(1, len(top))))
        size = 15 if row_h < 30 else 18
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 38))
        text(s, "TEAM", card.x + 28, y, 14, TEXT, bold=True, h=38)
        name_w = card.width - 56 - sum(w for _, w in cols)
        cx = card.x + 28 + name_w
        for lab, cw in cols:
            cx += cw
            text(s, lab, cx - 8, y, 14, TEXT, bold=True, align="right", h=38)
        y += 38
        for i, t in enumerate(top):
            if t == self.team:
                light = tuple(min(255, c + (255 - c) * 88 // 100) for c in team_color(t))
                pygame.draw.rect(s, light, (card.x, y, card.width, row_h))
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            text(s, str(i + 1), card.x + 28, y, size, SOFT, bold=True, h=row_h)
            pygame.draw.rect(s, team_color(t), (card.x + 64, y + row_h // 4, 6, row_h - 2 * (row_h // 4)))
            text(s, self.club_name(t), card.x + 82, y, size, TEXT, bold=True, h=row_h)
            r = rows.get(t, dict(w=0, l=0))
            was = (prev.index(t) + 1) if prev and t in prev[:n] else None
            change = "" if prev is None else ("NEW" if was is None else "-" if was == i + 1 else
                                               (f"+{was - i - 1}" if was > i + 1 else f"{was - i - 1}"))
            vals = [f"{r['w']}-{r['l']}", conf_name(sim.team_conference(t)), str(was) if was else ("-" if prev is None else "NR"),
                    change]
            cx = card.x + 28 + name_w
            for (lab, cw), v in zip(cols, vals):
                cx += cw
                col = TEXT
                if lab == "CHANGE" and v.startswith("+"):
                    col = hex_color("1E8E3E")
                elif lab == "CHANGE" and v.startswith("-") and v != "-":
                    col = hex_color("C62828")
                text(s, v, cx - 8, y, size, col, align="right", h=row_h)
            y += row_h

    def draw_conf_standings(self, s, card, lg, cid, st):
        rows = self.conf_table(lg, cid, st)
        cg = sum(1 for g in st["games"] if g.get("conf") and sim.team_conference(g["home"]) == cid)
        done = sum(1 for g in st["games"] if g.get("conf") and g["score"] and sim.team_conference(g["home"]) == cid)
        text(s, f"{season_label(st['season'])}   ·   {done} of {cg} conference games played", card.right - 28,
             card.y + 26, 18, SOFT, align="right")
        cols = [("CONF", 100), ("PCT", 80), ("OVERALL", 120), ("STRK", 80), ("PPG", 80), ("OPP", 80), ("RANK", 80)]
        y = card.y + 80
        avail = card.bottom - y - 38 - 40
        row_h = max(22, min(48, avail // max(1, len(rows))))
        size = 15 if row_h < 30 else 18
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 38))
        text(s, "TEAM", card.x + 28, y, 14, TEXT, bold=True, h=38)
        name_w = card.width - 56 - sum(w for _, w in cols)
        cx = card.x + 28 + name_w
        for lab, cw in cols:
            cx += cw
            text(s, lab, cx - 8, y, 14, TEXT, bold=True, align="right", h=38)
        y += 38
        cut = _int(conf_row(cid).get("tourneyTeams"), 0)
        for i, r in enumerate(rows):
            t = r["team"]
            if t == self.team:
                light = tuple(min(255, c + (255 - c) * 88 // 100) for c in team_color(t))
                pygame.draw.rect(s, light, (card.x, y, card.width, row_h))
            line = SOFT if cut and i + 1 == cut and i + 1 < len(rows) else LINE
            pygame.draw.line(s, line, (card.x, y + row_h - 1), (card.right, y + row_h - 1), 2 if line == SOFT else 1)
            text(s, str(i + 1), card.x + 28, y, size, SOFT, bold=True, h=row_h)
            pygame.draw.rect(s, team_color(t), (card.x + 64, y + row_h // 4, 6, row_h - 2 * (row_h // 4)))
            text(s, self.club_name(t), card.x + 82, y, size, TEXT, bold=True, h=row_h)
            gp = r["gp"]
            rank = self.poll_rank(lg, t)
            vals = [f"{r['cw']}-{r['cl']}", f"{r['cpct']:.3f}".lstrip("0") if r["cgp"] else "-", f"{r['w']}-{r['l']}",
                    r["strk"] or "-", f"{r['pf'] / gp:.1f}" if gp else "-", f"{r['pa'] / gp:.1f}" if gp else "-",
                    f"#{rank}" if rank else "-"]
            cx = card.x + 28 + name_w
            for (lab, cw), v in zip(cols, vals):
                cx += cw
                text(s, str(v), cx - 8, y, size, TEXT, align="right", h=row_h)
            y += row_h
        if cut and cut < len(rows):
            text(s, f"Top {cut} make the {tourney_name(cid)}.", card.x + 28, y + 10, 16, SOFT)

    # ----- the national tournament (March Madness) -----
    def selection_scores(self, lid, st):
        """{school: selection score} (see the module notes)."""
        row = self.college_row(lid)
        ww = _float(row.get("selectWinWeight"), 1.0)
        cw = _float(row.get("selectConfWeight"), 0.75)
        mw = _float(row.get("selectMarginWeight"), 0.75)
        cap = _float(row.get("pollMarginCap"), 25)
        teams = sorted(self.clubs.get(lid, []))
        conf = {t: sim.team_conference(t) for t in teams}
        rec = {t: [0, 0, 0.0] for t in teams}           # wins, games, capped margin
        outside = {}                                     # conference -> [wins, games] against other conferences
        for g in st["games"]:
            h, a = g["home"], g["away"]
            if g["score"] is None or g["comp"] == "playoff" or h not in rec or a not in rec:
                continue
            m = g["score"][0] - g["score"][1]
            for t, mm in ((h, m), (a, -m)):
                r = rec[t]
                r[0] += mm > 0
                r[1] += 1
                r[2] += max(-cap, min(cap, mm))
                if conf[h] != conf[a] and conf[t] is not None:
                    c = outside.setdefault(conf[t], [0, 0])
                    c[0] += mm > 0
                    c[1] += 1
        out = {}
        for t in teams:
            w, n, m = rec[t]
            c = outside.get(conf[t])
            strength = (c[0] / c[1] - 0.5) * 100 if c and c[1] else 0.0
            out[t] = ww * (100.0 * w / n if n else 50.0) + cw * strength + mw * (m / n if n else 0.0)
        return out

    def ncaa_field(self, lid, st):
        """(the field, best first; its automatic bids; the scores). Before the conference tournaments are done, a
        projection: each conference's leader stands in for its champion."""
        score = self.selection_scores(lid, st)
        teams = sorted(score, key=lambda t: -score[t])
        n = min(st["playoff_teams"], len(teams))
        auto = []
        for cid in self.league_conferences(lid, 2):
            if cid is None:
                continue
            t = (st.get("ctour") or {}).get(cid)
            champ = t.get("champion") if t else None
            if champ is None:
                rows = self.conf_table(lid, cid, st)
                champ = rows[0]["team"] if rows else None
            if champ is not None:
                auto.append(champ)
        auto = sorted(auto, key=lambda t: -score[t])[:n]
        rest = [t for t in teams if t not in auto][:n - len(auto)]
        return sorted(auto + rest, key=lambda t: -score[t]), auto, score

    def start_ncaa(self, st):
        """The field, the seeds and the bracket (see the module notes). The First Four go first if there are any."""
        field, auto, score = self.ncaa_field(st["league"], st)
        n = len(field)
        size = 1
        while size * 2 <= n:
            size *= 2
        extra = n - size                                # First Four games
        regions = 4 if size >= 8 else 1
        per = size // regions
        slot = {}                                       # (region, seed line) -> overall rank
        for r in range(size):
            line, j = r // regions + 1, r % regions
            slot[(j if line % 2 else regions - 1 - j, line)] = r
        order = [1]
        while len(order) < per:
            m = len(order) * 2 + 1
            order = [x for sd in order for x in (sd, m - sd)]
        region_order = [0, 3, 1, 2] if regions == 4 else [0]
        line_of, region_of = {}, {}
        main = []                                       # the main bracket's slots, in bracket order
        playin = {}                                     # overall rank of a slot -> which First Four game fills it
        for k in range(extra):
            playin[size - extra + k] = k
        for reg in region_order:
            for ln in order:
                r = slot[(reg, ln)]
                if r in playin:
                    k = playin[r]
                    a, b = field[size - extra + 2 * k], field[size - extra + 2 * k + 1]
                    for t in (a, b):
                        line_of[t], region_of[t] = ln, reg
                    main.append(("playin", k))
                else:
                    line_of[field[r]], region_of[field[r]] = ln, reg
                    main.append(field[r])
        po = dict(seeds=field, auto=list(auto), line=line_of, region=region_of, round=0, bracket=True,
                  next_day=st["playoffs_start"])
        if extra:
            po["pending"] = main
            po["series"] = [self.ncaa_game(po, field[size - extra + 2 * k], field[size - extra + 2 * k + 1], True)
                            for k in range(extra)]
        else:
            po["series"] = [self.ncaa_game(po, main[2 * i], main[2 * i + 1]) for i in range(len(main) // 2)]
        st["playoffs"] = po
        self.transactions.append((st["playoffs_start"] - datetime.timedelta(days=2),
                                  f"{season_label(st['season'])} NCAA Tournament field: {n} teams. 1 seeds: "
                                  + ", ".join(self.club_name(t) for t in field[:regions]), "award"))

    def ncaa_game(self, po, a, b, playin=False):
        hi, lo = sorted((a, b), key=lambda t: po["seeds"].index(t))
        return dict(high=hi, low=lo, wins={hi: 0, lo: 0}, length=1, winner=None, playin=playin)

    def ncaa_next(self, po, winners):
        """The next round: the First Four winners take their slots, then neighbours in the bracket meet."""
        if po.get("pending"):
            teams = [winners[x[1]] if isinstance(x, (tuple, list)) else x for x in po.pop("pending")]
        else:
            teams = winners
        if len(teams) == 4:
            po["final_four"] = list(teams)               # fame (gm_awards.add_fame)
        return [self.ncaa_game(po, teams[2 * i], teams[2 * i + 1]) for i in range(len(teams) // 2)]

    def ncaa_round_name(self, series):
        if series and series[0].get("playin"):
            return "First Four"
        n = 2 * len(series)
        return {2: "Championship", 4: "Final Four", 8: "Elite Eight", 16: "Sweet 16"}.get(n, f"Round of {n}")

    def draw_ncaa(self, s, card, st):
        lid = st["league"]
        po = st.get("playoffs")
        y = card.y + 80
        if not po:
            field, auto, score = self.ncaa_field(lid, st)
            start = st["playoffs_start"]
            text(s, f"Projected field ({len(field)} teams, * = automatic bid). The tournament starts "
                    f"{start.strftime('%b')} {start.day}.", card.x + 28, y, 17, SOFT)
            rows = self.other_table(lid, "reg", st)
            rec = {r["team"]: f"{r['w']}-{r['l']}" for r in rows}
            per = (len(field) + 3) // 4
            cw = (card.width - 56) // 4
            rh = max(18, min(30, (card.bottom - y - 50) // max(1, per)))
            for i, t in enumerate(field):
                x = card.x + 28 + (i // per) * cw
                yy = y + 36 + (i % per) * rh
                text(s, f"{i + 1}. {abbr(t)}{'*' if t in auto else ''}  {rec.get(t, '')}", x, yy, 15 if rh < 24 else 17,
                     TEXT, bold=True)
                text(s, f"{score[t]:.1f}", x + cw - 24, yy, 15 if rh < 24 else 17, SOFT, align="right")
            return
        rounds = [po["past"][r] for r in sorted(po.get("past") or {})] + [po["series"]]
        rows = sum((len(r) + 3) // 4 for r in rounds) + len(rounds)
        rh = max(16, min(26, (card.bottom - y - 50) // max(1, rows)))
        size = 14 if rh < 22 else 16
        cw = (card.width - 56) // 4
        for series in rounds:
            text(s, self.ncaa_round_name(series).upper(), card.x + 28, y, 13, SOFT, bold=True, h=rh)
            y += rh
            for i, x in enumerate(series):
                hi, lo = x["high"], x["low"]
                g = next((g for g in x.get("games", []) if g["score"]), None)
                sc = f"{g['score'][0]}-{g['score'][1]}" if g else ""
                won = x["winner"]
                line = f"{po['line'][hi]} {abbr(hi)} v {po['line'][lo]} {abbr(lo)}  {sc}"
                cx = card.x + 28 + (i % 4) * cw
                text(s, line + (f"  {abbr(won)}" if won else ""), cx, y + (i // 4) * rh, size, TEXT if won else SOFT,
                     bold=bool(won))
            y += ((len(series) + 3) // 4) * rh
        if st.get("champion"):
            text(s, f"National champions: {self.club_name(st['champion'])}", card.x + 28, card.bottom - 44, 22, TEXT,
                 bold=True)

    def draw_conf_tourney(self, s, card, lg, cid, st):
        t = (st.get("ctour") or {}).get(cid)
        c = conf_row(cid)
        title_y = card.y + 80
        if not t:
            n = _int(c.get("tourneyTeams"), 0) or len(self.league_conferences(lg).get(cid, []))
            start = LR._md(c.get("tourneyStart"))
            when = f"starts {datetime.date(2000, *start).strftime('%b')} {start[1]}" if start else "starts after the regular season"
            site = (c.get("tourneySite") or "").strip()
            text(s, f"{tourney_name(cid)}: top {n} teams, {when}" + (f", {site}" if site else "") + ".",
                 card.x + 28, title_y, 18, SOFT)
            rows = self.conf_table(lg, cid, st)[:n]
            for i, r in enumerate(rows):
                text(s, f"{i + 1}.  {self.club_name(r['team'])}   ({r['cw']}-{r['cl']})", card.x + 28,
                     title_y + 40 + i * 32, 17, TEXT, bold=True)
            return
        text(s, tourney_name(cid) + (f"   ·   {t['site']}" if t["site"] else ""), card.x + 28, title_y, 18, SOFT, bold=True)
        names = ["Final", "Semifinals", "Quarterfinals"]
        total_rounds = tourney_rounds(t)
        x, y = card.x + 28, title_y + 40
        col_w = (card.width - 56) // max(1, total_rounds)
        for r, games in enumerate(t["rounds"]):
            left = total_rounds - 1 - r
            label = names[left] if 0 <= left < 3 else f"Round {r + 1}"
            day = games[0]["date"] if games else None
            text(s, label.upper() + (f"  ·  {day.strftime('%a')}" if day else ""), x, y, 14, SOFT, bold=True)
            yy = y + 28
            for g in games:
                hi, lo = g["home"], g["away"]
                sh, sl = (g["score"] if g["score"] else ("", ""))
                for team, sc, other in ((hi, sh, sl), (lo, sl, sh)):
                    won = g["score"] and sc > other
                    text(s, f"({t['seeds'].index(team) + 1}) {abbr(team)}", x, yy, 16, TEXT if won or not g["score"] else SOFT,
                         bold=bool(won))
                    text(s, str(sc), x + col_w - 40, yy, 16, TEXT, align="right", bold=bool(won))
                    yy += 22
                yy += 12
            for b in t["byes"][r]:
                text(s, f"({t['seeds'].index(b) + 1}) {abbr(b)}  bye", x, yy, 15, SOFT)
                yy += 26
            x += col_w
        if t["champion"]:
            text(s, f"Champions: {self.club_name(t['champion'])}", card.x + 28, card.bottom - 48, 22, TEXT, bold=True)


def tourney_rounds(t):
    """How many rounds the tournament has, from its format."""
    alive, r = 0, 0
    while True:
        present = (len(t["entrants"][r]) if r < len(t["entrants"]) else 0) + alive
        if present <= 1 and r >= len(t["entrants"]):
            return max(1, r)
        alive = present // 2 + present % 2
        r += 1


def season_label(year):
    return f"{year}-{str(year + 1)[2:]}"


def _conference_calendar_events(self, lid, st, day):
    """A college's conference dates: conference play starting, each conference tournament's first day."""
    out = []
    conf_games = [g for g in st["games"] if g.get("conf")]
    if conf_games and day == min(g["date"] for g in conf_games):
        out.append(("Conference play begins", hex_color("1F5FD6")))
    mine = sim.team_conference(self.team) if self.team in self.clubs.get(lid, []) else None
    for cid in self.league_conferences(lid, 2):
        if cid is None:
            continue
        md = LR._md(conf_row(cid).get("tourneyStart"))
        if md and day == LR.on(md, st["season"]) and (mine is None or cid == mine):
            out.append((tourney_name(cid), hex_color("B5651D")))
    return out


ConferenceMixin.conference_calendar_events = _conference_calendar_events
