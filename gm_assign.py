"""G League assignments: NBA teams sending players to their affiliate, two-way players living there between call-ups,
rehab assignments, and calling guys back up. Plus G League rosters: who dresses, refilling them, and summer turnover.

The real rules (leagues tab):
  - assignMaxYears (NBA row, 3): players with this many years of service or fewer can be sent down any time. Veterans
    only go down on a rehab assignment (coming back from a long injury), for rehabGames G League games.
  - Two-way players are with the affiliate whenever they're not active for an NBA game.
  - gameRoster (G League row): how many dress for a G League game. NBA guys (assignments, two-ways) play first, the
    club's own guys fill in around them.
  - standardRoster (G League row): the club's own players (G League contracts, one season at a time).

An assigned player stays on his NBA team (contract, roster count) and shows up on both rosters (League.team adds him
to the club's). Called back up, he's only on the NBA one again. He plays wherever he's assigned; a two-way active
for an NBA game that night isn't in the G League game.

AI teams look at it once a week (ASSIGN below), on curves: the fewer minutes he'd get and the younger he is, the more
likely he goes down; short-handed (injuries), the best guy down there comes back right away.

G League players can be signed by any NBA team (call-ups, like real life): AI teams look at them like free agents,
and you sign one from his player page. Each summer (Aug 1) G League deals run out: some guys come back, the rest
become free agents. Clubs fill up from free agents nobody wanted in the NBA (camp cuts, guys who went unsigned), and
generated players if the pool runs dry. An Exhibit 10 cut from camp joins his team's affiliate (an affiliate player).

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *
import gm_gleague as GL
import league_rules as LR

ASSIGN = dict(
    top=15,                 # weekly check (plus 1-7 random days): a top-15 healthy player stays up / comes back up
    young_age=20.0,         # outside the top 15: chance he's sent down = exp(-(age - young_age) / age_scale),
    age_scale=2.5,          # ...so 20: 100%, 22: 45%, 24: 20%, 26: 9%
    healthy_floor=11,       # fewer healthy standard players up top than this: the best one down there comes back
    rehab_min_days=20,      # out this long: you can send him on a rehab assignment when he's back (AI teams don't)
    rehab_window=10,        # days after he's back that a rehab assignment can start
)
TWO_WAY_AI = dict(
    check_days=7,           # AI teams look at their two-ways every week, plus 1-7 random days (so 8-14)
    top=13,                 # one of the team's top this-many available players: up with the NBA team, otherwise down
    convert_games=30,       # standard deal: around this many NBA games on his two-way...
    games_width=6.0,        # ...on a curve this wide...
    convert_mpg=14.0,       # ...and around this many minutes a game in them...
    mpg_width=4.0,          # ...on a curve this wide (both together: the chance at each check)
    convert_years=2,        # the standard deal: a minimum, this many years
)
COLLEGE_FILL = dict(roster=15, gap=6.0, level=55.0, ages=(19.0, 23.9))   # ages: birth-year math, so about 18-22 on Aug 1    # leagues tab (college row): standardRoster, fillGap
TURNOVER = dict(
    day=(8, 1),             # G League deals run out
    stay=0.55,              # chance a young, solid guy comes back...
    stay_age=27.0,          # ...less the older he is past this...
    stay_age_width=2.5,
    stay_level=4.0,         # ...and the further under the club's typical level (overall points)
    camp=(10, 15),          # clubs start filling rosters for training camp...
    fill_chance=0.35,       # ...a spot a day in season (every day in camp)
)
# NBA minutes by where he ranks on his team (before he's played 5 games)
RANK_MPG = [34, 32, 30, 28, 26, 23, 20, 17, 13, 9, 6, 4, 2, 1, 0, 0, 0, 0, 0, 0]

_RULES = None
# Would he take a G League deal? Each player has a standard (the league he thinks he deserves) from his overall, and
# says yes if the league's reputation (leagues tab) clears it: chance = 1 / (1 + e^-((reputation - standard) / width)),
# standard = base + per_ovr x (overall - 70). At reputation 60: about 90% yes at 72, 50/50 at 74, 10% at 76.
# One roll a season (he doesn't change his mind day to day).
WILLING = dict(base=45.0, per_ovr=4.0, width=4.0)


def rules():
    global _RULES
    if _RULES is None:
        leagues, _ = GL._league_rows()
        feeders = sim.feeder_leagues()
        nba, gl = leagues.get(sim.top_league(), {}), leagues.get(feeders[0] if feeders else -1, {})
        _RULES = dict(max_years=GL._int(nba.get("assignMaxYears"), 3), rehab_games=GL._int(nba.get("rehabGames"), 3),
                      game_roster=GL._int(gl.get("gameRoster"), 13), own_roster=GL._int(gl.get("standardRoster"), 10),
                      salary=GL._int(gl.get("leagueSalary"), 45000), affiliates=GL._int(gl.get("affiliatePlayers"), 5),
                      reputation=GL._int(gl.get("reputation"), 60),
                      fill_level=float(gl.get("fillLevel") or GL.GLEAGUE["typical"]),   # placeholders' typical overall
                      draft_day=LR._md(gl.get("draftDate")) or (10, 25))
    return _RULES


def _sig(x):
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, x))))


class AssignMixin:
    # ----- who's where -----
    def assigned_to(self, p):
        return p.__dict__.get("assigned")

    def set_assigned(self, p, club, rehab=0):
        old = p.__dict__.get("assigned")
        plan = self.__dict__.get("plan")
        if plan and self.team is not None and not self.gm_mode():      # you coach the club: your plan follows
            if club == self.team and old != club and p.id not in plan["starters"] + plan["bench"]:
                plan["bench"].append(p.id)
            elif old == self.team and club != self.team:
                plan["bench"] = [i for i in plan["bench"] if i != p.id]
                if p.id in plan["starters"]:          # a starter recalled: the first guy off your bench takes his spot
                    sub = plan["bench"].pop(0) if plan["bench"] else None
                    plan["starters"] = [sub if i == p.id else i for i in plan["starters"] if sub or i != p.id]
        if club:
            p.assigned = club
            if rehab:
                p.rehab_left = rehab
            else:
                p.__dict__.pop("rehab_left", None)
        else:
            p.__dict__.pop("assigned", None)
            p.__dict__.pop("rehab_left", None)
        sim.Player.roster_version += 1

    def gleague_on(self, club, day=None):
        """Is the club's league in season (training camp to its last game)?"""
        day = day or self.today
        st = self.__dict__.get("other", {}).get(sim.team_league(club))
        if not st or not st["games"] or st["champion"] is not None:
            return False
        return st["games"][0]["date"] - datetime.timedelta(days=14) <= day

    def can_assign(self, p):
        """("assign" / "rehab", "") if he can go down now, else (None, why not)."""
        if p.team not in self.teams or p.info.get("retired"):
            return None, ""
        club = self.affiliate(p.team)
        if not club:
            return None, "No G League affiliate"
        if C.contract(p).two_way:
            return None, "Two-way: with the affiliate when he's not up"
        if not self.gleague_on(club):
            return None, "G League isn't in season"
        if p.injured:
            return None, "Hurt"
        back = p.__dict__.get("rehab_ready")
        if back and 0 <= (self.today - back).days <= ASSIGN["rehab_window"] and self.experience(p) > rules()["max_years"]:
            return "rehab", ""
        if self.experience(p) <= rules()["max_years"]:
            return "assign", ""
        if back and 0 <= (self.today - back).days <= ASSIGN["rehab_window"]:
            return "rehab", ""
        return None, f"Over {rules()['max_years']} years: rehab assignments only"

    def assign(self, p, rehab=False):
        club = self.affiliate(p.team)
        self.set_assigned(p, club, rules()["rehab_games"] if rehab else 0)
        what = "on a rehab assignment" if rehab else "to the"
        self.transactions.append((self.today, f"{abbr(p.team)} assigned {p.name} {what} {self.club_name(club)}"
                                  if not rehab else f"{abbr(p.team)} sent {p.name} {what} with the {self.club_name(club)}",
                                  "assignment"))
        if p.team == self.team:
            self.notice = (f"{p.name} assigned to the {self.club_name(club)}", self.today)
        elif club == self.team:
            self.notice = (f"{abbr(p.team)} sent you {p.name}" + (" (rehab)" if rehab else ""), self.today)

    def send_down(self, p, quiet=False):
        """A two-way to the affiliate: he plays there and isn't active for your games until you call him up."""
        club = self.affiliate(p.team)
        if not club:
            return
        self.set_assigned(p, club)
        if not quiet:
            self.transactions.append((self.today, f"{abbr(p.team)} sent two-way {p.name} to the {self.club_name(club)}",
                                      "assignment"))
            if p.team == self.team:
                self.notice = (f"{p.name} is with the {self.club_name(club)}", self.today)

    def call_up(self, p):
        """A two-way up with your team: active for your games (each one counts toward his limit)."""
        club = self.assigned_to(p)
        self.set_assigned(p, None)
        if club:
            self.transactions.append((self.today, f"{abbr(p.team)} called up two-way {p.name} from the "
                                      f"{self.club_name(club)}", "assignment"))
            if p.team == self.team:
                self.notice = (f"{p.name} called up (two-way: {self.two_way_games(p)}/{TWO_WAY_GAMES} games used)",
                               self.today)

    def recall(self, p, quiet=False):
        club = self.assigned_to(p)
        self.set_assigned(p, None)
        if not quiet and club:
            self.transactions.append((self.today, f"{abbr(p.team)} recalled {p.name} from the {self.club_name(club)}",
                                      "assignment"))
            if p.team == self.team:
                self.notice = (f"{p.name} recalled from the {self.club_name(club)}", self.today)
            elif club == self.team:
                self.notice = (f"{abbr(p.team)} recalled {p.name}", self.today)

    # ----- the day -----
    def assignments_day(self):
        """Before the day's G League games: assignments still valid, two-ways down, AI teams' moves."""
        if not self.gm_mode():
            self.sync_plan()
        for p in self.league.players:
            club = p.__dict__.get("assigned")
            if club and (p.team not in self.teams or self.affiliate(p.team) != club or p.info.get("retired")
                         or not self.gleague_on(club)):
                self.set_assigned(p, None)          # traded, cut, or the season's over: off the club's roster
        for tid in self.teams:
            club = self.affiliate(tid)
            if tid != self.team:            # AI two-ways: the same check all year (in the G League season or not)
                self.ai_two_ways(tid, club)
            if not club or not self.gleague_on(club):
                continue
            if not self.__dict__.get("start_down", {}).get(club):     # the sheet's starting spots (players tab:
                self.__dict__.setdefault("start_down", {})[club] = True  # assignment "down" = with the affiliate)
                for p in self.league.team(tid):
                    if (p.info.get("assignment") or "").strip().lower() == "down" and not p.injured:
                        self.set_assigned(p, club)
                for p in self.league.players:   # the sheet's starting spots are used once: clear them
                    if p.info.get("assignment") and (p.team == tid or p.team not in self.teams):
                        p.info["assignment"] = ""
            if tid != self.team:            # AI teams: their assignments
                self.ai_assignments(tid, club)

    def top_available(self, tid, n):
        """The team's n best available players today: not hurt, not suspended, not a standard guy on assignment."""
        out = self.suspended_ids(tid)
        team = [p for p in self.league.team(tid) if p.team == tid and not p.injured and p.id not in out
                and not (p.__dict__.get("assigned") and not C.contract(p).two_way)]
        return {p.id for p in sorted(team, key=lambda p: -p.overall)[:n]}

    def ai_two_ways(self, tid, club):
        """AI two-ways, checked every week plus 1-7 random days: one of the team's top 13 available players is up
        with the NBA team, anyone else is down (with the affiliate when its season is on; otherwise just not active).
        Same check: a two-way who's been playing a lot of NBA games and minutes gets a standard deal (more games and
        minutes, more likely)."""
        A = TWO_WAY_AI
        nxt = self.__dict__.setdefault("tw_check", {})
        if nxt.get(tid) and self.today < nxt[tid]:
            return
        rng = random.Random(hash((self.today.toordinal(), tid, 57)))
        nxt[tid] = self.today + datetime.timedelta(days=A["check_days"] + rng.randint(1, 7))
        twos = [p for p in self.league.team(tid) if p.team == tid and C.contract(p).two_way]
        if not twos:
            return
        top = self.top_available(tid, A["top"])
        totals = self.season_totals(tid)[0]
        import free_agency as FA
        for p in twos:
            games = self.two_way_games(p)
            mpg = totals.get(p.id, {}).get("sec", 0) / 60 / max(1, games)
            convert = _sig((games - A["convert_games"]) / A["games_width"]) * _sig((mpg - A["convert_mpg"]) / A["mpg_width"])
            if self.roster_spots(tid) > 0 and not FA.moratorium(self.today) and rng.random() < convert:
                self.sign(p, dict(kind="minimum", salary=N.minimum_for(self.experience(p)), years=A["convert_years"],
                                  option="none"), tid=tid)
                self.transactions.append((self.today, f"{abbr(tid)} converted {p.name} to a standard contract", "signing"))
                continue
            p.tw_down = p.id not in top
            on = bool(club) and self.gleague_on(club)
            if not p.tw_down and p.__dict__.get("assigned"):
                self.call_up(p)                  # in the news, like a real call-up
            elif p.tw_down and on and not p.__dict__.get("assigned"):
                self.send_down(p)

    def ai_assignments(self, tid, club):
        A = ASSIGN
        rng = random.Random(hash((self.today.toordinal(), tid, 41)))
        team = self.league.team(tid)
        std = [p for p in team if not C.contract(p).two_way]
        up = [p for p in std if not p.injured and not p.__dict__.get("assigned")]
        down = [p for p in std if p.__dict__.get("assigned")]
        # short-handed: the best guy down there comes back
        while len(up) < A["healthy_floor"] and down:
            best = max(down, key=lambda p: p.overall)
            down.remove(best)
            self.recall(best)
            up.append(best)
        # every week plus 1-7 random days (like the two-way check): top 15 healthy stays up; anyone else might go
        # down, more likely the younger he is (chance = exp(-(age - young_age) / age_scale), capped at 1)
        nxt = self.__dict__.setdefault("assign_check", {})
        if nxt.get(tid) and self.today < nxt[tid]:
            return
        nxt[tid] = self.today + datetime.timedelta(days=7 + rng.randint(1, 7))
        top = self.top_available(tid, A["top"])
        top |= {p.id for p in sorted((p for p in std if not p.injured), key=lambda p: -p.overall)[:A["top"]]}
        max_years = rules()["max_years"]
        for p in std:
            if p.injured or p.__dict__.get("rehab_left"):
                continue
            if p.__dict__.get("assigned"):
                if p.id in top:
                    self.recall(p)
                continue
            if p.id in top or self.experience(p) > max_years or len(up) - 1 < A["healthy_floor"]:
                continue
            age = self.exact_age(p) or 25.0
            if rng.random() < min(1.0, math.exp(-(age - A["young_age"]) / A["age_scale"])):
                self.assign(p)
                up = [q for q in up if q is not p]

    def came_back(self, p, days_out):
        """He's healthy again after days_out days: a rehab assignment's an option for a bit."""
        if days_out >= ASSIGN["rehab_min_days"]:
            p.rehab_ready = self.today

    # ----- G League games -----
    def nba_dressed(self, day):
        d = self.__dict__.get("_dressed")
        return d[1] if d and d[0] == day else set()

    def note_dressed(self, day, result):
        d = self.__dict__.get("_dressed")
        if not d or d[0] != day:
            d = self._dressed = (day, set())
        for side in (result.home, result.away):
            d[1].update(p.id for p in side.roster)

    def club_rest(self, tid, day):
        """Who doesn't play for a G League club tonight: up with the NBA team, or past gameRoster (NBA guys dress
        first, then the club's own best)."""
        busy = self.nba_dressed(day)
        team = self.league.team(tid)
        rest = {p.id for p in team if p.id in busy}
        avail = [p for p in team if not p.injured and p.id not in busy]
        prio = lambda p: (0 if p.__dict__.get("assigned") and not C.contract(p).two_way else
                          1 if p.__dict__.get("assigned") else 2, -p.overall)
        avail.sort(key=prio)
        rest |= {p.id for p in avail[rules()["game_roster"]:]}
        return rest

    def club_game_done(self, result):
        """Rehab assignments count down; done, he's back up."""
        for side in (result.home, result.away):
            for p in side.roster:
                left = p.__dict__.get("rehab_left")
                if left and side.box[p.id].sec > 0:
                    p.rehab_left = left - 1
                    if p.rehab_left <= 0:
                        self.recall(p)

    # ----- G League rosters: refills and turnover -----
    def own_players(self, club):
        return [p for p in self.league.team(club) if p.team == club]

    def gleague_contract(self, p, club):
        p.team = club
        p.info.update(contractType="gLeague", year1=str(rules()["salary"]), optionType="", optionYears="",
                      guaranteed="", signedDate=self.today.isoformat(), twoWayThrough="")
        for i in range(2, C.YEARS + 1):
            p.info[f"year{i}"] = ""
        if hasattr(p, "_contract"):
            del p._contract
        self.give_number(p)
        fill = self.club_fill().get(club, [])
        if fill and len(self.own_players(club)) > rules()["own_roster"]:     # a real player takes a placeholder's spot
            fill.remove(min(fill, key=lambda q: q.overall))
            sim.Player.roster_version += 1

    def club_rosters_day(self):
        """G League clubs: deals run out Aug 1, the G League Draft fills rosters (draftDate on the leagues tab), the
        waiver order fills open spots in season, and rosters are trimmed to size the day before the first game."""
        md = (self.today.month, self.today.day)
        if md == TURNOVER["day"]:
            self.gleague_turnover()
        self.college_day()
        for lid in self.feeder_clubs_leagues():
            season = C.season_of(self.today)
            if md == rules()["draft_day"] and season not in self.gl_drafts(lid) and not self.__dict__.get("gl_live"):
                st = self.start_gl_draft(lid)
                self.gl_draft_step(st)          # AI clubs pick until it's your turn (the Draft room opens)
                if self.__dict__.get("gl_live"):
                    self.notice = (f"{self.league_name(lid)} Draft today: you're on the clock", self.today)
            elif season in self.gl_drafts(lid):
                self.waiver_day(lid)
            st = self.__dict__.get("other", {}).get(lid)
            for club in self.clubs.get(lid, []):
                if st and st["games"] and self.today == st["games"][0]["date"] - datetime.timedelta(days=1):
                    self.trim_club(club)

    # ----- the G League Draft and the waiver order -----
    def gl_drafts(self, lid):
        """{season: [pick, ...]} for league lid. A pick: dict(round, pick, club, pid, name)."""
        return self.__dict__.setdefault("gl_draft", {}).setdefault(lid, {})

    def gleague_pool(self, club):
        """Free agents a club could sign: no NBA team would pay him more than the minimum, and he'd take a G League
        deal this season (willing). Best value first (the player value NBA teams use: younger guys win ties)."""
        import free_agency as FA
        pool = [p for p in self.league.players if C.is_free_agent(p, self.teams) and not p.info.get("retired")
                and not p.info.get("retiring") and not self.rfa_team(p) and not p.injured
                and self.willing(p, club) and FA.market_for(self, p)[1] <= N.minimum_for(self.experience(p))]
        pool.sort(key=lambda p: -self.player_value(p, 0))
        return pool

    def real_own(self, club):
        return [p for p in self.own_players(club) if not getattr(p, "placeholder", False)]

    def gl_draft_order(self, lid):
        """Worst record last season picks first (no last season: in club order)."""
        clubs = list(self.clubs.get(lid, []))
        past = self.__dict__.get("other_past", {}).get(lid) or []
        cur = self.__dict__.get("other", {}).get(lid)
        last = next((st for st in reversed(past + [cur]) if st and st["season"] < C.season_of(self.today)
                     and any(g["score"] for g in st["games"])), None)
        if not last:
            return clubs
        rows = {r["team"]: r for r in self.other_table(lid, "reg", last)}
        pct = lambda t: rows[t]["w"] / max(1, rows[t]["w"] + rows[t]["l"]) if t in rows else 0.5
        return sorted(clubs, key=lambda t: (pct(t), t))

    def you_run(self, club):
        """Do you run this club (you coach it: its draft, waiver claims, releases and who comes back are yours)?"""
        return self.team is not None and club == self.team and not self.gm_mode()

    def gl_draft_date(self):
        """This season's G League Draft day (leagues tab draftDate)."""
        return datetime.date(C.season_of(self.today), *rules()["draft_day"])

    def start_after_draft(self, lid):
        """A save that starts after this season's draft: no draft in the game (the players tab already has the real
        picks on their clubs), placeholders fill the rest, and the waiver order starts from the draft order."""
        order = self.gl_draft_order(lid)
        size = rules()["own_roster"]
        rng = random.Random(C.season_of(self.today) * 100 + lid)
        for club in order:
            self.clear_fill(club)
            short = size - len(self.own_players(club))
            if short > 0:
                self.add_fill(club, short, rng)
        self.__dict__.setdefault("waivers", {})[lid] = list(order)

    def run_gleague_draft(self, lid):
        """The whole draft at once, every club picking for itself (a new save, or simming past draft day)."""
        st = self.__dict__.get("gl_live") or self.start_gl_draft(lid)
        self.gl_draft_step(st, auto=True)

    def start_gl_draft(self, lid):
        """Returning and affiliate players are already on the rosters. Clubs pick in draft order (worst record last
        season first), the same order every round, until they're full or the pool runs out; placeholders fill the
        rest. The draft order is also where the season's waiver order starts. You pick for your club (Draft room)."""
        order = self.gl_draft_order(lid)
        for club in order:                  # last season's placeholders are gone: the draft fills those spots
            self.clear_fill(club)
            self.settle_returners(club)
        st = self.gl_live = dict(lid=lid, order=order, picks=[], rnd=1, i=0, taken=[], season=C.season_of(self.today))
        return st

    def gl_pool_for(self, st, club):
        return [p for p in self.gleague_pool(club) if p.id not in st["taken"]]

    def gl_on_clock(self, st):
        """The club picking now (skipping clubs that are full or have nobody left), or None when the draft's over."""
        size = rules()["own_roster"]
        for _ in range(len(st["order"])):
            club = st["order"][st["i"]]
            if len(self.real_own(club)) < size and self.gl_pool_for(st, club):
                return club
            self.gl_advance(st)
        return None

    def gl_advance(self, st):
        st["i"] += 1
        if st["i"] >= len(st["order"]):
            st["i"], st["rnd"] = 0, st["rnd"] + 1

    def gl_pick(self, st, club, p):
        st["taken"].append(p.id)
        self.gleague_contract(p, club)
        st["picks"].append(dict(round=st["rnd"], pick=len(st["picks"]) + 1, club=club, pid=p.id, name=p.name))
        self.gl_advance(st)

    def gl_draft_step(self, st, auto=False):
        """AI clubs pick until it's your turn (or, auto, everyone including you) and the draft finishes."""
        while True:
            club = self.gl_on_clock(st)
            if club is None:
                self.finish_gl_draft(st)
                return
            if self.you_run(club) and not auto:
                return
            self.gl_pick(st, club, self.gl_pool_for(st, club)[0])

    def you_pick(self, p):
        st = self.__dict__.get("gl_live")
        if st and self.gl_on_clock(st) == self.team:
            self.gl_pick(st, self.team, p)
            self.gl_draft_step(st)

    def finish_gl_draft(self, st):
        lid, order, picks, season = st["lid"], st["order"], st["picks"], st["season"]
        size = rules()["own_roster"]
        rng = random.Random(season * 100 + lid)
        for club in order:
            short = size - len(self.own_players(club))
            if short > 0:
                self.add_fill(club, short, rng)
        self.gl_drafts(lid)[season] = picks
        self.__dict__.setdefault("waivers", {})[lid] = list(order)
        self.gl_live = None
        name = self.league_name(lid)
        if picks:
            top = picks[0]
            self.transactions.append((self.today, f"{GL.season_label(season)} {name} Draft: the {self.club_name(top['club'])} "
                                      f"take {top['name']} first overall ({len(picks)} players picked)", "draft"))
        else:
            self.transactions.append((self.today, f"{GL.season_label(season)} {name} Draft: rosters were already full", "draft"))
        if self.screen == "gldraft":
            self.screen = "calendar"

    def gl_draft_waiting(self):
        st = self.__dict__.get("gl_live")
        return bool(st) and self.gl_on_clock(st) == self.team

    def waiver_day(self, lid):
        """In season: clubs with a spot open (or a placeholder a real player would take) claim free agents in waiver
        order, one each a day. A club that claims goes to the back of the order (rotating priority, like real life)."""
        order = self.__dict__.setdefault("waivers", {}).setdefault(lid, list(self.clubs.get(lid, [])))
        if not any(self.gleague_on(c) for c in order):
            return
        size = rules()["own_roster"]
        claimed = []
        for club in list(order):
            if len(self.real_own(club)) >= size or self.you_run(club):     # your claims are yours (Free agents)
                continue
            pool = self.gleague_pool(club)
            if not pool:
                break
            p = pool[0]
            self.gleague_contract(p, club)
            self.transactions.append((self.today, f"The {self.club_name(club)} claimed {p.name}", "signing"))
            claimed.append(club)
        for club in claimed:
            order.remove(club)
            order.append(club)

    def gleague_turnover(self):
        T = TURNOVER
        rng = random.Random(hash((self.today.year, 43)))
        typical = GL.GLEAGUE["typical"]
        left = []
        for lid in self.feeder_clubs_leagues():
            for club in self.clubs.get(lid, []):
                self.clear_fill(club)                # placeholders: a new set every season
                if self.you_run(club):               # you decide who comes back (Contracts), among guys who'd come back
                    for p in self.own_players(club):
                        if self.willing(p, club):
                            p.info["glReturn"] = "yes"
                        else:
                            self.to_free_agency(p)
                            left.append(p)
                    self.notice = ("G League deals ran out: choose who comes back on the Contracts screen (before the "
                                   "draft)", self.today)
                    continue
                for p in self.own_players(club):
                    age = self.exact_age(p) or 25.0
                    keep = T["stay"] * _sig((T["stay_age"] - age) / T["stay_age_width"]) * 2 \
                        * min(1.0, math.exp((p.overall - typical) / T["stay_level"]))
                    if rng.random() >= min(0.9, keep):
                        p.team = 0
                        p.info.update(contractType="freeAgent", faSince=self.today.isoformat(), year1="")
                        if hasattr(p, "_contract"):
                            del p._contract
                        left.append(p)
        if left:
            self.transactions.append((self.today, f"G League deals ran out: {len(left)} players are free agents",
                                      "signing"))

    def to_free_agency(self, p):
        p.team = 0
        p.info.update(contractType="freeAgent", faSince=self.today.isoformat(), year1="", glReturn="", affiliatePlayer="")
        if hasattr(p, "_contract"):
            del p._contract

    def settle_returners(self, club):
        """Draft day: the players you let go leave (the rest are back)."""
        for p in self.own_players(club):
            if p.info.get("glReturn") == "no":
                self.to_free_agency(p)
                self.transactions.append((self.today, f"The {self.club_name(club)} let {p.name} go", "signing"))
            p.info["glReturn"] = ""

    def toggle_return(self, p):
        p.info["glReturn"] = "no" if p.info.get("glReturn") == "yes" else "yes"

    def release_club_player(self, p):
        """Waive one of your G League players: he's a free agent, the spot's open (no dead money on a G League deal)."""
        club = p.team
        self.to_free_agency(p)
        self.confirm_release = None
        self.transactions.append((self.today, f"The {self.club_name(club)} waived {p.name}", "signing"))
        self.notice = (f"You waived {p.name}", self.today)

    def can_claim(self, p):
        """(True, "") if you can claim him for your club now, else (False, why)."""
        club = self.team
        if not self.you_run(club):
            return False, ""
        lid = sim.team_league(club)
        if C.season_of(self.today) not in self.gl_drafts(lid) or not self.gleague_on(club):
            return False, "Claims open after the draft"
        if not self.willing(p, club):
            return False, "Not interested"
        import free_agency as FA
        if FA.market_for(self, p)[1] > N.minimum_for(self.experience(p)) or self.rfa_team(p):
            return False, "Wants an NBA deal"
        if p.injured or p.info.get("retiring"):
            return False, "Not available"
        if len(self.real_own(club)) >= rules()["own_roster"]:
            return False, "Roster full"
        return True, ""

    def claim(self, p):
        ok, _ = self.can_claim(p)
        if not ok:
            return
        club = self.team
        self.gleague_contract(p, club)
        self.transactions.append((self.today, f"The {self.club_name(club)} claimed {p.name}", "signing"))
        self.notice = (f"You claimed {p.name}", self.today)
        order = self.__dict__.setdefault("waivers", {}).setdefault(sim.team_league(club), [])
        if club in order:                 # to the back of the waiver order
            order.remove(club)
            order.append(club)

    def claim_button(self, s, mouse, p, rect):
        ok, why = self.can_claim(p)
        if ok:
            color = team_color(self.team)
            self.button(s, mouse, rect, "Claim", lambda pl=p: self.claim(pl), color, color, WHITE, 15, 6)
        elif why:
            text(s, why, rect[0] + rect[2] // 2, rect[1], 14, OTHER_MONTH, bold=True, align="center", h=rect[3])

    def fill_club(self, club, urgent=False, camp=None):
        """Sign free agents nobody in the NBA wants (generated players if there aren't any). In camp: up to
        standardRoster. In season: a spot now and then, or right away (urgent) when the club can't put 8 on the floor."""
        own = self.own_players(club)
        if camp is None:
            camp = (self.today.month, self.today.day) >= TURNOVER["camp"] and not self.gleague_started(club)
        if urgent:
            need = max(1, sim.ROSTER["min_dressed"] - sum(not p.injured for p in own))
        else:
            if len(own) >= rules()["own_roster"]:
                return
            rng0 = random.Random(hash((self.today.toordinal(), club, 47)))
            if not camp and rng0.random() > TURNOVER["fill_chance"]:
                return
            need = rules()["own_roster"] - len(own) if camp else 1
        rng = random.Random(hash((self.today.toordinal(), club, 53)))
        import free_agency as FA
        # free agents no NBA team would pay more than the minimum, who'd take a G League deal; the club takes the
        # best value (the same player value NBA teams use, so younger guys win ties with older ones)
        pool = [p for p in self.league.players if C.is_free_agent(p, self.teams) and not p.info.get("retired")
                and not p.info.get("retiring") and not self.rfa_team(p) and not p.injured
                and self.willing(p, club) and FA.market_for(self, p)[1] <= N.minimum_for(self.experience(p))]
        pool.sort(key=lambda p: -self.player_value(p, 0))
        for p in pool[:need]:
            self.gleague_contract(p, club)
            self.transactions.append((self.today, f"{p.name} signed with the {self.club_name(club)}", "signing"))
            need -= 1
        if need > 0:
            self.add_fill(club, need, rng)

    def willing(self, p, club):
        """Would he sign with this club's league this season? (WILLING: his overall against the league's reputation.)"""
        W = WILLING
        standard = W["base"] + W["per_ovr"] * (p.overall - 70)
        chance = _sig((rules()["reputation"] - standard) / W["width"])
        roll = random.Random(p.id * 7907 + C.season_of(self.today) * 31 + sim.team_league(club)).random()
        return roll < chance

    def gleague_started(self, club):
        st = self.__dict__.get("other", {}).get(sim.team_league(club))
        return bool(st and st["games"] and self.today >= st["games"][0]["date"])

    # ----- placeholders: the rest of a G League roster -----
    def club_fill(self):
        """{club: [placeholder, ...]}: generic G League players filling out each club's roster (League.team adds
        them). Like the Olympics' placeholders: no player page, no development, no career, can't be signed, and a
        new set every season."""
        fill = self.__dict__.setdefault("fill", {})
        self.league.extra_rosters = fill
        return fill

    def clear_fill(self, club):
        self.club_fill()[club] = []
        sim.Player.roster_version += 1

    def add_fill(self, club, n, rng):
        fill = self.club_fill()
        for _ in range(n):
            fill.setdefault(club, []).append(self.make_fill(club, rng))
        sim.Player.roster_version += 1

    def fill_nation(self, club, rng):
        """Where a generated player is from (his nationality and his name pool): the teams tab's fillNations for his
        club, or else his league's (leagues tab). "Spain" = all Spanish; "Spain 70; USA 20; Serbia 10" = weighted
        (a name with no number counts 1). Blank = USA."""
        text = ((sim.TEAMS.get(club, {}).get("fillNations") or "").strip()
                or (GL._league_rows()[0].get(sim.team_league(club), {}).get("fillNations") or "").strip())
        table = []
        for part in text.split(";"):
            bits = part.strip().rsplit(None, 1)
            if not bits:
                continue
            try:
                table.append((bits[0], float(bits[1])) if len(bits) == 2 else (part.strip(), 1.0))
            except ValueError:
                table.append((part.strip(), 1.0))
        table = [(n, w) for n, w in table if n and w > 0]
        if not table:
            return "USA"
        x = rng.uniform(0, sum(w for _, w in table))
        for n, w in table:
            x -= w
            if x <= 0:
                return n
        return table[-1][0]

    def make_fill(self, club, rng):
        """A generic G League player: an NBA player's ratings as a template, moved to a G League level. A college
        club's: a walk-on, around the club's own level (college_fill)."""
        G = GL.GLEAGUE
        college = sim.team_league(club) in self.college_leagues()
        if college:
            target = GL.roll_level(rng, dict(G, typical=self.walk_on_level(club)))
        else:
            target = GL.roll_level(rng, dict(G, typical=rules()["fill_level"]))
        n = self.__dict__.get("fill_next", 9_000_000)
        self.fill_next = n + 1
        templates = [q for q in self.league.players if q.team in self.teams] or self.league.players
        slot = ("pointGuard", "shootingGuard", "smallForward", "powerForward", "center")[n % 5]
        base = rng.choice([q for q in templates if q.comfort.get(slot, 0) >= 80] or templates)
        row = dict(base.info)
        pools = DR.name_pools(self.league.players)
        nation = self.fill_nation(club, rng)
        firsts, lasts = pools.get(nation, pools["_all"])
        first, last = DR.unique_name(rng, firsts, lasts, set())
        age = rng.uniform(*COLLEGE_FILL["ages"]) if college else \
            min(G["age_max"], max(G["age_min"], rng.gauss(G["age_mid"], G["age_sd"])))
        row.update(firstName=first, lastName=last, playerID=str(n), nationality=nation, teamID=str(club), injured="",
                   careerStats="", rightsTeam="", rightsStatus="",
                   contractType="walkOn" if college else "gLeague", birdTeam="", experience="",
                   birthYear=str(self.today.year - int(age)), number="")
        import gm_faces                         # (imported here: at the top it would be a circular import)
        row.update(gm_faces.random_look(row["playerID"]))      # his own random face (not the template's)
        p = sim.Player(row)
        skip = {"height", "wingspan", "weight", "playerID", "teamID", "birthYear", "birthMonth", "birthDay", "number",
                "preferredNumber", "experience", "overall"}
        for _ in range(2):          # nudge every rating until he's about the target
            self.league.rate_player(p)
            d = target - p.overall
            for k in list(p.stats):
                if k not in skip and k in base.info and k not in sim.SLOTS:
                    p.stats[k] = max(20.0, min(95.0, p.stats[k] + d))
        self.league.rate_player(p)
        DR.refresh_positions(self.league, [p])     # his positions from his ratings, like everyone's
        for _ in range(3 if college else 0):       # walk-ons: land on the level (new positions move the overall)
            d = target - p.overall
            for k in list(p.stats):
                if k not in skip and k in base.info and k not in sim.SLOTS:
                    p.stats[k] = max(20.0, min(95.0, p.stats[k] + d))
            DR.refresh_positions(self.league, [p])
        p.two_way = 0.0
        p.placeholder = True
        return p

    # ----- college clubs: nobody signs, walk-ons fill the roster -----
    def college_leagues(self):
        """Other leagues that aren't feeders (leagueType "college"): no signings, no draft, no waivers."""
        feeders = set(sim.feeder_leagues())
        return [lid for lid in self.other_leagues() if lid not in feeders]

    def college_fill(self, lid):
        """(roster size, walk-on gap) from the league's row: standardRoster, fillGap (walk-ons are about this many
        overall points under the club's own players' average)."""
        r = GL._league_rows()[0].get(lid, {})
        return (GL._int(r.get("standardRoster"), COLLEGE_FILL["roster"]),
                float(r.get("fillGap") or COLLEGE_FILL["gap"]))

    def walk_on_level(self, club):
        """A college club's typical walk-on overall: the teams tab's teamLevel; blank, its real players' average
        minus fillGap; no real players either, the league row's fillLevel."""
        lid = sim.team_league(club)
        v = (sim.TEAMS.get(club, {}).get("teamLevel") or "").strip()
        if v:
            return float(v)
        _, gap = self.college_fill(lid)
        real = self.real_own(club)
        if real:
            return sum(q.overall for q in real) / len(real) - gap
        r = GL._league_rows()[0].get(lid, {})
        return float(r.get("fillLevel") or COLLEGE_FILL["level"])

    def fill_college(self, club, seed):
        """A new set of walk-ons: the roster up to size (none if it's full)."""
        self.clear_fill(club)
        size, _ = self.college_fill(sim.team_league(club))
        short = size - len(self.real_own(club))
        if short > 0:
            self.add_fill(club, short, random.Random(hash((seed, club, 61))))

    def college_day(self):
        """Aug 1 (after the draft and graduations): every college club gets its walk-ons for the new season."""
        if (self.today.month, self.today.day) != TURNOVER["day"]:
            return
        self.recruits_join()             # this year's signed recruits arrive first (gm_recruits)
        self.portal_join()               # and transfers move to their new schools (gm_portal)
        for lid in self.college_leagues():
            for club in self.clubs.get(lid, []):
                self.fill_college(club, self.today.year)

    def trim_club(self, club):
        """The day before the season: down to standardRoster (the club's worst go)."""
        fill = self.club_fill().get(club, [])
        extra = len(self.own_players(club)) - rules()["own_roster"]
        while extra > 0 and fill:            # placeholders go first
            fill.pop()
            extra -= 1
        sim.Player.roster_version += 1
        own = sorted((p for p in self.own_players(club) if not getattr(p, "placeholder", False)), key=lambda p: -p.overall)
        for p in own[len(own) - max(0, extra):] if extra > 0 else []:
            p.team = 0
            p.info.update(contractType="freeAgent", faSince=self.today.isoformat(), year1="")
            if hasattr(p, "_contract"):
                del p._contract
            self.transactions.append((self.today, f"The {self.club_name(club)} waived {p.name}", "signing"))

    def camp_cut_to_affiliate(self, p, tid):
        """An Exhibit 10 cut from camp: he joins his team's affiliate."""
        club = self.affiliate(tid)
        if not club:
            return
        season = str(C.season_of(self.today))
        have = sum(1 for q in self.own_players(club) if q.info.get("affiliatePlayer") == season)
        if have >= rules()["affiliates"]:          # the organization's affiliate player spots are full
            return
        self.gleague_contract(p, club)
        p.info["affiliatePlayer"] = season
        self.transactions.append((self.today, f"{p.name} joins the {self.club_name(club)} (affiliate player)", "signing"))

    def coaching_roster(self):
        """Who's on your Coaching screen: your roster, minus your guys who are down with the G League club (your
        national team in an International save)."""
        if self.__dict__.get("national") is not None:
            return self.national_roster()
        return [p for p in self.league.team(self.team) if not (p.team == self.team and p.__dict__.get("assigned"))]

    def sync_plan(self):
        """Your plan matches who's on your roster: anyone gone comes off it (a starter's spot goes to your first guy
        off the bench), anyone new goes to the end of the bench. Moves happen without you (call-ups, the parent
        club's assignments, signings), so this runs every day and on the Coaching screen."""
        plan = self.__dict__.get("plan")
        if not plan or (self.team is None and self.__dict__.get("national") is None):
            return
        ids = [p.id for p in self.coaching_roster()]
        here = set(ids)
        plan["bench"] = [i for i in plan["bench"] if i in here and i not in plan["starters"]]
        starters = []
        for i in plan["starters"]:
            if i not in here:
                i = plan["bench"].pop(0) if plan["bench"] else None
            if i is not None:
                starters.append(i)
        plan["starters"] = starters
        listed = set(plan["starters"]) | set(plan["bench"])
        plan["bench"] += [i for i in ids if i not in listed]
        while len(plan["starters"]) < 5 and plan["bench"]:
            plan["starters"].append(plan["bench"].pop(0))
        plan["rest"] = [i for i in plan.get("rest", []) if i in here]

    # ----- your controls (player page) -----
    def assign_button(self, s, mouse, p, rect):
        """Your player: Assign to / Recall from your affiliate (or why he can't go)."""
        if self.team is None or p.team != self.team:
            return
        club = self.assigned_to(p)
        if C.contract(p).two_way:           # your two-way: with you, or with the affiliate (your call, any day)
            aff = self.affiliate(p.team)
            if club:
                self.button(s, mouse, rect, f"Call up from {abbr(club)}", lambda: self.call_up(p), BUTTON, BUTTON_HOVER,
                            WHITE, 15)
            elif aff and self.gleague_on(aff) and not p.injured:
                self.button(s, mouse, rect, f"Send down to {abbr(aff)}", lambda: self.send_down(p), BUTTON,
                            BUTTON_HOVER, WHITE, 15)
            elif aff:
                text(s, "G League isn't in season" if not self.gleague_on(aff) else "Hurt", rect[0] + rect[2], rect[1],
                     14, SOFT, align="right", h=rect[3])
            return
        if club and not C.contract(p).two_way:
            label = "Recall (rehab)" if p.__dict__.get("rehab_left") else f"Recall from {abbr(club)}"
            self.button(s, mouse, rect, label, lambda: self.recall(p), BUTTON, BUTTON_HOVER, WHITE, 15)
            return
        how, why = self.can_assign(p)
        if how:
            label = f"Rehab with {abbr(self.affiliate(p.team))}" if how == "rehab" else f"Assign to {abbr(self.affiliate(p.team))}"
            self.button(s, mouse, rect, label, lambda: self.assign(p, rehab=how == "rehab"), BUTTON, BUTTON_HOVER, WHITE, 15)
        elif why:
            text(s, why, rect[0] + rect[2], rect[1], 14, SOFT, align="right", h=rect[3])

    # ----- contracts screen: a college team -----
    def draw_college_contracts(self, s, mouse, tid):
        """A college roster: NIL deals (year1), scholarships and walk-ons, against the team's nilBudget (teams tab)
        and the league's scholarships (leagues tab)."""
        import league_rules
        color = team_color(tid)
        card = pygame.Rect(32, 144, W - 64, H - 144 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, color, (card.x + 24, card.y + 22, 8, 32))
        title = f"{self.club_name(tid)} roster"
        text(s, title, card.x + 44, card.y + 18, 28, TEXT, bold=True)
        team = self.league.team(tid)
        nil_of = lambda p: DR.nil_now(p)
        kind_of = lambda p: ("walkOn" if getattr(p, "placeholder", False)
                             else (p.info.get("contractType") or "").strip() or "scholarship")
        aid = [p for p in team if kind_of(p) in ("nil", "scholarship")]
        walk = [p for p in team if kind_of(p) not in ("nil", "scholarship")]
        row = league_rules.load()[0].get(sim.team_league(tid), {})
        try:
            limit = int(float(row.get("scholarships") or 0))
        except ValueError:
            limit = 0
        try:
            budget = float(str(sim.TEAMS.get(tid, {}).get("nilBudget") or 0).replace(",", ""))
        except ValueError:
            budget = 0.0
        spent = sum(nil_of(p) for p in team)
        text(s, f"{len(aid)}{'/' + str(limit) if limit else ''} scholarships   ·   {len(walk)} walk-ons",
             card.x + 44 + font(28, True).size(title)[0] + 24, card.y + 27, 16, SOFT, bold=True)
        text(s, f"{C.season_label(C.season_of(self.today))}:  {C.money(spent)} in NIL"
             + (f" of {C.money(budget)}" if budget else ""), card.right - 24, card.y + 26, 18, SOFT, align="right")
        cols = [("AGE", 70), ("YEAR", 80), ("POS", 140), ("OVR", 90), ("DEAL", 200), ("NIL", 150), ("STATUS", 200)]
        name_w = card.width - 48 - sum(w for _, w in cols)
        y = card.y + 76
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 32))
        text(s, "PLAYER", card.x + 24, y, 14, TEXT, bold=True, h=32)
        cx = card.x + 24 + name_w
        for label, cw in cols:
            cx += cw
            text(s, label, cx - 8, y, 14, TEXT, bold=True, align="right", h=32)
        y += 32
        rows = ([("SCHOLARSHIPS", None)] + [(None, p) for p in sorted(aid, key=lambda p: (-nil_of(p), -self.seen_ovr(p)))]
                + ([("WALK-ONS", None)] if walk else []) + [(None, p) for p in sorted(walk, key=lambda p: -self.seen_ovr(p))])
        row_h = max(20, min(30, (card.bottom - 12 - y) // max(1, len(rows))))
        fs = 16 if row_h >= 26 else 14
        names = C.TYPE_NAMES          # contractTypes tab labels
        for head, p in rows:
            if y + row_h > card.bottom - 8:
                break
            if head:
                text(s, head, card.x + 24, y, 13, SOFT, bold=True, h=row_h)
                y += row_h
                continue
            ph = getattr(p, "placeholder", False)
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            name_rect = pygame.Rect(card.x + 16, y, name_w, row_h)
            if not ph:
                if name_rect.collidepoint(mouse):
                    pygame.draw.rect(s, HOVER_BG, name_rect, border_radius=4)
                self.buttons.append((name_rect, lambda pl=p: self.open_player(pl)))
            text(s, p.name, card.x + 24, y, fs, OTHER_MONTH if ph else TEXT, bold=not ph, h=row_h)
            k = kind_of(p)
            nil = nil_of(p)
            if k == "nil" and not nil:
                k = "scholarship"
            age = self.age(p)
            vals = [age if age is not None else "-", "-" if ph else self.experience_text(p),
                    " / ".join(sim.position_list(p)) or "-", "-" if ph else self.shown_ovr(p),
                    names.get(k, k) + ("  (placeholder)" if ph else ""), C.money(nil, True) if nil else "-",
                    "Healthy" if not p.injured else f"Out ({p.injury})"]
            cx = card.x + 24 + name_w
            for (label, cw), v in zip(cols, vals):
                cx += cw
                text(s, v, cx - 8, y, fs, SOFT if label in ("DEAL", "STATUS") else TEXT, bold=label in ("OVR", "NIL"),
                     align="right", h=row_h)
            y += row_h

    # ----- contracts screen: a G League club -----
    def draw_club_contracts(self, s, mouse, tid):
        """A G League club's roster and deals: its own players (one-season G League deals at the league salary),
        NBA players with it on assignment or two-ways (their NBA deals, paid by the parent), and placeholders."""
        color = team_color(tid)
        card = pygame.Rect(32, 144, W - 64, H - 144 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, color, (card.x + 24, card.y + 22, 8, 32))
        title = f"{self.club_name(tid)} roster"
        text(s, title, card.x + 44, card.y + 18, 28, TEXT, bold=True)
        team = self.league.team(tid)
        own = [p for p in team if p.team == tid and not getattr(p, "placeholder", False)]
        fill = [p for p in team if getattr(p, "placeholder", False)]
        nba = [p for p in team if p.team != tid]
        R = rules()
        parent = self.affiliate_of(tid)
        aff = sum(1 for p in own if p.info.get("affiliatePlayer") == str(C.season_of(self.today)))
        text(s, f"{len(own) + len(fill)}/{R['own_roster']} G League   ·   {len(nba)} from {abbr(parent) if parent else 'the NBA'}"
             f"   ·   {aff}/{R['affiliates']} affiliate players", card.x + 44 + font(28, True).size(title)[0] + 24,
             card.y + 27, 16, SOFT, bold=True)
        payroll = sum(int(float(p.info.get("year1") or 0)) for p in own) + R["salary"] * len(fill)
        text(s, f"{C.season_label(C.season_of(self.today))}:  {C.money(payroll)} in G League deals ({C.money(R['salary'])} each, "
             f"one season, no cap)", card.right - 24, card.y + 26, 18, SOFT, align="right")
        cols = [("AGE", 70), ("POS", 140), ("OVR", 80), ("CONTRACT", 260), ("THIS SEASON", 170), ("STATUS", 260)]
        name_w = card.width - 48 - sum(w for _, w in cols)
        y = card.y + 76
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 32))
        text(s, "PLAYER", card.x + 24, y, 14, TEXT, bold=True, h=32)
        cx = card.x + 24 + name_w
        for label, cw in cols:
            cx += cw
            text(s, label, cx - 8, y, 14, TEXT, bold=True, align="right", h=32)
        y += 32
        rows = ([("G LEAGUE CONTRACTS", None)] + [(None, p) for p in sorted(own, key=lambda p: -self.seen_ovr(p))]
                + [(None, p) for p in fill]
                + ([(f"FROM {abbr(parent) if parent else 'THE NBA'} (THEIR CONTRACTS)", None)] if nba else [])
                + [(None, p) for p in sorted(nba, key=lambda p: -self.seen_ovr(p))])
        row_h = max(20, min(30, (card.bottom - 12 - y) // max(1, len(rows))))
        fs = 16 if row_h >= 26 else 14
        first = self.season_index()
        for head, p in rows:
            if y + row_h > card.bottom - 8:
                break
            if head:
                text(s, head, card.x + 24, y, 13, SOFT, bold=True, h=row_h)
                y += row_h
                continue
            ph = getattr(p, "placeholder", False)
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            name_rect = pygame.Rect(card.x + 16, y, name_w, row_h)
            if not ph:
                if name_rect.collidepoint(mouse):
                    pygame.draw.rect(s, HOVER_BG, name_rect, border_radius=4)
                self.buttons.append((name_rect, lambda pl=p: self.open_player(pl)))
            text(s, p.name, card.x + 24, y, fs, OTHER_MONTH if ph else TEXT, bold=not ph, h=row_h)
            if not ph and p.team == tid and self.you_run(tid):
                row_hover = card.x <= mouse[0] <= card.right and y <= mouse[1] < y + row_h
                if p.info.get("glReturn"):       # deals ran out: keep him or let him go (decided on draft day)
                    back = p.info["glReturn"] == "yes"
                    rb = pygame.Rect(card.x + 24 + name_w - 120, y + 2, 112, row_h - 4)
                    pygame.draw.rect(s, WIN if back else LOSS, rb, border_radius=5)
                    text(s, "Coming back" if back else "Letting go", rb.centerx, rb.y, fs - 3, WHITE, bold=True,
                         align="center", h=rb.height)
                    self.buttons.insert(0, (rb, lambda pl=p: self.toggle_return(pl)))
                else:                            # waive him (click twice)
                    sure = self.__dict__.get("confirm_release") == p.id
                    rb = pygame.Rect(card.x + 24 + name_w - 96, y + 2, 84, row_h - 4)
                    if sure or row_hover:
                        pygame.draw.rect(s, LOSS if sure else (HEADER_BG if rb.collidepoint(mouse) else CARD), rb,
                                         border_radius=5)
                        text(s, "Confirm" if sure else "Release", rb.centerx, rb.y, fs - 3, WHITE if sure else LOSS,
                             bold=True, align="center", h=rb.height)
                    self.buttons.insert(0, (rb, (lambda pl=p: self.release_club_player(pl)) if sure
                                            else (lambda pl=p: setattr(self, "confirm_release", pl.id))))
            c = C.contract(p)
            if ph:
                kind, pay, status = "G League (placeholder)", C.money(R["salary"]), "-"
            elif p.team == tid:
                kind = "G League" + ("  (affiliate player)" if p.info.get("affiliatePlayer") == str(C.season_of(self.today)) else "")
                pay = C.money(int(float(p.info.get("year1") or 0)))
                status = "Healthy" if not p.injured else f"Out ({p.injury})"
            else:
                kind = f"{abbr(p.team)} " + C.TYPE_NAMES.get(c.type, c.type)
                pay = C.money(c.salary(first), True) if c.salary(first) else "-"
                status = ("Two-way" if c.two_way else "Rehab assignment" if p.__dict__.get("rehab_left") else "On assignment") \
                    + ("" if not p.injured else f", out ({p.injury})")
            age = self.age(p)
            vals = [age if age is not None else "-", " / ".join(sim.position_list(p)) or "-",
                    "-" if ph else self.shown_ovr(p), kind, pay, status]
            cx = card.x + 24 + name_w
            for (label, cw), v in zip(cols, vals):
                cx += cw
                text(s, v, cx - 8, y, fs, SOFT if label in ("CONTRACT", "STATUS") else TEXT, bold=label == "OVR",
                     align="right", h=row_h)
            y += row_h

    # ----- the Draft tab: a G League draft -----
    def draw_gleague_draft(self, s, mouse, lid):
        st = self.__dict__.get("gl_live")
        if st and st["lid"] == lid:
            return self.draw_gl_draft_room(s, mouse, st)
        drafts = self.gl_drafts(lid)
        card = pygame.Rect(32, 84, W - 64, H - 84 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        name = self.league_name(lid)
        if not drafts:              # no draft has happened in this save yet: nothing to show
            text(s, f"{name} Draft", card.x + 28, card.y + 18, 28, TEXT, bold=True)
            return
        seasons = sorted(drafts)
        season = getattr(self, "gl_draft_season", None)
        if season not in drafts:
            season = self.gl_draft_season = seasons[-1]
        picks = drafts[season]
        title = f"{GL.season_label(season)} {name} Draft"
        tw = text(s, title, card.x + 28, card.y + 18, 28, TEXT, bold=True)
        if len(seasons) > 1:
            self.choice_dropdown(s, mouse, (card.x + 48 + tw, card.y + 14, 160, 38), season,
                                 [(y, GL.season_label(y)) for y in reversed(seasons)],
                                 lambda y: setattr(self, "gl_draft_season", y), "gl_draft_season")
        d = rules()["draft_day"]
        text(s, f"{len(picks)} picked. Worst record last season picks first, the same order every round; returning "
                f"and affiliate players don't use a pick. Draft day: {datetime.date(2000, *d).strftime('%b')} {d[1]}.",
             card.x + 28, card.y + 58, 15, SOFT)
        cols = [("RND", 60), ("PICK", 70), ("CLUB", 280), ("PLAYER", 360), ("AGE", 70), ("POS", 140), ("OVR", 80),
                ("NOW", 200)]
        y = card.y + 92
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 32))
        cx = card.x + 24
        for label, cw in cols:
            text(s, label, cx, y, 14, TEXT, bold=True, h=32)
            cx += cw
        y += 32
        row_h = 28
        rows = max(1, (card.bottom - 8 - y) // row_h)
        self.dr_count, self.dr_rows = len(picks), rows          # the mouse wheel scrolls it (scroll_draft)
        first = max(0, min(getattr(self, "dr_scroll", 0), len(picks) - rows))
        for pk in picks[first:first + rows]:
            try:
                p = self.player_by_id(pk["pid"])
            except KeyError:
                p = None
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            now = "-" if p is None else (self.club_name(p.team) if p.team in C.OTHER_CLUBS else
                                         sim.TEAM_NAMES.get(p.team, "Free agent") if p.team else "Free agent")
            age = self.age(p) if p is not None else None
            vals = [pk["round"], pk["pick"], self.club_name(pk["club"]), pk["name"], age if age is not None else "-",
                    " / ".join(sim.position_list(p)) if p is not None else "-", self.shown_ovr(p) if p is not None else "-", now]
            cx = card.x + 24
            for (label, cw), v in zip(cols, vals):
                text(s, v, cx, y, 15, TEXT, bold=label == "PLAYER", h=row_h)
                cx += cw
            if p is not None:
                self.buttons.append((pygame.Rect(card.x + 24 + 410, y, 360, row_h), lambda pl=p: self.open_player(pl)))
            y += row_h

    # ----- your calendar when you coach outside the NBA -----
    def other_calendar_events(self, lid, day):
        """G League dates: deals running out, the draft, the opener, opening night, playoffs."""
        import league_rules as LR
        events = []
        md = (day.month, day.day)
        name = self.league_name(lid)
        if md == TURNOVER["day"] and lid not in self.college_leagues():
            events.append((f"{name} deals end", hex_color("6B4FA0")))
        if md == rules()["draft_day"] and self.has_draft(lid):
            events.append((f"{name} Draft", hex_color("7B3FC4")))
        if lid in self.college_leagues():
            events += self.college_calendar_events(day)
        st = self.__dict__.get("other", {}).get(lid)
        if st and st["season"] == C.season_of(day) and st["games"]:
            opener = [g for g in st["games"] if g["comp"] == "opener"]
            reg = [g for g in st["games"] if g["comp"] == "reg" and not g.get("ctour")]
            if opener and day == opener[0]["date"]:
                events.append((st.get("opener") or "Opener", hex_color("B5651D")))
            if reg and day == reg[0]["date"]:
                events.append(("Opening night", hex_color("1F5FD6")))
            if reg and day == max(g["date"] for g in reg):
                events.append(("Regular season ends", hex_color("1F5FD6")))
            if lid in self.college_leagues():
                events += self.conference_calendar_events(lid, st, day)
            if day == st["playoffs_start"]:
                events.append(("Playoffs", hex_color("B8860B")))
        return events

    def college_calendar_events(self, day):
        """A college's dates: the NBA's early entry deadline and draft, the transfer portal, signing day, the next
        recruiting class, and commits arriving."""
        import gm_recruits as GR
        import gm_portal as GP
        events = []
        draft_c, portal_c, rec_c = hex_color("7B3FC4"), hex_color("1F8A70"), hex_color("B5651D")
        year = C.season_of(day) + 1
        if day == DR.entry_day(year):
            events.append(("NBA early entry deadline", draft_c))
        if day == DR.draft_day(year):
            events.append(("NBA Draft: round 1", draft_c))
        if day == DR.draft_day(year) + datetime.timedelta(days=1):
            events.append(("NBA Draft: round 2", draft_c))
        o, cl, dl = self.portal_dates(day.year)
        if day == o:
            events.append(("Transfer portal opens", portal_c))
        if day == cl:
            events.append(("Portal entries close", portal_c))
        if day == dl:
            events.append(("Portal deadline", portal_c))
        R = GR.rules()
        for key, label in (("sign_day", "Signing day"), ("day", "New top 100 recruits")):
            try:
                t = datetime.datetime.strptime(R[key], "%b %d")
                if (day.month, day.day) == (t.month, t.day):
                    events.append((label, rec_c))
            except ValueError:
                pass
        if (day.month, day.day) == TURNOVER["day"]:
            events.append(("Commits and transfers arrive", rec_c))
        return events

    def draw_gl_draft_room(self, s, mouse, st):
        """The G League Draft as it happens: who's on the clock, the picks so far, and (your turn) the players you
        can take (best value first; everyone in the pool would come)."""
        lid = st["lid"]
        clock = self.gl_on_clock(st)
        yours = clock == self.team
        left = pygame.Rect(32, 84, 900, H - 84 - 24)
        pygame.draw.rect(s, CARD, left, border_radius=12)
        tw = text(s, f"{GL.season_label(st['season'])} {self.league_name(lid)} Draft", left.x + 28, left.y + 18, 28, TEXT, bold=True)
        status = ("You're on the clock" if yours else f"{self.club_name(clock)} on the clock" if clock else "Done") + \
            f"   ·   round {st['rnd']}, pick {len(st['picks']) + 1}   ·   you have {len(self.real_own(self.team))}/{rules()['own_roster']}"
        text(s, status, left.x + 28, left.y + 58, 16, team_color(self.team) if yours else SOFT, bold=yours)
        self.button(s, mouse, (left.right - 24 - 220, left.y + 16, 220, 38), "Auto-draft for me",
                    lambda: self.run_gleague_draft(lid), BUTTON, BUTTON_HOVER, WHITE, 15)
        cols = [("AGE", 70), ("POS", 150), ("HT", 80), ("OVR", 80), ("", 130)]
        name_w = left.width - 48 - sum(w for _, w in cols)
        y = left.y + 92
        pygame.draw.rect(s, HEADER_BG, (left.x, y, left.width, 32))
        text(s, "AVAILABLE (would sign with you)", left.x + 24, y, 14, TEXT, bold=True, h=32)
        cx = left.x + 24 + name_w
        for label, cw in cols:
            cx += cw
            text(s, label, cx - 8, y, 14, TEXT, bold=True, align="right", h=32)
        y += 32
        pool = self.gl_pool_for(st, self.team)
        row_h = 32
        rows = max(1, (left.bottom - 8 - y) // row_h)
        self.dr_count, self.dr_rows = len(pool), rows
        first = max(0, min(getattr(self, "dr_scroll", 0), len(pool) - rows))
        for p in pool[first:first + rows]:
            pygame.draw.line(s, LINE, (left.x, y + row_h - 1), (left.right, y + row_h - 1))
            nr = pygame.Rect(left.x + 16, y, name_w, row_h)
            if nr.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, nr, border_radius=4)
            text(s, p.name, left.x + 24, y, 16, TEXT, bold=True, h=row_h)
            self.buttons.append((nr, lambda pl=p: self.open_player(pl)))
            n = int(round(p.height_in))
            vals = [self.age(p) if self.age(p) is not None else "-", " / ".join(sim.position_list(p)) or "-",
                    f"{sim.feet_text(n)}", self.shown_ovr(p)]
            cx = left.x + 24 + name_w
            for (label, cw), v in zip(cols[:4], vals):
                cx += cw
                text(s, v, cx - 8, y, 16, TEXT, bold=label == "OVR", align="right", h=row_h)
            if yours:
                b = (left.right - 24 - 120, y + 3, 120, row_h - 6)
                color = team_color(self.team)
                self.button(s, mouse, b, "Draft", lambda pl=p: self.you_pick(pl), color, color, WHITE, 14, 6)
            y += row_h
        if not pool:
            text(s, "Nobody left who'd sign with you.", left.x + 24, y + 8, 16, SOFT)
        # the picks so far
        right = pygame.Rect(left.right + 24, 84, W - 32 - left.right - 24, H - 84 - 24)
        pygame.draw.rect(s, CARD, right, border_radius=12)
        text(s, "Picks", right.x + 24, right.y + 18, 24, TEXT, bold=True)
        y = right.y + 60
        for pk in list(reversed(st["picks"]))[:max(1, (right.bottom - 8 - y) // 28)]:
            mine = pk["club"] == self.team
            text(s, f"{pk['round']}.{pk['pick']}  {abbr(pk['club'])}  {pk['name']}", right.x + 24, y, 15,
                 team_color(self.team) if mine else TEXT, bold=mine, h=28)
            y += 28
