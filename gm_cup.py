"""The NBA Cup (in-season tournament).

Sheet:
  competitions tab, the league's row with kind "cup" (the top league's leagueID). No row = no Cup.
    firstYear, everyYears      when it's held
    groupNights                "Oct 30; Nov 6; ..." the Cup nights for group play (generated schedules only;
                               the real schedule already has its group games)
    quarterfinals, semifinals  "Dec 4; Dec 5" / "Dec 8; Dec 9" (one date per conference, or one for both)
    final, finalSite           "Dec 11", "Hinkle Fieldhouse, Indianapolis" (neutral floor)
    extraGameDays              "Dec 6; Dec 7; Dec 9; Dec 10": the two regular-season games every team that misses the
                               knockouts gets (first two days = its first game, last two = its second)
    groups, knockoutTeams      6 groups of 5 (3 per conference), 8 go through (3 group winners + 1 wild card a conference)
    importance                 "60; 80; 90" group games; quarterfinals and semifinals; final
    countsFor                  standings, stats (not the final)
  schedule tab: group games are competition CUP, with the group in info ("East A"). Every dated with the real Cup
  nights. The knockout games and the extra games are made by the game once the groups are done, unless the tab
  already has them (info "QF", "SF" or "extra", for a save that starts after they were set): then those are used.

Format (the NBA's): every team plays the other four in its group once. Group ties: head to head, then point
differential, then points scored, then last season's record, then a draw. The wild card is the best second-place team
in each conference (same order, no head to head). In each conference the group winners are seeds 1-3 by record, the
wild card is 4: 1 hosts 4 and 2 hosts 3 in the quarterfinals, the higher seed hosts the semifinal, and the final is on a
neutral floor. Group games, quarterfinals and semifinals are regular-season games (standings, stats, everything). The
final isn't: it lives in the Cup's own list, like Summer League. The 22 teams that miss the knockouts play two extra
regular-season games against teams near them in the Cup standings (two cross-conference games, between the bottom
teams), and the two quarterfinal losers in each conference play each other, so everyone ends on 82.

Future seasons (no real schedule): groups are drawn in tiers from last season's record (each group gets one team from
each tier of three), group games go on the Cup nights, and two games per team are held back for December.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

import csv as _csv_mod

from game_common import *


def LR_top():
    """The top league's id (leagues tab, leagueType "top")."""
    import league_rules
    return league_rules.top_league()
import league_rules as LR

CUP = dict(on=False, first_year=2026, every_years=1, nights=[], qf=[], sf=[], final=None, site="", extra=[],
           groups=6, knockout=8, importance=(60, 80, 90))


def _mds(v):
    return [m for m in (LR._md(x) for x in (v or "").split(";")) if m]


def _load_settings():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "competitions.csv")
    rows = list(_csv_mod.DictReader(open(path, newline="", encoding="utf-8"))) if os.path.exists(path) else []
    r = next((r for r in rows if (r.get("kind") or "").strip() == "cup" and str(r.get("leagueID") or "").strip() == str(LR_top())), None)
    if r is None:
        return
    CUP["on"] = True
    CUP["id"] = (r.get("competitionID") or "CUP").strip()
    CUP["name"] = (r.get("competitionName") or "NBA Cup").strip()
    for key, col in (("first_year", "firstYear"), ("every_years", "everyYears"), ("groups", "groups"),
                     ("knockout", "knockoutTeams")):
        try:
            CUP[key] = int(float(r.get(col) or CUP[key]))
        except ValueError:
            pass
    CUP["nights"] = _mds(r.get("groupNights"))
    CUP["qf"] = _mds(r.get("quarterfinals"))
    CUP["sf"] = _mds(r.get("semifinals"))
    CUP["final"] = LR._md(r.get("final"))
    CUP["site"] = (r.get("finalSite") or "").strip()
    CUP["extra"] = _mds(r.get("extraGameDays"))
    imp = [int(float(x)) for x in (r.get("importance") or "").replace(",", ";").split(";") if x.strip()]
    if imp:
        CUP["importance"] = tuple((imp + imp[-1:] * 3)[:3])


_load_settings()


KO_KINDS = ("QF", "SF", "F", "extra")     # schedule tab info for Cup games that aren't group games


def cup_year(season):
    """Is there a Cup this season (the year it starts)?"""
    return CUP["on"] and season >= CUP["first_year"] and (season - CUP["first_year"]) % max(1, CUP["every_years"]) == 0


def cup_dates(season):
    """This season's Cup calendar, each date on the same weekday as in the first season."""
    sw = lambda md: LR.same_weekday(md, season)
    return dict(nights=[sw(m) for m in CUP["nights"]], qf=[sw(m) for m in CUP["qf"]], sf=[sw(m) for m in CUP["sf"]],
                final=sw(CUP["final"]) if CUP["final"] else None, extra=[sw(m) for m in CUP["extra"]])


def cup_window(season):
    """Days the regular schedule leaves open for the knockouts (first quarterfinal through the final)."""
    d = cup_dates(season)
    days = d["qf"] + d["sf"] + d["extra"] + ([d["final"]] if d["final"] else [])
    if not days:
        return set()
    lo, hi = min(days), max(days)
    return {lo + datetime.timedelta(days=i) for i in range((hi - lo).days + 1)}


class CupMixin:
    # ----- state -----
    def cup(self):
        return self.__dict__.get("_cup")

    def cup_name(self):
        return CUP.get("name", "NBA Cup")

    def cup_new(self, season, groups, prev=None):
        self._cup = dict(season=season, groups=groups, stage="groups", seeds={}, qf=[], sf=[], losers=[], games=[],
                         final=None, champion=None, runner_up=None, mvp=None, prev=prev or {})

    def cup_from_schedule(self, season):
        """The real schedule's group games (cup = group name) make the groups."""
        groups = {}
        for g in self.schedule:
            name = g.get("cup")
            if name and name not in KO_KINDS:
                groups.setdefault(name, set()).update((g["home"], g["away"]))
        if not cup_year(season) or not groups:
            self._cup = None
            return
        self.cup_new(season, {k: sorted(v) for k, v in sorted(groups.items())})

    def last_season_pct(self):
        """team -> last season's regular-season win % (for the group draw and the last tiebreaker)."""
        past = self.past_seasons[-1]["schedule"] if getattr(self, "past_seasons", None) else []
        w, n = {}, {}
        for g in past:
            if not g.get("score") or g.get("playoff") or g.get("cup") == "F":
                continue
            hs, as_ = g["score"]
            for t, won in ((g["home"], hs > as_), (g["away"], as_ > hs)):
                w[t] = w.get(t, 0) + won
                n[t] = n.get(t, 0) + 1
        return {t: w[t] / n[t] for t in n}

    # ----- generated seasons: the draw and the group games -----
    def cup_plan(self, season, rng):
        """Draw the groups (tiers by last season's record) and lay out the group games on the Cup nights.
        Returns (fixed games [(date, home, away, group)], held-back pairs, blackout days) or None."""
        d = cup_dates(season)
        nights = d["nights"]
        if not cup_year(season) or len(nights) < 5:
            self._cup = None
            return None
        prev = self.last_season_pct()
        confs = {}
        for t in self.teams:
            confs.setdefault(sim.team_conference(t), []).append(t)
        per_conf = max(1, CUP["groups"] // max(1, len(confs)))
        groups, fixed = {}, []
        for ci, (conf, teams) in enumerate(sorted(confs.items(), key=lambda kv: str(kv[0]))):
            teams = sorted(teams, key=lambda t: (-prev.get(t, 0.5), rng.random()))
            size = len(teams) // per_conf
            names = [f"{self.conf_name(conf) if conf is not None else 'Group'} {chr(65 + i)}" for i in range(per_conf)]
            members = {n: [] for n in names}
            for k in range(0, size * per_conf, per_conf):        # each tier: one team to each group
                tier = teams[k:k + per_conf]
                rng.shuffle(tier)
                for n, t in zip(names, tier):
                    members[n].append(t)
            for gi, n in enumerate(names):
                m = members[n]
                groups[n] = sorted(m)
                if len(m) != 5:
                    continue
                # round robin, 2 home and 2 away each: i hosts i+1 and i+2. Round r: r sits, the other four play.
                use = sorted(rng.sample(range(len(nights)), 5))
                for r in range(5):
                    for a, b in (((r + 1) % 5, (r + 4) % 5), ((r + 2) % 5, (r + 3) % 5)):
                        h, aw = (a, b) if (b - a) % 5 in (1, 2) else (b, a)
                        fixed.append((nights[use[r]], m[h], m[aw], n))
        # two games a team held back for December: a ring through each conference
        held = []
        for conf, teams in confs.items():
            ring = list(teams)
            rng.shuffle(ring)
            held += [(ring[i], ring[(i + 1) % len(ring)]) for i in range(len(ring))] if len(ring) > 2 else []
        self.cup_new(season, groups, prev)
        return fixed, held, cup_window(season)

    # ----- group tables -----
    def cup_rand(self, t):
        return random.Random(f"cup-{self._cup['season']}-{t}").random()

    def cup_records(self, games):
        rec = {}
        for g in games:
            if not g["score"]:
                continue
            hs, as_ = g["score"]
            for t, me, them in ((g["home"], hs, as_), (g["away"], as_, hs)):
                r = rec.setdefault(t, dict(team=t, w=0, l=0, pd=0, pts=0))
                r["w" if me > them else "l"] += 1
                r["pd"] += me - them
                r["pts"] += me
        return rec

    def cup_key(self, r):
        return (-r["w"], -r["pd"], -r["pts"], -self._cup["prev"].get(r["team"], 0.0), self.cup_rand(r["team"]))

    def cup_table(self, name):
        """A group's table, in order (head to head breaks ties between teams level on wins)."""
        c = self._cup
        games = [g for g in self.schedule if g.get("cup") == name]
        rec = self.cup_records(games)
        for t in c["groups"][name]:
            rec.setdefault(t, dict(team=t, w=0, l=0, pd=0, pts=0))
        out = []
        by_w = {}
        for r in rec.values():
            by_w.setdefault(r["w"], []).append(r)
        for w in sorted(by_w, reverse=True):
            block = by_w[w]
            if len(block) > 1:
                ids = {r["team"] for r in block}
                h2h = self.cup_records([g for g in games if g["home"] in ids and g["away"] in ids])
                block.sort(key=lambda r: (-h2h.get(r["team"], {}).get("w", 0),) + self.cup_key(r)[1:])
            out += block
        return out

    def cup_groups_of(self, conf):
        return [n for n, m in sorted(self._cup["groups"].items()) if m and sim.team_conference(m[0]) == conf]

    def cup_conferences(self):
        return sorted({sim.team_conference(m[0]) for m in self._cup["groups"].values() if m}, key=lambda c: str(c))

    def cup_seeds(self, conf):
        """Group winners by record, then the wild card (best second-place team)."""
        tables = [self.cup_table(n) for n in self.cup_groups_of(conf)]
        winners = sorted((t[0] for t in tables if t), key=self.cup_key)
        seconds = sorted((t[1] for t in tables if len(t) > 1), key=self.cup_key)
        spots = max(1, CUP["knockout"] // max(1, len(self.cup_conferences())))
        return [r["team"] for r in winners][:spots] + [r["team"] for r in seconds][:max(0, spots - len(winners))]

    # ----- the knockouts -----
    def cup_home_count(self, t):
        return sum(1 for g in self.schedule if g["home"] == t and not g.get("playoff"))

    def cup_pick_home(self, a, b, rng):
        ha, hb = self.cup_home_count(a), self.cup_home_count(b)
        return (a, b) if ha < hb or (ha == hb and rng.random() < 0.5) else (b, a)

    def cup_game(self, day, home, away, kind, **kw):
        g = dict(date=day, home=home, away=away, score=None, result=None, cup=kind, **kw)
        self.schedule.append(g)
        self.schedule.sort(key=lambda x: x["date"])
        return g

    def cup_day(self):
        """End of the day: move the Cup along when a round is done."""
        c = self.cup()
        if not c or c["champion"]:
            return
        D = cup_dates(c["season"])
        if c["stage"] == "groups":
            grp = [g for g in self.schedule if g.get("cup") in c["groups"]]
            if grp and all(g["score"] for g in grp):
                self.cup_knockouts(D)
        elif c["stage"] == "qf" and c["qf"] and all(g["score"] for g in c["qf"]):
            self.cup_semis(D)
        elif c["stage"] == "sf" and c["sf"] and all(g["score"] for g in c["sf"]):
            self.cup_final_game(D)
        elif c["stage"] == "final" and c["final"] and c["final"]["score"]:
            self.cup_crown()

    def cup_knockouts(self, D):
        c = self._cup
        rng = random.Random(f"cup-ko-{c['season']}")
        confs = self.cup_conferences()
        qf_days = D["qf"] or [self.today + datetime.timedelta(days=7)]
        lines = []
        sheet_qf = self.cup_sheet_games("QF")
        for ci, conf in enumerate(confs):
            seeds = c["seeds"][conf] = self.cup_seeds(conf)
            if len(seeds) < 4:
                continue
            if sheet_qf:            # the real quarterfinals from the schedule tab
                c["qf"] += [g for g in sheet_qf if g["conf"] == conf]
                continue
            pairs = [(seeds[1], seeds[2]), (seeds[0], seeds[3])]
            if ci % 2:
                pairs.reverse()
            for k, (h, a) in enumerate(pairs):
                c["qf"].append(self.cup_game(qf_days[k % len(qf_days)], h, a, "QF", conf=conf))
            lines.append(f"{self.conf_name(conf)}: " + ", ".join(
                f"({seeds.index(h) + 1}) {abbr(h)} vs ({seeds.index(a) + 1}) {abbr(a)}" for h, a in sorted(pairs, key=lambda p: seeds.index(p[0]))))
        # everyone else: two more regular-season games against teams near them in the Cup standings
        ko = {t for s in c["seeds"].values() for t in s}
        paths = []
        for conf in confs:
            places = []
            for n in self.cup_groups_of(conf):
                for i, r in enumerate(self.cup_table(n)):
                    if r["team"] not in ko:
                        places.append((i,) + self.cup_key(r) + (r["team"],))
            ranked = [x[-1] for x in sorted(places)]
            n = len(ranked)
            # best to worst ... -> a path whose ends are the two worst teams: 9-7-5-3-1-0-2-4-6-8-10 (for 11)
            even = [i for i in range(2, n) if i % 2 == 0]
            order = list(reversed([i for i in range(1, n, 2)])) + [0] + even
            paths.append([ranked[i] for i in order if i < n])
        ring = paths[0] + (list(reversed(paths[1])) if len(paths) > 1 else []) + [t for p in paths[2:] for t in p]
        extra = D["extra"] or [qf_days[-1] + datetime.timedelta(days=i) for i in (1, 2, 4, 5)]
        c["sheet_extra"] = bool(self.cup_sheet_games("extra"))
        if len(ring) % 2 == 0 and len(ring) > 2 and not c["sheet_extra"]:
            for k in range(len(ring)):
                a, b = ring[k], ring[(k + 1) % len(ring)]
                window = extra[:2] if k % 2 == 0 else extra[2:] or extra[:2]
                h, aw = self.cup_pick_home(a, b, rng)
                self.cup_game(window[(k // 2) % len(window)], h, aw, "extra")
        c["stage"] = "qf"
        self.transactions.append((self.today, f"{self.cup_name()} quarterfinals set. " + "; ".join(lines), "other"))

    def cup_sheet_games(self, kind):
        """Cup games of this kind already on the schedule before the game makes its own: they're from the sheet."""
        games = [g for g in self.schedule if g.get("cup") == kind]
        for g in games:
            g.setdefault("conf", sim.team_conference(g["home"]))
        return games

    def cup_winner(self, g):
        hs, as_ = g["score"]
        return (g["home"], g["away"]) if hs > as_ else (g["away"], g["home"])

    def cup_seed_of(self, t):
        for s in self._cup["seeds"].values():
            if t in s:
                return s.index(t)
        return 9

    def cup_semis(self, D):
        c = self._cup
        rng = random.Random(f"cup-sf-{c['season']}")
        sf_days = D["sf"] or [max(g["date"] for g in c["qf"]) + datetime.timedelta(days=3)]
        extra = D["extra"] or [max(g["date"] for g in c["qf"]) + datetime.timedelta(days=2)]
        lines = []
        sheet_sf, sheet_extra = self.cup_sheet_games("SF"), c.get("sheet_extra")
        for ci, conf in enumerate(self.cup_conferences()):
            games = [g for g in c["qf"] if g.get("conf") == conf]
            win = [self.cup_winner(g)[0] for g in games]
            lose = [self.cup_winner(g)[1] for g in games]
            mine = [g for g in sheet_sf if g["conf"] == conf]
            if mine:                # the real semifinal from the schedule tab
                c["sf"] += mine
                lines += [f"{abbr(g['away'])} at {abbr(g['home'])}" for g in mine]
            elif len(win) == 2:
                h, a = sorted(win, key=self.cup_seed_of)
                c["sf"].append(self.cup_game(sf_days[ci % len(sf_days)], h, a, "SF", conf=conf))
                lines.append(f"{abbr(a)} at {abbr(h)}")
            if len(lose) == 2 and not sheet_extra:   # the two quarterfinal losers play each other (regular season)
                busy = {g["date"] for g in self.schedule if set(lose) & {g["home"], g["away"]}}
                day = next((d for d in extra[1:] + extra[:1] if d > max(g["date"] for g in games) and d not in busy), extra[-1])
                h, a = self.cup_pick_home(lose[0], lose[1], rng)
                c["losers"].append(self.cup_game(day, h, a, "extra"))
        c["stage"] = "sf"
        self.transactions.append((self.today, f"{self.cup_name()} semifinals: " + "; ".join(lines), "other"))

    def cup_final_game(self, D):
        c = self._cup
        champs = [self.cup_winner(g)[0] for g in c["sf"]]
        if len(champs) != 2:
            return
        recs = {}
        for n in c["groups"]:
            for r in self.cup_table(n):
                recs[r["team"]] = r
        h, a = sorted(champs, key=lambda t: self.cup_key(recs[t]) if t in recs else (0,))
        day = D["final"] or max(g["date"] for g in c["sf"]) + datetime.timedelta(days=2)
        g = dict(date=day, home=h, away=a, score=None, result=None, cup="F", neutral=True, site=CUP["site"])
        c["games"].append(g)
        c["final"] = g
        c["stage"] = "final"
        where = f" in {CUP['site'].split(',')[-1].strip()}" if CUP["site"] else ""
        self.transactions.append((self.today, f"{self.cup_name()} final set: {abbr(a)} vs {abbr(h)}, "
                                  f"{day.strftime('%b')} {day.day}{where}", "other"))

    def cup_crown(self):
        c = self._cup
        f = c["final"]
        champ, runner = self.cup_winner(f)
        c["champion"], c["runner_up"] = champ, runner
        hs, as_ = f["score"]
        # MVP: the champion's best player across the knockouts (game score)
        best = {}
        for g in c["qf"] + c["sf"] + [f]:
            res = g.get("result")
            if not res or champ not in (g["home"], g["away"]):
                continue
            side = res.home if g["home"] == champ else res.away
            for pid, ln in getattr(side, "box", {}).items():
                gs = (ln.pts + 0.4 * ln.fg - 0.7 * ln.fga - 0.4 * (ln.fta - ln.ft) + 0.7 * ln.orb + 0.3 * ln.drb
                      + ln.stl + 0.7 * ln.ast + 0.7 * ln.blk - 0.4 * ln.pf - ln.tov)
                best[pid] = best.get(pid, 0) + gs
        mvp = self.player_by_id(max(best, key=best.get)) if best else None
        c["mvp"] = mvp.id if mvp else None
        season = C.season_label(c["season"])
        where = f" in {CUP['site'].split(',')[-1].strip()}" if CUP["site"] else ""
        self.transactions.append((self.today, f"{season} {self.cup_name()}: {abbr(champ)} beat {abbr(runner)} "
                                  f"{max(hs, as_)}-{min(hs, as_)}{where}", "award"))
        if mvp:
            self.transactions.append((self.today, f"{season} {self.cup_name()} MVP: {mvp.name} ({abbr(champ)})", "award"))
        hist = self.__dict__.setdefault("cup_history", [])
        hist.append(dict(season=c["season"], champion=champ, runner_up=runner, score=[max(hs, as_), min(hs, as_)],
                         mvp=c["mvp"]))

    def cup_pending(self):
        """Regular-season games the Cup will still add (for 'x of y games played')."""
        c = self.cup()
        if not c:
            return 0
        n = sum(len(m) for m in c["groups"].values())
        ko = CUP["knockout"]
        if c["stage"] == "groups":
            return (n - ko) + ko // 2 + ko // 4 + ko // 4      # extra games, quarterfinals, semifinals, losers' games
        if c["stage"] == "qf":
            return ko // 4 + ko // 4
        return 0

    def cup_importance(self, g, base):
        imp = CUP["importance"]
        kind = g.get("cup")
        if kind in (None, "extra"):
            return base
        if kind == "F":
            return max(base, imp[2])
        if kind in ("QF", "SF"):
            return max(base, imp[1])
        return max(base, imp[0])

    def cup_events(self, day):
        c = self.cup()
        if not c:
            return []
        D = cup_dates(c["season"])
        if day in D["nights"] or any(g.get("cup") in c["groups"] for g in self.games_on(day)):
            return [(f"{self.cup_name()}: group play", hex_color("C8102E"))]
        if day in D["qf"]:
            return [(f"{self.cup_name()} quarterfinals", hex_color("C8102E"))]
        if day in D["sf"]:
            return [(f"{self.cup_name()} semifinals", hex_color("C8102E"))]
        if day == D["final"]:
            return [(f"{self.cup_name()} final", hex_color("C8102E"))]
        return []

    def cup_label(self, g):
        kind = g.get("cup")
        if not kind or kind == "extra":
            return ""
        return {"QF": "Cup QF ", "SF": "Cup SF ", "F": "Cup Final "}.get(kind, "Cup ")

    # ----- screen: standings tab -----
    def draw_cup_tab(self, s, mouse, card):
        c = self.cup()
        pygame.draw.rect(s, CARD, card, border_radius=12)
        text(s, self.cup_name(), card.x + 28, card.y + 18, 28, TEXT, bold=True)
        if not c:
            text(s, "No Cup this season.", card.x + 28, card.y + 84, 18, SOFT)
            return
        stage = {"groups": "Group play", "qf": "Quarterfinals", "sf": "Semifinals", "final": "Final"}.get(c["stage"], "")
        if c["champion"]:
            hs, as_ = c["final"]["score"]
            stage = f"Champion: {sim.TEAM_NAMES[c['champion']]} ({max(hs, as_)}-{min(hs, as_)} over {abbr(c['runner_up'])})"
            if c.get("mvp"):
                stage += f"   ·   MVP {self.player_by_id(c['mvp']).name}"
        text(s, f"{C.season_label(c['season'])}   ·   {stage}", card.right - 28, card.y + 26, 18, SOFT, align="right")
        ko = {t for sd in c["seeds"].values() for t in sd}
        confs = self.cup_conferences()
        col_w = (card.width - 56) // 3
        for ci, conf in enumerate(confs[:2]):
            for gi, name in enumerate(self.cup_groups_of(conf)[:3]):
                x = card.x + 28 + gi * col_w
                y = card.y + 70 + ci * 250
                text(s, name.upper(), x, y, 14, TEXT, bold=True)
                text(s, "W   L    +/-", x + col_w - 40, y, 13, SOFT, align="right")
                for i, r in enumerate(self.cup_table(name)):
                    ry = y + 26 + i * 34
                    t = r["team"]
                    if i == 0 or t in ko:
                        pygame.draw.rect(s, HEADER_BG, (x - 6, ry, col_w - 34, 32), border_radius=6)
                    pygame.draw.rect(s, team_color(t), (x, ry + 6, 6, 20))
                    mark = " *" if t in ko and i > 0 else ""
                    text(s, f"{sim.TEAM_NAMES[t]}{mark}", x + 14, ry, 17, TEXT, bold=t == self.team, h=32)
                    text(s, f"{r['w']}   {r['l']}   {r['pd']:+d}", x + col_w - 40, ry, 16, TEXT, align="right", h=32)
        y = card.y + 70 + 2 * 250
        if not c["seeds"]:
            text(s, "Group winners and one wild card (*) per conference go to the quarterfinals.", card.x + 28, y, 16, SOFT)
            return
        text(s, "KNOCKOUTS", card.x + 28, y, 14, TEXT, bold=True)
        y += 28
        def line(g, label):
            a, h = abbr(g["away"]), abbr(g["home"])
            sc = f"   {g['score'][1]}-{g['score'][0]}" if g["score"] else f"   {g['date'].strftime('%b')} {g['date'].day}"
            return f"{label}: {a} at {h}{sc}" if not g.get("neutral") else f"{label}: {a} vs {h}{sc}"
        rows = [line(g, f"QF {self.conf_name(g.get('conf'))}") for g in c["qf"]]
        rows += [line(g, f"SF {self.conf_name(g.get('conf'))}") for g in c["sf"]]
        if c["final"]:
            rows.append(line(c["final"], "Final"))
        for i, r in enumerate(rows):
            text(s, r, card.x + 28 + (i // 4) * 520, y + (i % 4) * 30, 17, TEXT, h=28)
