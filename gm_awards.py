"""Awards: the awards tab (awards.py) voted the day after the regular season ends. Winners go in the news, in
self.awards_history and on each player's Career view.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *
import awards as AW
import career as CA

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too

AWARD_RATINGS = dict(clutch_off=0.7)   # rclutch: 70% shot making and creation, 30% focus and confidence


AWARD_GM = dict(rep=3.0, owner=6.0)      # Executive of the Year: + GM reputation, + his owner's score


# Fame from awards and postseason runs (awards tab fame column):
#   gain = fame x market x role x (100 - his fame) / room
#   market = (his team's metro population / the league's median) ^ fameMarketPower (leagues tab), kept between
#            market_min and market_max: the Knicks about 4x, the Bucks about 0.4x, so New York counts ~10x Milwaukee
#   role   = team results only (CHAMP, FINALIST, FINALFOUR): his minutes rank on the team in those games, the top
#            3 get all of it, the next 3 40%, the rest a tenth (stars get famous from a run, role players barely)
#            DRAFTED: 1 / sqrt(pick), so #1 gets all of it, #10 about a third, #60 an eighth
#   room   = how much room he has left to get famous: a 60-fame role player gets 80% of it, a 95-fame star 10%
FAME = dict(room=50.0, market_min=0.3, market_max=4.0, power=0.9, top=100.0, roles=(3, 3), role_mid=0.4, role_low=0.1)


class AwardsMixin:
    # ----- fame -----
    def fame_value(self, aid, league):
        """The awards tab's fame for an award id in a league (conference finals MVPs ECFMVP/WCFMVP: CFMVP)."""
        rows = {a["id"]: a for a in self.award_list(league)}
        a = rows.get(aid) or (rows.get("CFMVP") if aid.endswith("CFMVP") else None)
        return a.get("fame", 0.0) if a else 0.0

    def fame_market(self, tid, league):
        """How much a market multiplies fame: (metro population / the league's median) ^ fameMarketPower."""
        import league_rules as LR
        cache = self.__dict__.setdefault("_fame_market", {})
        if league not in cache:
            def pop(t):
                lid_ = str(sim.TEAMS.get(t, {}).get("locationID", "")).strip()
                loc = sim.LOCATIONS.get(lid_) or sim.LOCATIONS.get(int(lid_) if lid_.isdigit() else lid_)
                try:
                    return float(str((loc or {}).get("greaterPopulation") or 0).replace(",", ""))
                except ValueError:
                    return 0.0
            pops = sorted(x for x in (pop(t) for t in sim.TEAMS if sim.team_league(t) == league) if x > 0)
            med = pops[len(pops) // 2] if pops else 0.0
            try:
                power = float(LR.load()[0].get(league, {}).get("fameMarketPower") or FAME["power"])
            except ValueError:
                power = FAME["power"]
            cache[league] = (med, power, pop)
        med, power, pop = cache[league]
        p_ = pop(tid) if tid is not None else 0.0
        if not med or not p_:
            return 1.0
        return max(FAME["market_min"], min(FAME["market_max"], (p_ / med) ** power))

    def add_fame(self, p, aid, league, team=None, role=1.0):
        """He won aid (or his team got that far): his fame goes up (see FAME)."""
        if p is None or getattr(p, "placeholder", False):
            return 0.0
        base = self.fame_value(aid, league)
        if base <= 0 or role <= 0:
            return 0.0
        now = abs(p.s("fame")) if "fame" in p.stats else 50.0
        gain = base * self.fame_market(team if team is not None else p.team, league) * role * \
            max(0.0, FAME["top"] - now) / FAME["room"]
        new = min(FAME["top"], now + gain)
        sign = -1 if p.stats.get("fame", 0) < 0 else 1
        p.stats["fame"] = sign * round(new, 1)
        p.info["fame"] = str(round(new, 1))
        return gain

    def decay_fame(self):
        """New season: everyone's fame fades by his league's fameDecay (leagues tab): fame x (1 - decay). Players
        with no team use the top league's. Awards and postseason runs are what keep it up."""
        import league_rules as LR
        rules = LR.load()[0]
        def decay(lid):
            try:
                return max(0.0, min(1.0, float(rules.get(lid, {}).get("fameDecay") or 0)))
            except ValueError:
                return 0.0
        top = sim.top_league()
        for p in self.league.players:
            if getattr(p, "placeholder", False) or "fame" not in p.stats:
                continue
            d = decay(sim.team_league(p.team) if p.team is not None else top)
            if d <= 0:
                continue
            new = round(abs(p.s("fame")) * (1 - d), 1)
            p.stats["fame"] = (-1 if p.stats["fame"] < 0 else 1) * new
            p.info["fame"] = str(new)

    def team_roles(self, tid, games):
        """player id -> his share of a team result: by minutes in these games (see FAME)."""
        sec = {}
        for g in games:
            res = g.get("result")
            if not res or tid not in (g["home"], g["away"]):
                continue
            side = res.home if g["home"] == tid else res.away
            for pid, b in getattr(side, "box", {}).items():
                sec[pid] = sec.get(pid, 0) + b.sec
        order = sorted(sec, key=sec.get, reverse=True)
        top, mid = FAME["roles"]
        return {pid: 1.0 if i < top else FAME["role_mid"] if i < top + mid else FAME["role_low"] for i, pid in enumerate(order)}

    def team_fame(self, tid, aid, league, games):
        """Everyone on tid's roster gets a team result's fame, by his role in these games."""
        roles = self.team_roles(tid, games)
        for p in self.league.team(tid):
            self.add_fame(p, aid, league, tid, roles.get(p.id, FAME["role_low"] / 2))

    def award_list(self, league=None):
        """The awards tab's rows for a league (default the top league)."""
        lid = league or sim.top_league()
        cache = self.__dict__.setdefault("_awards_by", {})
        if lid not in cache:
            cache[lid] = AW.load(league_id=lid)
        return cache[lid]

    def award_lines(self, league=None):
        """player id -> his regular season so far in a league (all teams there), the way the awards tab reads it.
        league: default the top league; another league (the G League) reads its own season (its Tip-Off games
        and regular season). G League placeholders aren't players, so they never show up."""
        top = sim.top_league()
        lid = league or top
        if lid == top:
            games = [g for g in self.schedule if g["result"] and not g.get("playoff")]
            win = {r["team"]: r["pct"] for r in self.standings()}
        else:
            st = (self.__dict__.get("other") or {}).get(lid) or {}
            games = [g for g in st.get("games", []) if g.get("result") and g.get("comp") in ("reg", "opener")]
            win = {r["team"]: r["pct"] for r in self.other_table(lid, "reg")} if st else {}
        tot, games_by_team = {}, {}
        for g in games:
            res = g["result"]
            for side in (res.home, res.away):
                for pid, b in side.box.items():
                    if b.sec <= 0:
                        continue
                    t = tot.setdefault(pid, dict.fromkeys(["gp", "sec", "pts", "fga", "fg", "tpa", "tp", "fta", "ft",
                                                           "orb", "drb", "ast", "stl", "blk", "tov", "dfga", "dfg",
                                                           "rfga", "rfg", "dposs", "dpts", "gs", "cpts", "cfga", "cfg",
                                                           "cfta", "cft", "cast", "ctov", "creb", "cstl", "cblk",
                                                           "cgame", "cwin", "pf"], 0))
                    t["gp"] += 1
                    t["quick"] = t.get("quick", 0) + bool(getattr(res, "quick", False))
                    for k in t:
                        if k not in ("gp", "quick"):
                            t[k] += getattr(b, k)
                    gt = games_by_team.setdefault(pid, {})
                    gt[side.id] = gt.get(side.id, 0) + 1
        team_games = {}
        for g in games:
            for t in (g["home"], g["away"]):
                team_games[t] = team_games.get(t, 0) + 1
        # league averages and each team's defensive rating (points allowed per 100 possessions); every
        # possession is on five defenders' lines, so a team's total is its players' sum / 5
        lg = {k: sum(t[k] for t in tot.values()) for k in ("dfga", "dfg", "rfga", "rfg", "dposs", "dpts")}
        lg_dfg = lg["dfg"] / lg["dfga"] if lg["dfga"] else 0.47
        lg_rfg = lg["rfg"] / lg["rfga"] if lg["rfga"] else 0.62
        lg_drtg = 100 * lg["dpts"] / lg["dposs"] if lg["dposs"] else 112.0
        team_d = {}
        for pid, t in tot.items():
            for tid, n in games_by_team[pid].items():
                d = team_d.setdefault(tid, [0.0, 0.0])
                share = n / t["gp"]                      # a traded player's possessions split by games
                d[0] += t["dpts"] * share
                d[1] += t["dposs"] * share
        tdrtg = {tid: 100 * d[0] / d[1] if d[1] else lg_drtg for tid, d in team_d.items()}
        rdef, rclutch = self.award_ratings()
        rteam, rdisc, rlead = self.award_z("teamWork"), self.award_z("playDiscipline"), self.award_z("leadership")
        out = {}
        active = {q.id: q for q in self.league.players}
        last = CA.season_label(self.schedule_season(games or self.schedule) - 1)
        for pid, t in tot.items():
            p = active.get(pid)
            if p is None:
                continue
            gp = t["gp"]
            team = max(games_by_team[pid].items(), key=lambda kv: kv[1])[0]
            tsa = t["fga"] + 0.44 * t["fta"]
            out[pid] = dict(gp=gp, mpg=t["sec"] / 60 / gp, minutes=t["sec"] / 60, gs=t["gs"], bench=(gp - t["gs"]) / gp, pts=t["pts"] / gp, reb=(t["orb"] + t["drb"]) / gp,
                            ast=t["ast"] / gp, stl=t["stl"] / gp, blk=t["blk"] / gp, tov=t["tov"] / gp,
                            ts=t["pts"] / (2 * tsa) if tsa else 0.0, fg=t["fg"] / t["fga"] if t["fga"] else 0.0,
                            tp=t["tp"] / t["tpa"] if t["tpa"] else 0.0, ft=t["ft"] / t["fta"] if t["fta"] else 0.0,
                            win=win.get(team, 0.5), team=team, conf=sim.team_conference(team),
                            gpshare=gp / max(1, team_games.get(team, gp)), pf=t["pf"] / gp,
                            rteam=rteam.get(pid, 0.0), rdisc=rdisc.get(pid, 0.0), rlead=rlead.get(pid, 0.0),
                            dfga=t["dfga"] / gp, dfg=t["dfg"] / t["dfga"] if t["dfga"] else lg_dfg,
                            stops=(lg_dfg * t["dfga"] - t["dfg"]) / gp,            # misses forced above average, a game
                            rimfga=t["rfga"] / gp, rimfg=t["rfg"] / t["rfga"] if t["rfga"] else lg_rfg,
                            rimstops=(lg_rfg * t["rfga"] - t["rfg"]) / gp,
                            ond=lg_drtg - (100 * t["dpts"] / t["dposs"] if t["dposs"] else lg_drtg),
                            tdef=lg_drtg - tdrtg.get(team, lg_drtg),
                            rookie=self.experience(p, lid) == 0, yrs=self.experience(p, lid),
                            # clutch: season totals in the last 5 minutes within 5 (see game_sim.CLUTCH)
                            cpts=t["cpts"], cast=t["cast"], ctov=t["ctov"], creb=t["creb"], cstl=t["cstl"],
                            cblk=t["cblk"], cgp=t["cgame"], cwins=t["cwin"], closses=t["cgame"] - t["cwin"],
                            ctsa=t["cfga"] + 0.44 * t["cfta"],
                            cts=t["cpts"] / (2 * (t["cfga"] + 0.44 * t["cfta"])) if t["cfga"] + t["cfta"] else 0.0,
                            # games that were quick box score sims (not your league): the awards lean on his
                            # ratings in proportion, since those box scores don't see who really defended or closed
                            quick=t.get("quick", 0) / gp, rdef=rdef.get(pid, 0.0), rclutch=rclutch.get(pid, 0.0))
            out[pid].update(self.previous_season(p, last, lid))
        return out

    def award_z(self, stat):
        """player id -> a rating in league standard deviations (0 = average)."""
        ps = self.league.players
        if not ps:
            return {}
        vals = {p.id: p.s(stat) for p in ps}
        m = sum(vals.values()) / len(vals)
        sd = (sum((v - m) ** 2 for v in vals.values()) / len(vals)) ** 0.5 or 1.0
        return {k: (v - m) / sd for k, v in vals.items()}

    def award_ratings(self):
        """(rdef, rclutch): player id -> his defense and his closing ability from ratings, in league standard
        deviations (0 = average, +2 = elite). Defense is what the engine defends with (def_comp); clutch is
        creating and making shots (off_comp) with some focus and confidence."""
        ps = self.league.players
        if not ps:
            return {}, {}

        def z(vals):
            m = sum(vals.values()) / len(vals)
            sd = (sum((v - m) ** 2 for v in vals.values()) / len(vals)) ** 0.5 or 1.0
            return {k: (v - m) / sd for k, v in vals.items()}
        d = z({p.id: p.def_comp for p in ps})
        o = z({p.id: p.off_comp for p in ps})
        nerve = z({p.id: (p.s("focus") + p.s("confidence")) / 2 for p in ps})
        return d, {k: AWARD_RATINGS["clutch_off"] * o[k] + (1 - AWARD_RATINGS["clutch_off"]) * nerve[k] for k in o}

    def previous_season(self, p, label, league=None):
        """His best season up to and including `label` (all teams together), as prev_* stats: Most Improved
        compares this year to his best year, so a bounce back from a down year or two isn't an improvement.
        Only seasons of 20+ games count. All 0 if he doesn't have one."""
        keys = dict(mpg="mp", pts="p", reb="r", ast="a", stl="s", blk="b", tov="to", fg="fg")
        seasons = {}
        top = sim.top_league()
        lid = league or top
        for r in self.career_of(p):
            if r.get("gp") and r["season"] <= label and (r.get("lg") or top) == lid:     # that league's seasons only
                seasons.setdefault(r["season"], []).append(r)
        out = {"prev_" + k: 0.0 for k in AW.PREV}
        best, best_score = None, None
        for rows in seasons.values():
            gp = sum(r["gp"] for r in rows)
            if gp < 20:
                continue
            line = {"prev_gp": gp}
            for k, ck in keys.items():
                have = [r for r in rows if r.get(ck) is not None]
                g = sum(r["gp"] for r in have)
                v = sum(r[ck] * r["gp"] for r in have) / g if g else 0.0
                line["prev_" + k] = v / 100 if k == "fg" else v          # career FG% is 0-100, awards use 0-1
            score = (line["prev_pts"] + 0.75 * line["prev_reb"] + 1.3 * line["prev_ast"] + 1.5 * line["prev_stl"]
                     + 1.5 * line["prev_blk"] - line["prev_tov"] + 30 * (line["prev_fg"] - 0.45))
            if best_score is None or score > best_score:
                best, best_score = line, score
        if best:
            out.update(best)
        return out

    def give_awards(self, league=None):
        """The day after a league's regular season: vote its awards on the awards tab (default the top league)."""
        top = sim.top_league()
        lid = league or top
        if lid == top:
            season = CA.season_label(self.schedule_season(self.schedule))
        else:
            season = CA.season_label((self.__dict__.get("other") or {})[lid]["season"])
        hist = self.__dict__.setdefault("awards_history", {})
        season_awards = [a for a in self.award_list(lid) if not a.get("when") and a.get("subject") != "result"]
        # (the dated ones are voted on their day; result rows aren't voted, see add_fame)
        if not season_awards or any(a["id"] in hist.get(season, {}) for a in season_awards):
            return
        coach_awards = [a for a in season_awards if a.get("subject") in ("coach", "gm")]      # won by a team's coach / GM
        season_awards = [a for a in season_awards if a.get("subject") not in ("coach", "gm")]
        lines = self.award_lines(lid)
        rng = random.Random(hash((self.today.toordinal(), 31, lid)))
        results = AW.vote(season_awards, lines, rng)
        hist.setdefault(season, {})
        names = []
        for a in season_awards:
            winners = results.get(a["id"], [])
            hist[season][a["id"]] = [(pid, self.player_by_id(pid).name, round(s, 1)) for pid, s in winners]
            for pid, _ in winners:
                p = self.player_by_id(pid)
                p.__dict__.setdefault("awards", []).append((season, a["id"], a["name"]))
                self.add_fame(p, a["id"], lid, lines[pid].get("team"))
            who = ", ".join(f"{self.player_by_id(pid).name} ({abbr(lines[pid]['team'])})" for pid, _ in winners)
            if a.get("by_conf") and winners and a["id"] != "ALLSTAR":      # per conference: say which is which
                by = {}
                for pid, _ in winners:
                    by.setdefault(lines[pid].get("conf"), []).append(
                        f"{self.player_by_id(pid).name} ({abbr(lines[pid]['team'])})")
                who = "; ".join(f"{self.conf_name(c) if c is not None else 'Other'}: {', '.join(v)}" for c, v in by.items())
            if who:
                self.transactions.append((self.today, f"{season} {a['name']}: {who}", "award"))
                names.append(f"{a['name']}: {who}")
        names += self.give_coach_awards(season, coach_awards, rng, lid)
        if names:
            self.notice = ("Awards: " + " · ".join(names[:2]) + (" (more in News)" if len(names) > 2 else ""), self.today)

    def coach_lines(self, league=None):
        """team id -> its season for the coach awards: wins, losses, expected (opening night's expected wins; in a
        league without preseason expectations, the G League, half its games)."""
        top = sim.top_league()
        lid = league or top
        out = {}
        for r in (self.standings() if lid == top else self.other_table(lid, "reg")):
            if not r["gp"]:
                continue
            exp = self.expected_wins(r["team"]) if lid == top else r["gp"] / 2
            prev = self.prev_season_wins(r["team"], r["gp"]) if lid == top else None
            out[r["team"]] = dict(wins=r["w"], losses=r["l"], expected=exp,
                                  prev_wins=exp if prev is None else prev,
                                  win=r["pct"], gp=r["gp"], conf=sim.team_conference(r["team"]))
        return out

    def prev_season_wins(self, tid, gp):
        """Last season's regular season wins (scaled to this season's games), or None if the save hasn't got it."""
        past = (self.__dict__.get("past_seasons") or [])[-1:] 
        games = [g for g in (past[0].get("schedule") or []) if g.get("score") and not g.get("playoff") and not g.get("playin")] if past else []
        w = n = 0
        for g in games:
            if tid in (g["home"], g["away"]):
                hs, as_ = g["score"]
                n += 1
                w += (hs > as_) == (g["home"] == tid)
        return w * gp / n if n else None

    def give_coach_awards(self, season, awards, rng, league=None):
        """Coach awards (subject coach on the awards tab): voted on team lines, won by the team's head coach."""
        hist = self.awards_history.setdefault(season, {})
        names = []
        if not awards:
            return names
        results = AW.vote(awards, self.coach_lines(league), rng)
        for a in awards:
            got = []
            gm_award = a.get("subject") == "gm"
            for tid, s in results.get(a["id"], []):
                if gm_award and tid == self.team:            # you: your reputation and your owner
                    self.__dict__.setdefault("my_awards", []).append((season, a["id"], a["name"]))
                    self.gm_rep_change(tid, AWARD_GM["rep"])
                    if tid in self.owners():
                        self.owners()[tid]["score"] += AWARD_GM["owner"]
                    got.append((tid, "You", round(s, 1)))
                    continue
                c = self.league.gm(tid) if gm_award else self.league.coaches.get(tid)
                if c is None:
                    continue
                c.__dict__.setdefault("awards", []).append((season, a["id"], a["name"]))
                if gm_award:                                  # it lifts his reputation and his owner's view of him
                    self.gm_rep_change(tid, AWARD_GM["rep"])
                    if tid in self.owners():
                        self.owners()[tid]["score"] += AWARD_GM["owner"]
                got.append((tid, c.name, round(s, 1)))
            hist[a["id"]] = got
            lines = self.coach_lines(league)
            top = not league or league == sim.top_league()
            if gm_award:
                who = ", ".join(f"{name} ({abbr(tid)}, {lines[tid]['wins']}-{lines[tid]['losses']}, "
                                f"{lines[tid]['wins'] - lines[tid]['prev_wins']:+.0f} wins on last season)" for tid, name, _ in got)
            else:
                who = ", ".join(f"{name} ({abbr(tid)}, {lines[tid]['wins']}-{lines[tid]['losses']}"
                                + (f", expected {lines[tid]['expected']:.0f} wins)" if top else ")") for tid, name, _ in got)
            if who:
                self.transactions.append((self.today, f"{season} {a['name']}: {who}", "award"))
                names.append(f"{a['name']}: {who}")
        return names

    def awards_in(self, p, season):
        """His awards for one season, short (MVP, ALLNBA1...)."""
        out = [aid for s, aid, _ in getattr(p, "awards", []) if s == season]
        for r in self.career_of(p):          # seasons before the save: the sheet's careerStats (aw...)
            if r.get("season") == season:
                out += [a for a in r.get("aw", []) if a not in out]
        return out

    def add_experience(self):
        """July 1: everyone who played in the season that just ended gets another year in each league he played in."""
        played = {}          # player id -> leagues he played in
        def note(games, lid):
            for g in games:
                res = g.get("result")
                if res:
                    for side in (res.home, res.away):
                        for pid, b in side.box.items():
                            if b.sec > 0:
                                played.setdefault(pid, set()).add(lid)
        note(self.schedule, sim.top_league())
        ended = C.season_of(self.today) - 1
        for lid, st in (self.__dict__.get("other") or {}).items():
            if st and st.get("season") == ended:
                note(st["games"], lid)
        for p in self.league.players:          # college: a year on the roster is a year of eligibility, games or not
            lid = sim.team_league(p.team)
            if DR.outside_kind(lid) == "college":
                played.setdefault(p.id, set()).add(lid)
        for p in self.league.players:
            if p.id in played:
                years = sim.exp_map(p.info.get("experience"))
                for lid in played[p.id]:
                    years[lid] = years.get(lid, 0) + 1
                p.info["experience"] = sim.exp_text(years)
