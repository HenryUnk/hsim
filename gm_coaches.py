"""The coaching market: coaches get fired for missing expectations and teams hire from the free agent pool.

Expectations: on opening night every team gets an expected win total from its roster (the same roster-strength
projection the draft odds use). A team expected to contend is also judged on the playoffs.

Each coach carries pressure: how far his teams have fallen short, the last season counting fully and the one before
it half. He's fired when pressure passes his rope:
  rope = 6 wins, + 1 per 4 points of reputation over 70 (Kerr and Spoelstra have a lot, a first-timer little),
         + 6 in his first season and 3 in his second (the honeymoon, counted from the coaches tab's signedDate), + 6 if he won a title in the last 2 seasons.
  Within 3 wins either side of his rope it can go either way (the owner's call); past that he's gone.
When: lottery teams right after the regular season, playoff teams the day they're knocked out. Mid-season (from 30
games in) only when it's really bad: on pace to miss expectations by 8+ wins past his rope (a 30-game start counts
60%, it's a small sample). An interim coach (one of
his assistants) finishes the season, and the job opens in the summer.

Hiring: a team takes 10-35 days to search, then hires the best available coach for it, by reputation. When
several teams are hiring the same day, the better jobs (stronger roster, bigger market) pick first. A team doesn't
rehire the coach it just fired. Fired coaches go back into the pool, so coaches get recycled like in real life.

The pool (coaches tab, teamID 0) gets 3 new assistant coaches every July 1; coaches 70 and older and anyone out of work
3 seasons retire. Your coach is never fired for you: fire and hire on the Coach market screen (Coaching tab).

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

import csv as _csv_mod

from game_common import *

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too

COACHING = dict(
    rope=6.0,              # wins short of expectations a coach survives...
    rep_rope=0.25,         # ...+ this per point of reputation over 70...
    honeymoon=(6.0, 3.0),  # ...+ this in his first and second seasons...
    title_rope=6.0,        # ...+ this with a title in the last 2 seasons
    carry=0.5,             # last season's shortfall still counts half
    band=3.0,              # within this many wins of his rope it can go either way
    goodwill=-8.0,         # beating expectations builds up to this much cushion
    contender=0.60,        # expected win % to be judged on the playoffs too...
    playoff=(5.0, 2.0, -2.0, -4.0, -8.0),   # ...lost in round 1, 2, conference finals, Finals, won it (wins short)
    surprise=-3.0,         # a team not expected to make it that does: credit
    spread=0.15,           # expected win % spread (1 standard deviation of roster strength = 15%, like real records)
    mid_games=30,          # mid-season: from this many games in...
    mid_extra=8.0,         # ...only if on pace to miss by this much past his rope (a small sample counts less)
    mid_every=14,          # ...checked every two weeks until the trade deadline
    search=(10, 35),       # days a team searches before hiring
    new_coaches=3,         # assistants who become candidates every July 1
    retire_age=70,
    idle_years=3,
)
STYLES_O = ["Dynamic", "DriveAndKick", "paceAndSpace", "Motion", "Motion", "Dynamic", "heliocentric", "insideOut"]
STYLES_D = ["switchEverything", "switchEverything", "dropCoverage", "dropCoverage", "blitzAndHustle", "paintProtection"]


class CoachesMixin:
    # ----- setup -----
    def coaching(self):
        """The market's state, set up the first time it's needed: the pool from the coaches tab (teamID 0)."""
        st = self.__dict__.get("_coaching")
        if st is None:
            pool = []
            path = sim.staff_file(os.path.join(os.path.dirname(os.path.abspath(sim.__file__)), "data"))
            if os.path.exists(path):
                for row in _csv_mod.DictReader(open(path, newline="", encoding="utf-8")):
                    if sim.has_name(row) and int(float(row.get("teamID") or 0)) not in self.teams:
                        row["teamID"] = "0"
                        pool.append(sim.Coach(row))
            self.league.coaches.pop(0, None)        # free agents aren't a team's coach
            for c in pool + list(self.league.coaches.values()):
                c.__dict__.setdefault("pressure", 0.0)
                d = self.coach_signed(c)
                if d and c not in pool:
                    # his first season: hired after the regular season (April-June) = the next one
                    c.since = C.season_of(d) + (1 if 4 <= d.month <= 6 else 0)
            st = self._coaching = dict(pool=pool, expect={}, openings={}, fired={}, titles={}, season=None)
        return st

    def coach_signed(self, c):
        """coaches tab signedDate: the day he got the job (interim included)."""
        path = sim.staff_file(os.path.join(os.path.dirname(os.path.abspath(sim.__file__)), "data"))
        if not hasattr(self, "_coach_dates"):
            self._coach_dates = {}
            if os.path.exists(path):
                for row in _csv_mod.DictReader(open(path, newline="", encoding="utf-8")):
                    self._coach_dates[" ".join(sim.row_name(row, "coachName")).strip()] = (row.get("signedDate") or "").strip()
        try:
            return datetime.date.fromisoformat(self._coach_dates.get(c.name, ""))
        except ValueError:
            return None

    def coach_age(self, c):
        """His age today, by his full birthday (like players)."""
        try:
            y = int(float(c.ratings.get("birthYear") or 0))
            m = int(float(c.ratings.get("birthMonth") or 1))
            d = int(float(c.ratings.get("birthDay") or 1))
        except ValueError:
            return None
        if not y:
            return None
        return self.today.year - y - ((self.today.month, self.today.day) < (m, d))

    # ----- expectations -----
    def expected_wins(self, tid):
        """Expected wins this season (set on opening night from the roster)."""
        st = self.coaching()
        if st["season"] != self.schedule_season(self.schedule) or (tid in self.teams and tid not in st["expect"]):
            self.set_expectations()
        return st["expect"].get(tid, GAMES_PER_TEAM / 2)

    def set_expectations(self):
        st = self.coaching()
        top = lambda t: sorted((p.overall for p in self.league.team(t)), reverse=True)[:8]
        strength = {t: sum(top(t)) / max(1, len(top(t))) for t in self.teams}
        mean = sum(strength.values()) / len(strength)
        sd = (sum((v - mean) ** 2 for v in strength.values()) / len(strength)) ** 0.5 or 1.0
        # spread like real records: the best roster ~60+ wins, the worst ~20
        st["expect"] = {t: GAMES_PER_TEAM * max(0.15, min(0.85, 0.5 + COACHING["spread"] * (strength[t] - mean) / sd))
                        for t in self.teams}
        st["season"] = self.schedule_season(self.schedule)

    def rope(self, tid):
        c = self.league.coaches.get(tid)
        if c is None:
            return COACHING["rope"]
        r = COACHING["rope"] + COACHING["rep_rope"] * max(0.0, c.r("reputation", 70) - 70)
        since = c.__dict__.get("since")
        if since is not None:
            yrs = self.schedule_season(self.schedule) - since
            if 0 <= yrs < len(COACHING["honeymoon"]):
                r += COACHING["honeymoon"][yrs]
        won = self.coaching()["titles"].get(tid)
        if won is not None and self.schedule_season(self.schedule) - won <= 1 and c.__dict__.get("title_coach"):
            r += COACHING["title_rope"]
        return r

    def shortfall(self, tid, result=None):
        """Wins short of expectations (negative = beat them), with the playoffs for teams expected to contend."""
        r = next((x for x in self.standings() if x["team"] == tid), None)
        if not r or not r["gp"]:
            return 0.0
        exp = self.expected_wins(tid)
        short = exp - r["pct"] * GAMES_PER_TEAM
        if result is not None:
            if exp / GAMES_PER_TEAM >= COACHING["contender"] and result != "lottery":
                short += COACHING["playoff"][min(4, (5 if result == "champion" else result) - 1)]
            elif exp / GAMES_PER_TEAM < 0.5 and result != "lottery":
                short += COACHING["surprise"]
        return short

    def hot_seat(self, tid):
        """'Safe' / 'Warm' / 'Hot seat' from his pressure (this season so far counted in) against his rope."""
        c = self.league.coaches.get(tid)
        if c is None:
            return "-"
        r = next((x for x in self.standings() if x["team"] == tid), None)
        if r and r["gp"] >= GAMES_PER_TEAM:          # season's done: his pressure already has it
            p = c.__dict__.get("pressure", 0.0)
        else:
            p = COACHING["carry"] * c.__dict__.get("pressure", 0.0) + self.shortfall(tid)
        room = self.rope(tid) - p
        return "Hot seat" if room < COACHING["band"] else "Warm" if room < 2 * COACHING["band"] + 3 else "Safe"

    # ----- firing -----
    def coach_review(self, tid, result):
        """His team's season is over (result: 'lottery', the round it lost in, or 'champion'): keep him or fire him."""
        self.owner_season_end(tid, result)        # the owner judges the GM's goals first (gm_owners)
        c = self.league.coaches.get(tid)
        if c is None:
            return
        st = self.coaching()
        short = self.shortfall(tid, result)
        if result == "champion":
            st["titles"][tid] = self.schedule_season(self.schedule)
            c.title_coach = True
        rope = self.rope(tid)
        c.pressure = max(COACHING["goodwill"], COACHING["carry"] * c.__dict__.get("pressure", 0.0) + short)
        if tid == self.team:
            return
        rng = random.Random(hash((self.today.toordinal(), tid, 53)))
        lo, hi = rope - COACHING["band"], rope + COACHING["band"]
        fired = c.pressure > hi or (c.pressure > lo and rng.random() < (c.pressure - lo) / (hi - lo))
        if c.__dict__.get("interim"):
            fired = True              # an interim coach's job opens up in the summer (he can be a candidate)
        if fired:
            r = next(x for x in self.standings() if x["team"] == tid)
            why = f"{r['w']}-{r['l']}, expected about {self.expected_wins(tid):.0f} wins"
            if isinstance(result, int):
                why += f", out in round {result}"
            self.fire_coach(tid, why)
        else:
            self.season_renewals(tid)        # kept and did his job: an extension before his last season (gm_staffmarket)

    def fire_coach(self, tid, why, interim=False):
        st = self.coaching()
        c = self.league.coaches.get(tid)
        name = c.name if c is not None else "his coach"
        if c is not None:
            if why == "retired":
                c.ratings["salary"] = c.ratings["contractEnd"] = 0.0
            else:
                self.owe_staff(tid, c)       # the rest of his deal is still owed (dead money, gm_staffmarket)
            c.team = 0
            c.ratings["teamID"] = 0
            c.pressure = 0.0
            c.fired_by, c.fired_year = tid, self.schedule_season(self.schedule)
            c.__dict__.pop("since", None)
            c.title_coach = False
            if not c.__dict__.get("interim"):
                st["pool"].append(c)
            verb = ("replaced interim coach" if c.__dict__.get("interim") else
                    "didn't renew head coach" if why == "contract not renewed" else "fired head coach")
            self.transactions.append((self.today, f"{abbr(tid)} head coach {name} retired" if why == "retired"
                                      else f"{abbr(tid)} {verb} {name} ({why})", "coach"))
        new = self.new_coach(random.Random(hash((self.today.toordinal(), tid, 59))), interim=True)
        new.team = tid
        new.since = self.schedule_season(self.schedule)
        self.sign_staff(new, tid, "headCoach", years=1)
        self.league.coaches[tid] = new
        if interim:
            self.transactions.append((self.today, f"{abbr(tid)}: {new.name} takes over as interim coach", "coach"))
        if interim:
            st["openings"].pop(tid, None)     # mid-season: the interim finishes the year, the search starts in the summer
        elif tid != self.team:
            lo, hi = COACHING["search"]
            st["openings"][tid] = self.today + datetime.timedelta(days=random.Random(hash((tid, self.today.toordinal()))).randint(lo, hi))
        else:
            st["openings"][tid] = None        # yours: you hire (the interim coach stays until you do)
        if tid == self.team:
            how = (f"{name}'s contract ran out" if why == "contract not renewed" else
                   f"{name} retired" if why == "retired" else f"You fired {name}")
            self.notice = (f"{how}. {new.name} is the interim coach: hire a new one on the Coach market screen.",
                           self.today)
        elif not interim:
            self.notice = (f"{abbr(tid)} fired {name}", self.today + datetime.timedelta(days=1))

    def mid_season_check(self):
        """Every two weeks from 25 games in to the trade deadline: a disaster gets the coach fired mid-season."""
        if self.today > T.TRADE_DEADLINE or self.today < OPENING_NIGHT or (self.today - OPENING_NIGHT).days % COACHING["mid_every"]:
            return
        for tid in self.teams:
            c = self.league.coaches.get(tid)
            r = next((x for x in self.standings() if x["team"] == tid), None)
            if tid == self.team or c is None or c.__dict__.get("interim") or not r or r["gp"] < COACHING["mid_games"]:
                continue
            sure = min(1.0, r["gp"] / 50)          # 30 games in, a bad start counts 60%
            on_pace = self.shortfall(tid) * sure + COACHING["carry"] * c.__dict__.get("pressure", 0.0)
            if on_pace > self.rope(tid) + COACHING["mid_extra"]:
                self.fire_coach(tid, f"{r['w']}-{r['l']}, expected about {self.expected_wins(tid):.0f} wins", interim=True)

    # ----- hiring -----
    def coach_score(self, c, tid):
        """How much team tid wants him: mostly reputation, and how good its GM thinks he is (gm_staffmarket)."""
        return 0.6 * c.r("reputation", 60) + 0.4 * (self.staff_score(c, "headCoach", tid) - 0.2 * c.r("reputation", 60))

    def candidates(self, tid):
        season = self.schedule_season(self.schedule)
        clubs = [self.league.coaches[t] for t in C.OTHER_CLUBS if t in self.league.coaches and t != self.team]
        return [c for c in self.coaching()["pool"]
                if not (c.__dict__.get("fired_by") == tid and season - c.__dict__.get("fired_year", -9) <= 1)
                and c.role in ("headCoach", "leadAssistant", "offensiveCoordinator", "defensiveCoordinator")] \
            + clubs + self.poachable(tid)

    def hire_coach(self, tid, c):
        st = self.coaching()
        club = c.team if c.team in C.OTHER_CLUBS and self.league.coaches.get(c.team) is c else None
        if club:                     # a G League head coach moving up: his club hires a new one
            self.transactions.append((self.today, f"{abbr(tid)} hired {c.name} away from the {self.club_name(club)}", "coach"))
            del self.league.coaches[club]
            self.club_coaches(also=[club])
            self.transactions.append((self.today, f"The {self.club_name(club)} hired {self.league.coaches[club].name} as head coach", "coach"))
        elif c in st["pool"]:
            st["pool"].remove(c)
        else:                        # another team's assistant: he can always leave for a head coach job
            for t, cs in self.league.__dict__.get("assistants", {}).items():
                if c in cs:
                    cs.remove(c)
                    self.transactions.append((self.today, f"{abbr(tid)} hired {c.name} away from {abbr(t)}'s staff", "coach"))
                    break
        # one coach, one job: wherever else he's still listed (another team's head coach, an assistant, the pool),
        # he's gone from there now, and a club that loses its head coach this way gets a new one
        if c in st["pool"]:
            st["pool"].remove(c)
        for t, cs in self.league.__dict__.get("assistants", {}).items():
            if c in cs:
                cs.remove(c)
        for t in [t for t, x in self.league.coaches.items() if x is c and t != tid]:
            del self.league.coaches[t]
            if t in C.OTHER_CLUBS:
                self.club_coaches(also=[t])
                if not club:
                    self.transactions.append((self.today, f"The {self.club_name(t)} hired {self.league.coaches[t].name} as head coach", "coach"))
            else:
                self.league.coaches[t] = c          # fire_coach clears him out and gives them an interim
                self.fire_coach(t, "left for another job", interim=True)
                if c in st["pool"]:
                    st["pool"].remove(c)
        old = self.league.coaches.get(tid)
        c.role = "headCoach"
        self.sign_staff(c, tid, "headCoach")
        c.team = tid
        c.ratings["teamID"] = tid
        c.pressure = 0.0
        c.interim = False
        # hired after the regular season: his first season is the next one
        c.since = C.season_of(self.today) + (1 if self.today.month < 7 and self.today > SEASON_END else 0)
        self.league.coaches[tid] = c
        st["openings"].pop(tid, None)
        self.transactions.append((self.today, f"{abbr(tid)} hired {c.name} as head coach", "coach"))
        if tid == self.team:
            self.notice = (f"You hired {c.name} as head coach", self.today)
        return old

    def hiring_day(self):
        """End of the day: teams whose search is done hire (better jobs first)."""
        st = self.coaching()
        due = [t for t, d in st["openings"].items() if d is not None and d <= self.today and t != self.team]
        due.sort(key=lambda t: -(self.strength_window(t) + sim.market_size(t) / 50))
        for tid in due:
            pool = self.candidates(tid)
            if not pool:
                st["openings"][tid] = self.today + datetime.timedelta(days=7)
                continue
            self.hire_coach(tid, max(pool, key=lambda c: self.coach_score(c, tid)))

    def coach_dev_mult(self, tid, age):
        """Growth multiplier from the team's development rating (head coach + development staff; sim.COACH: +-10% per
        30 points), half that for players 24 and older. Measured against the top league's average staff, so a league
        of great coaches still grows players at the normal rate, while a bum's players grow slower."""
        if tid not in self.league.coaches and not self.league.__dict__.get("assistants", {}).get(tid):
            return 1.0
        young = 1.0 if age is None or age < sim.COACH["dev_young"] else sim.COACH["dev_old"]
        e, avg = self.staff_dev(tid)["development"]
        return max(0.5, (1 + sim.COACH["dev"] * e * young) / (1 + sim.COACH["dev"] * avg * young))

    def coach_skill_mults(self, tid):
        """{skill: growth multiplier} from the team's staff areas (sim.STAFF_SKILLS), against the top league's average."""
        d = self.staff_dev(tid)
        out = {}
        for area, skills in sim.STAFF_SKILLS.items():
            e, avg = d[area]
            m = max(0.5, 1 + sim.STAFF["dev_skill"] * (e - avg))
            for k in skills:
                out[k] = m
        return out

    def staff_dev(self, tid):
        """{area: (this team's effect, the top league's average effect)} for development, cached for the day."""
        cache = self.__dict__.get("_staff_dev")
        if not cache or cache[0] != self.today:
            areas = ("development",) + tuple(sim.STAFF_SKILLS)
            eff = lambda t: {k: sim.Coach.e(None, k, self.league.staff_ratings(t)) for k in areas}
            top = [eff(t) for t in self.teams]
            avg = {k: sum(x[k] for x in top) / len(top) for k in areas} if top else {k: 0.0 for k in areas}
            cache = self._staff_dev = (self.today, avg, {})
        if tid not in cache[2]:
            mine = {k: sim.Coach.e(None, k, self.league.staff_ratings(tid)) for k in cache[1]}
            cache[2][tid] = {k: (mine[k], cache[1][k]) for k in cache[1]}
        return cache[2][tid]

    # ----- the pool -----
    def new_coach(self, rng, interim=False):
        """A new assistant coach (or an interim head coach from the bench)."""
        pools = DR.name_pools(self.league.players)
        firsts, lasts = pools.get("USA", pools["_all"])
        first, last = DR.unique_name(rng, firsts, lasts, DR.taken_names(self))
        age = rng.randint(38, 55)
        g = lambda lo, hi: rng.randint(lo, hi)
        row = dict(firstName=first, lastName=last, teamID="0", birthYear=str(self.today.year - age), birthMonth=str(g(1, 12)),
                   birthDay=str(g(1, 28)), nationality="USA", offensiveCoachingStyle=rng.choice(STYLES_O),
                   defensiveCoachingStyle=rng.choice(STYLES_D),
                   reputation=str(g(55, 62) if interim else g(58, 72)))
        c = sim.Coach(row)
        c.ratings["birthYear"] = float(row["birthYear"])
        c.pressure = 0.0
        c.interim = interim
        return c

    def coach_offseason(self):
        """July 1: staff contracts roll over (gm_staffmarket), new assistants join the pool; old or long-idle coaches retire."""
        st = self.coaching()
        self.staff_offseason()
        season = self.schedule_season(self.schedule)
        keep = []
        for c in st["pool"]:
            age = self.coach_age(c)
            idle = season - c.__dict__.get("fired_year", season)
            if (age and age >= COACHING["retire_age"]) or idle >= COACHING["idle_years"]:
                self.transactions.append((self.today, f"Coach {c.name} retired", "coach"))
                continue
            keep.append(c)
        st["pool"] = keep
        rng = random.Random(hash((self.today.toordinal(), 61)))
        for _ in range(COACHING["new_coaches"]):
            c = self.new_coach(rng)
            c.fired_year = season
            st["pool"].append(c)

    def coaching_day(self):
        """Daily hook (end of the day): mid-season checks and hires."""
        self.coaching()
        self.staff_setup()
        if (self.today.month, self.today.day) == (OPENING_NIGHT.month, OPENING_NIGHT.day):
            self.set_expectations()          # opening night: what each roster should do this season
        self.mid_season_check()
        self.hiring_day()
        self.staff_fill_day()
        self.owner_day()

    # ----- your coach: the Coach market screen -----
    def open_coach_market(self):
        self.screen = "coachmarket"
        self.coach_confirm = False

    def fire_my_coach(self):
        if not self.__dict__.get("coach_confirm"):
            self.coach_confirm = True
            return
        self.coach_confirm = False
        self.fire_coach(self.team, "your call")

    def my_coach_room(self):
        """What you can pay a new head coach: the staff budget's room plus whoever he replaces (the interim)."""
        cur = self.league.coaches.get(self.team)
        return self.staff_room(self.team) + (self.staff_salary(cur) if cur is not None else 0)

    def hire_my_coach(self, c):
        if self.staff_ask(c, "headCoach", self.team) > self.my_coach_room():
            return                            # the owner won't sign off on a contract over the staff budget
        self.hire_coach(self.team, c)
        self.coach_confirm = False

    def draw_coach_market(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        st = self.coaching()
        color = team_color(self.team)
        self.button(s, mouse, (32, 80, 120, 36), "<  Back", self.open_coaching, HEADER_BG, LINE, TEXT, 15)
        # ----- your coach -----
        mine = self.league.coaches.get(self.team)
        card = pygame.Rect(32, 128, W - 64, 120)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, color, (card.x + 24, card.y + 22, 8, 32))
        if mine:
            tag = "  (interim)" if mine.__dict__.get("interim") else ""
            text(s, f"{mine.name}{tag}", card.x + 44, card.y + 18, 26, TEXT, bold=True)
            exp = self.expected_wins(self.team)
            text(s, f"Expected about {exp:.0f} wins this season   ·   {self.hot_seat(self.team)}   ·   "
                    f"{self.coach_line(mine)}", card.x + 44, card.y + 58, 15, SOFT)
            sure = self.__dict__.get("coach_confirm")
            self.button(s, mouse, (card.right - 24 - 200, card.y + 30, 200, 44), "Confirm: fire him" if sure else "Fire coach",
                        self.fire_my_coach, LOSS if sure else HEADER_BG, LOSS if sure else LINE, WHITE if sure else LOSS, 16, 8)
        hiring = self.team in st["openings"] or (mine is not None and mine.__dict__.get("interim"))
        # ----- the pool -----
        box = pygame.Rect(32, 264, W - 64, H - 264 - 24)
        pygame.draw.rect(s, CARD, box, border_radius=12)
        text(s, "AVAILABLE COACHES", box.x + 24, box.y + 18, 16, TEXT, bold=True)
        text(s, "Fire your coach to hire one of these" if not hiring else "Pick your new head coach",
             box.x + 230, box.y + 20, 14, SOFT)
        cols = [("AGE", 60), ("OFFENSE", 150), ("DEFENSE", 160), ("REP", 60), ("", 150)]
        name_w = box.width - 48 - sum(w for _, w in cols)
        y = box.y + 56
        pygame.draw.rect(s, HEADER_BG, (box.x, y, box.width, 30))
        text(s, "COACH", box.x + 24, y, 13, TEXT, bold=True, h=30)
        cx = box.x + 24 + name_w
        for label, w in cols:
            cx += w
            text(s, label, cx - 8, y, 13, TEXT, bold=True, align="right", h=30)
        y += 30
        pool = sorted((c for c in st["pool"] if c.role in ("headCoach", "leadAssistant", "offensiveCoordinator", "defensiveCoordinator")),
                      key=lambda c: -c.r("reputation", 60))
        room = self.my_coach_room()
        for c in pool:
            if y + 32 > box.bottom - 8:
                break
            pygame.draw.line(s, LINE, (box.x, y + 31), (box.right, y + 31))
            note = ""
            if c.__dict__.get("fired_by"):
                note = f"  (ex-{abbr(c.fired_by)})"
            nw = text(s, c.name + note, box.x + 24, y, 16, TEXT, bold=True, h=32)
            self.buttons.append((pygame.Rect(box.x + 24, y, nw, 32), lambda cc=c: self.open_staff_profile(cc)))
            vals = [self.coach_age(c) or "-", c.offense.title() if c.offense != "paceandspace" else "Pace And Space",
                    c.defense.title(), round(c.r("reputation"))]
            vals[1] = {"driveandkick": "Drive And Kick", "postheavy": "Inside Out"}.get(c.offense, vals[1])
            vals[2] = {"switcheverything": "Switch", "blitzandhustle": "Blitz", "dropcoverage": "Drop",
                       "packline": "Pack Line"}.get(c.defense, vals[2])
            cx = box.x + 24 + name_w
            for (label, w), v in zip(cols[:-1], vals):
                cx += w
                text(s, v, cx - 8, y, 15, TEXT, align="right", h=32)
            if hiring:
                want = self.staff_want(c, "headCoach", self.team)
                if self.walked(c):
                    text(s, "Walked away", box.right - 24, y, 13, LOSS, align="right", h=32)
                elif want <= room:
                    self.button(s, mouse, (box.right - 24 - 170, y + 3, 170, 26), f"Talk  {C.money(want, True)}",
                                lambda cc=c: self.open_staff_talks(cc, "headCoach"), color, color, WHITE, 14, 6)
                else:
                    text(s, f"{C.money(want, True)}: over budget", box.right - 24, y, 13, LOSS, align="right", h=32)
            y += 32

    def coach_line(self, c):
        names = {"switcheverything": "Switch", "blitzandhustle": "Blitz", "dropcoverage": "Drop", "packline": "Pack line",
                 "driveandkick": "Drive and kick", "paceandspace": "Pace and space", "postheavy": "Inside out"}
        return (f"{names.get(c.offense, c.offense.title())} / {names.get(c.defense, c.defense.title())}   ·   "
                f"rep {c.r('reputation'):.0f}")
