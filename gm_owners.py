"""Owners: each club's ownership (the owners tab) sets goals for its GM every season and keeps an owner score.

The owners tab: teamID, ownership, netWorth ($ billions), frugalness, ambition, patience, involvement (0-100).
A club without a row (most G League teams) answers to its NBA affiliate's owner; anyone else gets average owners.

Goals (set on opening night, named and specific):
  - the main one, from the roster's expected wins pushed up by ambition: win the title, reach the Finals, the
    conference finals, win a series, make the playoffs, make the play-in, or (a bad roster) win N games.
    A hands-off owner says it vaguely ("Be competitive"), an involved one spells it out ("Make the playoffs").
  - more involved owners add specific asks, only when they make sense: extend the franchise star (a real star on an
    expiring deal), stay under the tax / get under the second apron (frugal, and the payroll is near it), make the
    young star a full-time starter or develop him into an All-Star (a real prospect), land an All-Star-level player
    (ambitious owner, good team without a second star), add first-round picks (bad roster, patient owner), find a new
    head coach (yours only: missed last year's goal, ambitious owner; AI teams already fire coaches on their own).
    involvement under 35: just the main goal; under 60: +1; under 80: +2; else +3.
Score: every GM starts at OWNER["start"]. A goal met adds its weight, a missed one takes it away (the main goal by
how many levels it missed, and beating it by a lot earns a bonus). Losses shrink with the owner's patience and the GM's
reputation (Riley and Presti have a cushion), and a GM's first season counts half.
Fired: at the season's end (and July 10, when the re-sign asks are judged) a GM below the owner's line is fired:
  line = OWNER["line"] + (50 - patience) * OWNER["line_patience"]   (an impatient owner fires sooner)
An AI team hires a new GM, who may bring in his own coach. You: the owner fires you (you can keep going anyway).

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

import csv as _csv_mod
import zlib

from game_common import *
import contracts as C

RULE_MODULES.append(sys.modules[__name__])

OWNER = dict(
    start=55.0,            # a new GM's score
    line=32.0,             # fired below this...
    line_patience=0.2,     # ...+ this per point of patience under 50 (- over 50)
    main=10.0,             # main goal: met adds this...
    main_level=10.0,       # ...missed takes this per level short
    club_win=0.40,         # affiliate objective: win this share of games at ambition 50...
    club_win_amb=0.20,     # ...plus this per 50 points of ambition above 50 (kept 30% to 60%)
    main_bonus=3.0,        # ...beating it adds this per level (up to 2)
    keep=8.0,              # extend / re-sign the franchise star
    tax=6.0,               # stay under the tax / get under the second apron
    young=6.0,             # make the young star a starter / an All-Star
    addstar=8.0,           # land an All-Star-level player
    picks=5.0,             # add first-round picks
    coach=5.0,             # find a new head coach
    patience_loss=(1.5, 1.0),   # losses x (a - b * patience / 100): 1.3 at patience 20, 0.6 at 90
    rep_from=60.0, rep_per=80.0, rep_floor=0.5,   # losses x (1 - (rep - 60) / 80), at least 0.5
    honeymoon=0.5,         # a GM's first season: losses x this
    ambition_step=20.0,    # main goal: one level higher per this much ambition over 60
    ambition_reach=2,      # ...but never more than this many levels past what the roster should do
    tab_reach=1,           # goals-tab clubs (colleges): ambition pushes the main goal at most this many levels
    young_age=22,          # "play X" asks: players this age or younger
    keep_age=32,           # "extend X": his best players this age or younger with an expiring deal
    keep_day=(7, 10),      # re-sign asks are judged on this day (after the July re-signing window opens)
    default=dict(netWorth=2.0, frugalness=50, ambition=50, patience=50, involvement=50),
    # budget (payroll the owner will pay, as a multiple of the league's cap):
    #   wealth   = 40 + 15 x log2(net worth in $B), 0..100   ($1B = 40, $2B = 55, $10B = 90, $40B+ = 100)
    #   spending = wealth x (1.2 - frugalness / 100)
    #   budget   = cap x (base + per_spend x (spending - 50) + direction x window)   window: -1 rebuilding .. +1 contending
    # never below the league's minimum payroll
    budget_base=1.10, per_spend=0.0025, direction=0.13,
    budget_weight=6.0,     # every GM's standing goal: stay within the budget (met: + this)
    # over it: what it really cost the owner past his budget (salaries + luxury tax, see contracts.real_cost), in $M,
    # x over_per_m x (0.5 + frugalness / 100). The tax makes the 2nd apron brutal: a $162M-budget Grizzlies team at the
    # 2nd apron costs ~$110M more than budgeted = -75 points (gone); $5M over for an average owner = -3
    over_per_m=0.6,
    staff_share=0.12,      # the staff budget (head coach, assistants, and you on your team): this share of the payroll budget
    # reputation (every GM, you too: you start at my_rep_start): after the season it moves by rep_gain x the owner points
    # the season's goals earned (+-rep_max at most), +rep_title for a title; fired: -rep_fired
    my_rep_start=60.0, rep_gain=0.2, rep_max=6.0, rep_title=4.0, rep_fired=5.0,
)
# AI GMs (their staff-tab stats, 50 = average; your team has no AI GM). b = (business - 50) / 50 etc.
GM = dict(
    # talent evaluation (the team's pro scouting, GM included): how far off its read of a player is (sd, value
    #   points): see x (100 - talent) / 50. Talent 95: +-0.15  75: +-0.75  50: +-1.5 (so up to about +-3)
    #   A new read each season.
    see=1.5,
    # ...and in the draft: his board leans this share toward a prospect's real upside (instead of the consensus)
    # at talent 100 (none at 50 and below), and his board's noise is x (0.3 + 1.4 x (100 - talent) / 100)
    draft_truth=0.5,
    # riskTaking: how busy he is (trade talk weight x (0.5 + risk / 100), most trades a year x the same),
    # and how far ahead he needs to come out of a deal (risk 100: accepts deals this much closer to even)
    risk_edge=0.5,
)

# main goal levels: what the roster's expected wins say it should do
LEVELS = [(60, 6), (55, 5), (50, 4), (45, 3), (39, 2), (31, 1), (0, 0)]
GOAL_TEXT = {6: "Win the championship", 5: "Reach the Finals", 4: "Reach the conference finals",
             3: "Win a playoff series", 2: "Make the playoffs", 1: "Make the play-in", 0: "Win {n} games"}
VAGUE_TEXT = {6: "Contend for a title", 5: "Contend for a title", 4: "Be one of the best teams in the conference",
              3: "Make some noise in the playoffs", 2: "Be a playoff team", 1: "Be competitive", 0: "Show progress"}
_OWNERS = None


def owners_table():
    """The owners tab: {teamID: row}."""
    global _OWNERS
    if _OWNERS is None:
        _OWNERS = {}
        path = os.path.join(os.path.dirname(os.path.abspath(sim.__file__)), "data", "owners.csv")
        if os.path.exists(path):
            for r in _csv_mod.DictReader(open(path, newline="", encoding="utf-8")):
                r = {k.split("(")[0].strip(): v for k, v in r.items() if k}     # netWorth(billions) -> netWorth
                try:
                    _OWNERS[int(r["teamID"])] = r
                except (KeyError, ValueError):
                    pass
    return _OWNERS


_GOALS = None


def goals_table():
    """The goals tab: [row], each a goal one or more leagues can hand out (kind main / budget / talent, and a check)."""
    global _GOALS
    if _GOALS is None:
        path = os.path.join(os.path.dirname(os.path.abspath(sim.__file__)), "data", "goals.csv")
        _GOALS = list(_csv_mod.DictReader(open(path, newline="", encoding="utf-8"))) if os.path.exists(path) else []
    return _GOALS


def league_goals(lid):
    """The goals tab rows for league lid."""
    out = []
    for r in goals_table():
        ids = [x.strip() for x in str(r.get("leagues") or "").replace(";", ",").split(",")]
        if str(lid) in ids:
            out.append(r)
    return out


def _f(v, default=None):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


class OwnersMixin:
    # ----- who owns the club -----
    def owner(self, tid):
        """{ownership, netWorth, frugalness, ambition, patience, involvement} for a club: its row, else its NBA
        affiliate's (a G League team), else average."""
        rows = owners_table()
        row = rows.get(tid)
        if row is None:
            parent = self.affiliate_of(tid) if hasattr(self, "affiliate_of") else None
            row = rows.get(parent) if parent is not None else None
        out = dict(OWNER["default"], ownership=(row or {}).get("ownership") or "Ownership",
                   type=((row or {}).get("type") or "").strip() or "person")     # person, company or institution
        for k in OWNER["default"]:
            try:
                out[k] = float((row or {}).get(k) or out[k])
            except ValueError:
                pass
        return out

    def owner_spending(self, tid):
        o = self.owner(tid)
        wealth = max(0.0, min(100.0, 40 + 15 * math.log2(max(0.01, o["netWorth"]))))
        return wealth * (1.2 - o["frugalness"] / 100)

    def owner_budget(self, tid):
        """The payroll the owner will pay this season (see OWNER: net worth, frugalness, and how hard the team is
        going for it)."""
        M = C.LEAGUE_MONEY
        m = OWNER["budget_base"] + OWNER["per_spend"] * (self.owner_spending(tid) - 50) + OWNER["direction"] * self.team_window(tid)
        return int(max(M["minimum_payroll"], M["cap"] * m))

    def budget_goal(self, tid):
        """Every GM's standing goal: stay within the budget (already over it when the goals are set: don't add more)."""
        budget, pay = self.owner_budget(tid), self.team_payroll(tid)
        limit = max(budget, pay)
        text_ = (f"Stay within the {C.money(budget, True)} budget" if pay <= budget
                 else f"Don't add payroll (budget {C.money(budget, True)}, payroll {C.money(pay, True)})")
        return dict(kind="budget", limit=limit, text=text_, weight=OWNER["budget_weight"], status="open")

    def staff_budget(self, tid):
        if tid not in self.teams:          # a G League (or other) club: a couple of top coaching salaries in its league
            return int(self.staff_max(tid) * 2.5)
        return int(self.owner_budget(tid) * OWNER["staff_share"])

    def owners(self):
        """Owner state: {team: {score, since, goals, history}}, set up the first time it's needed."""
        st = self.__dict__.get("owner_state")
        if st is None:
            st = self.owner_state = {}
        clubs = list(self.teams) + self.affiliate_clubs()
        if self.team is not None and self.team not in clubs:      # you run a club outside them (a college)
            clubs.append(self.team)
        for t in clubs:
            st.setdefault(t, dict(score=OWNER["start"], since=self.schedule_season(self.schedule), goals=[],
                                  season=None, history=[]))
        return st

    def is_affiliate(self, tid):
        """An affiliate: a club outside the top league with a parent team (same owner, affiliate objectives)."""
        return sim.team_league(tid) != sim.top_league() and self.affiliate_of(tid) is not None

    def affiliate_clubs(self):
        """Every affiliate club (the G League's 30)."""
        return [t for ts in self.__dict__.get("clubs", {}).values() for t in ts if self.is_affiliate(t)]

    # ----- goals -----
    def owner_level(self, wins):
        return next(lv for w, lv in LEVELS if wins >= w * GAMES_PER_TEAM / 82)

    def set_owner_goals(self):
        """Opening night: every owner sets this season's goals (normal team or affiliate, see make_goals)."""
        season = self.schedule_season(self.schedule)
        for t, st in self.owners().items():
            if st["season"] != season:
                st["season"], st["goals"] = season, self.make_goals(t)

    def club_games(self, tid):
        """Regular season games for an affiliate's league (leagues tab gamesPerTeam)."""
        from gm_gleague import _league_rows
        try:
            return int(float(_league_rows()[0].get(sim.team_league(tid), {}).get("gamesPerTeam") or 34))
        except ValueError:
            return 34

    def club_goals(self, tid):
        """Affiliate objective: win N games, N = games x (0.40 + 0.20 x (ambition - 50) / 50), kept 30% to 60%."""
        o = self.owner(tid)
        share = max(0.30, min(0.60, OWNER["club_win"] + OWNER["club_win_amb"] * (o["ambition"] - 50) / 50))
        n = int(round(self.club_games(tid) * share))
        return [dict(kind="club_wins", wins=n, text=f"Win {n} games", weight=OWNER["main"], status="open")]

    def club_season_end(self, tid, rows, champion):
        """The G League season's over: the affiliate GM's goals are judged, then the owner's verdict."""
        st = self.owners().get(tid)
        if not st or not st["goals"] or st["season"] is None:
            return
        me = next((r for r in rows if r["team"] == tid), None)
        for g in st["goals"]:
            if g["status"] != "open":
                continue
            if g["kind"] == "club_wins":
                ok = (me["w"] if me else 0) >= g["wins"] or tid == champion
                self.judge(tid, g, g["weight"] if ok else -OWNER["main_level"])
        st["history"].append(dict(season=st["season"], wins=me["w"] if me else 0,
                                  result="champion" if tid == champion else "lottery", score=round(st["score"], 1)))
        st["history"] = st["history"][-6:]
        self.owner_verdict(tid)

    def make_goals(self, tid):
        """Three objective types: a league with rows on the goals tab gets those (tab_goals), an affiliate gets
        club_goals, a normal team the ones below."""
        if league_goals(sim.team_league(tid)):
            return self.tab_goals(tid)
        if self.is_affiliate(tid):
            return self.club_goals(tid)
        o = self.owner(tid)
        exp = self.expected_wins(tid)
        base = self.owner_level(exp)
        lift = int(round((o["ambition"] - 60) / OWNER["ambition_step"]))
        reach = OWNER["ambition_reach"] if base >= 2 else 1     # a bad roster: an ambitious owner still won't ask for miracles
        level = max(0, min(6, base + max(-1, min(reach, lift))))
        vague = o["involvement"] < 35
        n = int(round(exp + 3 * (1 + lift))) if level == 0 else None
        text_ = (VAGUE_TEXT if vague else GOAL_TEXT)[level].format(n=n)
        goals = [dict(kind="main", level=level, wins=n, text=text_, weight=OWNER["main"], status="open"),
                 self.budget_goal(tid)]
        extras = 0 if o["involvement"] < 35 else 1 if o["involvement"] < 60 else 2 if o["involvement"] < 80 else 3
        return goals + self.owner_asks(tid, o, base, level)[:extras]

    def star_line(self, rank=30):
        """The overall of the league's Nth best player (30: a star, 24: All-Star level)."""
        ovr = sorted((p.overall for t in self.teams for p in self.league.team(t)), reverse=True)
        return ovr[min(rank, len(ovr)) - 1] if ovr else 80

    def owner_asks(self, tid, o, base, level):
        """The specific asks that make sense for this team right now, most important first (each one has a check:
        a real star, a real prospect, a payroll actually near the line...)."""
        season = C.season_of(self.today)
        roster = sorted(self.league.team(tid), key=lambda p: -p.overall)
        star, allstar = self.star_line(30), self.star_line(24)
        M = C.LEAGUE_MONEY
        pay = self.team_payroll(tid)
        asks = []
        # keep the franchise star: his best player (a real star) on an expiring deal
        for p in roster[:2]:
            c = C.contract(p)
            if (p is roster[0] or p.overall >= star) and p.overall >= star - 3 and c.salaries \
                    and (c.last_season() or 99) <= season and (self.age(p) or 0) <= OWNER["keep_age"]:
                asks.append(dict(kind="keep", pid=p.id, text=f"Extend {p.name}", weight=OWNER["keep"], status="open"))
                break
        # money: only when the payroll is actually near the line
        if pay > M["apron2"] and o["frugalness"] >= 50:
            asks.append(dict(kind="pay", line="apron2", text="Get under the second apron", weight=OWNER["tax"], status="open"))
        elif pay > 0.95 * M["tax"] and o["frugalness"] >= 65:
            asks.append(dict(kind="pay", line="tax", text="Stay under the luxury tax", weight=OWNER["tax"], status="open"))
        # develop the young star: a real prospect (one of his 2 best, or a top-5 pick in his first two years)
        for k, p in enumerate(roster[:6]):
            age = self.age(p) or 99
            try:
                pick, year = int(p.info.get("draftPick") or 99), int(p.info.get("draftYear") or 0)
            except ValueError:
                pick, year = 99, 0
            if any(x.get("pid") == p.id for x in asks):      # already asked about him (extend him)
                continue
            if age <= OWNER["young_age"] and (k < 2 or (pick <= 5 and season - year <= 1)):
                if p.overall >= allstar - 2:
                    asks.append(dict(kind="allstar", pid=p.id, had=self.allstar_count(p),
                                     text=f"Develop {p.name} into an All-Star", weight=OWNER["young"], status="open"))
                else:
                    asks.append(dict(kind="starter", pid=p.id, text=f"Make {p.name} a full-time starter",
                                     weight=OWNER["young"], status="open"))
                break
        # add a star: an ambitious owner with a good (not great) team and no second star
        if o["ambition"] >= 70 and 2 <= base <= 4 and len(roster) > 1 and roster[1].overall < allstar:
            asks.append(dict(kind="addstar", had=[p.id for p in roster], line=allstar,
                             text="Land an All-Star-level player", weight=OWNER["addstar"], status="open"))
        # rebuild properly: a bad roster and a patient owner wants picks
        if base <= 1 and o["patience"] >= 60:
            asks.append(dict(kind="picks", had=self.first_count(tid), text="Add first-round picks",
                             weight=OWNER["picks"], status="open"))
        # change the coach: missed last year's main goal, an ambitious owner, a coach who's been there a while
        last = (self.owners()[tid]["history"] or [None])[-1]
        coach = self.league.coaches.get(tid)
        if tid == self.team and last and last.get("missed_main") and o["ambition"] >= 75 and coach is not None \
                and season - (coach.__dict__.get("since") or season) >= 1:
            asks.append(dict(kind="coach", coach=coach.name, text=f"Find a new head coach (replace {coach.name})",
                             weight=OWNER["coach"], status="open"))
        return asks

    def allstar_count(self, p):
        return sum(1 for _, aid, _ in getattr(p, "awards", []) if aid == "ALLSTAR")

    def first_count(self, tid):
        return sum(1 for k in self.team_picks(tid) if int(k["round"]) == 1)

    def starts(self, pid):
        """(games started, games played) this regular season."""
        gs = gp = 0
        for g in self.schedule:
            res = g.get("result")
            if g.get("playoff") or not res:
                continue
            for side in (res.home, res.away):
                b = getattr(side, "box", {}).get(pid)
                if b is not None and b.sec > 0:
                    gp += 1
                    gs += 1 if getattr(b, "gs", 0) else 0
        return gs, gp

    # ----- judging -----
    def owner_loss_mult(self, tid):
        o, gm = self.owner(tid), self.league.gm(tid)
        a, b = OWNER["patience_loss"]
        m = a - b * o["patience"] / 100
        if tid != self.team and gm is not None:
            m *= max(OWNER["rep_floor"], 1 - max(0.0, gm.r("reputation", 60) - OWNER["rep_from"]) / OWNER["rep_per"])
        elif tid == self.team:
            m *= max(OWNER["rep_floor"], 1 - max(0.0, self.my_rep() - OWNER["rep_from"]) / OWNER["rep_per"])
        st = self.owners()[tid]
        if self.schedule_season(self.schedule) == st.get("since"):
            m *= OWNER["honeymoon"]
        return m

    def my_rep(self):
        """Your reputation as a GM (starts at OWNER["my_rep_start"], moves like the AI GMs')."""
        return self.__dict__.get("my_rep_value", OWNER["my_rep_start"])

    def gm_rep_change(self, tid, change):
        """Move a GM's reputation (yours on your team)."""
        if tid == self.team:
            self.my_rep_value = max(1.0, min(99.0, self.my_rep() + change))
        else:
            gm = self.league.gm(tid)
            if gm is not None:
                gm.ratings["reputation"] = max(1.0, min(99.0, gm.r("reputation", 60) + change))

    def season_rep(self, tid):
        """All this season's goals are in: the GM's reputation moves with how it went."""
        st = self.owners()[tid]
        if st.get("rep_done") == st["season"]:
            return
        st["rep_done"] = st["season"]
        earned = sum(g.get("delta", 0.0) for g in st["goals"])
        change = max(-OWNER["rep_max"], min(OWNER["rep_max"], OWNER["rep_gain"] * earned))
        if (st["history"] or [{}])[-1].get("result") == "champion":
            change += OWNER["rep_title"]
        self.gm_rep_change(tid, change)

    # ----- goals from the goals tab (colleges): main ladder + budget + talent, each graded by its check -----
    def club_strength(self, t):
        top = sorted((p.overall for p in self.league.team(t)), reverse=True)[:8]
        return sum(top) / max(1, len(top))

    def tab_goals(self, tid):
        """This season's goals from the goals tab. Main: the highest level whose strength (best 8's average overall)
        the roster has, pushed by ambition like the NBA's (at most tab_reach levels); then every budget / talent
        row the owner qualifies for (minAmbition, maxWorth = endowment / net worth in $B, minFrugal)."""
        lid = sim.team_league(tid)
        rows, o = league_goals(lid), self.owner(tid)
        mains = sorted((r for r in rows if r.get("kind") == "main"), key=lambda r: _f(r.get("level"), 0))
        goals = []
        if mains:
            power = self.club_strength(tid)          # his best 8's average overall vs each level's strength
            base = max([int(_f(m.get("level"), 0)) for m in mains if power >= (_f(m.get("strength"), 0) or 0)] or [0])
            top = int(_f(mains[-1].get("level"), 0))
            lift = int(round((o["ambition"] - 60) / OWNER["ambition_step"]))
            level = max(0, min(top, base + max(-1, min(OWNER["tab_reach"], lift))))
            r = min(mains, key=lambda m: abs(_f(m.get("level"), 0) - level))
            goals.append(dict(kind="main", level=int(_f(r["level"], 0)), check=r["check"], target=r.get("target", ""),
                              text=r["text"], weight=_f(r.get("weight"), OWNER["main"]), status="open", tab=True))
        seen = set()
        budget = self.nil_budget(tid)
        for r in rows:
            if r.get("kind") == "main" or r["text"] in seen:
                continue
            if _f(r.get("minAmbition")) is not None and o["ambition"] < _f(r["minAmbition"]):
                continue
            if _f(r.get("maxWorth")) is not None and o["netWorth"] > _f(r["maxWorth"]):
                continue
            if _f(r.get("minFrugal")) is not None and o["frugalness"] < _f(r["minFrugal"]):
                continue
            seen.add(r["text"])
            goals.append(dict(kind=r.get("kind") or "ask", check=r["check"], target=r.get("target", ""),
                              text=r["text"].replace("{budget}", C.money(budget, True)), limit=budget,
                              weight=_f(r.get("weight"), 5.0), status="open", tab=True))
        return goals

    def nil_budget(self, tid):
        return _f(sim.TEAMS.get(tid, {}).get("nilBudget"), 0.0) or 0.0

    def goal_check(self, tid, g, st):
        """Did goal g happen? (None: can't tell yet.) The checks the goals tab can use."""
        check, target = g.get("check"), g.get("target")
        if check == "wins":
            me = next((r for r in self.other_table(st["league"], "reg", st) if r["team"] == tid), None)
            return (me["w"] if me else 0) >= (_f(target, 0) or 0)
        if check == "confRank":
            conf = sim.TEAMS.get(tid, {}).get("conferenceID")
            table = [r for r in self.other_table(st["league"], "reg", st) if sim.TEAMS.get(r["team"], {}).get("conferenceID") == conf]
            rank = next((i for i, r in enumerate(table) if r["team"] == tid), 99)
            n = (len(table) + 1) // 2 if str(target).strip() == "half" else int(_f(target, 1))
            return rank < n
        if check == "alive":            # still alive when this many teams (or fewer) were left; 1 = the champion
            po = st.get("playoffs") or {}
            n = int(_f(target, 1))
            if n <= 1:
                return st.get("champion") == tid
            if tid in (po.get("seeds") or []) and len(po.get("seeds") or []) <= n:
                return True
            rounds = list((po.get("past") or {}).values()) + [po.get("series") or []]
            return any(tid in (x["high"], x["low"]) and 2 * len(series) <= n and not x.get("playin")
                       for series in rounds for x in series)
        if check == "budget":
            import draft as DR_
            return sum(DR_.nil_now(p) for p in self.league.team(tid)) <= g.get("limit", 0) * 1.01
        if check in ("drafted", "firstRound"):
            year = C.season_of(self.today) + (0 if self.today.month >= 7 else 1)     # the draft that ends this season
            res = self.__dict__.get("draft_results", {}).get(year)
            if res is None:
                return None
            n = sum(1 for r in res if r.get("player") is not None and r["player"].info.get("draftFrom") == str(tid)
                    and (check == "drafted" or r.get("round") == 1))
            return n >= (_f(target, 1) or 1)
        return None

    def tab_season_end(self, tid, st_league):
        """A goals-tab club's season is over: the main ladder (how far it got) and the budget are judged now, the
        talent goals after the draft (owner_summer)."""
        st = self.owners().get(tid)
        if not st or not st["goals"]:
            return
        mains = sorted((r for r in league_goals(sim.team_league(tid)) if r.get("kind") == "main"),
                       key=lambda r: _f(r.get("level"), 0))
        got = -1
        for r in mains:                 # the highest rung it reached
            if self.goal_check(tid, dict(check=r["check"], target=r.get("target")), st_league):
                got = int(_f(r.get("level"), 0))
        for g in st["goals"]:
            if g["status"] != "open":
                continue
            if g["kind"] == "main":
                short = max(0, g["level"] - got)
                self.judge(tid, g, -OWNER["main_level"] * short if short else
                           g["weight"] + OWNER["main_bonus"] * min(2, got - g["level"]))
            elif g.get("check") == "budget":
                ok = self.goal_check(tid, g, st_league)
                self.judge(tid, g, g["weight"] if ok else -g["weight"])
        me = next((r for r in self.other_table(st_league["league"], "reg", st_league) if r["team"] == tid), None)
        st["history"].append(dict(season=st["season"], wins=me["w"] if me else 0,
                                  result="champion" if st_league.get("champion") == tid else "season",
                                  score=round(st["score"], 1)))
        st["history"] = st["history"][-6:]

    def owner_line(self, tid):
        return OWNER["line"] + (50 - self.owner(tid)["patience"]) * OWNER["line_patience"]

    def judge(self, tid, goal, delta):
        """Mark a goal met/missed and move the score (losses scaled by patience and reputation)."""
        st = self.owners()[tid]
        if delta < 0:
            delta *= self.owner_loss_mult(tid)
        goal["status"] = "met" if delta >= 0 else "missed"
        goal["delta"] = round(delta, 1)
        st["score"] = max(0.0, min(100.0, st["score"] + delta))

    def owner_season_end(self, tid, result):
        """His team's season is over (result: 'lottery', the round it lost in, or 'champion'): judge the goals."""
        if tid not in self.teams:
            return
        st = self.owners()[tid]
        if st["season"] != self.schedule_season(self.schedule) or not st["goals"]:
            return
        r = next((x for x in self.standings() if x["team"] == tid), None)
        wins = r["w"] if r else 0
        if result == "champion":
            got = 6
        elif isinstance(result, int):
            got = result + 1              # out in round 1 = made the playoffs (2) ... lost the Finals = 5
        else:
            conf = self.conference(tid)
            rank = next((i for i, x in enumerate(self.standings(conf)) if x["team"] == tid), 99)
            got = 1 if rank < 10 else 0
        totals = None
        for g in st["goals"]:
            if g["status"] != "open":
                continue
            if g["kind"] == "main":
                need = g["level"]
                if need == 0:
                    short = 0 if wins >= (g.get("wins") or 0) else 1
                else:
                    short = max(0, need - got)
                self.judge(tid, g, -OWNER["main_level"] * short if short else
                           OWNER["main"] + OWNER["main_bonus"] * min(2, got - need))
            elif g["kind"] == "starter":
                p = self.player_by_id(g["pid"])
                gs, gp = self.starts(g["pid"])
                if p is None or p.team != tid or gp < 20:
                    g["status"] = "excused"           # hurt, or traded away: no blame
                    continue
                self.judge(tid, g, g["weight"] if gs >= 0.6 * gp else -g["weight"])
            elif g["kind"] == "allstar":
                p = self.player_by_id(g["pid"])
                if p is None or p.team != tid:
                    g["status"] = "excused"
                    continue
                self.judge(tid, g, g["weight"] if self.allstar_count(p) > g["had"] else -g["weight"])
            elif g["kind"] == "budget":
                pay = self.team_payroll(tid)
                extra = (C.real_cost(pay) - C.real_cost(g["limit"])) / 1e6
                if extra <= 0.01 * g["limit"] / 1e6:
                    self.judge(tid, g, g["weight"])
                else:
                    g["cost"] = round(extra, 1)
                    hit = extra * OWNER["over_per_m"] * (0.5 + self.owner(tid)["frugalness"] / 100)
                    self.judge(tid, g, -hit / max(0.1, self.owner_loss_mult(tid)))   # money isn't softened by patience
            elif g["kind"] == "pay":
                self.judge(tid, g, g["weight"] if self.team_payroll(tid) <= C.LEAGUE_MONEY[g["line"]] else -g["weight"])
            elif g["kind"] == "addstar":
                got_one = any(p.overall >= g["line"] - 1 and p.id not in g["had"] for p in self.league.team(tid))
                self.judge(tid, g, g["weight"] if got_one else -g["weight"])
            elif g["kind"] == "picks":
                self.judge(tid, g, g["weight"] if self.first_count(tid) > g["had"] else -g["weight"])
            elif g["kind"] == "coach":
                c = self.league.coaches.get(tid)
                self.judge(tid, g, g["weight"] if c is not None and c.name != g["coach"] else -g["weight"])
        main = next((g for g in st["goals"] if g["kind"] == "main"), {})
        st["history"].append(dict(season=self.schedule_season(self.schedule), wins=wins, result=str(result),
                                  score=round(st["score"], 1), missed_main=main.get("status") == "missed"))
        st["history"] = st["history"][-6:]
        if not any(g["status"] == "open" for g in st["goals"]):
            self.owner_verdict(tid)

    def owner_summer(self):
        """July 10: the re-sign asks (did he extend / re-sign the guy?), then the verdict."""
        season = C.season_of(self.today) - 1          # the season that just ended
        tab = [t for t in self.owners() if t not in self.teams and league_goals(sim.team_league(t))]
        for t in list(self.teams) + tab:
            st = self.owners()[t]
            open_ = [g for g in st["goals"] if g["status"] == "open"]
            if not open_:
                continue
            for g in open_:
                if g.get("tab") and g.get("check") in ("drafted", "firstRound"):
                    ok = self.goal_check(t, g, {})
                    if ok is None:
                        g["status"] = "excused"
                    else:
                        self.judge(t, g, g["weight"] if ok else -g["weight"])
                elif g["kind"] == "keep":
                    p = next((q for q in self.league.players if q.id == g["pid"]), None)
                    kept = p is not None and p.team == t and (C.contract(p).last_season() or 0) > season
                    self.judge(t, g, g["weight"] if kept else -g["weight"])
                else:
                    g["status"] = "excused"
            self.owner_verdict(t)

    def owner_verdict(self, tid):
        """All this season's goals are judged: the GM's reputation moves, and below the owner's line he's fired."""
        st = self.owners()[tid]
        self.season_rep(tid)
        if st["score"] >= self.owner_line(tid):
            self.gm_renewal(tid)              # a GM the owner is happy with gets extended (gm_staffmarket)
        if st["score"] >= self.owner_line(tid) or st.get("judged") == st["season"]:
            return
        st["judged"] = st["season"]
        o = self.owner(tid)
        missed = [g["text"] for g in st["goals"] if g["status"] == "missed"]
        why = f"missed: {missed[0]}" if missed else "lost the owner's confidence"
        self.gm_rep_change(tid, -OWNER["rep_fired"])
        if tid == self.team:
            self.fired_by_owner = dict(team=tid, date=self.today, why=why)
            self.transactions.append((self.today, f"{o['ownership']} fired you as {abbr(tid)} GM ({why})", "coach"))
            self.notice = (f"{o['ownership']} fired you ({why}). See the Owner screen.", self.today + datetime.timedelta(days=3))
            return
        self.fire_gm(tid, why)

    def fire_gm(self, tid, why, retired=False):
        """An AI team's GM is out (fired, not renewed, or retired): he goes to the staff pool (unless he retired), and
        the owner hires the best GM he can find there (a fired GM, an exec on the rise, even a coach); a made-up one only
        if the pool has nobody. The new GM may bring in his own coach."""
        fo = self.league.__dict__.setdefault("front_office", {})
        old = self.league.gm(tid)
        season = self.staff_season()
        if old is not None:
            fo[tid] = [c for c in fo.get(tid, []) if c is not old]
            if retired:
                self.transactions.append((self.today, f"{abbr(tid)} GM {old.name} retired", "coach"))
            else:
                verb = "didn't renew GM" if why == "contract not renewed" else "fired GM"
                self.transactions.append((self.today, f"{abbr(tid)} {verb} {old.name} ({why})", "coach"))
                self.to_pool(old, season)
                old.fired_by = tid
        rng = random.Random(hash((self.today.toordinal(), tid, 71)))
        new = self.pick_gm(tid)
        if new is None:
            new = self.new_gm(rng, tid)
        elif new in self.coaching()["pool"]:
            self.coaching()["pool"].remove(new)
        else:                     # a director of scouting (or other staffer) stepping up to GM
            was = self.leave_job(new)
            self.transactions.append((self.today, f"{abbr(tid)} hired {new.name} away from {abbr(was)}'s staff", "coach"))
        new.role = "generalManager"
        new.team = tid
        new.ratings["teamID"] = tid
        self.sign_staff(new, tid, "generalManager", rng=rng)
        fo.setdefault(tid, []).insert(0, new)
        self.transactions.append((self.today, f"{abbr(tid)} hired {new.name} as GM", "coach"))
        st = self.owners()[tid]
        st.update(score=OWNER["start"], since=self.schedule_season(self.schedule) + (1 if self.today.month >= 4 else 0))
        coach = self.league.coaches.get(tid)
        # a new GM may bring in his own coach, but not over one who's doing his job (met expectations, big name)
        if coach is not None and not coach.__dict__.get("interim") and rng.random() < 0.5 \
                and coach.__dict__.get("pressure", 0.0) > 0 and coach.r("reputation", 60) < 85 \
                and self.schedule_season(self.schedule) - (coach.__dict__.get("since") or 0) >= 1:
            self.fire_coach(tid, f"new GM {new.name} wants his own coach")

    def pick_gm(self, tid):
        """The owner's pick from the staff pool: reputation and how good he'd be at the job (talent evaluation and
        business), anyone under 70 who wasn't just fired by this team."""
        import gm_staffmarket as SM
        season = self.staff_season()
        pool = [c for c in self.hire_candidates("generalManager", tid)
                if SM.role_fit(c, "generalManager") >= 55 and (self.coach_age(c) or 50) < 70
                and not (c.__dict__.get("fired_by") == tid and season - c.__dict__.get("fired_year", -9) <= 1)]
        if not pool:
            return None
        fresh = lambda c: 8.0 if c.__dict__.get("fired_by") and season - c.__dict__.get("fired_year", -9) <= 1 else 0.0
        return max(pool, key=lambda c: 0.6 * c.r("reputation", 50) + 0.4 * SM.role_fit(c, "generalManager") - fresh(c))

    def new_gm(self, rng, tid=0):
        import draft as DR
        pools = DR.name_pools(self.league.players)
        firsts, lasts = pools.get("USA", pools["_all"])
        first, last = DR.unique_name(rng, firsts, lasts, DR.taken_names(self))
        age = rng.randint(36, 55)
        g = lambda mid, sd: str(int(max(35, min(90, rng.gauss(mid, sd)))))
        row = dict(firstName=first, lastName=last, teamID=str(tid), role="generalManager", nationality="USA",
                   birthYear=str(self.today.year - age), talentEvaluation=g(68, 8), business=g(68, 8),
                   riskTaking=g(55, 15), reputation=str(rng.randint(55, 70)))
        return sim.Coach(row)

    # ----- daily hook -----
    def owner_day(self):
        """Daily hook: opening night goals, July re-sign checks (every club, with or without a club of your own)."""
        if not self.teams:
            return
        self.owners()
        if (self.today.month, self.today.day) == (OPENING_NIGHT.month, OPENING_NIGHT.day):
            self.set_owner_goals()
        else:                                     # a save from before club goals: hand them out now
            season = self.schedule_season(self.schedule)
            late = self.affiliate_clubs() + [t for t in self.owner_state if t not in self.teams      # a college you run
                                             and league_goals(sim.team_league(t))]
            for t in late:
                st = self.owner_state[t]
                if st["season"] is None:
                    st["season"], st["goals"] = season, self.make_goals(t)
        if (self.today.month, self.today.day) == OWNER["keep_day"]:
            self.owner_summer()

    # ----- AI GMs: how their stats shape their decisions (see GM) -----
    def gm_stat(self, tid, stat):
        """An AI GM's stat (50 for your team, or a team without a GM)."""
        if tid == self.team or tid not in self.teams:
            return 50.0
        gm = self.league.gm(tid)
        return gm.r(stat, 50.0) if gm is not None else 50.0

    def scout_score(self, tid, area):
        """How well team tid reads an area (game_sim.SCOUT_AREAS): its scouting department, with the GM's own eye
        mixed in (game_sim.SCOUTING gm_share). Your team: just your department (you're the GM). An affiliate (a G
        League club) uses its NBA parent's scores."""
        if tid not in self.teams and self.affiliate_of(tid):
            tid = self.affiliate_of(tid)
        dept = self.league.scout_dept(tid).get(area, 50.0)
        gm = self.league.gm(tid) if tid != self.team else None
        if gm is None:
            return dept
        stat = sim.SCOUT_AREAS[area][0]
        g = sim.SCOUTING["gm_share"]
        return dept * (1 - g) + gm.r(stat, 50.0) * g

    def gm_read(self, p, tid):
        """Team tid's scouting eye on player p (value points): a fixed error for the season, bigger the worse its talent
        evaluation (pro scouting: the department, with the GM's say). 0 for your team (you judge for yourself) and for a team's own players."""
        if tid == self.team or tid not in self.teams or p.team == tid:
            return 0.0          # a team knows its own guys
        talent = self.scout_score(tid, "proTalent")
        memo = self.__dict__.setdefault("_gm_noise", {})
        key = (tid, p.id, C.season_of(self.today))
        z = memo.get(key)
        if z is None:
            z = memo[key] = random.Random(zlib.crc32(f"{key}".encode())).gauss(0, 1)
        return z * GM["see"] * max(0.0, 100 - talent) / 50

    def gm_risk(self, tid):
        """riskTaking as a multiplier: 0.5 (never swings) .. 1.5 (always swinging)."""
        return 0.5 + self.gm_stat(tid, "riskTaking") / 100

    def gm_risk_edge(self, tid):
        """A risk taker accepts deals closer to even (trade value)."""
        return GM["risk_edge"] * (self.gm_stat(tid, "riskTaking") - 50) / 50

    # ----- your owner: the Owner screen -----
    def open_owner(self):
        self.screen = "owner"

    def keep_going(self):
        """Fired, but you keep running the team anyway (sandbox): a fresh start with the owner."""
        self.fired_by_owner = None
        st = self.owners()[self.team]
        st.update(score=OWNER["start"] - 10, judged=st.get("season"))

    def draw_owner(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        tid = self.team
        st = self.owners()[tid]
        if st["season"] is None and self.today >= OPENING_NIGHT - datetime.timedelta(days=60):
            st["season"], st["goals"] = self.schedule_season(self.schedule), self.make_goals(tid)
        o = self.owner(tid)
        color = team_color(tid)
        self.button(s, mouse, (32, 80, 120, 36), "<  Back", self.open_coaching, HEADER_BG, LINE, TEXT, 15)
        card = pygame.Rect(32, 128, W - 64, 150)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, color, (card.x + 24, card.y + 22, 8, 32))
        w = text(s, o["ownership"], card.x + 44, card.y + 18, 26, TEXT, bold=True)
        text(s, o["type"].title(), card.x + 44 + w + 14, card.y + 26, 15, SOFT, bold=True)
        if DR.outside_kind(sim.team_league(tid)) == "college":       # a school: NIL money instead of a payroll
            try:
                nil_budget = float(str(sim.TEAMS.get(tid, {}).get("nilBudget") or 0).replace(",", ""))
            except ValueError:
                nil_budget = 0.0
            money_line = (f"NIL budget {C.money(nil_budget, True)} "
                          f"(NIL now {C.money(sum(DR.nil_now(p) for p in self.league.team(tid)), True)})")
        else:
            money_line = (f"Payroll budget {C.money(self.owner_budget(tid), True)} "
                          f"(payroll now {C.money(self.team_payroll(tid), True)})")
        worth = "Endowment" if o["type"] == "institution" else "Net worth"
        text(s, f"{worth} ${o['netWorth']:.1f}B   ·   Frugalness {o['frugalness']:.0f}   ·   Ambition {o['ambition']:.0f}   ·   "
                f"Patience {o['patience']:.0f}   ·   Involvement {o['involvement']:.0f}   ·   "
                f"{money_line}   ·   Staff budget {C.money(self.staff_budget(tid), True)}", card.x + 44, card.y + 60, 15, SOFT)
        # confidence meter
        score, line = st["score"], self.owner_line(tid)
        bar = pygame.Rect(card.x + 44, card.y + 100, 600, 18)
        pygame.draw.rect(s, HEADER_BG, bar, border_radius=9)
        fill = pygame.Rect(bar.x, bar.y, int(bar.width * score / 100), bar.height)
        pygame.draw.rect(s, WIN if score >= line + 15 else color if score >= line else LOSS, fill, border_radius=9)
        lx = bar.x + int(bar.width * line / 100)
        pygame.draw.line(s, LOSS, (lx, bar.y - 4), (lx, bar.bottom + 4), 2)
        mood = "Very happy" if score >= 80 else "Happy" if score >= 65 else "Content" if score >= line + 15 else \
            "Concerned" if score >= line else "Losing patience"
        text(s, f"Owner confidence {score:.0f}/100: {mood}   (fired below {line:.0f})   ·   Your reputation {self.my_rep():.0f}",
             bar.right + 20, bar.y - 4, 16, TEXT, bold=True)
        fired = self.__dict__.get("fired_by_owner")
        if fired:
            text(s, f"You were fired on {fired['date'].strftime('%b %d, %Y')} ({fired['why']}).", card.x + 44, card.y + 124, 15, LOSS, bold=True)
            self.button(s, mouse, (card.right - 24 - 220, card.y + 100, 220, 40), "Keep going anyway", self.keep_going,
                        HEADER_BG, LINE, TEXT, 15)
        # goals
        box = pygame.Rect(32, 294, W - 64, 330)
        pygame.draw.rect(s, CARD, box, border_radius=12)
        season = st["season"]
        text(s, f"GOALS{f'  ({season}-{str(season + 1)[2:]})' if season else ''}", box.x + 24, box.y + 18, 16, TEXT, bold=True)
        y = box.y + 56
        if not st["goals"]:
            text(s, "The owner sets this season's goals on opening night.", box.x + 24, y, 15, SOFT)
        for g in st["goals"]:
            weight = "Main goal" if g["kind"] == "main" else "Big ask" if g["weight"] >= 8 else "Ask"
            status = g["status"]
            col = WIN if status == "met" else LOSS if status == "missed" else SOFT
            label = {"open": "In progress", "met": "Met", "missed": "Missed", "excused": "Excused"}[status]
            if "delta" in g:
                label += f"  ({g['delta']:+.0f})"
            if g.get("cost"):
                label = f"${g['cost']:.0f}M over (incl. tax)   " + label
            text(s, g["text"], box.x + 24, y, 18, TEXT, bold=g["kind"] == "main", h=34)
            text(s, weight, box.x + 700, y, 14, SOFT, h=34)
            text(s, label, box.right - 24, y, 16, col, bold=True, align="right", h=34)
            pygame.draw.line(s, LINE, (box.x, y + 34), (box.right, y + 34))
            y += 38
        # history
        hist = pygame.Rect(32, 640, W - 64, H - 640 - 24)
        pygame.draw.rect(s, CARD, hist, border_radius=12)
        text(s, "PAST SEASONS", hist.x + 24, hist.y + 18, 16, TEXT, bold=True)
        y = hist.y + 52
        for h in reversed(st["history"]):
            res = h["result"]
            res = {"lottery": "Missed the playoffs", "champion": "Won the title", "season": "Season over"}.get(res, f"Out in round {res}")
            text(s, f"{h['season']}-{str(h['season'] + 1)[2:]}:  {h['wins']} wins, {res}   ·   owner confidence {h['score']:.0f}",
                 hist.x + 24, y, 15, TEXT)
            y += 28
