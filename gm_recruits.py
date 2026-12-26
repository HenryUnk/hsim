"""High school recruits: a top 100 that comes out every fall (leagues tab, the college league's row).

Every recruitDay (May 16, the day after signing day) the next class drops: the class that finishes high school the
spring after (class of 2028 on May 16, 2027). A new save starts with this year's class, its recruiting since May
already played out. Built with the draft class generator
(draft.new_player: a body from the league's body model, positions, skills fitted to an overall, work ethic of his
own), just younger and earlier in his growth:

  his overall now = the rank's typical (recruitOverallTop at #1 down to recruitOverallBottom at the last spot,
                    along recruitGradeCurve) + the draft generator's tails (steals and busts both happen)
                    + the class's strength: a roll (sd recruitClassStrength, at most 2 sd either way) that's all
                    there at #1 and fades out by #recruitStrengthReach (some classes are 2024, some are 2023)
  age             = about 17.9 on recruitDay
  hometown        = a random USA city from the locations tab

Then the rankings (ESPN style): scouts order the class by where he's headed (draft.upside, his ceiling) with a
lot of noise (recruitNoise: sd of the scouts' miss, in rating points; high school rankings miss a lot), and each
rank gets a grade: recruitGradeTop at #1 down to recruitGradeBottom at the last, along
recruitGradeCurve. Stars from the grade: fiveStarGrade and up = 5 stars, fourStarGrade and up = 4, else 3.

Recruiting: every school a recruit could go to gets an interest level (0-100ish):
  interest = w_nil x NIL + w_coach x coach + w_program x program + w_location x location + gut
    NIL      = 100 x r / (r + 0.43), r = the school's offer / his value (recruitValueTop at #1 down to
               recruitValueBottom at the last, along the grade curve): his value = 70, double = 82, half = 54, none = 0
    coach    = the head coach's recruiting rating (staff tab): it follows the coach, so a coach leaving can flip a kid
    program  = the teams tab's prestige
    location = 100 x e^(-miles / recruitMiles) from his hometown to the school (locations tab coordinates)
    gut      = his own feel for each school (sd recruitGut), rolled once and kept
  Only the schools in the game: a recruit picks among the ones that offered him (and still have a spot). No offer, no
  commitment: after signing day he's unsigned and goes away.
Offers: AI schools offer his value to the best recruits they have a shot at, for their open scholarships, out of
their nilBudget. You (a college) make yours on the Scouting tab's recruit board.
Commitments: every recruit gets a decision day when the class comes out (busier months more likely:
recruitCommitMonths, Jan..Dec; the top 25 later). That day he picks the school he likes most among the ones that
offered him and have room (yours is scored like any other). No offers yet: he looks again in two weeks. Signing day
(recruitSignDay, May 15): everyone left picks. A top recruitAnnounceRank (50) guy within three weeks of his day
shows "Committing soon". Committed recruits join on Aug 1.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *

RECRUIT = dict(day="May 16", count=100, overall_top=76.0, overall_bottom=60.0, grade_top=95.4, grade_bottom=82.0,
               curve=0.55, five_star=90.0, four_star=80.0, age=17.9, age_sd=0.45, noise=4.0,
               # recruiting: interest = w_nil x NIL + w_coach x coach + w_program x program + w_location x location + gut
               w_nil=0.45, w_coach=0.25, w_program=0.15, w_location=0.2, gut=8.0, miles=500.0,
               value_top=4_000_000, value_bottom=300_000, sign_day="May 15", need=1.0, target_noise=2.0, reach=2.8, class_size=4, announce_rank=50, local_target=2.0, local_miles=400.0,
               margin=6.0, months="0.6,0.6,0.6,0.8,0.8,0.3,0.6,1.0,1.0,1.5,1.5,0.6",
               strength=1.5, strength_reach=100)
COLS = dict(day="recruitDay", count="recruitCount", overall_top="recruitOverallTop",
            overall_bottom="recruitOverallBottom", grade_top="recruitGradeTop", grade_bottom="recruitGradeBottom",
            curve="recruitGradeCurve", five_star="fiveStarGrade", four_star="fourStarGrade", noise="recruitNoise",
            w_nil="recruitNilWeight", w_coach="recruitCoachWeight", w_program="recruitProgramWeight",
            w_location="recruitLocationWeight", gut="recruitGut", miles="recruitMiles", value_top="recruitValueTop",
            value_bottom="recruitValueBottom", sign_day="recruitSignDay", need="recruitNeed",
            target_noise="recruitTargetNoise", reach="recruitReach", class_size="recruitClassSize",
            announce_rank="recruitAnnounceRank", local_target="recruitLocalTarget", local_miles="recruitLocalMiles",
            margin="recruitMargin", months="recruitCommitMonths",
            strength="recruitClassStrength", strength_reach="recruitStrengthReach")


def college_league():
    """The first college league on the leagues tab (leagueType college), or None."""
    import league_rules as LR
    for lid, r in sorted(LR.load()[0].items()):
        if (r.get("leagueType") or "").strip().lower() == "college":
            return lid
    return None


def rules():
    """RECRUIT, with the college league's row on top."""
    import league_rules as LR
    out = dict(RECRUIT)
    lid = college_league()
    row = LR.load()[0].get(lid, {}) if lid is not None else {}
    for k, col in COLS.items():
        v = (row.get(col) or "").strip()
        if not v:
            continue
        if k in ("day", "sign_day", "months"):
            out[k] = v
        else:
            try:
                out[k] = float(v.replace(",", ""))
            except ValueError:
                pass
    return out


def along(rank, n, top, bottom, curve):
    """top at #1 down to bottom at #n, falling fastest at the top (curve < 1)."""
    f = ((rank - 1) / max(1, n - 1)) ** curve
    return top - (top - bottom) * f


def draw_stars(s, n, x, y, size=14, color=None, gap=3):
    """n filled five-point stars in a row, top-left at (x, y), each size pixels wide. Returns the width used."""
    import math as _m
    color = color or hex_color("D4A017")
    r_out, r_in = size / 2, size / 2 * 0.45
    for i in range(int(n)):
        cx, cy = x + i * (size + gap) + size / 2, y + size / 2
        pts = []
        for k in range(10):
            r = r_out if k % 2 == 0 else r_in
            a = -_m.pi / 2 + k * _m.pi / 5
            pts.append((cx + r * _m.cos(a), cy + r * _m.sin(a)))
        pygame.draw.polygon(s, color, pts)
    return int(n) * (size + gap)



def offer_text(amount, short=False):
    """An offer as words: its NIL, or a scholarship with no NIL (amount 0)."""
    if amount:
        return C.money(amount, True) if short else f"NIL {C.money(amount, True)}"
    return "Scholarship" if short else "scholarship, no NIL"

class RecruitsMixin:
    def recruit_seed(self):
        """This save's own seed for recruits (rolled once, kept in the save)."""
        if "recruit_seed_n" not in self.__dict__:
            self.recruit_seed_n = random.randrange(1 << 30)
        return self.recruit_seed_n

    def recruit_class(self):
        """(year, [recruits]) for the class out now, or (None, [])."""
        rc = self.__dict__.get("recruit_classes") or {}
        if not rc:
            return None, []
        year = max(rc)
        return year, rc[year]

    def reveal_date(self, R=None):
        R = R or rules()
        try:
            t = datetime.datetime.strptime(R["day"], "%b %d")
            return t.month, t.day
        except ValueError:
            return 5, 16

    def recruit_day(self, force=False):
        """Daily: on recruitDay (May 16, the day after the last class's signing day) the next class comes out:
        the class that finishes high school the spring after. force (a new save): this year's class, with the
        recruiting that already happened since its recruitDay played out week by week (your school's staff
        recruiting for you, the same way the AI schools do: you take over its commitments and offers)."""
        R = rules()
        m, d = self.reveal_date(R)
        year = self.today.year + (1 if (self.today.month, self.today.day) >= (m, d) else 0)
        rc = self.__dict__.setdefault("recruit_classes", {})
        if year in rc:
            return
        if not force and (self.today.month, self.today.day) != (m, d):
            return
        if college_league() is None:
            return
        out = datetime.date(year - 1, m, d)
        rc[year] = self.make_recruits(year, R, out)
        top = rc[year][0]
        if not force:
            self.transactions.append((self.today, f"The class of {year} top {int(R['count'])} is out: "
                                      f"{top.name} ({top.info.get('hometown', '')}) is #1", "draft"))
            return
        today, day = self.today, out              # a new save: the months since it came out, week by week
        while day < today:
            self.today = day
            if day.weekday() == 0:
                self.ai_offers(R, include_you=True)      # before you got here, your staff recruited too
            self.decide_day(R)
            day += datetime.timedelta(days=1)
        self.today = today

    def make_recruits(self, year, R, day):
        """The class of `year`: draft.new_player built, ranked ESPN style (see the module notes)."""
        rng = random.Random(self.recruit_seed() + year * 6271)      # a new class every save
        ctx = DR.player_context(self)
        ctx["nations"] = {"USA": 1}
        next_id = DR.next_free_id(self) + 1000
        towns = [r for r in self.us_locations()]
        n = int(R["count"])
        # how good this class is: a roll that lifts or sinks the top of it (2024 and 2025 great, 2023 awful)
        sd = R["strength"]
        strength = max(-2 * sd, min(2 * sd, rng.gauss(0, sd)))
        self.__dict__.setdefault("recruit_strength", {})[year] = round(strength, 2)
        out = []
        for i in range(n):
            rank = i + 1
            now = along(rank, n, R["overall_top"], R["overall_bottom"], R["curve"]) \
                + (DR.roll_now(rng, rank) - DR.typical_now(rank)) \
                + strength * max(0.0, 1 - (rank - 1) / R["strength_reach"])     # the draft generator's tails, the class
            age = max(17.0, min(19.0, rng.gauss(R["age"], R["age_sd"])))
            p = DR.new_player(self, rng, ctx, now, age, next_id + i, day, contract="recruit", team=-1,
                              fame=25 + (n - rank) * 0.3, nation="USA")
            town = rng.choice(towns) if towns else {}
            p.info["hometown"] = f"{town.get('location', '')}, {town.get('region', '')}".strip(", ")
            p.info["hometownID"] = str(town.get("locationID", ""))
            p.recruit_year = year
            p.scout_read = DR.upside(p, age) + rng.gauss(0, R["noise"])     # where scouts think he's headed (often wrong)
            out.append(p)
        out.sort(key=lambda p: -p.scout_read)
        for i, p in enumerate(out):
            p.recruit_rank = i + 1
            p.recruit_grade = round(along(i + 1, n, R["grade_top"], R["grade_bottom"], R["curve"]))
            p.stars = 5 if p.recruit_grade >= R["five_star"] else 4 if p.recruit_grade >= R["four_star"] else 3
        self.set_decision_days(out, year, R)
        return out

    def us_locations(self):
        """The locations tab's USA cities."""
        return [r for r in sim.LOCATIONS.values() if (r.get("nation") or "").strip() == "USA"]

    def is_recruit(self, p):
        return (p.info.get("contractType") or "").strip() == "recruit"

    # ----- recruiting: interest, offers, commitments -----
    def recruiting_live(self):
        """You run a college team: recruiting plays out week by week (otherwise it all resolves on signing day)."""
        return self.team is not None and DR.outside_kind(self.user_league()) == "college"

    def recruit_value(self, p, R=None):
        """His NIL value: a recruit's by his rank, a transfer's from his player value (gm_portal)."""
        if p.__dict__.get("in_portal"):
            return self.portal_worth(p)
        R = R or rules()
        _, cl = self.recruit_class()
        return along(p.recruit_rank, max(1, len(cl)), R["value_top"], R["value_bottom"], R["curve"])

    def place(self, loc_id):
        r = sim.LOCATIONS.get(str(loc_id).strip(), {})
        try:
            return float(r.get("latitude")), float(r.get("longitude"))
        except (TypeError, ValueError):
            return None

    def miles(self, a, b):
        if not a or not b:
            return 1500.0
        import math as _m
        la1, lo1, la2, lo2 = map(_m.radians, (a[0], a[1], b[0], b[1]))
        h = _m.sin((la2 - la1) / 2) ** 2 + _m.cos(la1) * _m.cos(la2) * _m.sin((lo2 - lo1) / 2) ** 2
        return 3959 * 2 * _m.asin(min(1.0, _m.sqrt(h)))

    def gut(self, p, key, R):
        g = p.__dict__.setdefault("gut", {})
        if key not in g:
            g[key] = random.Random(hash((p.id, str(key), 919, self.recruit_seed()))).gauss(0, R["gut"])
        return g[key]

    def interest(self, p, tid, offer=None, R=None):
        """How much he wants school tid (see the module notes). offer: what it's offering (default its offer now)."""
        R = R or rules()
        if offer is None:
            offer = p.__dict__.get("offers", {}).get(tid, 0)
        r = offer / max(1.0, self.recruit_value(p, R))
        nil = 100 * r / (r + 0.43) if r > 0 else 0.0
        c = self.league.coaches.get(tid)
        coach = c.r("recruiting", 50) if c is not None else 40.0
        try:
            program = float(sim.TEAMS.get(tid, {}).get("prestige") or 50)
        except ValueError:
            program = 50.0
        import math as _m
        d = self.miles(self.place(p.info.get("hometownID")), self.place(sim.TEAMS.get(tid, {}).get("locationID")))
        loc = 100 * _m.exp(-d / max(1.0, R["miles"]))
        base = (R["w_nil"] * nil + R["w_coach"] * coach + R["w_program"] * program + R["w_location"] * loc
                + self.gut(p, tid, R))
        if p.__dict__.get("in_portal"):           # a transfer also wants minutes (gm_portal)
            import gm_portal as GP
            w = GP.portal_rules()["play_time"]
            return (1 - w) * base + w * self.playing_time(p, tid)
        return base


    def college_schools(self):
        lid = college_league()
        return list(self.clubs.get(lid, [])) if lid is not None and hasattr(self, "clubs") else []

    def returning(self, tid):
        """Who's back next season: his real players who aren't seniors and aren't headed for the first round."""
        lid = sim.team_league(tid)
        return [p for p in self.league.team(tid) if not getattr(p, "placeholder", False)
                and self.experience(p, lid) < 3 and not getattr(p, "rank", 99) <= 30
                and not p.__dict__.get("in_portal")]          # in the transfer portal: counted where he commits

    def _rcache(self):
        """A cache for the board's math, good until the day, an offer, a commitment or the rosters change."""
        key = (self.today, self.__dict__.get("_rec_ver", 0), sim.Player.roster_version)
        if self.__dict__.get("_rec_key") != key:
            self._rec_key, self._rec_cache = key, {}
        return self._rec_cache

    def _rec_changed(self):
        self._rec_ver = self.__dict__.get("_rec_ver", 0) + 1

    def open_spots(self, tid):
        c = self._rcache()
        if ("spots", tid) not in c:
            c[("spots", tid)] = self._open_spots(tid)
        return c[("spots", tid)]

    def _open_spots(self, tid):
        """Scholarships open next season: the league's scholarships minus who's back minus who's committed."""
        import league_rules as LR
        try:
            n = int(float(LR.load()[0].get(sim.team_league(tid), {}).get("scholarships") or 15))
        except ValueError:
            n = 15
        return n - len(self.returning(tid)) - len(self.signed(tid))

    def signed(self, tid):
        """Recruits (any class) committed to tid who haven't joined yet."""
        c = self._rcache()
        if "signed_by" not in c:            # every school's at once (cached till a commitment or roster move)
            rc = self.__dict__.get("recruit_classes") or {}
            here = {id(q) for q in self.league.players}
            by = {}
            for cl in rc.values():
                for p in cl:
                    t = p.__dict__.get("commit")
                    if t is not None and id(p) not in here:
                        by.setdefault(t, []).append(p)
            for p in self.portal_players():                   # and transfers (gm_portal)
                t = p.__dict__.get("commit")
                if t is not None:
                    by.setdefault(t, []).append(p)
            c["signed_by"] = by
        return list(c["signed_by"].get(tid, []))

    def nil_left(self, tid):
        """NIL money left: nilBudget minus who's back and who's signed. Offers don't hold money: a school can only
        sign a kid it can still pay when he decides."""
        try:
            budget = float(str(sim.TEAMS.get(tid, {}).get("nilBudget") or 0).replace(",", ""))
        except ValueError:
            budget = 0.0
        out = sum(DR.nil_now(p) for p in self.returning(tid)) + sum(p.offers.get(tid, 0) for p in self.signed(tid))
        return budget - out

    def make_offer(self, p, tid, amount):
        """School tid offers p a scholarship with this much NIL (0: a scholarship, no NIL; None pulls the offer).
        False if it can't afford it."""
        offers = p.__dict__.setdefault("offers", {})
        if amount is not None and amount > 0 and self.nil_left(tid) < amount:
            return False
        if amount is not None:
            offers[tid] = int(max(0, amount))
        else:
            offers.pop(tid, None)
        self._rec_changed()
        return True

    def school_profiles(self):
        """{school: its skill profile next season (who's back + who's signed)}, and the schools' average. Cached."""
        c = self._rcache()
        if "profiles" not in c:
            prof = {t: V.team_profile(self.returning(t) + self.signed(t)) for t in self.college_schools()}
            c["profiles"] = (prof, V.league_skills(list(prof.values())) if prof else None)
        return c["profiles"]

    def target_score(self, p, tid, R):
        """How much school tid wants him: his player value + recruitNeed x how much he fills its holes (value.fit,
        like the mock drafts) + its own read on him (sd recruitTargetNoise, rolled once) + a local bump (up to
        recruitLocalTarget, fading with distance over recruitLocalMiles: a school's own backyard)."""
        prof, league = self.school_profiles()
        try:
            need = V.fit(p, prof[tid], league) if league else 0.0
        except Exception:
            need = 0.0
        read = random.Random(hash((p.id, tid, 313, self.recruit_seed()))).gauss(0, R["target_noise"])
        import math as _m                         # a kid nearby is on its radar: up to recruitLocalTarget points
        d = self.miles(self.place(p.info.get("hometownID")), self.place(sim.TEAMS.get(tid, {}).get("locationID")))
        local = R["local_target"] * _m.exp(-d / max(1.0, R["local_miles"]))
        return V.player_value(p, self.exact_age(p) or 18) + R["need"] * need + read + local

    def recruit_reach(self, tid, R):
        """The lowest-ranked recruit a school bothers with: its level (prestige) decides. Count - (prestige - 70) x
        recruitReach: prestige 95 recruits the top 30, 72 about the whole top 100. Spots it can't fill that way
        stay open (walk-ons)."""
        try:
            prestige = float(sim.TEAMS.get(tid, {}).get("prestige") or 50)
        except ValueError:
            prestige = 50.0
        _, cl = self.recruit_class()
        return len(cl) - max(0.0, prestige - 70) * R["reach"]

    def ai_offers(self, R=None, include_you=False):
        """AI schools offer his value (always just his value) to the recruits they want most (target_score: value +
        positional need + a little randomness), for their open spots (two offers out per open spot), spreading the
        money (no offer past 2.5x what's left per open spot), and not bothering with a kid who's out of reach (he
        likes a school that's offered more than he'd like them, by recruitMargin or more). A school recruits a class
        of recruitClassSize at most (the rest of its open spots: walk-ons, transfers later)."""
        R = R or rules()
        _, cl = self.recruit_class()
        for tid in self.college_schools():
            if tid == self.team and not include_you:     # your school's offers are yours (before the save: your staff's)
                continue
            signed = sum(1 for p in cl if p.__dict__.get("commit") == tid)
            spots = min(self.open_spots(tid), R["class_size"] - signed)     # a class is a few kids, not 15
            out = sum(1 for p in cl if p.__dict__.get("commit") is None and tid in p.__dict__.get("offers", {}))
            if spots <= 0 or out >= 2 * spots:
                continue
            reach = self.recruit_reach(tid, R)
            board = sorted((p for p in cl if p.__dict__.get("commit") is None and tid not in p.__dict__.get("offers", {})
                            and p.recruit_rank <= reach), key=lambda p: -self.target_score(p, tid, R))
            for p in board:
                if out >= 2 * spots:
                    break
                v = self.recruit_value(p, R)
                per_spot = self.nil_left(tid) / max(1.0, spots)
                if v > 2.5 * per_spot:
                    continue                      # spread the money over the open spots
                others = [iv for t, iv in self.recruit_choices(p, R).items() if t != tid]
                if others and self.interest(p, tid, v, R) < max(others) - R["margin"]:
                    continue                      # out of reach: he likes someone else more
                if self.make_offer(p, tid, v):
                    out += 1

    def commit_name(self, p):
        c = p.__dict__.get("commit")
        if c is None:
            return None
        return self.club_name(c)

    def commit(self, p, tid):
        p.commit = tid
        self._rec_changed()
        self.transactions.append((self.today, f"{p.name} (#{p.recruit_rank}, {p.stars}-star, {p.info.get('hometown', '')}) "
                                  f"commits to {self.club_name(tid)}"
                                  + f" ({offer_text(p.offers.get(tid, 0))})", "draft"))
        if self.open_spots(tid) <= 0:              # full: its other offers come off the table (those kids are free)
            _, cl = self.recruit_class()
            pulled = [q for q in cl if q.__dict__.get("commit") is None and tid in q.__dict__.get("offers", {})]
            for q in pulled:
                del q.offers[tid]
            if pulled:
                self._rec_changed()
                if tid == self.team:
                    self.notice = (f"Your scholarships are full: offers to {', '.join(q.name for q in pulled[:4])}"
                                   + (f" and {len(pulled) - 4} more" if len(pulled) > 4 else "") + " were pulled", self.today)

    def recruit_choices(self, p, R):
        """{school: interest} for every school that offered and still has a spot (cached)."""
        c = self._rcache()
        if ("choices", p.id) not in c:
            c[("choices", p.id)] = self._recruit_choices(p, R)
        return c[("choices", p.id)]

    def _recruit_choices(self, p, R):
        out = {}
        for tid, amount in p.__dict__.get("offers", {}).items():
            if self.open_spots(tid) > 0 and self.nil_left(tid) >= amount:     # room, and the money to pay him
                out[tid] = self.interest(p, tid, None, R)
        return out

    def set_decision_days(self, cl, year, R):
        """Every recruit's decision day, set once when the class comes out: a day between the class coming out and
        signing day, more likely in the busy months (recruitCommitMonths, Jan..Dec); the top 25 take the later of
        two draws (they wait longer)."""
        m, d = self.reveal_date(R)
        start = datetime.date(year - 1, m, d)
        try:
            t = datetime.datetime.strptime(R["sign_day"], "%b %d")
            sign = datetime.date(year, t.month, t.day)
        except ValueError:
            sign = datetime.date(year, 5, 15)
        try:
            months = [float(x) for x in str(R["months"]).split(",")]
        except ValueError:
            months = [1.0] * 12
        days = [start + datetime.timedelta(days=k) for k in range((sign - start).days)]
        weights = [max(0.0, months[(x.month - 1) % len(months)]) if months else 1.0 for x in days]
        rng = random.Random(self.recruit_seed() + year * 31)
        for p in cl:
            pick = rng.choices(days, weights)[0]
            if p.recruit_rank <= 25:
                pick = max(pick, rng.choices(days, weights)[0])
            p.decide = pick

    def decide_day(self, R, final=False):
        """Every day: recruits whose decision day has come pick the school they like most among the ones that offered
        and still have room (your school is scored the same as any other). No offers yet: he looks again in two
        weeks. final (signing day): everyone left picks."""
        _, cl = self.recruit_class()
        for p in cl:
            if p.__dict__.get("commit") is not None:
                continue
            day = p.__dict__.get("decide")
            if not final and (day is None or self.today < day):
                continue
            ch = self.recruit_choices(p, R)
            if ch:
                self.commit(p, max(ch, key=ch.get))
            elif not final:
                p.decide = self.today + datetime.timedelta(days=14)

    def committing_soon(self, p, R=None):
        """A top recruitAnnounceRank recruit within three weeks of his decision: the day, else None."""
        R = R or rules()
        day = p.__dict__.get("decide")
        if p.__dict__.get("in_portal"):
            return None
        if (p.__dict__.get("commit") is None and day is not None and p.recruit_rank <= R["announce_rank"]
                and 0 <= (day - self.today).days <= 21 and p.__dict__.get("offers")):
            return day
        return None

    def signing_over(self, year):
        """Signing day for the class of `year` has passed."""
        R = rules()
        try:
            t = datetime.datetime.strptime(R["sign_day"], "%b %d")
            return self.today > datetime.date(year, t.month, t.day)
        except ValueError:
            return False

    def recruiting_day(self):
        """Daily: offers and commitments every Monday from the class coming out to signing day; on signing day
        everyone left picks his top school."""
        year, cl = self.recruit_class()
        if not cl:
            return
        R = rules()
        try:
            m, d = datetime.datetime.strptime(R["sign_day"], "%b %d").month, datetime.datetime.strptime(R["sign_day"], "%b %d").day
        except ValueError:
            m, d = 4, 15
        sign = datetime.date(year, m, d)
        if self.today > sign:
            return
        if self.today == sign:
            self.ai_offers(R)
            self.decide_day(R, final=True)
            got = sum(1 for p in cl if p.__dict__.get("commit") is not None)
            self.transactions.append((self.today, f"Signing day: {got} of the class of {year} top {len(cl)} signed with "
                                      f"schools in the game", "draft"))
        else:
            if self.today.weekday() == 0:
                self.ai_offers(R)
            self.decide_day(R)

    def recruits_join(self):
        """Aug 1: committed recruits join their schools (freshmen, NIL from their offer)."""
        rc = self.__dict__.get("recruit_classes") or {}
        for year, cl in rc.items():
            for p in cl:
                tid = p.__dict__.get("commit")
                if tid is None or p in self.league.players:
                    continue
                nil = p.offers.get(tid, 0)
                p.team = tid
                p.info.update(teamID=str(tid), contractType="nil" if nil else "scholarship", year1=str(nil) if nil else "",
                              experience="")
                if hasattr(p, "_contract"):
                    del p._contract
                self.add_to_league(p)
        self._rec_changed()
        newest = max(rc) if rc else None
        for year in [y for y in rc if y != newest]:          # joined (the unsigned are gone): the class is done
            del rc[year]

    # ----- the board (Scouting tab, when you run a college team) -----
    def scroll_recruits(self, rows):
        _, cl = self.recruit_class()
        self.rec_scroll = max(0, min(getattr(self, "rec_scroll", 0) + rows, len(cl) - getattr(self, "rec_rows", 1)))

    OFFER_STEPS = (0, 0.5, 1.0, 1.5, 2.0)          # your offer button: scholarship only, half his value, his value, ...

    def cycle_offer(self, p):
        """Your offer to p: the next step up (back to none after the top)."""
        v = self.recruit_value(p)
        now = p.__dict__.get("offers", {}).get(self.team, 0)
        steps = [round(v * k / 25_000) * 25_000 for k in self.OFFER_STEPS]
        nxt = next((x for x in steps if x > now), None) if self.team in p.__dict__.get("offers", {}) else 0
        if not self.make_offer(p, self.team, nxt):
            self.notice = (f"Not enough NIL left for {C.money(nxt, True)} (you have {C.money(max(0, self.nil_left(self.team)), True)})",
                           self.today)

    def draw_recruits(self, s, mouse, card):
        year, cl = self.recruit_class()
        R = rules()
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, team_color(self.team), (card.x + 24, card.y + 22, 8, 32))
        w = text(s, f"Class of {year} top {len(cl)}" if year else "Recruits", card.x + 44, card.y + 18, 26, TEXT, bold=True)
        if not cl:
            text(s, f"The next class comes out {R['day']}.", card.x + 24, card.y + 76, 15, SOFT)
            return
        mine = self.team
        text(s, f"NIL left {C.money(max(0, self.nil_left(mine)), True)}   ·   {max(0, self.open_spots(mine))} open scholarships"
                f"   ·   signing day {R['sign_day']}", card.x + 44 + w + 20, card.y + 26, 15, SOFT)
        cols = [("POS", 100), ("HOMETOWN", 230), ("HT", 60), ("STARS", 100), ("GRADE", 70), ("VALUE", 90),
                ("YOUR OFFER", 140), ("INTEREST", 110), ("STATUS", 230)]
        name_w = card.width - 48 - 50 - sum(w for _, w in cols)
        y = card.y + 72
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 32))
        text(s, "RK", card.x + 24, y, 13, TEXT, bold=True, h=32)
        text(s, "PLAYER", card.x + 74, y, 13, TEXT, bold=True, h=32)
        cx = card.x + 24 + 50 + name_w
        for label, w in cols:
            text(s, label, cx, y, 13, TEXT, bold=True, h=32)
            cx += w
        y += 32
        row_h = 34
        self.rec_rows = max(1, (card.bottom - 12 - y) // row_h)
        self.rec_scroll = max(0, min(getattr(self, "rec_scroll", 0), len(cl) - self.rec_rows))
        for p in cl[self.rec_scroll:self.rec_scroll + self.rec_rows]:
            name_rect = pygame.Rect(card.x + 12, y, 50 + name_w, row_h)
            if name_rect.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, name_rect, border_radius=4)
            self.buttons.append((name_rect, lambda pl=p: self.open_player(pl)))
            text(s, p.recruit_rank, card.x + 24, y, 15, SOFT, h=row_h)
            text(s, clip(p.name, 16, name_w - 8, True), card.x + 74, y, 16, TEXT, bold=True, h=row_h)
            n = round(p.height_in)
            commit = p.__dict__.get("commit")
            offer = p.__dict__.get("offers", {}).get(mine, 0)
            if commit is None:
                ch = self.recruit_choices(p, R)
                ranked = sorted(ch.items(), key=lambda kv: -kv[1])
                place = next((i + 1 for i, (t, _) in enumerate(ranked) if t == mine), None)
                ann = self.committing_soon(p, R)
                if ann is not None and ranked:
                    status = f"Committing soon ({ann.strftime('%b')} {ann.day})"
                elif ranked:
                    status = "Leaning " + abbr(ranked[0][0])
                else:
                    status = "Unsigned" if self.signing_over(year) else "No offers yet"
                you = f"{self.interest(p, mine, None, R):.0f}" + (f" ({place})" if place else "")
            else:
                status = "Committed: " + self.commit_name(p)
                you = "-"
            vals = [" / ".join(sim.position_list(p)[:2]), clip(p.info.get("hometown", ""), 15, 220), f"{sim.feet_text(n)}",
                    None, str(p.recruit_grade), C.money(self.recruit_value(p, R), True), None, you, status]
            cx = card.x + 24 + 50 + name_w
            for (label, w), v in zip(cols, vals):
                if label == "STARS":
                    draw_stars(s, p.stars, cx, y + (row_h - 14) // 2, 14,
                               hex_color("D4A017") if p.stars >= 5 else hex_color("8A8B8E"))
                elif label == "YOUR OFFER":
                    rect = (cx, y + 4, w - 14, row_h - 8)
                    if commit is None:
                        on = mine in p.__dict__.get("offers", {})
                        c = team_color(mine)
                        self.button(s, mouse, rect, offer_text(offer, True) if on else "Offer", lambda pl=p: self.open_offer(pl),
                                    c if on else BUTTON, c if on else BUTTON_HOVER, WHITE, 13)
                    else:
                        text(s, offer_text(offer, True) if mine in p.__dict__.get("offers", {}) else "-", cx, y, 15, SOFT, h=row_h)
                else:
                    fg = WIN if label == "STATUS" and commit == mine else LOSS if label == "STATUS" and commit not in (None, mine) else TEXT
                    text(s, v, cx, y, 15, fg, bold=label in ("GRADE", "STATUS") and commit is not None, h=row_h)
                cx += w
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            y += row_h

    # ----- commits (Recruitment tab): your incoming recruits and transfers, with a quick breakdown -----
    def class_rank(self, tid):
        """Where your incoming class ranks: schools by their recruits' grades added up (transfers count their
        overall). Returns (rank, schools)."""
        def score(t):
            got = self.signed(t)
            return sum(p.recruit_grade for p in got if not p.__dict__.get("in_portal") and hasattr(p, "recruit_grade")) + \
                sum(p.overall for p in got if p.__dict__.get("in_portal"))
        schools = self.college_schools()
        mine = score(tid)
        if not mine:
            return None, len(schools)
        return 1 + sum(1 for t in schools if t != tid and score(t) > mine), len(schools)

    def draw_commits(self, s, mouse, card):
        tid = self.team
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, team_color(tid), (card.x + 24, card.y + 22, 8, 32))
        w = text(s, "Your commits", card.x + 44, card.y + 18, 26, TEXT, bold=True)
        text(s, "Recruits and transfers headed to " + self.club_name(tid) + " (they join Aug 1)",
             card.x + 44 + w + 20, card.y + 26, 15, SOFT)
        got = self.signed(tid)
        recs = sorted((p for p in got if not p.__dict__.get("in_portal")), key=lambda p: getattr(p, "recruit_rank", 999))
        trans = sorted((p for p in got if p.__dict__.get("in_portal")), key=lambda p: -p.overall)
        # breakdown: class rank, stars, NIL, scholarships, positions
        rank, n = self.class_rank(tid)
        nil = sum(p.offers.get(tid, 0) for p in got)
        stars = {k: sum(1 for p in recs if getattr(p, "stars", 0) == k) for k in (5, 4, 3)}
        pos = {}
        for p in got:
            sp = (sim.position_list(p) or ["-"])[0]
            pos[sp] = pos.get(sp, 0) + 1
        facts = [("Class rank", f"#{rank} of {n}" if rank else "-"),
                 ("Recruits", f"{len(recs)}" + (f"  ({'  '.join(f'{v}x{k}*' for k, v in stars.items() if v)})" if recs else "")),
                 ("Transfers", str(len(trans))),
                 ("NIL committed", C.money(nil, True)),
                 ("NIL left", C.money(max(0, self.nil_left(tid)), True)),
                 ("Open scholarships", str(max(0, self.open_spots(tid)))),
                 ("Positions", "  ".join(f"{k} {v}" for k, v in sorted(pos.items(), key=lambda kv: sim.SLOT_LABELS.index(kv[0])
                                                                        if kv[0] in sim.SLOT_LABELS else 9)) or "-")]
        x, y = card.x + 44, card.y + 72
        bw = (card.width - 88) // len(facts)
        for label, v in facts:
            box = pygame.Rect(x, y, bw - 12, 64)
            pygame.draw.rect(s, PAGE_BG, box, border_radius=10)
            text(s, label.upper(), box.x + 14, box.y + 10, 12, SOFT, bold=True)
            text(s, clip(v, 18, box.width - 24, True), box.x + 14, box.y + 30, 18, TEXT, bold=True)
            x += bw
        # the list
        cols = (("", 70), ("PLAYER", 300), ("POS", 110), ("HT", 70), ("FROM", 300), ("GRADE / OVR", 130), ("NIL", 120))
        top = y + 64 + 24
        x = card.x + 44
        for label, cw in cols:
            text(s, label, x, top, 13, SOFT, bold=True)
            x += cw
        y = top + 26
        rows = [("r", p) for p in recs] + [("t", p) for p in trans]
        row_h = 30
        if not rows:
            text(s, "No commits yet. Make offers from the Top 100 recruits list or the Portal.", card.x + 44, y + 6, 16, SOFT)
        for kind, p in rows:
            if y > card.bottom - row_h - 8:
                text(s, f"+ {len(rows) - rows.index((kind, p))} more", card.x + 44, y, 14, SOFT, h=row_h)
                break
            rect = pygame.Rect(card.x + 30, y, card.width - 60, row_h)
            if rect.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, rect, border_radius=4)
            self.buttons.append((rect, lambda pl=p: self.open_player(pl)))
            x = card.x + 44
            if kind == "r":
                text(s, f"#{getattr(p, 'recruit_rank', '-')}", x, y, 14, SOFT, h=row_h)
                draw_stars(s, getattr(p, "stars", 3), x + 34, y + (row_h - 12) // 2, 10,
                           hex_color("D4A017") if getattr(p, "stars", 3) >= 5 else hex_color("8A8B8E"))
                frm = p.info.get("hometown", "") or p.info.get("nationality", "")
                grade = str(getattr(p, "recruit_grade", "-"))
            else:
                text(s, "TRANSFER", x, y, 12, ACCENT, bold=True, h=row_h)
                frm = self.club_name(p.portal_from) if getattr(p, "portal_from", None) is not None else ""
                grade = f"{p.overall:.0f} ovr"
            vals = (p.name, " / ".join(sim.position_list(p)[:2]) or "-", sim.feet_text(p.height_in), frm, grade,
                    C.money(p.offers.get(tid, 0), True) if p.offers.get(tid) else "-")
            x += cols[0][1]
            for (label, cw), v in zip(cols[1:], vals):
                text(s, clip(str(v), 15, cw - 12, label == "PLAYER"), x, y, 15, TEXT, bold=label == "PLAYER", h=row_h)
                x += cw
            pygame.draw.line(s, LINE, (card.x + 30, y + row_h - 1), (card.right - 30, y + row_h - 1))
            y += row_h

    # ----- the offer letter (a recruit: who's offered, his interest, your NIL offer) -----
    def open_offer(self, p):
        self.offer_p = p
        mine = p.__dict__.get("offers", {}).get(self.team)
        self.offer_amt = mine if mine is not None else int(round(self.recruit_value(p) / 25_000) * 25_000)
        self.back_from_offer = self.screen
        self.screen = "recruitoffer"

    def close_offer(self):
        self.screen = self.__dict__.get("back_from_offer") or "scouting"

    def bump_offer(self, d):
        self.offer_amt = max(0, int(self.offer_amt + d))

    def send_nil_offer(self):
        p = self.offer_p
        if self.make_offer(p, self.team, self.offer_amt):
            self.notice = (f"Offer sent: {p.name}, {offer_text(self.offer_amt)}", self.today)
        else:
            self.notice = (f"Not enough NIL left for {C.money(self.offer_amt, True)} "
                           f"(you have {C.money(max(0, self.nil_left(self.team)), True)})", self.today)

    def pull_nil_offer(self):
        self.make_offer(self.offer_p, self.team, None)
        self.notice = (f"Offer pulled: {self.offer_p.name}", self.today)

    @staticmethod
    def interest_word(v):
        return "Very high" if v >= 80 else "High" if v >= 72 else "Warm" if v >= 64 else "Lukewarm" if v >= 56 else "Cold"

    def draw_recruit_offer(self, s, mouse):
        p, R = self.offer_p, rules()
        mine = self.team
        color = team_color(mine)
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        self.button(s, mouse, (32, 80, 120, 36), "<  Back", self.close_offer, HEADER_BG, LINE, TEXT, 15)
        # ----- who he is -----
        head = pygame.Rect(32, 128, W - 64, 110)
        pygame.draw.rect(s, CARD, head, border_radius=12)
        pygame.draw.rect(s, color, (head.x, head.y, 12, head.height), border_top_left_radius=12, border_bottom_left_radius=12)
        nr = pygame.Rect(head.x + 40, head.y + 16, font(32, True).size(p.name)[0], 40)
        text(s, p.name, nr.x, nr.y, 32, ACCENT if nr.collidepoint(mouse) else TEXT, bold=True)
        self.buttons.append((nr, lambda: self.open_player(p)))
        x = nr.right + 18
        n = round(p.height_in)
        portal = bool(p.__dict__.get("in_portal"))
        if portal:
            import gm_portal as GP
            dl = self.portal_dates(self.today.year)[2]
            deadline = f"decides by {dl.strftime('%b')} {dl.day}"
            text(s, f"Transfer from {self.club_name(p.portal_from)}   ·   #{self.portal_rank(p)} in the portal   ·   "
                    f"{' / '.join(sim.position_list(p)[:2])}   ·   {sim.feet_text(n)}   ·   age {self.exact_age(p):.0f}   ·   "
                    f"{p.overall:.0f} overall   ·   worth about {C.money(self.recruit_value(p, R), True)} in NIL",
                 head.x + 40, head.y + 66, 16, SOFT)
        else:
            deadline = f"signing day {R['sign_day']}"
            x += draw_stars(s, p.stars, x, head.y + 28, 18, hex_color("D4A017") if p.stars >= 5 else hex_color("8A8B8E")) + 10
            text(s, f"#{p.recruit_rank} in the class of {p.recruit_year}   ·   grade {p.recruit_grade}   ·   "
                    f"{' / '.join(sim.position_list(p)[:2])}   ·   {sim.feet_text(n)}   ·   {p.info.get('hometown', '')}   ·   "
                    f"{self.shown_ovr(p)} overall   ·   worth about {C.money(self.recruit_value(p, R), True)} in NIL",
                 head.x + 40, head.y + 66, 16, SOFT)
        commit = p.__dict__.get("commit")
        # ----- the field: every school that's offered, and how he feels -----
        left = pygame.Rect(32, 254, 880, H - 254 - 24)
        pygame.draw.rect(s, CARD, left, border_radius=12)
        text(s, "WHO'S OFFERED", left.x + 24, left.y + 18, 16, TEXT, bold=True)
        cols = [("SCHOOL", 24), ("COACH", 300), ("OFFER", 520), ("HIS INTEREST", 680)]
        y = left.y + 54
        pygame.draw.rect(s, HEADER_BG, (left.x, y, left.width, 30))
        for label, dx in cols:
            text(s, label, left.x + dx, y, 13, TEXT, bold=True, h=30)
        y += 30
        rows = [(t, self.interest(p, t, None, R)) for t in p.__dict__.get("offers", {})]
        rows.sort(key=lambda kv: -kv[1])
        for i, (t, v) in enumerate(rows):
            lead = i == 0 and commit is None
            c = self.league.coaches.get(t)
            name, coach, off = self.club_name(t), (c.name if c is not None else "-"), offer_text(p.offers[t], True)
            if t == mine:
                pygame.draw.rect(s, HOVER_BG, (left.x + 8, y, left.width - 16, 36), border_radius=4)
            text(s, name + ("   (leading)" if lead else ""), left.x + 24, y, 16, TEXT, bold=lead or t == mine, h=36)
            text(s, coach, left.x + 300, y, 15, SOFT, h=36)
            text(s, off, left.x + 520, y, 15, TEXT, h=36)
            text(s, f"{self.interest_word(v)} ({v:.0f})", left.x + 680, y, 15, WIN if lead else TEXT, bold=lead, h=36)
            pygame.draw.line(s, LINE, (left.x, y + 36), (left.right, y + 36))
            y += 38
        if commit is not None:
            text(s, f"Committed to {self.commit_name(p)}.", left.x + 24, y + 16, 20, WIN if commit == mine else LOSS, bold=True)
        # ----- your letter -----
        right = pygame.Rect(left.right + 24, 254, W - 32 - left.right - 24, H - 254 - 24)
        pygame.draw.rect(s, CARD, right, border_radius=12)
        text(s, "YOUR OFFER LETTER", right.x + 24, right.y + 18, 16, TEXT, bold=True)
        if commit is not None:
            text(s, "He's made his decision.", right.x + 24, right.y + 60, 16, SOFT)
            return
        if mine in p.__dict__.get("offers", {}):
            text(s, f"Offer on the table: {offer_text(p.offers[mine])}", right.right - 24, right.y + 20, 14, SOFT, align="right")
        ann = self.committing_soon(p, R)
        if ann is not None:
            text(s, f"Committing soon: he announces {ann.strftime('%b')} {ann.day} ({(ann - self.today).days} days)",
                 right.x + 24, right.y + 40, 14, LOSS, bold=True)
        y = right.y + 60
        text(s, C.money(self.offer_amt, True) if self.offer_amt else "Scholarship", right.x + 24, y, 44, color, bold=True)
        text(s, "NIL, one season, with a scholarship" if self.offer_amt else "A scholarship, no NIL money",
             right.x + 24, y + 54, 14, SOFT)
        y += 86
        bw = (right.width - 48 - 3 * 8) // 4
        for i, (label, d) in enumerate((("- $100k", -100_000), ("- $25k", -25_000), ("+ $25k", 25_000), ("+ $100k", 100_000))):
            self.button(s, mouse, (right.x + 24 + i * (bw + 8), y, bw, 36), label, lambda dd=d: self.bump_offer(dd),
                        HEADER_BG, LINE, TEXT, 14)
        y += 46
        v = self.recruit_value(p, R)
        for i, (label, k) in enumerate((("No NIL", 0.0), ("Half", 0.5), ("His value", 1.0), ("2x", 2.0))):
            self.button(s, mouse, (right.x + 24 + i * (bw + 8), y, bw, 36), label,
                        lambda kk=k: setattr(self, "offer_amt", int(round(v * kk / 25_000) * 25_000)), BUTTON, BUTTON_HOVER, WHITE, 14)
        y += 60
        # what this offer would do
        mine_v = self.interest(p, mine, self.offer_amt, R)
        others = sorted(((t, iv) for t, iv in rows if t != mine), key=lambda kv: -kv[1])
        place = 1 + sum(1 for _, iv in others if iv > mine_v)
        best = others[0] if others else None
        text(s, f"At this offer: {self.interest_word(mine_v)} ({mine_v:.0f}), you'd be #{place}", right.x + 24, y, 17, TEXT, bold=True)
        y += 28
        if best:
            bname = self.club_name(best[0])
            text(s, f"Top other option: {bname} ({best[1]:.0f})", right.x + 24, y, 15, SOFT)
            y += 24
        left_now = self.nil_left(mine)
        text(s, f"NIL left (after your signees): {C.money(left_now, True)}"
                + ("   ·   can't afford this" if self.offer_amt > left_now else ""), right.x + 24, y, 15,
             LOSS if self.offer_amt > left_now else SOFT)
        y += 24
        spots = self.open_spots(mine)
        text(s, (f"Open scholarships: {spots}" if spots > 0 else "No open scholarships: he can't commit to you")
             + f"   ·   {deadline}", right.x + 24, y, 15, SOFT if spots > 0 else LOSS)
        y += 44
        sent = mine in p.__dict__.get("offers", {})
        self.button(s, mouse, (right.x + 24, y, 220, 44), "Update offer" if sent else "Send offer", self.send_nil_offer,
                    color, color, WHITE, 17)
        if sent:
            self.button(s, mouse, (right.x + 24 + 232, y, 160, 44), "Pull offer", self.pull_nil_offer, HEADER_BG, LINE, LOSS, 15)
