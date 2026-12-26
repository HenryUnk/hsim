"""10-day contracts, like the NBA's.

  - Length: tenDayDays (10) days or three of his team's games, whichever is longer. Salary: his minimum, prorated
    for those days (counts on the cap like any standard deal; no dead money when it ends).
  - When: from tenDayStart (Jan 5) to the end of the regular season, with an open standard roster spot.
  - Hardship: any time in the regular season, a team with hardshipOut (4) or more players out can sign one more on a
    10-day even with a full roster.
  - Two per team at most (tenDayMax): after the second, the team signs him for the rest of the season (a one-year
    minimum) or lets him go.
  - When it ends he's a free agent again, or back with his G League club if that's where he came from (when it has
    a spot).
  - AI teams: injury cover (hardship, or short-handed in the window) and G League call-ups, from the same pool as
    minimum deals. When a 10-day ends they decide on the next step by how much he played.
  - You: "Sign 10-day" on his player page (a free agent or a G League player who'd take a minimum).

Rules on the leagues tab, NBA row. Part of the Game class (hoops_game.py). Methods are used through Game."""

import json

from game_common import *
import gm_gleague as GL
import league_rules as LR

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too

TEN_DAY = dict(
    min_games=3,            # it runs until his team has played this many games, if that's longer than the days
    season_days=174,        # a season's days, for prorating the minimum
    hardship_left=14,       # hardship: each of the players out must be out at least this many more days...
    hardship_missed=5,      # ...and already have been out this many (about three games), like the real rule
    hardship_healthy=11,    # AI teams use a hardship spot when they're down to fewer healthy standard players than this...
    hardship_chance=0.3,    # ...this often a day
    need_out=2,             # AI teams in the window: this many out before they look for a 10-day...
    chance=0.25,            # ...and how often a day they act on it
    keep_mpg=8.0,           # minutes a game on his 10-day: around this, a second one is a coin flip...
    keep_width=3.0,         # ...on a curve this wide
    stay_mpg=14.0,          # after the second: around this many minutes, he's kept for the rest of the season
)
_RULES = None


def rules():
    global _RULES
    if _RULES is None:
        leagues, _ = GL._league_rows()
        nba = leagues.get(sim.top_league(), {})
        _RULES = dict(start=LR._md(nba.get("tenDayStart")) or (1, 5), days=GL._int(nba.get("tenDayDays"), 10),
                      max=GL._int(nba.get("tenDayMax"), 2), hardship=GL._int(nba.get("hardshipOut"), 4))
    return _RULES


def _sig(x):
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, x))))


class TenDayMixin:
    # ----- who can sign one -----
    def ten_day_window(self):
        """In the regular season, Jan 5 on (the normal window)."""
        s = C.season_of(self.today)
        start = datetime.date(s + 1, *rules()["start"])
        return start <= self.today <= SEASON_END

    def players_out(self, tid):
        return sum(1 for p in self.league.team(tid) if p.injured)

    def long_out(self, tid):
        """Players who count for a hardship: out 3+ games already and 2+ more weeks to go."""
        n = 0
        for p in self.league.team(tid):
            if not p.injured:
                continue
            back = self.out.get(p.id)
            since = p.__dict__.get("hurt_on")
            if back is not None and (back - self.today).days < TEN_DAY["hardship_left"]:
                continue
            if since is not None and (self.today - since).days < TEN_DAY["hardship_missed"]:
                continue
            n += 1
        return n

    def hardship(self, tid):
        """Hardship: in the regular season, hardshipOut or more long injuries at once (one extra 10-day spot)."""
        in_season = OPENING_NIGHT <= self.today <= SEASON_END
        return in_season and self.long_out(tid) >= rules()["hardship"] \
            and not any(p.info.get("hardship") for p in self.league.team(tid))

    def ten_days_with(self, p, tid):
        try:
            got = json.loads(p.info.get("tenDays") or "{}")
        except ValueError:
            got = {}
        return int(got.get(str(tid), 0)) if got.get("season") == C.season_of(self.today) else 0

    def can_ten_day(self, p, tid):
        """(how, why): how is "window" or "hardship" when team tid can sign him to a 10-day now."""
        if not C.can_sign(p, self.teams) or p.injured or p.info.get("retired") or p.info.get("retiring"):
            return None, ""
        if self.rfa_team(p) or self.big_rosters():
            return None, "Not in the season"
        if self.ten_days_with(p, tid) >= rules()["max"]:
            return None, f"Had {rules()['max']} 10-days with you: sign him for the season"
        import free_agency as FA
        if FA.market_for(self, p)[1] > N.minimum_for(self.experience(p)) * 1.5:
            return None, "Wants a real contract"
        if self.ten_day_window() and self.roster_spots(tid) > 0:
            return "window", ""
        if self.hardship(tid):
            return "hardship", ""
        return None, ("Roster full" if self.ten_day_window() else
                      f"10-days open {datetime.date(2000, *rules()['start']).strftime('%b')} {rules()['start'][1]} "
                      f"(or with {rules()['hardship']}+ players out)")

    # ----- signing and ending -----
    def ten_day_salary(self, p):
        return int(N.minimum_for(self.experience(p)) * rules()["days"] / TEN_DAY["season_days"])

    def sign_ten_day(self, p, tid, how):
        came_from = p.team if p.team in C.OTHER_CLUBS else ""
        n = self.ten_days_with(p, tid) + 1
        if p.__dict__.get("assigned"):
            self.set_assigned(p, None)
        p.team = tid
        self.give_number(p)
        pay = self.ten_day_salary(p)
        p.info.update(contractType="tenDay", optionType="none", optionYears="0", guaranteed=str(pay),
                      signedDate=self.today.isoformat(), twoWayThrough="", faSince="", glReturn="", affiliatePlayer="",
                      tenDayEnd=(self.today + datetime.timedelta(days=rules()["days"])).isoformat(),
                      tenDays=json.dumps({"season": C.season_of(self.today), str(tid): n}),
                      tenDayFrom=str(came_from), hardship="yes" if how == "hardship" else "")
        first = self.season_index()
        for i in range(1, C.YEARS + 1):
            p.info[f"year{i}"] = str(pay) if i - 1 == first else ""
        if hasattr(p, "_contract"):
            del p._contract
        self._lps = (None, None)
        if tid == self.team and self.plan:
            self.plan["bench"].append(p.id)
        what = f"{'second ' if n == 2 else ''}10-day" + (" (hardship)" if how == "hardship" else "")
        text_ = f"{p.name} to {abbr(tid)} ({what})" + (f", called up from the {self.club_name(came_from)}" if came_from else "")
        self.transactions.append((self.today, text_, "signing"))
        if tid == self.team:
            self.notice = (f"Signed {p.name} to a {what}", self.today)
        return text_

    def ten_day_games(self, p):
        """(games his team has played since he signed, his minutes in them)."""
        try:
            since = datetime.date.fromisoformat(p.info.get("signedDate") or "")
        except ValueError:
            return 0, 0.0
        games = sec = 0
        for g in self.schedule:
            if g.get("result") and g["date"] >= since and p.team in (g["home"], g["away"]):
                games += 1
                side = g["result"].home if g["home"] == p.team else g["result"].away
                b = side.box.get(p.id)
                sec += b.sec if b else 0
        return games, sec / 60

    def ten_day_over(self, p):
        try:
            end = datetime.date.fromisoformat(p.info.get("tenDayEnd") or "")
        except ValueError:
            return True
        return self.today >= end and (self.ten_day_games(p)[0] >= TEN_DAY["min_games"] or self.today > SEASON_END)

    def end_ten_day(self, p, why=""):
        """His 10-day is up: back to free agency, or to his G League club."""
        tid = p.team
        club = int(p.info.get("tenDayFrom") or 0)
        if tid == self.team and self.plan:
            self.plan["starters"] = [i for i in self.plan["starters"] if i != p.id]
            self.plan["bench"] = [i for i in self.plan["bench"] if i != p.id]
        p.info.update(tenDayEnd="", hardship="", tenDayFrom="")
        if club and len(self.real_own(club)) < GL_own_roster():
            self.gleague_contract(p, club)
            back = f", back to the {self.club_name(club)}"
        else:
            self.to_free_agency(p)
            back = ""
        self.transactions.append((self.today, f"{p.name}'s 10-day with {abbr(tid)} ended{back}", "signing"))
        if tid == self.team:
            self.notice = (f"{p.name}'s 10-day ended{back}" + (f" ({why})" if why else "") +
                           ": sign him again from his page", self.today)

    def keep_for_season(self, p):
        """After his second 10-day: a one-year minimum (the rest of the season)."""
        tid = p.team
        p.info.update(tenDayEnd="", hardship="", tenDayFrom="")
        self.sign(p, dict(kind="minimum", salary=N.minimum_for(self.experience(p)), years=1, option="none"), tid=tid)
        self.transactions.append((self.today, f"{abbr(tid)} signed {p.name} for the rest of the season", "signing"))

    # ----- the day (end of day, with free agency) -----
    def ten_day_day(self):
        A = TEN_DAY
        rng = random.Random(hash((self.today.toordinal(), 71)))
        # 10-days that are up: AI teams decide by how much he played; yours just end (sign him again if you like)
        for p in [q for q in self.league.players if q.team in self.teams and C.contract(q).type == "tenDay"]:
            if not self.ten_day_over(p):
                continue
            tid = p.team
            if tid == self.team:
                self.end_ten_day(p)
                continue
            games, mins = self.ten_day_games(p)
            mpg = mins / max(1, games)
            n = self.ten_days_with(p, tid)
            hardship = bool(p.info.get("hardship"))
            if n < rules()["max"]:
                keep = rng.random() < _sig((mpg - A["keep_mpg"]) / A["keep_width"])
                healthy = sum(1 for q in self.league.team(tid) if not q.injured and not C.contract(q).two_way)
                ok = (self.long_out(tid) >= rules()["hardship"] and healthy - 1 < A["hardship_healthy"]) \
                    if hardship else self.ten_day_window()
                if keep and ok:
                    how = "hardship" if hardship else "window"
                    self.end_ten_day_quietly(p)
                    self.sign_ten_day(p, tid, how)
                    continue
            elif rng.random() < _sig((mpg - A["stay_mpg"]) / A["keep_width"]) and not hardship \
                    and self.roster_spots(tid) > 0:
                self.keep_for_season(p)
                continue
            self.end_ten_day(p)
        # AI teams sign 10-days: hardship any time in the season, or short-handed in the window with a spot open
        if self.big_rosters():
            return
        for tid in self.teams:
            if tid == self.team:
                continue
            healthy = sum(1 for p in self.league.team(tid) if not p.injured and not C.contract(p).two_way)
            if self.hardship(tid) and healthy < A["hardship_healthy"] and rng.random() < A["hardship_chance"]:
                how = "hardship"            # (real teams only use it when they're really short of bodies)
            elif self.ten_day_window() and self.roster_spots(tid) > 0 and self.players_out(tid) >= A["need_out"] \
                    and rng.random() < A["chance"]:
                how = "window"
            else:
                continue
            pool = [p for p in self.league.players if self.can_ten_day(p, tid)[0]]
            if pool:
                self.sign_ten_day(max(pool, key=lambda q: self.player_value(q, tid)), tid, how)

    def end_ten_day_quietly(self, p):
        p.info.update(tenDayEnd="", hardship="", tenDayFrom="")

    # ----- your button (player page) -----
    def ten_day_button(self, s, mouse, p, rect):
        if not self.gm_mode() or p.team == self.team:
            return
        how, why = self.can_ten_day(p, self.team)
        if how:
            color = team_color(self.team)
            label = "Sign 10-day" + (" (hardship)" if how == "hardship" else "")
            self.button(s, mouse, rect, label, lambda: self.sign_ten_day(p, self.team, how), color, color, WHITE, 15, 6)
        elif why and C.can_sign(p, self.teams):
            text(s, why, rect[0] + rect[2], rect[1], 13, SOFT, align="right", h=rect[3])


def GL_own_roster():
    import gm_assign
    return gm_assign.rules()["own_roster"]
