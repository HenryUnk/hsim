"""The season: schedule, game days, rest and importance, daily development, play-in, playoffs, standings, and simming ahead.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *
import quick_sim as Q
import career as CA
from gm_cup import CUP

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too


class SeasonMixin:
    def game_days(self, rounds):
        """Days games can be played: opening night to the last day, minus league off days and the
        All-Star break. Returns `rounds` of them, spread as evenly as possible."""
        days, d = [], OPENING_NIGHT
        while d <= SEASON_END:
            if d not in OFF_DAYS and not (ALL_STAR_BREAK[0] <= d <= ALL_STAR_BREAK[1]):
                days.append(d)
            d += datetime.timedelta(days=1)
        rounds = min(rounds, len(days))
        picked = [days[round(i * (len(days) - 1) / (rounds - 1))] for i in range(rounds)]
        # Christmas is a game day in the NBA: move the nearest game day onto it
        xmas = datetime.date(OPENING_NIGHT.year, 12, 25)
        if xmas not in picked:
            i = min(range(len(picked)), key=lambda k: abs((picked[k] - xmas).days))
            if xmas not in picked[i - 1:i + 2]:
                picked[i] = xmas
        return sorted(picked)

    def matchup_counts(self):
        """How many times each pair of teams meets. The leagues tab says how often you see a division rival,
        a conference rival and a team from the other conference (MATCHUP_WEIGHTS); those get scaled so every team
        plays GAMES_PER_TEAM, then rounded so the totals come out exact. No conferences: everyone the same."""
        teams = list(self.teams)
        T = GAMES_PER_TEAM
        def weight(a, b):
            ca, cb = sim.team_conference(a), sim.team_conference(b)
            if ca is None or cb is None:
                return 1.0
            if ca != cb:
                return MATCHUP_WEIGHTS["other"]
            da, db = sim.team_division(a), sim.team_division(b)
            return MATCHUP_WEIGHTS["division"] if da is not None and da == db else MATCHUP_WEIGHTS["conference"]
        pairs = [(a, b) for i, a in enumerate(teams) for b in teams[i + 1:]]
        w = {p: max(0.0, weight(*p)) for p in pairs}
        # scale each team so its games add up to T (a few passes settle it)
        k = {t: 1.0 for t in teams}
        for _ in range(60):
            for t in teams:
                tot = sum(w[p] * k[p[0]] * k[p[1]] for p in pairs if t in p)
                if tot > 0:
                    k[t] *= (T / tot) ** 0.5
        want = {p: w[p] * k[p[0]] * k[p[1]] for p in pairs}
        count = {p: int(want[p]) for p in pairs}
        played = {t: 0 for t in teams}
        for (a, b), c in count.items():
            played[a] += c
            played[b] += c
        # hand out the leftover games, biggest fractions first, to pairs where both teams still need one
        for p in sorted(pairs, key=lambda p: -(want[p] - count[p])):
            a, b = p
            if played[a] < T and played[b] < T:
                count[p] += 1
                played[a] += 1
                played[b] += 1
        # anyone still short (odd leftovers): add games with other short teams, or split an existing game
        short = [t for t in teams if played[t] < T]
        guard = 0
        while short and guard < 500:
            guard += 1
            a = short[0]
            others = [b for b in short if b != a]
            if others:
                b = others[0]
                count[tuple(x for x in teams if x in (a, b))] += 1
                played[a] += 1
                played[b] += 1
            elif T - played[a] >= 2:
                # take a game between two other teams and give each of them one against this team instead
                for (x, y), c in count.items():
                    if c and a not in (x, y):
                        count[(x, y)] -= 1
                        count[tuple(t for t in teams if t in (a, x))] += 1
                        count[tuple(t for t in teams if t in (a, y))] += 1
                        played[a] += 2
                        break
            else:
                break    # one game short with nobody to play: the total games can't be even
            short = [t for t in teams if played[t] < T]
        return count

    def sheet_schedule(self):
        """This season's regular season from the schedule tab (competition "season", dated opening night through
        the last day), or None if the tab doesn't have it. Every league team needs games. A game dated before the
        save starts can carry its real final (homeScore / awayScore) and box score (box column, see box_cell)."""
        path = os.path.join(DATA_DIR, "schedule.csv")
        if not os.path.exists(path):
            return None
        by_id = {p.id: p for p in self.league.players}
        games = []
        for r in _csv.DictReader(open(path, newline="", encoding="utf-8")):
            comp = (r.get("competition") or "").strip()
            if comp != "season" and comp != CUP.get("id", "CUP"):      # Cup group games are regular-season games
                continue
            try:
                d = sheet_date(r["date"])
                h, a = int(r["home"]), int(r["away"])
            except (KeyError, ValueError, TypeError):
                continue
            if not (OPENING_NIGHT <= d <= SEASON_END and h in self.teams and a in self.teams):
                continue
            g = dict(date=d, home=h, away=a, score=None, result=None)
            if comp != "season":
                g["cup"] = (r.get("info") or "").strip() or "Group"
            gid = (r.get("gameID") or "").strip()
            hs, as_ = (r.get("homeScore") or "").strip(), (r.get("awayScore") or "").strip()
            box = self.box_cell(r.get("box") or "", h, a, by_id) if d < SAVE_START else None
            if d < SAVE_START and ((hs and as_) or box):
                g["result"] = self.real_result(h, a, box or {})
                if hs and as_:
                    g["result"].home.score, g["result"].away.score = int(float(hs)), int(float(as_))
                g["score"] = (g["result"].home.score, g["result"].away.score)
                self.note_played(g["result"])
            games.append(g)
        if not games or {t for g in games for t in (g["home"], g["away"])} != set(self.teams):
            return None
        return sorted(games, key=lambda g: g["date"])

    # A real game's box score, one cell (schedule tab, box column), like careerStats on the players tab.
    # Away team first, then "|", then home; players split by ";". One player:
    #   1 Tyrese Maxey* 39:34 fg9-19 3p2-9 ft8-9 or1 dr3 a5 s3 b3 to2 pf3 p28 pm+11
    # playerID, his name (just to read it, * = started), minutes, then made-attempted shots and the rest.
    BOX_KEYS = (("fg", "fg", "fga"), ("3p", "tp", "tpa"), ("ft", "ft", "fta"), ("or", "orb"), ("dr", "drb"), ("a", "ast"),
                ("s", "stl"), ("b", "blk"), ("to", "tov"), ("pf", "pf"), ("p", "pts"), ("pm", "pm"))

    def box_cell(self, text, home, away, by_id):
        """{teamID: [(player, Line)]} from a box column cell, or None if it's blank. Players not in the league are skipped."""
        text = (text or "").strip()
        if not text or text.startswith("{"):          # blank, or a save's own box (JSON)
            return None
        out = {}
        for tid, half in zip((away, home), text.split("|")):
            lines = out.setdefault(tid, [])
            for entry in half.split(";"):
                bits = entry.split()
                if not bits or not bits[0].lstrip("-").isdigit():
                    continue
                p = by_id.get(int(bits[0]))
                if p is None:
                    continue
                b = sim.Line()
                b.gs = 1 if any(x.endswith("*") for x in bits[1:]) else 0
                for x in bits[1:]:
                    if ":" in x and x.replace(":", "").isdigit():
                        mm, ss = (x.split(":") + ["0"])[:2]
                        b.sec = int(mm) * 60 + int(ss)
                        continue
                    for key in sorted(self.BOX_KEYS, key=lambda k: -len(k[0])):
                        if x.startswith(key[0]) and x[len(key[0]):].replace("-", "", 1).replace("+", "").isdigit():
                            val = x[len(key[0]):]
                            if len(key) == 3:
                                made, _, att = val.partition("-")
                                setattr(b, key[1], int(made))
                                setattr(b, key[2], int(att or made))
                            else:
                                setattr(b, key[1], int(val.replace("+", "")))
                            break
                lines.append((p, b))
        return out

    def real_result(self, home, away, box):
        """A finished real game as a result the rest of the game reads (box score, stats, awards)."""
        import gm_save
        res = gm_save.SavedGame()
        res.quarter = 4
        for key, tid in (("home", home), ("away", away)):
            side = gm_save.SavedSide()
            lines = box.get(tid, [])
            side.id, side.name = tid, sim.TEAM_NAMES.get(tid, str(tid))
            side.score = sum(b.pts for _, b in lines)
            side.fbp, side.breaks, side.team_fouls = 0, 0, 0
            side.coach = self.league.coaches.get(tid) or sim.Coach({"teamID": tid})
            side.box = {p.id: b for p, b in lines}
            side.roster = [p for p, _ in lines]
            side.starters = [p for p, b in lines if b.gs]
            side.out, side.rested, side.hurt, side.plays, side.inactive = [], [], {}, {}, []
            setattr(res, key, side)
        return res

    def sim_before_start(self):
        """New save: any game before the start date without a real result is simmed (no injuries or wear, the
        sheet's rosters and injuries are already as of the start date)."""
        for g in self.schedule:
            if g["date"] >= SAVE_START:
                break
            if g["score"] is None:
                plans = {self.team: self.plan} if self.team in (g["home"], g["away"]) and self.plan else None
                result = sim.Game(self.league, g["home"], g["away"], plans=plans).play()
                g["score"], g["result"] = (result.home.score, result.away.score), result
                self.note_played(result)

    def make_schedule(self):
        """The full season, laid out day by day the way the NBA does it: every night a slate of games, each team
        on its own rhythm (about 3-4 games a week, some back-to-backs, never three nights in a row), road trips
        that move between nearby cities and home stands, a light opening night, Christmas games and a full last
        day. Who plays whom comes from matchup_counts(); every team gets half its games at home.
        Settings: leagues tab (SCHEDULE); city coordinates: locations tab (latitude, longitude).
        If the schedule tab already has this season's games (the real 2026-27 schedule), those are used instead."""
        season = C.season_of(OPENING_NIGHT)
        real = self.sheet_schedule()
        if real:
            self.schedule = real
            self.cup_from_schedule(season)
            return
        rng = random.Random(OPENING_NIGHT.toordinal())
        S = SCHEDULE
        teams = list(self.teams)
        # every game, home and away alternating within each pairing, then balanced so everyone hosts half
        games = []
        for (a, b), c in self.matchup_counts().items():
            first = rng.random() < 0.5
            for i in range(c):
                games.append([a, b] if (i % 2 == 0) == first else [b, a])
        # NBA Cup: the group games go on Cup nights, two games a team wait for December, and the knockout window
        # stays empty (gm_cup.py). Each Cup game replaces one of the pair's normal meetings.
        plan = self.cup_plan(season, rng)
        fixed, blackout = [], set()
        if plan:
            fixed, held, blackout = plan
            for d_, h_, a_, grp in fixed + [(None, a, b, None) for a, b in held]:
                k = next((i for i, g in enumerate(games) if set(g) == {h_, a_}), None)
                if k is None:      # they weren't meeting: take a game from each side's busiest pairing instead
                    continue
                games.pop(k)
        cup_on = {}
        for d_, h_, a_, grp in fixed:
            cup_on.setdefault(d_, []).append((h_, a_, grp))
        target = GAMES_PER_TEAM // 2
        for _ in range(3):
            for g in games:
                homes = {t: 0 for t in teams}
                for x in games:
                    homes[x[0]] += 1
                if homes[g[0]] > target and homes[g[1]] < target:
                    g.reverse()
        left = {t: 0 for t in teams}
        for h, a in games + [(h_, a_) for d_, h_, a_, grp in fixed]:
            left[h] += 1
            left[a] += 1
        home_left = {t: sum(1 for g in games if g[0] == t) + sum(1 for f in fixed if f[1] == t) for t in teams}
        pending = {}
        for h, a in games:
            pending[(h, a)] = pending.get((h, a), 0) + 1

        days = []
        d = OPENING_NIGHT
        while d <= SEASON_END:
            if (d not in OFF_DAYS and not (ALL_STAR_BREAK[0] <= d <= ALL_STAR_BREAK[1]) and d not in blackout) \
                    or d in cup_on:
                days.append(d)
            d += datetime.timedelta(days=1)
        christmas = datetime.date(OPENING_NIGHT.year, 12, 25)
        city = {t: sim.team_coords(t) for t in teams}

        def miles(a, b):
            if not a or not b:
                return 1500.0
            (la1, lo1), (la2, lo2) = a, b
            x = math.radians(lo2 - lo1) * math.cos(math.radians((la1 + la2) / 2))
            y = math.radians(la2 - la1)
            return 3959 * math.hypot(x, y)

        last = {t: None for t in teams}          # date of his last game
        prev = {t: None for t in teams}          # the one before that (no three nights in a row)
        where = {t: city[t] for t in teams}      # city of his last game
        streak = {t: ("H", 0) for t in teams}    # home stand or road trip so far
        b2b = {t: 0 for t in teams}
        met = {}
        self.schedule = []
        total_left = len(games)
        keep_last = S["last_day_games"] * 2 >= len(teams)    # everyone plays on the last day
        for i, day in enumerate(days):
            days_left = len(days) - i
            yesterday = day - datetime.timedelta(days=1)
            if i == 0:
                want = S["opening_games"]
            elif day == days[-1]:
                want = S["last_day_games"]
            elif day == christmas and S["christmas_games"]:
                want = S["christmas_games"]
            else:
                want = round(total_left / days_left * rng.uniform(0.55, 1.45))
            # how badly each team needs a game today to finish on time
            need = {t: left[t] / days_left for t in teams}
            def ok(t):
                if left[t] == 0:
                    return False
                if left[t] == 1 and keep_last and day != days[-1]:
                    return False                                       # save his last game for the final day
                if last[t] == yesterday:
                    if prev[t] == yesterday - datetime.timedelta(days=1):
                        return False                                   # never three nights in a row
                    if b2b[t] >= S["back_to_backs"] + 3 and need[t] < 0.9:
                        return False
                return True
            free = {t for t in teams if ok(t)}
            cands = []
            for (h, a), c in pending.items():
                if not c or h not in free or a not in free:
                    continue
                score = need[h] + need[a] + rng.random() * 0.35
                # keep home and away games spread out, so nobody ends the season on a ten-game trip
                score += 0.8 * (home_left[h] / left[h] - 0.5) + 0.8 * (0.5 - home_left[a] / left[a])
                for t in (h, a):
                    if last[t] == yesterday:   # back-to-backs: spread through the season, more when behind
                        score -= 0.55 - min(0.5, max(0.0, need[t] - 0.5))
                    elif last[t] and (day - last[t]).days >= 3:
                        score += 0.2 * ((day - last[t]).days - 2)    # rested long enough, get back out there
                # road trips: the away team keeps moving to a nearby city; home stands stay home
                kind, n = streak[a]
                if kind == "A":
                    score += (0.5 * math.exp(-miles(where[a], city[h]) / 700)) if n < S["max_trip"] else -1.5
                kind, n = streak[h]
                if kind == "H":
                    score += 0.12 if n < S["max_trip"] else -1.5
                lm = met.get(frozenset((h, a)))
                if lm and (day - lm).days < S["rematch_days"]:
                    score -= 0.8
                cands.append((score, h, a))
            cands.sort(reverse=True)
            busy = set()
            today = []
            for h, a, grp in cup_on.get(day, ()):      # Cup nights: the group games are already set
                busy |= {h, a}
                today.append((h, a))
            must = {t for t in teams if left[t] >= days_left and t in free}    # out of days: has to play
            for score, h, a in cands:
                if len(today) >= want and not (must & {h, a}):
                    continue
                if h in busy or a in busy or not pending[(h, a)]:
                    continue
                busy |= {h, a}
                today.append((h, a))
                pending[(h, a)] -= 1
            groups_today = {(h, a): grp for h, a, grp in cup_on.get(day, ())}
            for h, a in today:
                for t, kind in ((h, "H"), (a, "A")):
                    if last[t] == yesterday:
                        b2b[t] += 1
                    prev[t], last[t] = last[t], day
                    k, n = streak[t]
                    streak[t] = (kind, n + 1) if k == kind else (kind, 1)
                    where[t] = city[h]
                    left[t] -= 1
                home_left[h] -= 1
                met[frozenset((h, a))] = day
                total_left -= 1
                g_ = dict(date=day, home=h, away=a, score=None, result=None)
                if (h, a) in groups_today:
                    g_["cup"] = groups_today[(h, a)]
                self.schedule.append(g_)
        # anything that didn't fit (rare): the latest day both teams are free without three nights in a row
        one = datetime.timedelta(days=1)
        for (h, a), c in pending.items():
            for _ in range(c):
                played = {g["date"] for g in self.schedule if h in (g["home"], g["away"]) or a in (g["home"], g["away"])}
                def fits(d):
                    if d in played:
                        return False
                    run = [d - 2 * one, d - one, d, d + one, d + 2 * one]
                    return not any(all(x in played or x == d for x in run[k:k + 3]) for k in range(3))
                day = next((d for d in reversed(days) if fits(d)), None) or next(d for d in reversed(days) if d not in played)
                self.schedule.append(dict(date=day, home=h, away=a, score=None, result=None))
        self.schedule.sort(key=lambda g: g["date"])

    def games_on(self, day):
        if self.schedule and day < self.schedule[0]["date"]:      # a past season's calendar
            for past in reversed(self.past_seasons):
                if past["schedule"] and day >= past["schedule"][0]["date"]:
                    return [g for g in past["schedule"] if g["date"] == day]
        out = [g for g in self.schedule if g["date"] == day]
        c = self.__dict__.get("_cup")
        if c:          # the Cup final isn't a regular-season game: it lives in the Cup's own list
            out += [g for g in c.get("games") or () if g["date"] == day]
        return out + self.allstar_games_on(day)

    def new_season(self):
        """Schedule release day: last season (its games, standings and playoffs) goes into past_seasons,
        the new season's calendar comes from the leagues tab, and its schedule is made."""
        season = C.season_of(self.today)
        self.past_seasons.append(dict(season=season - 1, schedule=self.schedule, playoffs=self.playoffs,
                                      seeds=self.playoff_seed, play_in=self.play_in))
        self.archive_season(self.schedule)      # everyone's season goes into his career stats
        self.decay_fame()                       # last year's fame fades (leagues tab fameDecay)
        self.play_in = None
        [league_rules.apply_season(m, season) for m in RULE_MODULES]
        self.playoffs = None
        self.playoff_seed = {}
        self._locked = (None, set())
        self.make_schedule()
        self.ensure_draft_class()
        mine = next((g for g in self.schedule if self.team in (g["home"], g["away"])), None)
        first = f" Your opener: {abbr(mine['away'])} @ {abbr(mine['home'])}, {mine['date'].strftime('%b')} {mine['date'].day}." if mine else ""
        self.notice = (f"The {season}-{str(season + 1)[2:]} schedule is out. Opening night is "
                       f"{OPENING_NIGHT.strftime('%b')} {OPENING_NIGHT.day}.{first}", self.today)

    def record(self):
        if not self.gm_mode() and self.team is not None:      # a G League coach: his league's regular season
            rows = self.other_table(self.user_league(), "reg")
            r = next((r for r in rows if r["team"] == self.team), None)
            return (r["w"], r["l"]) if r else (0, 0)
        w = l = 0
        for g in self.schedule:
            if g["score"] and self.team in (g["home"], g["away"]) and not g.get("playoff"):
                hs, as_ = g["score"]
                mine = hs if g["home"] == self.team else as_
                theirs = as_ if g["home"] == self.team else hs
                w, l = (w + 1, l) if mine > theirs else (w, l + 1)
        return w, l

    def my_game_today(self):
        if self.__dict__.get("national") is not None:          # International: your country's Olympic game
            return self.my_olympic_game()
        return next((g for g in self.calendar_games(self.today) if self.team in (g["home"], g["away"])), None)

    def gm_mode(self):
        """Running an NBA team (vs coaching a G League club or a national team)."""
        return self.team is not None and self.user_league() == sim.top_league()

    def calendar_games(self, day):
        """Games on your calendar: your league's (a G League coach sees the G League, not the NBA)."""
        lid = self.user_league()
        if self.team is None or lid == sim.top_league():
            return self.games_on(day)
        out = []
        for st in [self.__dict__.get("other", {}).get(lid)] + list(self.__dict__.get("other_past", {}).get(lid, [])):
            if st:
                out += [g for g in st["games"] if g["date"] == day]
        return out

    # ----- condition, rest, importance -----
    def condition(self, p):
        return getattr(p, "condition", 100.0)

    def wear(self, p, minutes):
        """Condition lost playing `minutes`: low stamina and age (past 30) wear you down faster."""
        age = max(0, (self.exact_age(p) or 27) - 30)
        loss = minutes * WEAR["per_minute"] * (1.5 - p.s("stamina") / 100) * (1 + 0.03 * age)
        p.condition = max(0.0, self.condition(p) - loss)

    def recover(self):
        """New day: everyone gets some condition back (a bit slower past 30), G League placeholders too."""
        fill = [q for v in (self.__dict__.get("fill") or {}).values() for q in v]
        for p in self.league.players + fill:
            c = self.condition(p)
            if c < 100:
                age = max(0, (self.exact_age(p) or 27) - 30)
                rate = WEAR["recovery"] * max(0.5, 1 - 0.02 * age)
                p.condition = min(100.0, c + (100 - c) * rate)

    def locked_teams(self):
        """Teams with nothing left to play for: playoff spot clinched, or out of it (cached for the day)."""
        if getattr(self, "_locked", (None,))[0] == self.today:
            return self._locked[1]
        locked = set()
        for conf in self.conferences():
            rows = self.standings(conf)
            spots = min(self.conf_spots(conf) + (PLAY_IN // 2 if PLAY_IN else 0), len(rows))
            if spots >= len(rows):
                locked |= {r["team"] for r in rows}
                continue
            best_out = max(r["w"] + r["left"] for r in rows[spots:])   # most wins anyone outside can reach
            last_in = rows[spots - 1]["w"]
            for r in rows:
                if r["w"] > best_out or r["w"] + r["left"] < last_in:
                    locked.add(r["team"])
        self._locked = (self.today, locked)
        return locked

    def importance(self, g, tid):
        """How much this game matters to this team, 0-100."""
        I = IMPORTANCE
        if g.get("playin"):          # one game, and for some the season's on the line
            v = (I["playoffs"] or [80])[0]
            return min(100, v + (I["elimination"] if g["playin"][1] in ("B", "C") else 0))
        if g.get("playoff"):
            sr = g["series"]
            lst = I["playoffs"] or [80]
            v = lst[min(sr["round"], len(lst)) - 1]
            need = sr.get("length", series_length(sr["round"])) // 2 + 1
            if max(sr["wins"].values()) == need - 1:
                v += I["elimination"]
            return min(100, v)
        if (SEASON_END - g["date"]).days > I["race_days"]:
            return I["regular"]
        return I["locked"] if tid in self.locked_teams() else I["race"]

    def rest_line(self, p, coach, imp):
        """Condition below which the coach wants to sit him. Durable, driven players (injuryResistance,
        passion) play through it; fragile and older players get rested sooner; big games, nobody sits."""
        line = WEAR["rest_threshold"]
        line -= 0.25 * (p.s("injuryResistance") - 70) + 0.15 * (p.s("passion") - 70)
        line += 0.5 * max(0, (self.exact_age(p) or 27) - 30)
        line -= 0.5 * (imp - IMPORTANCE["regular"])
        return line

    def ai_rest(self, tid, imp):
        """AI coach: who sits tonight. Only rotation players, at most 2, never in big games."""
        if imp >= IMPORTANCE["no_rest"]:
            return set()
        coach = self.league.coaches.get(tid)
        healthy = sorted((p for p in self.league.team(tid) if not p.injured), key=lambda p: -p.overall)
        spare = len(healthy) - sim.ROSTER["min_dressed"] - 1
        rested = []
        for p in healthy[:9]:
            if len(rested) >= min(2, spare):
                break
            gap = self.rest_line(p, coach, imp) - self.condition(p)
            if random.random() < 1 / (1 + math.exp(-gap / 2.5)):
                rested.append(p)
        return {p.id for p in rested}

    def season_load(self, day):
        """Injury risk multiplier for the time of year: 1.0 on opening night up to 1 + INJURY_LOAD at season's end."""
        span = max(1, (SEASON_END - OPENING_NIGHT).days)
        frac = min(1.0, max(0.0, (day - OPENING_NIGHT).days / span))
        return 1 + sim.INJURY_LOAD * frac

    def off_court_day(self):
        """Not every absence comes from a game: illness, a tweak in practice, personal reasons. During the
        season every rostered player has a small chance each day of missing a few days."""
        if not (OPENING_NIGHT <= self.today <= SEASON_END + datetime.timedelta(days=75)):
            return
        rng = random.Random(f"offcourt-{self.today.isoformat()}")
        load = self.season_load(self.today)
        for tid in self.teams:
            if self.today > SEASON_END and self.season_phase(tid) == "offSeason":
                continue          # season's over for them (missed the playoffs or knocked out): no more absences
            for p in self.league.team(tid):
                if p.injured or rng.random() >= OFF_COURT["rate"] * load:
                    continue
                lo, hi = sim.pick(rng, OFF_COURT["days"], [w for w, _, _ in OFF_COURT["days"]])[1:]
                self.hurt(p, rng.randint(lo, hi), self.today)

    def youth_bonus(self, g):
        """Young guys on rebuilding / selling AI teams: a small boost when their coach sets the lineup."""
        Y = YOUTH_MINUTES
        out = {}
        if g.get("playoff") or g.get("playin"):
            return out
        for tid in (g["home"], g["away"]):
            if tid == self.team or (self.__dict__.get("directions") or {}).get(tid) not in Y["directions"]:
                continue
            for p in self.league.team(tid):
                age = self.exact_age(p)
                if age is None:
                    continue
                k = min(1.0, max(0.0, (Y["none_age"] - age) / (Y["none_age"] - Y["full_age"])))
                if k > 0:
                    out[p.id] = Y["bonus"] * k
        return out

    def play(self, g):
        if g.get("allstar"):
            return self.play_allstar(g)
        if g.get("stage"):                     # an Olympic game
            return self.play_olympic(g)
        if g.get("league") not in (None, sim.top_league()):          # a G League game (you coach in the G League)
            return self.play_other(g)
        sim.SEASON_LOAD = self.season_load(g["date"])
        sim.YOUTH_BONUS = self.youth_bonus(g)
        plans = {self.team: self.plan} if self.team in (g["home"], g["away"]) else None
        imp = {tid: self.cup_importance(g, self.importance(g, tid)) for tid in (g["home"], g["away"])}
        rest = set()
        for tid in (g["home"], g["away"]):
            if tid == self.team:
                rest |= {pid for pid in (self.plan or {}).get("rest", []) if not self.player_by_id(pid).injured}
            else:
                rest |= self.ai_rest(tid, imp[tid])
            # two-way players: none in the playoffs or play-in, and only TWO_WAY_GAMES in the regular season
            # Unless he's one of the team's 10 best healthy guys, a two-way is in the G League while the team
            # has 13 healthy standard players (your own: whoever your plan has in the rotation).
            post = g.get("playoff") or g.get("playin")
            down = {p.id for p in self.league.team(tid) if p.__dict__.get("assigned") and not C.contract(p).two_way}
            rest |= down                # on assignment in the G League
            team = [p for p in self.league.team(tid) if not p.injured and p.id not in down]
            standard = sum(not C.contract(p).two_way for p in team)
            top = {p.id for p in sorted(team, key=lambda p: -p.overall)[:10]}
            if tid == self.team and self.plan:
                top |= set(self.plan.get("starters", [])) | set(self.plan.get("bench", [])[:5])
            two = set()
            for p in team:
                if not C.contract(p).two_way:
                    continue
                if tid == self.team:        # yours: up unless you sent him down (and never past his limit or in the playoffs)
                    if post or self.two_way_games(p) >= TWO_WAY_GAMES or p.__dict__.get("assigned"):
                        rest.add(p.id)
                        two.add(p.id)
                    continue
                # AI: up unless his team's last check sent him down (gm_assign ai_two_ways)
                sent_down = p.__dict__.get("assigned") or p.__dict__.get("tw_down")
                if post or self.two_way_games(p) >= TWO_WAY_GAMES or (standard >= TWO_WAY_UP_BELOW and sent_down):
                    rest.add(p.id)
                    two.add(p.id)
            out = self.suspended_ids(tid)          # suspended: he sits, however short they are
            rest |= out
            healthy = [p for p in self.league.team(tid) if not p.injured and p.id not in out]
            mine = sorted((p.id for p in healthy if p.id in rest), key=lambda i: i not in two)   # two-ways sit last
            while mine and len(healthy) - len(mine) < sim.ROSTER["min_dressed"]:
                rest.discard(mine.pop())      # not enough bodies: he plays
        g["importance"] = imp
        # a team down to fewer than 8 healthy: the guys closest to coming back play through it
        forced = []
        for tid in (g["home"], g["away"]):
            team = self.league.team(tid)
            healthy = sum(not p.injured for p in team)
            hurt = sorted((p for p in team if p.injured),
                          key=lambda p: self.out.get(p.id) or datetime.date.max)
            for p in hurt[:max(0, sim.ROSTER["min_dressed"] - healthy)]:
                p.injured = False
                forced.append(p)
        if self.engine_league() == sim.top_league():
            result = sim.Game(self.league, g["home"], g["away"], plans=plans, rest=rest, importance=imp,
                              edge=0.0 if g.get("neutral") else None).play()
        else:       # you're not in the NBA: its games are quick box score sims (only your league gets the full engine)
            profiles = self.quick_profiles(sim.top_league())
            lg = sum(q.pf for q in profiles.values()) / max(1, sum(q.n for q in profiles.values()))
            result = Q.play(self.league, g["home"], g["away"], profiles, rest=rest, lg_pts=lg)

        if self.team in (g["home"], g["away"]) and self.plan:
            self.plan["rest"] = []      # rest is one game at a time
        regular = not (g.get("playoff") or g.get("playin") or g.get("cup") == "F")
        for side in (result.home, result.away):
            for p in side.roster:
                self.wear(p, side.box[p.id].sec / 60)
                if regular and C.contract(p).two_way:      # active (dressed) counts, played or not
                    if self.count_two_way_game(p) == TWO_WAY_GAMES:
                        self.two_way_limit_reached(p, side.id)
        for p in forced:
            p.injured = True
        g["score"] = (result.home.score, result.away.score)
        g["result"] = result
        for tid in (g["home"], g["away"]):
            self.serve_suspensions(tid)
        self.note_dressed(g["date"], result)     # two-ways up tonight aren't in the G League game
        self.note_played(result)        # everyone who got in has now played in the NBA (no more scouting range)
        self.scout_watch(sim.top_league(), result)
        for side in (result.home, result.away):
            for pid, days in side.hurt.items():
                self.hurt(self.player_by_id(pid), days, g["date"])
        if g.get("playin"):
            self.play_in_game_done(g)
        elif g.get("playoff"):
            self.playoff_game_done(g)

    def continue_day(self):
        """Game day: open your game first. Otherwise play the rest of today's games and move to tomorrow."""
        self.season_marks_day()
        if self.callup_waiting():            # International: Olympic call-up day, name your team and staff
            self.open_callup()
            return
        if self.gl_draft_waiting():          # the G League Draft: you're on the clock
            self.open_draft()
            self.dr_league = self.gl_live["lid"]
            return
        mine = self.my_game_today()
        if mine and mine["score"] is None:
            self.open_game(mine)
            return
        if self.my_sheet() is not None:      # an offer sheet on your player: the day waits for your answer
            self.open_offer_sheet()
            return
        if self.summer_needs_review():       # Summer League starts today: look over your roster first
            if not self.gm_mode():
                (self.summer() or self.build_summer())["reviewed"] = True
            else:
                self.open_summer()
                return
        if self.draft_night_today():
            if self.gm_mode():
                self.open_draft_room()
                return
            self.start_draft()                # a G League coach: the draft happens without you
            self.sim_draft(to_end=True)
            if self.tonight() == 2:
                self.finish_draft()
        for g in self.games_on(self.today):
            if g["score"] is None:
                self.play(g)
        self.cup_day()              # NBA Cup: knockouts once the groups are done, and so on
        self.allstar_day()          # All-Stars named (the awards tab's ALLSTAR voteDate)
        self.other_leagues_day()    # the G League (and any other league): its games, opener, playoffs
        # deadline day: if you didn't make your cuts, your GM makes them before the day ends
        self.option_day()
        self.qo_day()               # June 29: qualifying offers (restricted free agents)
        if cut_day(self.today) and self.over_limit(self.team):
            cut = self.trim_roster(self.team)
            self.notice = (f"Your GM made the cuts: {', '.join(p.name for p in cut)}", self.today + datetime.timedelta(days=1))
        if cut_day(self.today):
            self.end_of_camp()
        self.rights_day()           # July 1: AI teams decide on their picks; training camp: your GM decides on yours
        # free agents sign with AI teams at the end of the day (you get first crack each day)
        signed = FA.ai_day(self)
        self.ten_day_day()          # 10-day contracts: ones that are up, and AI teams' new ones
        self.sheet_day()            # your offer sheets: the other team decides after 2 days
        if signed:
            more = f" +{len(signed) - 3} more" if len(signed) > 3 else ""
            self.notice = ("Signings: " + ", ".join(signed[:3]) + more, self.today + datetime.timedelta(days=1))
        traded = AT.day(self)
        self.offer_day()            # maybe a team calls you with a trade offer
        if traded:
            self.notice = ("Trade: " + traded[0] + (f" (+{len(traded) - 1} more, see News)" if len(traded) > 1 else ""),
                           self.today + datetime.timedelta(days=1))
        tomorrow = self.today + datetime.timedelta(days=1)
        quiet = not (self.notice and self.notice[1] == tomorrow)
        self.summer_day()           # Summer League games (July)
        self.olympics_day()         # Olympic years: rosters July 1, then the tournament
        self.scouting_day()         # your staff learns about your guys who've never played in the NBA
        self.coaching_day()         # coaches: opening night expectations, mid-season firings, hires
        extended = self.extension_day()      # extension check-ins and signing days (your reminders too)
        if extended and quiet and not (self.notice and self.notice[1] == tomorrow):
            more = f" +{len(extended) - 2} more" if len(extended) > 2 else ""
            self.notice = ("Extensions: " + ", ".join(extended[:2]) + more, tomorrow)
        new_year =C.season_of(self.today + datetime.timedelta(days=1)) != C.season_of(self.today)
        self.today += datetime.timedelta(days=1)
        self.month = (self.today.year, self.today.month)
        if self.today.month == 1 and self.today.day == 1 and self.__dict__.get("pos_year") != self.today.year:
            DR.refresh_positions(self.league)     # a new year: positions follow how players have changed
            self.pos_year = self.today.year
        if new_year:   # July 1: new cap numbers, expiring contracts are up, free agency opens
            N.set_season(C.season_of(self.today))
            self.used_mle = False
            self.mle_used = set()
            self.add_experience()        # a year in the league for everyone who played last season
            self.coach_offseason()       # new assistants join the coaching pool, old coaches retire
            gone = self.expire_contracts()
            FA.renounce_unwanted(self)
            self.shift_contract_years()  # year1 is this season again (salary columns slide over one)
            if gone:
                mine = [p.name for p in gone if p.id in self.prev_roster]
                done = f" {', '.join(p.name for p in self.retired_today)} retired." if self.retired_today else ""
                self.notice = (f"Free agency is open: {len(gone)} contracts expired" + (f", including yours: {', '.join(mine)}" if mine else "")
                               + "." + done + " Deals agreed before July 6 become official then.", self.today)
        if self.today == T.TRADE_DEADLINE - datetime.timedelta(days=DIRECTION["check_days"]):
            self.midseason_directions()
        self.jersey_day()                # jersey retirement ceremonies (gm_jerseys)
        self.declare_day()               # early entry day: outside players decide on the draft
        self.mock_day()                  # the media's mock drafts (media tab)
        self.recruit_day()               # Nov 1: the next class of high school recruits (gm_recruits)
        self.recruiting_day()            # offers and commitments (weekly when you run a college, else signing day)
        self.scout_week()                # watched recruits get scouted weekly (gm_scouting)
        self.portal_day()                # the transfer portal: Apr 7 - Jun 1 (gm_portal)
        if self.today == DR.lottery_day(self.draft_year()) and self.draft_year() not in self.lotteries \
                and self.today > SAVE_START:
            self.run_lottery()
        if self.today == SEASON_END + datetime.timedelta(days=1):
            self.give_awards()           # the regular season's done: the awards tab is voted
        if self.playoffs is None and self.today > SEASON_END and PLAY_IN and self.play_in is None:
            self.start_play_in()
        elif self.playoffs is None and self.today > SEASON_END and (not self.play_in or self.play_in_done()):
            self.start_playoffs()
            for t in self.teams:      # lottery teams: season over, time to decide
                if t not in self.playoff_seed:
                    self.set_direction(t, "Season review")
                    self.coach_review(t, "lottery")
        release = league_rules.release_day(C.season_of(self.today)) or datetime.date(C.season_of(self.today), 8, 12)
        if self.today == release and self.today > SAVE_START:
            self.new_season()
        if cut_day(self.today):
            cuts = []
            for tid in self.teams:
                if tid != self.team:
                    cuts += [f"{abbr(tid)} {p.name}" for p in self.trim_roster(tid)]
            if cuts:
                self.notice = ("Cut day: " + ", ".join(cuts), self.today)
        if (cut_day(self.today) or not self.big_rosters()) and self.playoffs is None and self.today <= SEASON_END:
            for tid in self.teams:      # under 14 standard: the best guys who'll take the minimum sign
                filled = self.fill_minimum(tid)
                if filled and tid == self.team:
                    self.notice = (f"Roster under {STANDARD_MIN}: the league signed " + ", ".join(p.name for p in filled)
                                   + " to minimum deals", self.today)
        self.heal()
        self.club_rosters_day()     # G League rosters: deals running out, camp, refills
        self.assignments_day()      # G League assignments: still valid, two-ways down, AI teams' moves
        self.open_pick_years()      # after the draft, the next year's picks open (PICK_YEARS out)
        self.off_court_day()        # illness, practice tweaks, personal reasons
        self.recover()
        # retirement: a few days after the Finals, and Oct 1 for anyone still unsigned
        msg = None
        if (self.today.month, self.today.day) == R_PRESEASON and self.today > SAVE_START:
            self.take_qos()          # training camp: unsigned restricted free agents sign their qualifying offers
        if self.playoffs and self.playoffs.get("retire_day") == self.today:
            msg = R.season_end(self)
        elif (self.today.month, self.today.day) == R_PRESEASON and self.today > SAVE_START:
            msg = R.preseason(self)
        if msg:
            self.notice = (msg, self.today)
        self.develop()

    def develop(self):
        """A day of player development, then re-rate everyone so the sim uses the new ratings."""
        if self.__dict__.get("national") is not None:
            # International: nobody develops day to day; every league catches up in big steps (its season's end,
            # July 1, Oct 1), like the leagues you don't run in a club save
            self.dev_split(None, None, None, None)
            self.dev.date = self.today
            self._rerate_days = getattr(self, "_rerate_days", 0) + 1
            if self._rerate_days >= RERATE_DAYS:
                self.league.refresh()
                self._rerate_days = 0
            return
        mpg, shots, shots_pg = {}, {}, {}
        lg_pts = lg_tsa = 0.0
        for tid in self.teams:
            totals, games, _, _ = self.season_totals(tid)
            if games:   # once the team has played, guys who never got in (inactive, hurt) count as 0 minutes
                for p in self.league.team(tid):
                    mpg[p.id] = 0.0
            for pid, t in totals.items():
                mpg[pid] = t["sec"] / 60 / games if games else None
                tsa = t["fga"] + 0.44 * t["fta"]
                shots[pid] = (t["pts"], tsa)
                if t["gp"]:
                    shots_pg[pid] = (t["fga"] + 0.44 * t["fta"]) / t["gp"]
                lg_pts += t["pts"]
                lg_tsa += tsa
        lg_ts = lg_pts / (2 * lg_tsa) if lg_tsa else None

        def shooting(p):
            pts, tsa = shots.get(p.id, (0, 0))
            if not tsa or lg_ts is None:
                return None
            return pts / (2 * tsa) - lg_ts, tsa

        self.prev_roster = {p.id for p in self.league.team(self.team)}
        mentoring = {tid: self.team_mentoring(tid) for tid in self.teams}
        for p in self.league.players:
            p.unsigned = C.is_free_agent(p, self.teams) or bool(p.info.get("retired"))   # not playing: no development
            # young players grow faster with good veterans around them, and with a coach who develops players
            age = self.exact_age(p)
            p.mentor_boost = 1.0 if p.unsigned else (V.mentor_boost(age, mentoring.get(p.team, 0.0))
                                                     * self.coach_dev_mult(p.team, age))
            p.coach_skill = None if p.unsigned else self.coach_skill_mults(p.team)   # his staff's specialties
        reps = self.season_reps()
        for lid in self.other_leagues():          # G League reps for whoever has none in the NBA
            for pid, r in self.league_minutes(lid)[1].items():
                reps.setdefault(pid, r)
        lower = self.lower_stats()
        off = {tid: self.season_phase(tid) == "offSeason" for tid in self.teams}
        # unsigned picks and stashed players follow the calendar of the team holding their rights
        # every day only for players in your league; everyone else catches up in a few big steps (the end of his
        # league's season, July 1, Oct 1) or the day he joins your league (gm_gleague.dev_catch_up)
        fluid = self.dev_split(mpg, shooting, reps, off)
        self.dev.date = self.today
        def off_of(p):
            if p.team in C.OTHER_CLUBS:          # G League players (your league): their own calendar
                return self.dev_off(p, self.today)
            return off.get(p.team if p.team in off else self.rights_team(p), True)

        self.dev.day(fluid, self.exact_age, lambda p: mpg.get(p.id), shooting, lambda p: shots_pg.get(p.id),
                     lambda p: reps.get(p.id), off_of, lower_of=lambda p: lower.get(p.id))
        # re-rating everyone is slow and daily changes are tiny: once a week (an injury re-rates its player
        # right away, new players are rated when they arrive)
        self._rerate_days = getattr(self, "_rerate_days", 0) + 1
        if self._rerate_days >= RERATE_DAYS:
            self.league.refresh()
            self._rerate_days = 0

    def season_reps(self, games=None):
        """What each player has done per game this season (regular season and playoffs), for development:
        player id -> {rep: per game}. Players with fewer than a handful of games get None (no read yet).
        games: another league's games instead of the NBA schedule."""
        tot, gp = {}, {}
        for g in (self.schedule if games is None else games):
            res = g.get("result")
            if not res:
                continue
            for side in (res.home, res.away):
                for pid, b in side.box.items():
                    if b.sec <= 0:
                        continue
                    gp[pid] = gp.get(pid, 0) + 1
                    t = tot.setdefault(pid, {})
                    for k, v in getattr(b, "reps", {}).items():
                        t[k] = t.get(k, 0) + v
                    t["fta"] = t.get("fta", 0) + b.fta
                    t["blk"] = t.get("blk", 0) + b.blk          # defense and the glass: doing it every night builds it
                    t["stl"] = t.get("stl", 0) + b.stl
                    t["reb"] = t.get("reb", 0) + b.orb + b.drb
        return {pid: {k: v / gp[pid] for k, v in t.items()} for pid, t in tot.items() if gp[pid] >= D.REP["min_games"]}

    def season_phase(self, tid):
        """"onSeason" or "offSeason" for this team today, from its league's calendar (LEAGUE_CALENDAR)
        and whether its season is still going (playoffs)."""
        league = int(float(sim.TEAMS.get(tid, {}).get("leagueID") or sim.top_league()))
        cal = LEAGUE_CALENDAR.get(league) or LEAGUE_CALENDAR.get(sim.top_league()) or next(iter(LEAGUE_CALENDAR.values()))
        md = (self.today.month, self.today.day)
        # the season runs across the new year: opening night in the fall to the end of the regular season in spring
        if cal["regular_end"] < md < cal["opening"]:
            # between the end of the regular season and next opening night: still playing only if alive in the playoffs
            if self.playoffs is None or self.playoffs.get("champion") is not None:
                return "offSeason"
            if tid not in self.playoff_seed:
                return "offSeason"
            out = any(sr["winner"] is not None and sr["winner"] != tid
                      for rnd in self.playoffs["rounds"] for sr in rnd if tid in (sr["high"], sr["low"]))
            return "offSeason" if out else "onSeason"
        return "onSeason"

    # ----- playoffs -----
    def start_playoffs(self):
        """Seed each conference by its final standings and schedule game 1s. Bracket order keeps the top two
        seeds apart (1 v 4, 2 v 3; with 8: 1 v 8, 4 v 5, 3 v 6, 2 v 7). Conference champions meet in the Finals.
        Without conferences it's one bracket for the whole league."""
        seeds = {conf: [r["team"] for r in self.standings(conf)][:self.conf_spots(conf)] for conf in self.conferences()}
        for conf, pi in (self.play_in or {}).items():     # the last two seeds come from the play-in
            seeds[conf] = seeds[conf][:self.conf_spots(conf) - 2] + [pi["seed7"], pi["seed8"]]
        self.playoff_seed = {t: i + 1 for lst in seeds.values() for i, t in enumerate(lst)}
        first = []
        for conf, lst in seeds.items():
            order = [lst[k - 1] for k in bracket_order(len(lst) - len(lst) % 2)]
            first += [self.new_series(order[i], order[i + 1], 1, conf) for i in range(0, len(order), 2)]
        self.playoffs = dict(seeds=seeds, rounds=[first], champion=None, conf_champs={})
        for sr in first:
            self.schedule_series(sr, PLAYOFFS_START)
        self.notice = ("Regular season over. Playoffs start " + PLAYOFFS_START.strftime("%b") + f" {PLAYOFFS_START.day}: "
                       + ", ".join(f"({self.playoff_seed[sr['high']]}) {abbr(sr['high'])} vs ({self.playoff_seed[sr['low']]}) "
                                   f"{abbr(sr['low'])}" for sr in first), self.today)

    # ----- play-in -----
    def play_in_days(self, ci):
        """(first games for conference number ci, last game): Tuesday/Wednesday after the season, then Friday."""
        return SEASON_END + datetime.timedelta(days=2 + ci), SEASON_END + datetime.timedelta(days=5)

    def play_in_game(self, conf, kind, home, away, day):
        g = dict(date=day, home=home, away=away, score=None, result=None, playoff=True, playin=(conf, kind))
        self.schedule.append(g)
        self.play_in[conf]["games"][kind] = g
        return g

    def start_play_in(self):
        """Regular season over: seeds 7-10 in each conference go to the play-in."""
        self.play_in = {}
        lines = []
        for ci, conf in enumerate(self.conferences()):
            rows = [r["team"] for r in self.standings(conf)]
            direct = self.conf_spots(conf) - 2
            group = rows[direct:direct + PLAY_IN]
            if direct < 0 or len(group) < 4:
                continue
            first, _ = self.play_in_days(ci)
            self.play_in[conf] = dict(seeds=group, games={}, seed7=None, seed8=None, out=[])
            s7, s8, s9, s10 = group
            self.play_in_game(conf, "A", s7, s8, first)
            self.play_in_game(conf, "B", s9, s10, first)
            lines.append(f"{abbr(s7)}-{abbr(s8)}, {abbr(s9)}-{abbr(s10)}")
        if not self.play_in:
            self.play_in = None
            self.start_playoffs()
            return
        start, end = self.play_in_days(0)
        self.notice = (f"Regular season over. Play-In ({start.strftime('%b')} {start.day}-{end.day}): " + "; ".join(lines)
                       + f". Playoffs start {PLAYOFFS_START.strftime('%b')} {PLAYOFFS_START.day}.", self.today)

    def play_in_game_done(self, g):
        conf, kind = g["playin"]
        pi = self.play_in[conf]
        hs, as_ = g["score"]
        win, lose = (g["home"], g["away"]) if hs > as_ else (g["away"], g["home"])
        name = lambda t: f"{sim.TEAM_NAMES[t]} {sim.TEAMS.get(t, {}).get('teamName', '')}".strip()
        if kind == "A":
            pi["seed7"] = win
            msg = f"Play-In: {abbr(win)} beat {abbr(lose)} and are the {self.conf_name(conf)}'s 7 seed"
        elif kind == "B":
            pi["out"].append(lose)
            msg = f"Play-In: {abbr(win)} eliminate {abbr(lose)}"
        else:
            pi["seed8"] = win
            pi["out"].append(lose)
            msg = f"Play-In: {abbr(win)} beat {abbr(lose)} for the {self.conf_name(conf)}'s 8 seed"
        self.transactions.append((g["date"], msg, "other"))
        if self.team in (win, lose):
            self.notice = (msg + ".", g["date"])
        games = pi["games"]
        if kind in ("A", "B") and "C" not in games and games.get("A", {}).get("score") and games.get("B", {}).get("score"):
            a, b = games["A"], games["B"]
            loser_a = a["away"] if a["score"][0] > a["score"][1] else a["home"]
            winner_b = b["home"] if b["score"][0] > b["score"][1] else b["away"]
            self.play_in_game(conf, "C", loser_a, winner_b, self.play_in_days(0)[1])

    def draw_play_in_list(self, s, conf, x, y):
        """The play-in games for a conference: played ones with scores, the rest as matchups."""
        pi = (self.play_in or {}).get(conf)
        if pi:
            seeds = pi["seeds"]
        else:
            rows = [r["team"] for r in self.standings(conf)]
            d = self.conf_spots(conf) - 2
            seeds = rows[d:d + PLAY_IN]
        if len(seeds) < 4:
            return
        n7 = self.conf_spots(conf) - 1
        text(s, "PLAY-IN", x, y, 13, SOFT, bold=True)
        y += 22
        games = (pi or {}).get("games", {})
        rows = [("A", seeds[0], seeds[1], f"winner is the {n7} seed"), ("B", seeds[2], seeds[3], "loser is out")]
        if "C" in games:
            rows.append(("C", games["C"]["home"], games["C"]["away"], f"winner is the {n7 + 1} seed"))
        else:
            rows.append(("C", None, None, f"loser of the first game vs winner of the second, for the {n7 + 1} seed"))
        for kind, home, away, what in rows:
            g = games.get(kind)
            if home is None:
                line = what[0].upper() + what[1:]
            elif g and g["score"]:
                hs, as_ = g["score"]
                line = f"{abbr(home)} {hs}, {abbr(away)} {as_}  ({what})"
            else:
                line = f"{abbr(away)} @ {abbr(home)}  ({what})"
            text(s, line, x, y, 15, TEXT, bold=self.team in (home, away), h=22)
            y += 24

    def play_in_done(self):
        return all(pi["seed7"] and pi["seed8"] for pi in self.play_in.values())

    def new_series(self, high, low, rnd, conf=None):
        return dict(high=high, low=low, round=rnd, conf=conf, length=series_length(rnd),
                    wins={high: 0, low: 0}, games=[], winner=None)

    def finals_order(self, t):
        """Finals home court (FINALS_HOME): "record" = better regular-season record, then point differential;
        a conference's name = that conference's champion always hosts."""
        conf = self.conference(t)
        if FINALS_HOME.lower() != "record":
            named = conf is not None and FINALS_HOME.lower() in (self.conf_name(conf).lower(), self.conf_name(conf, True).lower())
            first = 0 if named else 1
        else:
            first = 0
        r = next(x for x in self.standings() if x["team"] == t)
        return (first, -r["pct"], -(r["pf"] - r["pa"]))

    def conference(self, t):
        """The team's conference id (from its division, or the teams tab's conferenceID), or None."""
        return sim.team_conference(t)

    def conferences(self):
        """Every conference in the league in the conferences tab's order. [None] means no conferences:
        one table, one bracket."""
        confs = {self.conference(t) for t in self.teams}
        if None in confs or len(confs) < 2:
            return [None]
        def order(c):
            try:
                return float(sim.CONFERENCES[c].get("order") or c)
            except ValueError:
                return c
        return sorted(confs, key=order)

    def conf_name(self, conf, full=False):
        """"East" or "Eastern Conference" (conferences tab: name, fullName)."""
        if conf is None:
            return "League"
        row = sim.CONFERENCES.get(conf, {})
        short = (row.get("name") or "").strip() or f"Conference {conf}"
        return ((row.get("fullName") or "").strip() or short) if full else short

    def conf_spots(self, conf):
        """Playoff teams from this conference: the conferences tab's playoffTeams, or the league's."""
        v = sim._int_or_none(sim.CONFERENCES.get(conf, {}).get("playoffTeams")) if conf is not None else None
        return v or PLAYOFF_SPOTS

    def schedule_series(self, sr, day):
        """Start a series: the games it has to go (a sweep is the shortest it can be) go on the schedule."""
        sr["start"] = day
        self.add_series_games(sr)

    def add_series_games(self, sr):
        """Make sure every game that has to be played is on the schedule: in a best of 7, 1-1 needs at least
        5 games, 2-2 needs 6, 3-3 needs 7. Each game number has its own date and home court (HOME_PATTERN_TEXT)."""
        length = sr.get("length", series_length(sr["round"]))
        need = length // 2 + 1
        pattern = home_pattern(length)
        played = sum(1 for x in sr["games"] if x["score"] is not None)
        lead = max(sr["wins"].values())
        while len(sr["games"]) < played + need - lead:
            n = len(sr["games"])
            high_home = pattern[n]
            g = dict(date=sr["start"] + datetime.timedelta(days=n * SERIES_GAP),
                     home=sr["high"] if high_home else sr["low"], away=sr["low"] if high_home else sr["high"],
                     score=None, result=None, playoff=True, series=sr, number=n + 1)
            sr["games"].append(g)
            self.schedule.append(g)

    def playoff_game_done(self, g):
        sr = g["series"]
        hs, as_ = g["score"]
        winner = g["home"] if hs > as_ else g["away"]
        sr["wins"][winner] += 1
        need = sr.get("length", series_length(sr["round"])) // 2 + 1
        if sr["wins"][winner] < need:
            self.add_series_games(sr)     # e.g. 1-1: game 5 is now certain, so it goes on the calendar
            return
        sr["winner"] = winner
        loser = sr["low"] if winner == sr["high"] else sr["high"]
        self.set_direction(loser, "Season review")      # knocked out: season over
        self.coach_review(loser, sr["round"])
        rounds = self.playoffs["rounds"]
        current = rounds[-1]
        if not all(x["winner"] for x in current):
            return
        last_day = max(x["games"][-1]["date"] for x in current)
        champs = self.playoffs.setdefault("conf_champs", {})
        # winners by conference, in bracket order
        by_conf = {}
        for x in current:
            by_conf.setdefault(x["conf"], []).append(x["winner"])
        is_finals = current[0]["conf"] is None and (len(self.conferences()) > 1 or len(current) == 1)
        if is_finals and len(current) == 1:
            self.playoffs["champion"] = winner
            self.playoffs["finals_day"] = g["date"]
            self.set_direction(winner, "Season review")
            self.coach_review(winner, "champion")
            self.playoffs["retire_day"] = g["date"] + datetime.timedelta(days=R_DAYS_AFTER_FINALS)
            self.crown(winner, loser, sr)
            self.notice = (f"The {sim.TEAM_NAMES[winner]} {sim.TEAMS.get(winner, {}).get('teamName', '')} are "
                           f"{C.season_of(g['date']) + 1} champions! ({sr['wins'][winner]}-{sr['wins'][loser]} over {abbr(loser)})",
                           g["date"] + datetime.timedelta(days=1))
            return
        # next round inside each conference: reseeded (best left plays worst left) or a fixed bracket (neighbors meet)
        nxt = []
        for conf, ws in by_conf.items():
            if len(ws) == 1:
                if conf not in champs and len(self.conferences()) > 1:      # a conference final: its MVP
                    x = next((x for x in current if x["winner"] == ws[0] and x["conf"] == conf), None)
                    if x is not None:
                        self.series_award(x, ws[0], f"{self.conf_name(conf)[:1].upper()}CFMVP", f"{self.conf_name(conf)} Finals MVP")
                champs[conf] = ws[0]
                continue
            if RESEED:
                ws = sorted(ws, key=self.playoff_seed.get)
                pairs = [(ws[i], ws[-1 - i]) for i in range(len(ws) // 2)]
            else:
                pairs = [(ws[i], ws[i + 1]) for i in range(0, len(ws) - 1, 2)]
            for a, b in pairs:
                hi, lo = sorted((a, b), key=self.playoff_seed.get)
                nxt.append(self.new_series(hi, lo, len(rounds) + 1, conf))
        confs = self.conferences()
        if not nxt and len(confs) > 1 and len(champs) == len(confs):
            # every conference has its champion: the Finals
            order = sorted(champs.values(), key=self.finals_order)
            nxt = [self.new_series(order[0], order[-1], len(rounds) + 1, None)]
        if not nxt and len(confs) == 1:
            # one bracket for the league: its last winner is the champion
            self.playoffs["champion"] = winner
            self.playoffs["finals_day"] = g["date"]
            self.set_direction(winner, "Season review")
            self.coach_review(winner, "champion")
            self.playoffs["retire_day"] = g["date"] + datetime.timedelta(days=R_DAYS_AFTER_FINALS)
            self.crown(winner, loser, sr)
            self.notice = (f"The {sim.TEAM_NAMES[winner]} {sim.TEAMS.get(winner, {}).get('teamName', '')} are "
                           f"{C.season_of(g['date']) + 1} champions! ({sr['wins'][winner]}-{sr['wins'][loser]} over {abbr(loser)})",
                           g["date"] + datetime.timedelta(days=1))
            return
        rounds.append(nxt)
        for x in nxt:
            self.schedule_series(x, last_day + datetime.timedelta(days=ROUND_GAP))

    # ----- the big playoff awards: champions, Finals MVP, conference finals MVPs -----
    @staticmethod
    def game_score(ln):
        return (ln.pts + 0.4 * ln.fg - 0.7 * ln.fga - 0.4 * (ln.fta - ln.ft) + 0.7 * ln.orb + 0.3 * ln.drb
                + ln.stl + 0.7 * ln.ast + 0.7 * ln.blk - 0.4 * ln.pf - ln.tov)

    def series_best(self, games, team):
        """The team's best player over these games (total game score), or None."""
        best = {}
        for g in games:
            res = g.get("result")
            if not res or team not in (g["home"], g["away"]):
                continue
            side = res.home if g["home"] == team else res.away
            for pid, ln in getattr(side, "box", {}).items():
                best[pid] = best.get(pid, 0.0) + self.game_score(ln)
        for pid in sorted(best, key=best.get, reverse=True):
            try:
                return self.player_by_id(pid)
            except KeyError:
                continue
        return None

    def series_award(self, sr, team, aid, name, season=None, games=None):
        """A series MVP (Finals, conference finals): the winner's best player in it. On his awards and the news."""
        season = season or CA.season_label(self.schedule_season(self.schedule))
        p = self.series_best(games if games is not None else sr["games"], team)
        if p is None:
            return None
        p.__dict__.setdefault("awards", []).append((season, aid, name))
        self.add_fame(p, aid, sim.team_league(team) or sim.top_league(), team)
        self.__dict__.setdefault("awards_history", {}).setdefault(season, {})[aid] = [(p.id, p.name, 0.0)]
        self.transactions.append((self.today, f"{season} {name}: {p.name} ({abbr(team)})", "award"))
        return p

    def crown(self, winner, loser, sr):
        """The champions: everyone on the roster gets a ring (on his awards), and the Finals MVP."""
        season = CA.season_label(self.schedule_season(self.schedule))
        name = f"{self.league_name(sim.top_league())} Champion"
        for p in self.league.team(winner):
            p.__dict__.setdefault("awards", []).append((season, "CHAMP", name))
        lid = sim.top_league()
        for t in (winner, loser):                     # making the Finals: both rosters get famous, the champs more
            self.team_fame(t, "FINALIST", lid, sr["games"])
        self.team_fame(winner, "CHAMP", lid, sr["games"])
        self.series_award(sr, winner, "FMVP", "Finals MVP", season)

    def series_text(self, sr):
        a, b = sr["high"], sr["low"]
        wa, wb = sr["wins"][a], sr["wins"][b]
        if sr["winner"]:
            w = sr["winner"]
            return f"{abbr(w)} wins {max(wa, wb)}-{min(wa, wb)}"
        if wa == wb:
            return f"Tied {wa}-{wb}" if wa else "Game 1 next"
        lead = a if wa > wb else b
        return f"{abbr(lead)} leads {max(wa, wb)}-{min(wa, wb)}"

    def draw_bracket(self, s, mouse, box):
        po = self.playoffs
        pygame.draw.rect(s, CARD, box, border_radius=12)
        text(s, "Playoffs", box.x + 28, box.y + 16, 24, TEXT, bold=True)
        if po["champion"]:
            c = po["champion"]
            text(s, f"Champions: {sim.TEAM_NAMES[c]} {sim.TEAMS.get(c, {}).get('teamName', '')}", box.right - 28, box.y + 20,
                 20, team_color(c), bold=True, align="right")
        confs = self.conferences()
        conf_rounds = max(1, (max(self.conf_spots(c) for c in confs) // 2).bit_length())
        total_rounds = conf_rounds + (1 if len(confs) > 1 else 0)
        col_w = (box.width - 56) // total_rounds
        seed = self.playoff_seed
        for ri in range(total_rounds):
            x = box.x + 28 + ri * col_w
            if ri == total_rounds - 1:
                title = "Finals"
            elif len(confs) > 1 and ri == conf_rounds - 1:
                title = "Conference finals"
            elif len(confs) == 1 and ri == total_rounds - 2:
                title = "Semifinals"
            else:
                title = "First round" if ri == 0 else f"Round {ri + 1}"
            text(s, title.upper(), x, box.y + 64, 13, SOFT, bold=True)
            series = po["rounds"][ri] if ri < len(po["rounds"]) else []
            y = box.y + 92
            # cards shrink when a round has more series than fit (8 teams a conference = 8 first-round series)
            step = min(124, (box.bottom - y - 8) // max(1, len(series)))
            k = step / 124
            for sr in series:
                card = pygame.Rect(x, y, col_w - 40, int(step - 20 * k))
                pygame.draw.rect(s, HEADER_BG, card, border_radius=10)
                for j, t in enumerate((sr["high"], sr["low"])):
                    ty = int(card.y + 12 * k + j * 34 * k)
                    won = sr["winner"] == t
                    out = sr["winner"] and not won
                    pygame.draw.rect(s, team_color(t), (card.x + 12, int(ty + 4 * k), 6, int(22 * k)))
                    text(s, f"({seed.get(t, '-')}) {sim.TEAM_NAMES[t]}", card.x + 28, ty, max(12, round(17 * k)),
                         OTHER_MONTH if out else TEXT, bold=won or t == self.team, h=int(30 * k))
                    text(s, sr["wins"][t], card.right - 16, ty, max(13, round(20 * k)), OTHER_MONTH if out else TEXT, bold=True,
                         align="right", h=int(30 * k))
                status_y = int(card.bottom - 26 * k)
                text(s, self.series_text(sr), card.x + 28, status_y, max(10, round(13 * k)), SOFT, bold=True)
                if sr.get("conf") is not None:
                    text(s, self.conf_name(sr["conf"]).upper(), card.right - 16, status_y, max(10, round(13 * k)), SOFT, bold=True,
                         align="right")
                y += step
            if not series:
                text(s, "Waiting on the round before", x, y, 15, OTHER_MONTH)

    # ----- standings -----
    def open_standings(self):
        self.screen = "standings"

    def standings(self, conf=None):
        """The table, best first: the whole league, or one conference (games back from that conference's leader)."""
        rows = []
        for t in self.teams:
            if conf and self.conference(t) != conf:
                continue
            played = sorted((g for g in self.schedule if g["score"] and t in (g["home"], g["away"]) and not g.get("playoff")),
                            key=lambda g: g["date"])
            res = []
            r = dict(team=t, w=0, l=0, hw=0, hl=0, aw=0, al=0, cw=0, cl=0, dw=0, dl=0, pf=0, pa=0)
            my_conf, my_div = sim.team_conference(t), sim.team_division(t)
            for g in played:
                hs, as_ = g["score"]
                home = g["home"] == t
                me, them = (hs, as_) if home else (as_, hs)
                won = me > them
                res.append(won)
                r["w" if won else "l"] += 1
                r[("h" if home else "a") + ("w" if won else "l")] += 1
                opp = g["away"] if home else g["home"]
                if my_conf is not None and sim.team_conference(opp) == my_conf:
                    r["c" + ("w" if won else "l")] += 1
                if my_div is not None and sim.team_division(opp) == my_div:
                    r["d" + ("w" if won else "l")] += 1
                r["pf"] += me
                r["pa"] += them
            n = r["w"] + r["l"]
            r["pct"] = r["w"] / n if n else 0.0
            last = res[-10:]
            r["l10"] = f"{sum(last)}-{len(last) - sum(last)}"
            streak = ""
            if res:
                k = 1
                while k < len(res) and res[-k - 1] == res[-1]:
                    k += 1
                streak = ("W" if res[-1] else "L") + str(k)
            r["strk"] = streak
            r["gp"] = n
            r["left"] = sum(1 for g in self.schedule if not g["score"] and t in (g["home"], g["away"]) and not g.get("playoff"))
            rows.append(r)
        rows.sort(key=lambda r: (-r["pct"], -(r["w"] - r["l"]), -(r["pf"] - r["pa"])))
        lead = rows[0]
        for r in rows:
            r["gb"] = ((lead["w"] - r["w"]) + (r["l"] - lead["l"])) / 2
        return rows

    def scroll_standings(self, rows):
        self.st_scroll = max(0, min(getattr(self, "st_scroll", 0) + rows,
                                    getattr(self, "st_count", 0) - getattr(self, "st_rows", 1)))

    def draw_standings(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        # two tabs: the table and the playoffs (bracket, or the projected matchups before they start)
        confs = [c for c in self.conferences() if c is not None]
        tabs = [(f"c{c}", self.conf_name(c)) for c in confs] + [("league", "League"), ("playoffs", "Playoffs")]
        if self.cup():
            tabs.append(("cup", self.cup_name()))
        tabs.append(("awards", "Award race"))
        tab = getattr(self, "standings_tab", None)
        if tab not in [k for k, _ in tabs]:
            tab = f"c{self.conference(self.team)}" if self.conference(self.team) in confs else "league"
            self.standings_tab = tab
        if self.standings_pickers(s, mouse, tab, tabs):      # another league's standings (G League...)
            return
        card = pygame.Rect(32, 136, W - 64, H - 136 - 24)
        if tab == "playoffs":
            self.draw_playoffs_tab(s, mouse, card)
            return
        if tab == "cup":
            self.draw_cup_tab(s, mouse, card)
            return
        if tab == "awards":
            self.draw_ladder_tab(s, mouse, card)
            return
        pygame.draw.rect(s, CARD, card, border_radius=12)
        conf = int(tab[1:]) if tab.startswith("c") else None
        title = self.conf_name(conf, True) if conf is not None else "Standings"
        text(s, title, card.x + 28, card.y + 18, 28, TEXT, bold=True)
        rows = self.standings(conf)
        done = sum(r["gp"] for r in self.standings()) // 2
        total = sum(1 for g in self.schedule if not g.get("playoff")) + self.cup_pending()
        show_line = conf is not None or not confs     # the playoff line only means something inside a conference
        text(s, f"{C.season_label(C.season_of(self.today))} regular season   ·   {done} of {total} games played",
             card.right - 28, card.y + 26, 18, SOFT, align="right")
        has_div = any(sim.team_division(t) is not None for t in self.teams)
        cols = ([("W", 64), ("L", 64), ("PCT", 80), ("GB", 70), ("HOME", 88), ("AWAY", 88)]
                + ([("CONF", 88)] if confs else []) + ([("DIV", 80)] if has_div else [])
                + [("L10", 76), ("STRK", 76), ("PPG", 76), ("OPP", 76), ("DIFF", 76), ("LEFT", 66), ("DIRECTION", 150)])
        name_w = card.width - 56 - sum(w for _, w in cols)
        y = card.y + 80
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 38))
        text(s, "TEAM", card.x + 28, y, 14, TEXT, bold=True, h=38)
        cx = card.x + 28 + name_w
        for label, cw in cols:
            cx += cw
            text(s, label, cx - 8, y, 14, TEXT, bold=True, align="right", h=38)
        y += 38
        row_h = 48
        big = True
        # scrolling: mouse wheel or the arrow keys (up/down, page up/down); back to the top on a new tab
        if getattr(self, "st_scroll_tab", None) != tab:
            self.st_scroll, self.st_scroll_tab = 0, tab
        self.st_rows = max(1, (card.bottom - 12 - y) // row_h)
        self.st_count = len(rows)
        self.st_scroll = max(0, min(getattr(self, "st_scroll", 0), len(rows) - self.st_rows))
        first = self.st_scroll
        if len(rows) > self.st_rows:   # scrollbar on the right edge
            track = pygame.Rect(card.right - 10, y, 6, self.st_rows * row_h)
            pygame.draw.rect(s, HEADER_BG, track, border_radius=3)
            th = max(30, track.height * self.st_rows // len(rows))
            tby = track.y + (track.height - th) * first // max(1, len(rows) - self.st_rows)
            pygame.draw.rect(s, SOFT, (track.x, tby, track.width, th), border_radius=3)
        for i, r in enumerate(rows):
            if i < first or i >= first + self.st_rows:
                continue
            t = r["team"]
            mine = t == self.team
            if mine:
                light = tuple(min(255, c + (255 - c) * 88 // 100) for c in team_color(t))
                pygame.draw.rect(s, light, (card.x, y, card.width, row_h))
            direct = self.conf_spots(conf) - (2 if PLAY_IN else 0)
            cut = i + 1 in (direct, direct + PLAY_IN) if PLAY_IN else i + 1 == self.conf_spots(conf)
            if show_line and PLAY_IN and direct < i + 1 <= direct + PLAY_IN and not mine:
                pygame.draw.rect(s, hex_color("F6F2E6"), (card.x, y, card.width, row_h))   # play-in spots
            line_color = SOFT if show_line and cut and i + 1 < len(rows) else LINE   # playoff and play-in lines
            pygame.draw.line(s, line_color, (card.x, y + row_h - 1), (card.right, y + row_h - 1), 2 if line_color == SOFT else 1)
            text(s, str(i + 1), card.x + 28, y, 18 if big else 16, SOFT, bold=True, h=row_h)
            bar = max(4, row_h // 4)
            pygame.draw.rect(s, team_color(t), (card.x + 60, y + bar, 8, row_h - 2 * bar))
            name = f"{sim.TEAM_NAMES[t]} {sim.TEAMS.get(t, {}).get('teamName', '')}".strip()
            text(s, name, card.x + 82, y, 20 if big else 17, TEXT, bold=True, h=row_h)
            gp = r["gp"]
            diff = (r["pf"] - r["pa"]) / gp if gp else 0.0
            vals = ([r["w"], r["l"], f"{r['pct']:.3f}".lstrip("0") if gp else "-", "-" if r["gb"] == 0 else f"{r['gb']:g}",
                     f"{r['hw']}-{r['hl']}", f"{r['aw']}-{r['al']}"]
                    + ([f"{r['cw']}-{r['cl']}"] if confs else []) + ([f"{r['dw']}-{r['dl']}"] if has_div else [])
                    + [r["l10"] if gp else "-", r["strk"] or "-",
                       f"{r['pf'] / gp:.1f}" if gp else "-", f"{r['pa'] / gp:.1f}" if gp else "-",
                       (f"{diff:+.1f}" if gp else "-"), r["left"], self.direction_label(t)])
            cx = card.x + 28 + name_w
            for (label, cw), v in zip(cols, vals):
                cx += cw
                color = TEXT
                if label == "DIFF" and gp:
                    color = WIN if diff > 0 else LOSS if diff < 0 else TEXT
                if label == "STRK" and r["strk"]:
                    color = WIN if r["strk"][0] == "W" else LOSS
                if label == "DIRECTION":
                    color = DIRECTION_COLORS.get(self.directions.get(t), SOFT)
                text(s, v, cx - 8, y, 18 if big else 16, color, bold=label in ("W", "L", "PCT"), align="right", h=row_h)
            y += row_h
        if not done:
            text(s, f"The season starts {OPENING_NIGHT.strftime('%b')} {OPENING_NIGHT.day}.", card.centerx, y + 16, 18, SOFT, align="center")

    def draw_playoffs_tab(self, s, mouse, card):
        if self.playoffs:
            self.draw_bracket(s, mouse, card)
            return
        # before the playoffs: who'd be in if they started today
        pygame.draw.rect(s, CARD, card, border_radius=12)
        text(s, "Playoffs", card.x + 28, card.y + 18, 28, TEXT, bold=True)
        confs = self.conferences()
        each = " in each conference" if len(confs) > 1 else ""
        spots = sorted({self.conf_spots(c) for c in confs})
        top = "/".join(str(x) for x in spots)
        msg = f"Top {top}{each} make it. They start {PLAYOFFS_START.strftime('%b')} {PLAYOFFS_START.day}."
        if PLAY_IN:
            msg = (f"Seeds 1-{spots[0] - 2} are in, {spots[0] - 1}-{spots[0] + 2} go to the Play-In"
                   f"{each}. Playoffs start {PLAYOFFS_START.strftime('%b')} {PLAYOFFS_START.day}.")
        text(s, msg, card.right - 28, card.y + 26, 18, SOFT, align="right")
        text(s, "PLAY-IN UNDERWAY" if self.play_in else "IF THE SEASON ENDED TODAY", card.x + 28, card.y + 84, 13, SOFT, bold=True)
        for ci, conf in enumerate(confs):
            seeds = [r["team"] for r in self.standings(conf)][:self.conf_spots(conf)]
            x = card.x + 28 + ci * 520
            y = card.y + 112
            if conf is not None:
                text(s, self.conf_name(conf, True).upper(), x, y, 15, TEXT, bold=True)
                y += 32
            order = bracket_order(len(seeds) - len(seeds) % 2)
            for a, b in [(order[i] - 1, order[i + 1] - 1) for i in range(0, len(order), 2)]:
                box = pygame.Rect(x, y, 460, 104)
                pygame.draw.rect(s, HEADER_BG, box, border_radius=10)
                for j, k in enumerate((a, b)):
                    t = seeds[k]
                    ty = box.y + 12 + j * 40
                    pi = (self.play_in or {}).get(conf)
                    if PLAY_IN and k >= len(seeds) - 2:          # 7 and 8 come out of the play-in
                        t = (pi or {}).get("seed7" if k == len(seeds) - 2 else "seed8")
                        if not t:
                            text(s, f"({k + 1}) Play-In winner", box.x + 28, ty, 18, SOFT, h=36)
                            continue
                    pygame.draw.rect(s, team_color(t), (box.x + 12, ty + 6, 6, 24))
                    text(s, f"({k + 1}) {sim.TEAM_NAMES[t]} {sim.TEAMS.get(t, {}).get('teamName', '')}".strip(), box.x + 28, ty, 18,
                         TEXT, bold=t == self.team, h=36)
                y += 124
            if PLAY_IN:
                self.draw_play_in_list(s, conf, x, y)

    def season_marks_day(self):
        """Opening night of a league: its players' rating changes (the +1s on the player page) start over.
        Free agents go with the top league's opening night."""
        if not self.dev or self.__dict__.get("_marks_day") == self.today:
            return
        self._marks_day = self.today
        top = sim.top_league()
        md = (self.today.month, self.today.day)

        def opens(lg):
            cal = LEAGUE_CALENDAR.get(lg) or LEAGUE_CALENDAR.get(top) or {}
            return cal.get("opening") == md
        league_of = lambda p: sim.team_league(p.team) or top     # free agents: the top league
        players = [p for p in self.league.players if opens(league_of(p))] if self.today > SAVE_START else []
        if not players:
            return
        self.dev.new_season(players)

    def calendar_events(self, day):
        """The day's markers on your calendar: your league's dates only (the Olympics only in an International save)."""
        lid = self.user_league()
        if lid != sim.top_league():
            events = self.other_calendar_events(lid, day)
            return events
        events = []
        if day == T.TRADE_DEADLINE:
            events.append(("Trade deadline", hex_color("B5651D")))
        if cut_day(day):
            events.append(("Roster cut day", hex_color("6B4FA0")))
        if (day.month, day.day) == C.ROOKIE_OPTION_DAY:
            events.append(("Rookie option deadline", hex_color("1F5FD6")))
        if (day.month, day.day) == C.OPTION_DAY:
            events.append(("Option deadline", hex_color("1F5FD6")))
        year = C.season_of(day) + 1
        if day == DR.entry_day(year):
            events.append(("Early entry deadline", hex_color("7B3FC4")))
        if day == DR.lottery_day(year):
            events.append(("Draft lottery", hex_color("7B3FC4")))
        if day == DR.draft_day(year):
            events.append(("Draft: round 1", hex_color("7B3FC4")))
        if day == DR.draft_day(year) + datetime.timedelta(days=1):
            events.append(("Draft: round 2", hex_color("7B3FC4")))
        if (day.month, day.day) == (7, 1):
            events.append(("Free agency opens", FA_TAG))
        if (day.month, day.day) == FA.MORATORIUM:
            events.append(("Deals official", FA_TAG))
        if self.summer_game_day(day):
            events.append(("Summer League", hex_color("E07A1F")))
        events += self.cup_events(day)
        events += self.allstar_events(day)
        if self.__dict__.get("national") is not None:     # International saves only: a club save gets news and stats
            from gm_olympics import comp_days, comp_callup, comp_name
            for c in self.events_in(day.year):
                stage = comp_days(c, day.year).get(day)
                if stage:
                    events.append((f"{comp_name(c)}: {stage.lower()}", hex_color("B8860B")))
                if day == comp_callup(c, day.year) and self.in_field(self.national, day.year, c):
                    events.append((f"{comp_name(c)} call-up day", hex_color("B8860B")))
        return events

    def fa_rush(self, day):
        """The opening stretch of free agency (July 1-15): most of the signings happen here.
        Yellow on the calendar (NBA calendar only)."""
        return day.month == 7 and day.day <= FA_RUSH_DAYS and self.user_league() == sim.top_league()

    def sim_to(self, target):
        """Play every day up to the one you picked (your games are simmed too, no box scores)."""
        self.sim_target = None
        while self.today < target:
            if self.my_sheet() is not None:       # an offer sheet on your player: stop and decide
                self.open_offer_sheet()
                break
            if self.callup_waiting():             # Olympic call-up day: stop and pick your team
                self.open_callup()
                break
            if self.summer_needs_review():        # simming past Summer League: your roster is auto-picked
                (self.summer() or self.build_summer())["reviewed"] = True
            if self.gl_draft_waiting():           # simming past your G League pick: your GM picks for you
                self.run_gleague_draft(self.gl_live["lid"])
            mine = self.my_game_today()
            if mine and mine["score"] is None:
                self.play(mine)
            if self.draft_night_today():
                self.start_draft()
                self.sim_draft(to_end=True)
                if self.tonight() == 2:
                    self.finish_draft()
            self.continue_day()
        self.month = (self.today.year, self.today.month)
