"""Other leagues (the G League first): their clubs, generated rosters, and keeping them apart from the NBA.

The teams tab has every club with its leagueID (the leagues tab says which is the top league and which feed it: leagueType,
parentLeague) and, for feeder clubs, affiliateID (its parent
parent). Everything NBA (the cap, trades, free agency, the draft, awards) runs on Game.teams, NBA clubs only. Other
leagues' clubs are in Game.clubs by league, and their players aren't NBA free agents (contracts.OTHER_CLUBS).

A club with nobody on it gets a generated roster: the same player builder as the draft (names by nation, bodies,
work ethic, positions), at a G League level (GLEAGUE below): mostly mid-60s to low 70s, a few call-up candidates.
They sign G League contracts (contractType gLeague, the G League salary, one season at a time).

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *
import draft as DR
import value as V

GLEAGUE = dict(
    roster=10,               # players a generated G League roster starts with (the leagues tab: standardRoster)
    # overall: typical level, then a tail each way like the draft (see draft.roll_now): above it, chance of at least
    # d better = 0.5 * exp(-(d / up_scale) ** up_shape); below it, 0.5 * exp(-d / down_scale)
    typical=68.0, up_scale=3.0, up_shape=1.5, down_scale=2.5,
    age_mid=24.0, age_sd=2.6, age_min=19.5, age_max=33.0,
    salary=45_000,           # (the leagues tab's leagueSalary is what's used: gm_assign.rules)
)


def roll_level(rng, cfg=GLEAGUE):
    u = rng.random()
    if u < 0.5:
        return cfg["typical"] + cfg["down_scale"] * math.log(max(2 * u, 1e-300))
    return cfg["typical"] + cfg["up_scale"] * math.log(0.5 / max(1 - u, 1e-300)) ** (1 / cfg["up_shape"])


class LeaguesMixin:
    def setup_clubs(self):
        """Game.clubs: {leagueID: [club ids]} from the teams tab. Clubs outside the top league: their players aren't free agents."""
        self.clubs = {}
        for t in sim.league_clubs():
            self.clubs.setdefault(sim.team_league(t), []).append(t)
        top = sim.top_league()
        C.OTHER_CLUBS = {t for lid, ts in self.clubs.items() if lid != top for t in ts}
        C.GLEAGUE_CLUBS = {t for ts in self.clubs.values() for t in ts if sim.team_type(t) == "affiliate"}   # farm teams

    def club_coaches(self, also=()):
        """G League clubs without a head coach get one: a new coach, the kind NBA teams later hire from. also: other
        clubs that just lost theirs (a college whose coach an NBA team hired away)."""
        rng = random.Random(hash(("club coaches", len(self.league.players))))
        groups = [[t for ts in self.clubs.values() for t in ts if sim.team_type(t) == "affiliate"]]
        for ts in groups + [list(also)]:
            for t in ts:
                if t not in self.league.coaches:
                    c = self.new_coach(rng)
                    c.ratings["reputation"] = float(rng.randint(52, 64))
                    c.team = t
                    c.ratings["teamID"] = t
                    c.since = C.season_of(self.today)
                    self.sign_staff(c, t, "headCoach", rng=rng)
                    self.league.coaches[t] = c

    def club_coach_season(self, st):
        """The G League season's over: its coaches' reputations move with how their teams did (that's how a G
        League coach gets an NBA job). The champion's coach gets the most."""
        rows = self.other_table(st["league"], "reg", st)
        for r in rows:
            c = self.league.coaches.get(r["team"])
            if not c or r["team"] == self.team:
                continue
            games = max(1, r["w"] + r["l"])
            bump = CLUB_COACH["per_pct"] * (r["w"] / games - 0.5) + (CLUB_COACH["title"] if r["team"] == st["champion"] else 0)
            rep = c.r("reputation", 60) + bump
            c.ratings["reputation"] = max(40.0, min(CLUB_COACH["max_rep"], rep))

    def club_league(self, tid):
        """1 for an NBA team, 2 for the G League..., None for a national team."""
        return sim.team_league(tid)

    def affiliate_of(self, tid):
        """A farm, B or youth team's parent club (or None), from the teams tab's affiliateID."""
        try:
            return int(float(sim.TEAMS.get(tid, {}).get("affiliateID") or 0)) or None
        except ValueError:
            return None

    def affiliate(self, nba_tid):
        """An NBA team's G League club, or None."""
        return next((t for ts in self.clubs.values() for t in ts if self.affiliate_of(t) == nba_tid), None)

    def fill_club_rosters(self, seed=None):
        """Every club outside the NBA gets a coach if it has none, and a full roster: free agents nobody in the NBA
        wants, then placeholders (gm_assign) for the rest."""
        self.club_coaches()
        new = "fill" not in self.__dict__          # a saved game keeps its rosters as they are
        self.club_fill()
        if not new:
            return
        for lid in self.college_leagues():
            for club in self.clubs.get(lid, []):
                self.fill_college(club, self.today.year)
        for lid in self.feeder_clubs_leagues():
            if self.today > self.gl_draft_date():
                self.start_after_draft(lid)      # the real draft already happened: the sheet has who went where
            else:
                self.run_gleague_draft(lid)      # a save that starts before draft day: it happens now


# ---------------------------------------------------------------------------------------------------------------
# Seasons for other leagues (the G League): schedule, games, standings, the opener tournament, playoffs
# ---------------------------------------------------------------------------------------------------------------
# The league's row on the leagues tab: gamesPerTeam (regular season), openingNight, regularSeasonEnd, playoffsStart,
# playoffTeams, seriesLengths ("1,3": single-game semis, best-of-3 final). Its competitions row with kind "opener"
# (the G League's Tip-Off Tournament): start, gamesPerTeam; it runs until a week before opening night, and the
# best record wins it. A season that started before the save did is simmed up to the save's first day (the NBA
# comes with its real games instead).
import league_rules as LR
import quick_sim as Q

OTHER = dict(opener_gap=6, round_gap=2)
# Quick sim profiles (quick_sim): a club whose roster changes by up to max_swaps players keeps its profile, the
# newcomers taking over the departed players' lines; up to unseen_ok newcomers with nobody to replace play as unknowns.
QUICK_PROFILE = dict(max_swaps=4, unseen_ok=2,
                     games=10)              # games simmed for a new G League profile (31 clubs: fewer than the NBA's)
# G League head coaches: a season moves his reputation by per_pct x (win% - .500), + title for winning it all,
# never past max_rep (NBA teams hire on reputation, so a winner gets looked at for NBA jobs)
CLUB_COACH = dict(per_pct=8.0, title=3.0, max_rep=74.0)    # days between the opener and opening night, and between playoff rounds


def rules_own_roster():
    import gm_assign
    return gm_assign.rules()["own_roster"]


def _league_rows():
    leagues, _ = LR.load()
    comps = []
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "competitions.csv")
    if os.path.exists(path):
        import csv as _csv
        comps = list(_csv.DictReader(open(path, newline="", encoding="utf-8")))
    return leagues, comps


def _int(v, default=0):
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return default


def round_robin_rounds(teams, games_per_team):
    """Rounds of games [(home, away), ...]: the circle method over and over (home and away flipping each time
    through) until everyone has games_per_team, or as close as an odd number of teams allows."""
    arr = list(teams) + ([None] if len(teams) % 2 else [])
    n = len(arr)
    count = {t: 0 for t in teams}
    rounds, cycle = [], 0
    while min(count.values()) < games_per_team and cycle < 400:
        a = list(arr)
        for _ in range(n - 1):
            rnd = []
            for i in range(n // 2):
                x, y = a[i], a[n - 1 - i]
                if x is None or y is None or count[x] >= games_per_team or count[y] >= games_per_team:
                    continue
                home, away = (x, y) if (cycle + i) % 2 == 0 else (y, x)
                rnd.append((home, away))
                count[x] += 1
                count[y] += 1
            if rnd:
                rounds.append(rnd)
            a = [a[0]] + [a[-1]] + a[1:-1]
        cycle += 1
    return rounds


class OtherSeasonsMixin:
    def other_leagues(self):
        """League ids with clubs, other than the NBA (seasons, standings, stats)."""
        return [lid for lid, ts in sorted(getattr(self, "clubs", {}).items()) if lid != sim.top_league() and ts]

    def feeder_clubs_leagues(self):
        """The other leagues that feed the NBA (leagueType "feeder": the G League): its draft, placeholders,
        waivers, turnover and generated club coaches. A college league (leagueType "college") just has its clubs."""
        feeders = set(sim.feeder_leagues())
        return [lid for lid in self.other_leagues() if lid in feeders]

    def league_name(self, lid):
        leagues, _ = _league_rows()
        r = leagues.get(lid, {})
        return (r.get("CommonName") or r.get("leagueName") or f"League {lid}").strip()

    def other_season(self, lid):
        """This season's state for league lid (built the first time it's needed, simmed up to today if it started
        before the save did)."""
        allst = self.__dict__.setdefault("other", {})
        season = C.season_of(self.today)
        st = allst.get(lid)
        if st and st["season"] == season:
            return st
        if st:                                   # last season's: kept for the stats screen, and into careers
            self.__dict__.setdefault("other_past", {}).setdefault(lid, []).append(st)
            if st.get("games"):
                self.archive_season(st["games"], lid)
        st = allst[lid] = self.build_other_season(lid, season)
        catchup = [g for g in st["games"] if g["date"] < self.today]
        for day in sorted({g["date"] for g in catchup}):
            self.other_day(lid, day)
        return st

    def build_other_season(self, lid, season):
        leagues, comps = _league_rows()
        row = leagues.get(lid, {})
        teams = sorted(self.clubs.get(lid, []))
        when = lambda v, default: LR.on(LR._md(v) or default, season)
        opening = when(row.get("openingNight"), (12, 27))
        end = when(row.get("regularSeasonEnd"), (3, 28))
        games = []

        def lay(rounds, first, last, comp):
            span = max(1, (last - first).days + 1)
            for i, rnd in enumerate(rounds):
                day = first + datetime.timedelta(days=int(i * span / max(1, len(rounds))))
                for home, away in rnd:
                    games.append(dict(date=day, home=home, away=away, score=None, result=None, league=lid, comp=comp))

        opener = next((c for c in comps if _int(c.get("leagueID"), -1) == lid and (c.get("kind") or "").strip() == "opener"), None)
        if opener and teams:
            start = when(opener.get("start"), (11, 9))
            gpt = _int(opener.get("gamesPerTeam"), 16)
            lay(round_robin_rounds(teams, gpt), start, opening - datetime.timedelta(days=OTHER["opener_gap"]), "opener")
        if teams and lid in self.college_leagues():         # conferences: non-conference, then conference play
            games += self.college_games(lid, row, season, opening, end)
        elif teams:
            lay(round_robin_rounds(teams, _int(row.get("gamesPerTeam"), 34)), opening, end, "reg")
        games.sort(key=lambda g: g["date"])
        return dict(season=season, league=lid, games=games, playoffs=None, champion=None, opener_champ=None,
                    opener=(opener.get("competitionName") or "Opener").strip() if opener else None,
                    playoffs_start=when(row.get("playoffsStart"), (4, 1)),
                    series=[_int(x, 1) for x in (row.get("seriesLengths") or "1,3").split(",") if x.strip()],
                    playoff_teams=_int(row.get("playoffTeams"), 4))

    # ----- the day -----
    def other_leagues_day(self):
        for lid in self.other_leagues():
            self.other_season(lid)
            self.other_day(lid, self.today)

    def other_day(self, lid, day):
        st = self.__dict__.get("other", {}).get(lid)
        if not st:
            return
        for g in st["games"]:
            if g["date"] <= day and g["score"] is None:      # today's (and any that slipped through on an older save)
                self.play_other(g)
        name = self.league_name(lid)
        opener = [g for g in st["games"] if g["comp"] == "opener"]
        if opener and st["opener_champ"] is None and all(g["score"] for g in opener):
            rows = self.other_table(lid, "opener")
            st["opener_champ"] = rows[0]["team"]
            self.transactions.append((day, f"{season_label(st['season'])} {name} {st['opener']}: "
                                      f"{self.club_name(rows[0]['team'])} win it ({rows[0]['w']}-{rows[0]['l']})", "award"))
        college = lid in self.college_leagues()
        if college:
            self.conference_day(st, day)     # the poll, conference tournaments
        reg = [g for g in st["games"] if g["comp"] == "reg"]
        if reg and all(g["score"] for g in reg) and st["playoffs"] is None and day >= max(g["date"] for g in reg) \
                and (not college or self.conf_tourneys_done(st)):
            self.give_awards(lid)            # its awards (awards tab, this league's rows), then the playoffs
            self.start_other_playoffs(st)
        if st["playoffs"]:
            self.give_awards(lid)            # (a save from before G League awards: voted now, once)
            self.advance_other_playoffs(st, day)

    def user_league(self):
        """The league whose games get the full engine (play-by-play): the one you coach in. Every other league's
        games are quick box score sims (quick_sim)."""
        if self.team is None:
            return 1
        return sim.team_league(self.team) or sim.top_league()

    def engine_league(self):
        """The league whose games get the full engine: yours. A national team save (International) has no club
        league, so every league is quick box score sims (much faster); only the Olympics use the full engine."""
        if self.__dict__.get("national") is not None:
            return None
        return self.user_league()

    def quick_profiles(self, lid):
        """Quick sim profiles for league lid's clubs, rebuilt for a club whose roster has changed."""
        allp = self.__dict__.setdefault("_qprof", {})
        teams = sorted(self.clubs.get(lid, []))
        keys = {t: frozenset(p.id for p in self.league.team(t)) for t in teams}
        have = allp.get(lid) or {}
        # a small roster change (an assignment, a call-up, a signing): newcomers take over the departed players'
        # lines (closest overall first) instead of re-simming the club. A bigger turnover gets a new profile.
        for t in teams:
            prof = have.get(t)
            if not prof or prof.key == keys[t]:
                continue
            roster = {p.id: p for p in self.league.team(t)}
            seen = set(prof.sec) | set(prof.tot)
            new = [roster[i] for i in keys[t] if i not in seen]
            gone = [i for i in seen if i not in roster]
            if len(new) > len(gone) + QUICK_PROFILE["unseen_ok"] or len(new) > QUICK_PROFILE["max_swaps"]:
                continue                     # too much has changed: rebuilt below
            ovr = {}
            for i in gone:
                try:
                    ovr[i] = self.player_by_id(i).overall
                except KeyError:
                    ovr[i] = 65.0
            for p in sorted(new, key=lambda q: -q.overall):
                if not gone:
                    break
                old = min(gone, key=lambda i: abs(ovr[i] - p.overall))
                gone.remove(old)
                prof.swap(old, p.id)
            prof.key = keys[t]
        allp[lid] = Q.build_profiles(self.league, teams, have=have, keys=keys,
                                     games=QUICK_PROFILE["games"] if lid != sim.top_league() else None)
        return allp[lid]

    def play_other(self, g):
        """A game in another league: the full engine if it's your league, otherwise a quick box score sim."""
        forced = []
        quick = g.get("league") != self.engine_league()
        rest = self.club_rest(g["home"], g["date"]) | self.club_rest(g["away"], g["date"])
        suspended = {pid for t in (g["home"], g["away"]) for pid in self.suspended_ids(t, own=True)}
        rest |= suspended
        mine = not quick and self.team in (g["home"], g["away"]) and self.plan
        if mine:            # you coach this club: your lineup, bench order, styles and rest
            self.sync_plan()
            rest |= {pid for pid in self.plan.get("rest", []) if not self.player_by_id(pid).injured}
        busy = self.nba_dressed(g["date"])
        for tid in (g["home"], g["away"]):
            # not enough to play: rested guys first, then the ones closest to coming back from injuries
            team = self.league.team(tid)
            playable = lambda: sum(not p.injured and p.id not in rest for p in team)
            for p in sorted((p for p in team if p.id in rest and p.id not in busy and not p.injured
                             and p.id not in suspended),
                            key=lambda p: -p.overall):
                if playable() >= sim.ROSTER["min_dressed"]:
                    break
                rest.discard(p.id)
            hurt = sorted((p for p in team if p.injured and p.id not in busy),
                          key=lambda p: self.out.get(p.id) or datetime.date.max)
            if len(hurt) < sim.ROSTER["min_dressed"] - playable():   # not even then: the club signs somebody today
                if sim.team_league(tid) in self.college_leagues():      # (a college can't: a walk-on joins)
                    self.add_fill(tid, sim.ROSTER["min_dressed"] - playable() - len(hurt),
                                  random.Random(hash((self.today.toordinal(), tid, 67))))
                else:
                    self.fill_club(tid, urgent=True)
                team = self.league.team(tid)
            for p in hurt[:max(0, sim.ROSTER["min_dressed"] - playable())]:
                p.injured = False
                rest.discard(p.id)
                forced.append(p)
        if quick:
            profiles = self.quick_profiles(g["league"])
            lg = sum(p.pf for p in profiles.values()) / max(1, sum(p.n for p in profiles.values()))
            result = Q.play(self.league, g["home"], g["away"], profiles, rest=rest, lg_pts=lg)
        else:
            imp = 70 if g["comp"] == "playoff" else 40
            result = sim.Game(self.league, g["home"], g["away"], rest=rest, plans={self.team: self.plan} if mine else None,
                              importance={g["home"]: imp, g["away"]: imp}).play()
            if mine:
                self.plan["rest"] = []
        self.club_game_done(result)
        for t in (g["home"], g["away"]):
            self.serve_suspensions(t, own=True)
        self.note_played_in(g["league"], result)
        self.scout_watch(g["league"], result)
        for side in (result.home, result.away):
            for p in side.roster:
                self.wear(p, side.box[p.id].sec / 60)
        for p in forced:
            p.injured = True
        g["score"] = (result.home.score, result.away.score)
        g["result"] = result
        for side in (result.home, result.away):
            for pid, days in side.hurt.items():
                p = self.player_by_id(pid)
                if not getattr(p, "placeholder", False):       # placeholders don't get hurt
                    self.hurt(p, days, g["date"])

    # ----- tables -----
    def club_name(self, tid):
        return f"{sim.TEAM_NAMES.get(tid, tid)} {sim.TEAMS.get(tid, {}).get('teamName', '')}".strip()

    def other_table(self, lid, comp="reg", season_state=None):
        """Standings rows for a competition (reg / opener): team, w, l, pct, pf, pa, gp, gb, strk, l10, left."""
        st = season_state or self.__dict__.get("other", {}).get(lid)
        teams = sorted(self.clubs.get(lid, []))
        rows = {t: dict(team=t, w=0, l=0, pf=0, pa=0, res=[], left=0) for t in teams}
        for g in (st["games"] if st else []):
            if g["comp"] != comp:
                continue
            for t, us, them in ((g["home"], 0, 1), (g["away"], 1, 0)):
                if t not in rows:
                    continue
                r = rows[t]
                if g["score"] is None:
                    r["left"] += 1
                    continue
                won = g["score"][us] > g["score"][them]
                r["w" if won else "l"] += 1
                r["pf"] += g["score"][us]
                r["pa"] += g["score"][them]
                r["res"].append(won)
        out = []
        for r in rows.values():
            n = r["w"] + r["l"]
            r["gp"], r["pct"] = n, (r["w"] / n if n else 0.0)
            last = r["res"][-10:]
            r["l10"] = f"{sum(last)}-{len(last) - sum(last)}"
            k = 0
            while k < len(r["res"]) and r["res"][-k - 1] == r["res"][-1]:
                k += 1
            r["strk"] = (("W" if r["res"][-1] else "L") + str(k)) if r["res"] else ""
            out.append(r)
        out.sort(key=lambda r: (-r["pct"], -(r["w"] - r["l"]), -(r["pf"] - r["pa"])))
        if out:
            lead = out[0]
            for r in out:
                r["gb"] = ((lead["w"] - r["w"]) + (r["l"] - lead["l"])) / 2
        return out

    # ----- playoffs -----
    def start_other_playoffs(self, st):
        if st["league"] in self.college_leagues():      # March Madness (gm_conferences)
            self.start_ncaa(st)
            return
        seeds = [r["team"] for r in self.other_table(st["league"], "reg", st)][:st["playoff_teams"]]
        st["playoffs"] = dict(seeds=seeds, round=0, series=self.pair_series(seeds, 0, st), next_day=st["playoffs_start"])

    def crown_other(self, st, champ, loser):
        """Another league's champions (the G League): a ring for everyone on the roster, and its Finals MVP."""
        import career as CA
        season = CA.season_label(st["season"])
        name = self.league_name(st["league"])
        lid = st["league"]
        college = lid in self.college_leagues()
        tag = "GL" if "G League" in name else "NCAA" if college else f"L{lid}"
        for p in self.league.team(champ):
            p.__dict__.setdefault("awards", []).append((season, f"{tag}CHAMP", "National Champion" if college else f"{name} Champion"))
        po_games = [g for g in st["games"] if g.get("comp") == "playoff"]
        games = [g for g in po_games if {g["home"], g["away"]} == {champ, loser}]
        # fame: the Final Four, the title game, the title (awards tab: FINALFOUR, FINALIST, CHAMP rows)
        ff = (st.get("playoffs") or {}).get("final_four") or []
        ff_games = [g for g in po_games if g["home"] in ff and g["away"] in ff]
        for t in ff:
            self.team_fame(t, "FINALFOUR", lid, ff_games)
        for t in (champ, loser):
            self.team_fame(t, f"{tag}FINALIST" if tag != "GL" else "GLFINALIST", lid, ff_games or games)
        self.team_fame(champ, f"{tag}CHAMP", lid, ff_games or games)
        if college:                                    # the Final Four's Most Outstanding Player
            self.series_award(None, champ, "NCAAMOP", "Final Four Most Outstanding Player", season, ff_games or games)
        else:
            self.series_award(None, champ, f"{tag}FMVP", f"{name} Finals MVP", season, games)

    def pair_series(self, teams, rnd, st):
        seeds = st["playoffs"]["seeds"] if st.get("playoffs") else teams
        order = sorted(teams, key=lambda t: seeds.index(t))
        n = len(order)
        length = st["series"][min(rnd, len(st["series"]) - 1)]
        return [dict(high=order[i], low=order[n - 1 - i], wins={order[i]: 0, order[n - 1 - i]: 0}, length=length,
                     winner=None) for i in range(n // 2)]

    def advance_other_playoffs(self, st, day):
        po = st["playoffs"]
        if st["champion"] is not None:
            return
        live = [s for s in po["series"] if s["winner"] is None]
        if not live:
            winners = [s["winner"] for s in po["series"]]
            if len(winners) == 1:
                st["champion"] = winners[0]
                done = [p for p in self.league.players if sim.team_league(p.team) == st["league"] and not self.dev_fluid(p)]
                self.dev_catch_up(done, day)          # the season's over: its development comes in one go
                self.club_coach_season(st)
                rows = self.other_table(st["league"], "reg", st)
                for t in self.affiliate_clubs():          # the owner judges each affiliate's GM (gm_owners)
                    if t in self.clubs.get(st["league"], []):
                        self.club_season_end(t, rows, st.get("champion"))
                for t in self.owners():                   # goals-tab clubs (a college you run): ladder + budget now
                    if t in self.clubs.get(st["league"], []) and t not in self.affiliate_clubs():
                        self.tab_season_end(t, st)
                f = po["series"][0]
                loser = f["low"] if f["winner"] == f["high"] else f["high"]
                self.crown_other(st, f["winner"], loser)
                w, l = f["wins"][f["winner"]], f["wins"][loser]
                self.transactions.append((day, f"{season_label(st['season'])} {self.league_name(st['league'])} champions: "
                                          f"{self.club_name(f['winner'])} ({w}-{l} over {abbr(loser)})" if f["length"] > 1 else
                                          f"{season_label(st['season'])} {self.league_name(st['league'])} champions: "
                                          f"{self.club_name(f['winner'])} (over {abbr(loser)})", "award"))
                return
            po.setdefault("past", {})[po["round"]] = po["series"]
            po["round"] += 1
            po["series"] = self.ncaa_next(po, winners) if po.get("bracket") else self.pair_series(winners, po["round"], st)
            po["next_day"] = day + datetime.timedelta(days=OTHER["round_gap"])
            return
        tomorrow = day + datetime.timedelta(days=1)
        if day < po["next_day"] - datetime.timedelta(days=1):
            return
        for s in live:          # finished games count, the next one goes on the calendar
            for g in s.get("games", []):
                if g["score"] and not g.get("counted"):
                    g["counted"] = True
                    win = g["home"] if g["score"][0] > g["score"][1] else g["away"]
                    s["wins"][win] += 1
            need = s["length"] // 2 + 1
            for t, w in s["wins"].items():
                if w >= need:
                    s["winner"] = t
            if s["winner"] is None and not any(g["score"] is None for g in s.get("games", [])):
                k = len(s.get("games", []))
                home, away = (s["high"], s["low"]) if k % 2 == 0 else (s["low"], s["high"])
                g = dict(date=max(tomorrow, po["next_day"]), home=home, away=away, score=None, result=None,
                         league=st["league"], comp="playoff", round=po["round"])
                s.setdefault("games", []).append(g)
                st["games"].append(g)


def season_label(year):
    return f"{year}-{str(year + 1)[2:]}"


class OtherStandingsMixin:
    """Standings and stats for other leagues: a league dropdown, then that league's competitions."""

    def standings_league_options(self):
        top = sim.top_league()
        return [(top, self.league_name(top))] + [(lid, self.league_name(lid)) for lid in self.other_leagues()]

    def has_draft(self, lid):
        """leagues tab hasDraft: blank/yes = the league runs a draft, no = it doesn't (college: players come to it)."""
        v = (_league_rows()[0].get(lid, {}).get("hasDraft") or "").strip().lower()
        return v not in ("no", "n", "false", "0")

    def draft_league_options(self):
        """Leagues with a draft, for the Draft screen's dropdown."""
        return [(lid, name) for lid, name in self.standings_league_options() if self.has_draft(lid)]

    def standings_pickers(self, s, mouse, nba_tab, nba_tabs):
        """The two dropdowns at the top of Standings. Draws another league's page and returns True when one's picked."""
        opts = self.standings_league_options() + [("INT", "International")]     # + the FIBA ranking
        lg = getattr(self, "standings_league", None) or ("INT" if self.__dict__.get("national") is not None else self.user_league())
        if lg not in dict(opts):
            lg = self.standings_league = 1
        text(s, "League:", 32, 84, 16, SOFT, bold=True, h=40)
        self.choice_dropdown(s, mouse, (110, 84, 220, 40), lg, opts, lambda k: setattr(self, "standings_league", k),
                             "st_league")
        if lg == "INT":
            self.draw_fiba_ranking(s, mouse, pygame.Rect(32, 136, W - 64, H - 136 - 24))
            return True
        text(s, "Competition:", 350, 84, 16, SOFT, bold=True, h=40)
        if lg == sim.top_league():
            self.choice_dropdown(s, mouse, (470, 84, 300, 40), nba_tab, nba_tabs,
                                 lambda k: setattr(self, "standings_tab", k), "st_comp")
            return False
        st = self.other_season(lg)
        college = lg in self.college_leagues()
        if college:
            comps = self.college_comps()
        else:
            comps = [("reg", "Regular Season")] + ([("opener", st["opener"])] if st.get("opener") else []) \
                + [("playoffs", "Playoffs")] + [("awards", "Award race")]
        comp = getattr(self, "other_comp", "poll" if college else "reg")
        if comp not in dict(comps):
            comp = self.other_comp = comps[0][0]
        self.choice_dropdown(s, mouse, (470, 84, 300, 40), comp, comps, lambda k: setattr(self, "other_comp", k),
                             "st_comp")
        card = pygame.Rect(32, 136, W - 64, H - 136 - 24)
        if comp == "awards":
            self.draw_ladder_tab(s, mouse, card, lg)
            return True
        pygame.draw.rect(s, CARD, card, border_radius=12)
        title = f"{self.league_name(lg)}   ·   {dict(comps)[comp]}"
        text(s, title, card.x + 28, card.y + 18, 28, TEXT, bold=True)
        cid = self.conf_picker(s, mouse, lg) if comp in ("conf", "ctour") else None
        if comp == "playoffs":
            self.draw_other_playoffs(s, card, st)
        elif comp == "poll":
            self.draw_poll(s, card, lg, st)
        elif comp == "conf" and cid is not None:
            self.draw_conf_standings(s, card, lg, cid, st)
        elif comp == "ctour" and cid is not None:
            self.draw_conf_tourney(s, card, lg, cid, st)
        elif comp in ("conf", "ctour"):
            text(s, "No conferences in this league.", card.x + 28, card.y + 84, 18, SOFT)
        else:
            self.draw_other_table(s, card, lg, comp, st)
        return True

    def draw_other_table(self, s, card, lg, comp, st):
        rows = self.other_table(lg, comp, st)
        played = sum(1 for g in st["games"] if g["comp"] == comp and g["score"])
        total = sum(1 for g in st["games"] if g["comp"] == comp)
        text(s, f"{season_label(st['season'])}   ·   {played} of {total} games played", card.right - 28, card.y + 26, 18,
             SOFT, align="right")
        cols = [("W", 64), ("L", 64), ("PCT", 80), ("GB", 70), ("L10", 76), ("STRK", 76), ("PPG", 76), ("OPP", 76),
                ("DIFF", 76), ("LEFT", 66), ("NBA PARENT", 150)]
        name_w = card.width - 56 - sum(w for _, w in cols)
        y = card.y + 80
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 38))
        text(s, "TEAM", card.x + 28, y, 14, TEXT, bold=True, h=38)
        cx = card.x + 28 + name_w
        for label, cw in cols:
            cx += cw
            text(s, label, cx - 8, y, 14, TEXT, bold=True, align="right", h=38)
        y += 38
        row_h = max(22, min(48, (card.bottom - y - 40) // max(1, len(rows))))
        size = 15 if row_h < 30 else 20
        cut = st["playoff_teams"] if comp == "reg" else 1
        for i, r in enumerate(rows):
            t = r["team"]
            parent = self.affiliate_of(t)
            if parent == self.team:
                light = tuple(min(255, c + (255 - c) * 88 // 100) for c in team_color(t))
                pygame.draw.rect(s, light, (card.x, y, card.width, row_h))
            line = SOFT if i + 1 == cut and i + 1 < len(rows) else LINE
            pygame.draw.line(s, line, (card.x, y + row_h - 1), (card.right, y + row_h - 1), 2 if line == SOFT else 1)
            text(s, str(i + 1), card.x + 28, y, min(18, size), SOFT, bold=True, h=row_h)
            bar = row_h // 4
            pygame.draw.rect(s, team_color(t), (card.x + 60, y + bar, 8, row_h - 2 * bar))
            text(s, self.club_name(t), card.x + 82, y, size, TEXT, bold=True, h=row_h)
            gp = r["gp"]
            vals = [r["w"], r["l"], f"{r['pct']:.3f}".lstrip("0") if gp else "-",
                    "-" if r.get("gb", 0) == 0 else f"{r['gb']:g}", r["l10"] if gp else "-", r["strk"] or "-",
                    f"{r['pf'] / gp:.1f}" if gp else "-", f"{r['pa'] / gp:.1f}" if gp else "-",
                    f"{(r['pf'] - r['pa']) / gp:+.1f}" if gp else "-", r["left"],
                    sim.TEAM_NAMES.get(parent, "-") if parent else "-"]
            cx = card.x + 28 + name_w
            for (label, cw), v in zip(cols, vals):
                cx += cw
                text(s, str(v), cx - 8, y, min(17, size), TEXT, align="right", h=row_h)
            y += row_h
        if comp == "opener" and st.get("opener_champ"):
            text(s, f"Won by the {self.club_name(st['opener_champ'])}", card.x + 28, y + 16, 18, SOFT, bold=True)

    def draw_other_playoffs(self, s, card, st):
        if st["league"] in self.college_leagues():
            self.draw_ncaa(s, card, st)
            return
        po = st.get("playoffs")
        if not po:
            start = st["playoffs_start"]
            text(s, f"Top {st['playoff_teams']} make it. The playoffs start {start.strftime('%b')} {start.day}.",
                 card.x + 28, card.y + 84, 18, SOFT)
            rows = self.other_table(st["league"], "reg", st)[:st["playoff_teams"]]
            for i, r in enumerate(rows):
                text(s, f"{i + 1}.  {self.club_name(r['team'])}   ({r['w']}-{r['l']})", card.x + 28, card.y + 130 + i * 40,
                     19, TEXT, bold=True)
            return
        y = card.y + 84
        names = {0: "Semifinals", 1: "Final"} if len(st["series"]) == 2 else {}
        for rnd in range(po["round"] + 1):
            series = po["series"] if rnd == po["round"] else po.setdefault("past", {}).get(rnd, [])
            if not series:
                continue
            text(s, names.get(rnd, f"Round {rnd + 1}").upper(), card.x + 28, y, 14, SOFT, bold=True)
            y += 28
            for x in series:
                hi, lo = x["high"], x["low"]
                score = f"{x['wins'][hi]}-{x['wins'][lo]}" if x["length"] > 1 else \
                    next((f"{g['score'][0]}-{g['score'][1]}" for g in x.get("games", []) if g["score"]), "")
                tag = f"   ·   {abbr(x['winner'])} win" if x["winner"] else ""
                text(s, f"({po['seeds'].index(hi) + 1}) {self.club_name(hi)}  vs  ({po['seeds'].index(lo) + 1}) "
                        f"{self.club_name(lo)}   {score}{tag}", card.x + 28, y, 19, TEXT, bold=True)
                y += 36
            y += 16
        if st.get("champion"):
            text(s, f"Champions: {self.club_name(st['champion'])}", card.x + 28, y + 8, 22, TEXT, bold=True)


# ---------------------------------------------------------------------------------------------------------------
# Development: daily for your league, in a few big steps for everyone else
# ---------------------------------------------------------------------------------------------------------------
DEV_STEP = 14       # days per catch-up step (14 matches day-by-day development within noise, ~12x faster)


class DevSplitMixin:
    def dev_fluid(self, p):
        """Develops every day: players in your league (an NBA team's players, its draft rights and stashed picks).
        A national team save (International) has no league: everyone catches up in big steps (much faster)."""
        if self.__dict__.get("national") is not None:
            return False
        lid = self.user_league()
        if lid == sim.top_league():
            return p.team in self.teams or (not p.team or p.team not in sim.TEAMS) and self.rights_team(p) in self.teams
        club = p.__dict__.get("assigned")       # NBA guys playing in your G League develop every day too
        return sim.team_league(p.team) == lid or bool(club and sim.team_league(club) == lid)

    def lower_stats(self):
        """player id -> (G League minutes per game of his own team's schedule, (TS% vs the G League, attempts)),
        this season: what development counts at development.LOWER's weights."""
        c = self.__dict__.get("_lower")
        if c and c[0] == self.today:
            return c[1]
        sec, pts, tsa, lg = {}, {}, {}, {}
        team_games = {}
        for g in self.schedule:
            if g.get("result") and not g.get("allstar"):
                for t in (g["home"], g["away"]):
                    team_games[t] = team_games.get(t, 0) + 1
        for lid in self.other_leagues():
            st = self.__dict__.get("other", {}).get(lid)
            lp = lt = 0.0
            for g in (st["games"] if st else []):
                res = g.get("result")
                if not res:
                    continue
                for side in (res.home, res.away):
                    team_games[side.id] = team_games.get(side.id, 0) + 1
                    for pid, b in side.box.items():
                        if b.sec <= 0:
                            continue
                        a = b.fga + 0.44 * b.fta
                        sec[pid] = sec.get(pid, 0) + b.sec
                        pts[pid] = pts.get(pid, 0) + b.pts
                        tsa[pid] = tsa.get(pid, 0) + a
                        lg[pid] = lid
                        lp += b.pts
                        lt += a
            lg[("ts", lid)] = lp / (2 * lt) if lt else None
        out = {}
        for pid, s in sec.items():
            try:
                p = self.player_by_id(pid)
            except KeyError:            # a placeholder from an earlier season
                continue
            n = team_games.get(p.team) if p else None
            if not n:
                continue
            lts = lg.get(("ts", lg[pid]))
            shoot = (pts[pid] / (2 * tsa[pid]) - lts, tsa[pid]) if tsa[pid] and lts else None
            out[pid] = (s / 60 / n, shoot)
        self._lower = (self.today, out)
        return out

    def dev_split(self, mpg, shooting, reps, off):
        """Today's daily-development players. Whoever just joined your league catches up first; whoever left
        starts waiting for his next catch-up. Catch-ups for everyone else on their days."""
        fluid = [p for p in self.league.players if self.dev_fluid(p)]
        ids = {p.id for p in fluid}
        prev = self.__dict__.get("fluid_prev")
        if prev is None:              # first day (or an older save): everyone's up to date as of today
            for p in self.league.players:
                p.dev_last = self.today
        else:
            joined = [p for p in fluid if p.id not in prev]
            if joined:
                self.dev_catch_up(joined, self.today)
            for p in self.league.players:
                if p.id in prev and p.id not in ids:
                    p.dev_last = self.today
        self.fluid_prev = ids
        md = (self.today.month, self.today.day)
        if md in ((7, 1), (10, 1)):           # the NBA's season (July 1) and everyone's summer (Oct 1)
            self.dev_catch_up([p for p in self.league.players if p.id not in ids], self.today)
        return fluid

    def league_minutes(self, lid):
        """(mpg, reps) this season for a league's players: player id -> minutes a game / reps a game."""
        if lid == sim.top_league():
            games = [g for g in self.schedule if g.get("result")]
        else:
            st = self.__dict__.get("other", {}).get(lid)
            games = [g for g in (st["games"] if st else []) if g.get("result")]
        sec, gp = {}, {}
        team_games = {}
        for g in games:
            for side in (g["result"].home, g["result"].away):
                team_games[side.id] = team_games.get(side.id, 0) + 1
                for pid, b in side.box.items():
                    sec[pid] = sec.get(pid, 0) + b.sec
        mpg = {}
        for p in self.league.players:
            n = team_games.get(p.team)
            if n:
                mpg[p.id] = sec.get(p.id, 0) / 60 / n
        return mpg, self.season_reps(games)

    def dev_off(self, p, day):
        """Is his season over on `day` (summer work instead of games)?"""
        lid = sim.team_league(p.team)
        if lid not in (None, sim.top_league()):
            st = self.__dict__.get("other", {}).get(lid)
            if st and st["season"] == C.season_of(day) and st["games"]:
                first = st["games"][0]["date"] - datetime.timedelta(days=21)
                last = max(g["date"] for g in st["games"])
                if st["champion"] is None:
                    last = max(last, st["playoffs_start"] + datetime.timedelta(days=10))
                return not (first <= day <= last)
        season = C.season_of(day)
        return not (datetime.date(season, 10, 1) <= day <= datetime.date(season + 1, 5, 31))

    def dev_catch_up(self, players, until):
        """Development for players who haven't had it since their dev_last: in DEV_STEP-day steps up to `until`."""
        if not self.dev or not players:
            return
        stats = {lid: self.league_minutes(lid) for lid in [1] + self.other_leagues()}
        lower = self.lower_stats()
        nba_mpg = stats[1][0]

        def reps_of(p):
            for lid in stats:
                r = stats[lid][1].get(p.id)
                if r:
                    return r
            return None
        groups = {}
        for p in players:
            last = p.__dict__.get("dev_last") or until
            if last < until:
                groups.setdefault(last, []).append(p)
            p.dev_last = until
        keep = self.dev.date
        try:
            for start, group in sorted(groups.items()):
                day = start
                for p in group:
                    p.unsigned = C.is_free_agent(p, self.teams) or bool(p.info.get("retired"))
                    p.mentor_boost = 1.0 if p.unsigned else self.coach_dev_mult(p.team, self.exact_age(p))
                    p.coach_skill = None if p.unsigned else self.coach_skill_mults(p.team)
                while day < until:
                    step = min(DEV_STEP, (until - day).days)
                    day += datetime.timedelta(days=step)
                    self.dev.date = day

                    def age(p, d=day):
                        b = self.exact_age(p)
                        return None if b is None else b - (self.today - d).days / 365.25

                    # NBA minutes, plus G League minutes at development.LOWER's weights
                    self.dev.day(group, age, lambda p: nba_mpg.get(p.id) if p.team in self.teams else None, None, None,
                                 reps_of, lambda p, d=day: self.dev_off(p, d), dt=step, lower_of=lambda p: lower.get(p.id))
                    for p in group:          # re-rated each step, so a season report mid catch-up shows the real change
                        self.league.rate_player(p)
        finally:
            self.dev.date = keep
        for p in players:
            self.league.rate_player(p)
