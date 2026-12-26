"""Staff contracts and the staff pool (coaches, assistants, GMs), simple like the player side but with no cap:
each team just has its owner's staff budget (gm_owners.staff_budget).

Salary: what a staff member asks for a job in a league:
    ask = staffMax (leagues tab: the league's top head coach salary) x role share x reputation curve x quality
    reputation curve = ((rep - 30) / 65)^2, 0.03..1.0   (rep 60: 0.21, 75: 0.48, 95+: 1.0)
    quality = 1 +- 10% from how well his ratings fit the job (a good unknown is still cheap: he has to prove it)
    a head coach taking an assistant job asks x step_down more
Contracts: salary + contractEnd (the last season), fully guaranteed, never over budget (you can't hire or extend
someone the staff budget can't fit). Fired: the rest of the deal is still owed (dead money against the budget).
Renewals, like real life: AI teams extend a head coach who met expectations a year before his deal ends (no lame
ducks), re-sign assistants when the team did its job (or the assistant is clearly good), and owners extend GMs they're
happy with. Everyone else walks when the deal runs out. On your team you extend people yourself (Staff page); a coach
you don't extend leaves July 1. Your own contract: long-term, low salary, out of the staff budget; the owner offers an
extension when he's happy (score 20+ over his firing line), and if it runs out without one, you're out.
The pool: unemployed coaches and GMs, plus generated assistants every July 1. AI teams fill open jobs from it
(their GM's talent evaluation judges who's good), and AI head coach searches also look at other teams' top
assistants (an assistant can always leave for a head coach job).

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

import zlib

from game_common import *
import contracts as C
import league_rules

RULE_MODULES.append(sys.modules[__name__])

STAFF_PAY = dict(
    share={"headCoach": 1.0, "generalManager": 0.8, "directorOfScouting": 0.03, "proScout": 0.012, "localScout": 0.01,
           "internationalScout": 0.01, "analyst": 0.01, "headTrainer": 0.03, "physicalTherapist": 0.012,
           "sportsScientist": 0.012, "leadAssistant": 0.12, "offensiveCoordinator": 0.08,
           "defensiveCoordinator": 0.08, "playerDevelopment": 0.04, "shootingCoach": 0.04, "skillsCoach": 0.04,
           "bigsCoach": 0.04, "strengthConditioning": 0.03, "videoCoordinator": 0.01},
    rep_from=30.0, rep_span=65.0, rep_floor=0.03,
    quality=0.10,          # +-10% at a fit 30 points above / below 60
    step_down=1.3,         # a head coach taking an assistant job
    years={"headCoach": (3, 5), "generalManager": (4, 5)}, assistant_years=(1, 3),
    you_years=5,           # your deal as GM (at the reputation you start with)
    new_assistants=40,     # generated assistants joining the pool every July 1...
    pool_cover=1.2,        # ...and at least enough that the pool covers this many times the open jobs
    fill_chance=0.15,      # each day an AI team with an open job tries to fill it (summer), ...
    fill_chance_season=0.02,   # ... during the season
    keep_fit=55,           # expiring: re-signed if his fit for the job is at least this (and the budget allows)
    poach_rep=65,          # assistants this reputation or better get head coach interviews
    # prestige: a job's standing = role prestige x the league's reputation (leagues tab) / 100. A coach won't consider
    # a job more than `tolerance` below his own standing (reputation, +head_bump if he's been a head coach or GM).
    role_prestige={"headCoach": 100, "generalManager": 100, "leadAssistant": 60, "offensiveCoordinator": 55,
                   "defensiveCoordinator": 55, "playerDevelopment": 40, "shootingCoach": 40, "skillsCoach": 40,
                   "bigsCoach": 40, "strengthConditioning": 35, "videoCoordinator": 15,
                   "directorOfScouting": 45, "proScout": 30, "localScout": 25, "internationalScout": 25, "analyst": 25,
                   "headTrainer": 40, "physicalTherapist": 25, "sportsScientist": 25},
    head_bump=10, tolerance=40,
    # negotiating: what he wants = ask x (1 + beneath x points the job is beneath him past 10) x team appeal x years
    beneath=0.01, eager=0.005, eager_floor=0.85,   # a job above him: he'll take a bit less (down to 85%)
    appeal=0.10,           # a winning team (expected win %) gets up to 10% off, a bad one pays 10% more
    years_off=0.05,        # +5% per year off what he wants (older coaches want long deals, young ones short)
    counter_at=0.85,       # an offer this close to what he wants gets a counter...
    patience=3,            # ...lowball him this many times and he walks
    walk_days=30,          # and won't talk to you for this long
    start_pool=False,      # generate a full staff pool when a save starts (off: only the sheet's people at first)
    new_execs=5,           # generated front office people (GM candidates) joining the pool every July 1
    retire_from=70,        # employed staff this age or older may retire on July 1...
    retire_per_year=0.12,  # ...this much more likely each year past it (75: 72%)
    keep_good=70,          # an AI team re-signs an assistant this good at his job even after a bad year
    gm_keep_score=55,      # an owner extends (or re-signs) a GM with at least this owner score
    you_renew_over_line=20,    # your owner offers you an extension when your score is this far over his firing line
)
COACH_FIT = ("offensiveKnowledge", "defensiveKnowledge", "gamePrep", "development", "lockerRoomManagement",
             "motivating", "adaptability", "conditioning")
STYLES_POOL_O = ("Motion", "paceAndSpace", "Dynamic", "DriveAndKick", "heliocentric", "InsideOut")
STYLES_POOL_D = ("switchEverything", "dropCoverage", "blitzAndHustle")


def role_fit(c, role, tid=None):
    """How good he'd be in a job: the average of the ratings that job uses (+ a scout's home edge for team tid)."""
    if role == "headCoach":
        keys = COACH_FIT
    elif role == "generalManager":
        keys = ("talentEvaluation", "characterEvaluation", "analytics", "business")
    else:
        keys = sim.STAFF_ROLES.get(role) or COACH_FIT
    return sum(c.r(k, 0) for k in keys) / len(keys) + (sim.scout_home_edge(c, role, tid) if tid is not None else 0.0)


# Retired players into the staff pool. Only guys with a coach's brain have a shot, and most of them still don't:
#   coach score = average of basketballIQ, focus, dedication, passion, leadership, teamWork
#   chance      = base x ((coach score - floor) / span)^2   (0 at the floor or below)
# Each staff rating comes from his player stats (EX_SOURCES): the same likelihood curve as blank staff ratings
# (100 x U^p), with the sources moving it: p = 2^((mid - source) / step), source = his stats for it blended with
# a little of his focus/dedication/passion. A high source makes a good rating likely, never certain.
EX_PLAYER = dict(base=0.25, floor=70, span=25, mid=75, step=20, general=0.2, rep_base=30, rep_fame=0.5, rep_sd=5,
                 analytics_p=2.5, medical_p=50.0)
EX_SOURCES = {
    "offensiveKnowledge": ("basketballIQ", "courtVision"),
    "defensiveKnowledge": ("basketballIQ", "defensePositioning"),
    "gamePrep": ("focus", "basketballIQ"),
    "adaptability": ("basketballIQ", "focus"),
    "development": ("teamWork", "passion"),
    "lockerRoomManagement": ("teamWork",),
    "motivating": ("leadership",),
    "demanding": ("playDiscipline",),
    "conditioning": ("dedication",),
    "shotCoaching": ("threeShooting", "freeThrow"),
    "skillsCoaching": ("ballHandling", "passAbility"),
    "bigManCoaching": ("postUpFinesse", "postUpPower", "reboundIQ", "blockAbility"),
    "talentEvaluation": ("basketballIQ",),
    "business": ("leadership", "fame"),
    "characterEvaluation": ("teamWork",),
    "riskTaking": ("confidence",),
}
EX_BRAIN = ("basketballIQ", "focus", "dedication", "passion", "leadership", "teamWork")


class StaffMarketMixin:
    # ----- money -----
    def staff_max(self, tid):
        return league_rules.staff_max(sim.team_league(tid))

    def staff_ask(self, c, role, tid):
        """What he asks to do this job for team tid (see STAFF_PAY)."""
        P = STAFF_PAY
        rep = c.r("reputation", 50)
        curve = max(P["rep_floor"], min(1.0, ((rep - P["rep_from"]) / P["rep_span"]) ** 2 if rep > P["rep_from"] else 0))
        q = 1 + P["quality"] * max(-1.0, min(1.0, (role_fit(c, role) - 60) / 30))
        top = self.staff_max(tid) * P["share"].get(role, 0.04)
        ask = min(top, top * curve * q)              # nobody asks more than the league's top salary for the job
        if (c.__dict__.get("was_head") or c.role == "headCoach") and role not in ("headCoach", "generalManager"):
            ask *= P["step_down"]                    # a head coach taking an assistant job
        return int(round(ask / 5000) * 5000)

    def staff_salary(self, c):
        return int(c.r("salary", 0) or 0)

    def staff_season(self):
        """The season contracts are counted in (the new one from July 1)."""
        return C.season_of(self.today)

    def sign_staff(self, c, tid, role, salary=None, years=None, rng=None):
        """Put him under contract for this job."""
        rng = rng or random.Random(zlib.crc32(f"{c.name}|{tid}|{self.today}".encode()))
        lo, hi = STAFF_PAY["years"].get(role, STAFF_PAY["assistant_years"])
        years = years or rng.randint(lo, hi)
        hist = c.__dict__.setdefault("history", [])
        if not hist or hist[-1][1] != tid or hist[-1][2] != role:
            hist.append((self.staff_season(), tid, role))      # his career: (season, team, job)
        c.ratings["salary"] = float(salary if salary is not None else self.staff_ask(c, role, tid))
        c.ratings["contractEnd"] = float(self.staff_season() + years - 1)
        if role == "headCoach":
            c.was_head = True

    def my_contract(self):
        """Your deal as GM: long-term, low salary (out of the staff budget)."""
        mc = self.__dict__.get("my_gm_contract")
        if mc is None and self.team is not None:
            P = STAFF_PAY
            rep = self.my_rep()
            curve = max(P["rep_floor"], min(1.0, ((rep - P["rep_from"]) / P["rep_span"]) ** 2))
            mc = self.my_gm_contract = dict(salary=int(round(self.staff_max(self.team) * P["share"]["generalManager"] * curve / 5000) * 5000),
                                            end=self.staff_season() + P["you_years"] - 1)
        return mc

    def staff_dead(self):
        return self.__dict__.setdefault("staff_dead_money", {})

    def staff_payroll(self, tid):
        """This season's staff spending: head coach + assistants (+ you, on your team) + money still owed to staff
        they let go."""
        season = self.staff_season()
        total = 0
        if self.league.coaches.get(tid) is not None:
            total += self.staff_salary(self.league.coaches[tid])
        total += sum(self.staff_salary(c) for c in self.league.__dict__.get("assistants", {}).get(tid, []))
        total += sum(self.staff_salary(c) for c in self.league.__dict__.get("front_office", {}).get(tid, [])
                     if c.role != "generalManager")          # the scouting department (an AI team's owner pays its GM)
        total += sum(self.staff_salary(c) for c in self.league.__dict__.get("medical", {}).get(tid, []))
        if tid == self.team and self.my_contract():
            total += self.my_contract()["salary"]
        total += sum(sal for sal, end in self.staff_dead().get(tid, []) if end >= season)
        return total

    def staff_room(self, tid):
        return self.staff_budget(tid) - self.staff_payroll(tid)

    def owe_staff(self, tid, c):
        """He's let go with years left: the rest of his deal is dead money."""
        end = int(c.r("contractEnd", 0) or 0)
        if end >= self.staff_season() and self.staff_salary(c):
            self.staff_dead().setdefault(tid, []).append((self.staff_salary(c), end))
        c.ratings["salary"] = 0.0
        c.ratings["contractEnd"] = 0.0

    # ----- setup: everyone employed gets a contract, your team's real GM steps aside for you -----
    def club_gms(self):
        """Every affiliate (G League club) has a GM: an AI one with lower stats. Its owner is the NBA parent's."""
        lg = self.league
        for t in self.affiliate_clubs():
            if t == self.team:                 # you run this club: its GM is let go to the pool
                self.gm_to_pool(t)
            elif lg.gm(t) is None:
                rng = random.Random(zlib.crc32(f"club gm|{t}".encode()))
                g = self.new_gm(rng, t)
                for k in ("talentEvaluation", "characterEvaluation", "analytics", "business"):
                    g.ratings[k] = float(max(30, min(85, round(rng.gauss(60, 8)))))
                g.ratings["reputation"] = float(rng.randint(45, 60))
                self.sign_staff(g, t, "generalManager", rng=rng)
                lg.__dict__.setdefault("front_office", {}).setdefault(t, []).insert(0, g)

    def gm_to_pool(self, tid):
        """Your club's GM steps aside for you: into the pool (the scouts stay)."""
        fo = self.league.__dict__.setdefault("front_office", {})
        gms = [c for c in fo.get(tid, []) if c.role == "generalManager"]
        fo[tid] = [c for c in fo.get(tid, []) if c.role != "generalManager"]
        for c in gms:
            c.team = 0
            c.ratings["teamID"] = 0
            c.ratings["salary"] = c.ratings["contractEnd"] = 0.0
            self.coaching()["pool"].append(c)

    def staff_setup(self):
        self.club_gms()
        if self.__dict__.get("staff_ready", "never") == self.team:     # (a national team save: team is None)
            return
        rng = random.Random(77)
        lg = self.league
        for tid, c in list(lg.coaches.items()):
            if tid and not c.r("salary", 0):
                self.sign_staff(c, tid, "headCoach", rng=rng)
            elif tid and not c.r("contractEnd", 0):
                c.ratings["contractEnd"] = float(self.staff_season() + rng.randint(0, 3))
            if tid:
                c.was_head = True
        for key in ("assistants", "front_office", "medical"):
            for tid, cs in lg.__dict__.get(key, {}).items():
                for c in cs:
                    if not c.r("salary", 0):
                        self.sign_staff(c, tid, c.role, rng=rng)
                    elif not c.r("contractEnd", 0):
                        c.ratings["contractEnd"] = float(self.staff_season() + rng.randint(0, 3))
        if self.team is not None:          # you are the GM: the sheet's GM goes to the pool
            self.gm_to_pool(self.team)
            self.my_contract()
        st = self.coaching()          # a pool big enough to staff the league (off for now: STAFF_PAY["start_pool"])
        rng2 = random.Random(91)
        for _ in range(max(0, self.open_staff_jobs() - len(st["pool"])) if STAFF_PAY["start_pool"] else 0):
            c = self.new_assistant(rng2)
            c.fired_year = self.staff_season()
            st["pool"].append(c)
        self.staff_ready = self.team

    # ----- July 1: deals run out, new assistants -----
    def staff_offseason(self):
        season = self.staff_season()
        st = self.coaching()
        self.staff_retirements()
        for tid, deals in list(self.staff_dead().items()):
            self.staff_dead()[tid] = [d for d in deals if d[1] >= season]
        lg = self.league
        gone = lambda c: int(c.r("contractEnd", season) or season) < season
        # assistants: kept when the team did its job (or he's clearly good); on your team only if you extended him
        for tid, cs in list(lg.__dict__.get("assistants", {}).items()):
            keep = []
            for c in cs:
                if not gone(c):
                    keep.append(c)
                elif tid != self.team and self.ai_renews_assistant(c, tid):
                    self.extend_staff(c, tid, c.role, from_season=season)
                    keep.append(c)
                else:
                    self.to_pool(c, season)
                    if tid in self.teams:
                        self.transactions.append((self.today, f"{abbr(tid)}'s {self.role_name(c.role).lower()} {c.name} left (contract up)", "coach"))
            lg.assistants[tid] = keep
        # head coaches: an AI team renews one who met expectations, lets the rest walk; yours walks unless you extended him
        for tid, c in list(lg.coaches.items()):
            if not tid or not gone(c):
                continue
            if tid != self.team and c.__dict__.get("pressure", 0.0) <= 0 and not c.__dict__.get("interim"):
                self.extend_staff(c, tid, "headCoach", from_season=season)
                if tid in self.teams:
                    self.transactions.append((self.today, f"{abbr(tid)} re-signed head coach {c.name}", "coach"))
            else:
                self.fire_coach(tid, "contract not renewed")
        # the medical staff: like assistants
        for tid, cs in list(lg.__dict__.get("medical", {}).items()):
            for c in list(cs):
                if not gone(c):
                    continue
                if tid != self.team and self.ai_renews_assistant(c, tid):
                    self.extend_staff(c, tid, c.role, from_season=season)
                else:
                    cs.remove(c)
                    self.to_pool(c, season)
                    if tid in self.teams:
                        self.transactions.append((self.today, f"{abbr(tid)}'s {self.role_name(c.role).lower()} {c.name} left (contract up)", "coach"))
        # GMs: the owner keeps one he's happy with (gm_owners), otherwise his contract runs out
        for tid, cs in list(lg.__dict__.get("front_office", {}).items()):
            for c in list(cs):
                if gone(c) and c.role != "generalManager":     # scouts: like assistants
                    if tid != self.team and self.ai_renews_assistant(c, tid):
                        self.extend_staff(c, tid, c.role, from_season=season)
                    else:
                        cs.remove(c)
                        self.to_pool(c, season)
                        if tid in self.teams:
                            self.transactions.append((self.today, f"{abbr(tid)}'s {self.role_name(c.role).lower()} {c.name} left (contract up)", "coach"))
                elif gone(c):
                    judged = tid in self.owners()        # an NBA team or an affiliate: its owner decides
                    if judged and self.owners()[tid]["score"] >= STAFF_PAY["gm_keep_score"]:
                        self.extend_staff(c, tid, c.role, from_season=season)
                    elif judged:
                        self.fire_gm(tid, "contract not renewed")
                    else:
                        self.extend_staff(c, tid, c.role, from_season=season)
        mc = self.my_contract()
        if mc and mc["end"] < season and self.team is not None:      # nobody extended you: the owner moved on
            self.fired_by_owner = dict(team=self.team, date=self.today, why="your contract wasn't renewed")
            self.notice = ("Your contract ran out and the owner didn't renew it. See the Owner screen.", self.today + datetime.timedelta(days=3))
            mc["end"] = season              # the sandbox keeps going one season at a time if you keep playing
        rng = random.Random(hash((self.today.toordinal(), 67)))
        for _ in range(STAFF_PAY["new_execs"]):          # front office people on the rise (GM candidates)
            c = self.new_gm(rng)
            c.ratings["teamID"] = 0
            c.team = 0
            c.ratings["reputation"] = float(rng.randint(48, 64))
            c.fired_year = season
            st["pool"].append(c)
        for _ in range(max(STAFF_PAY["new_assistants"], self.open_staff_jobs() - len(st["pool"]))):
            c = self.new_assistant(rng)
            c.fired_year = season
            st["pool"].append(c)

    def staff_retirements(self):
        """July 1: older staff (head coaches, assistants, GMs) may retire, more likely every year past retire_from."""
        P = STAFF_PAY
        rng = random.Random(hash((self.today.toordinal(), 73)))
        old = lambda c: max(0, (self.coach_age(c) or 0) - P["retire_from"] + 1) * P["retire_per_year"]
        lg = self.league
        for tid, c in list(lg.coaches.items()):
            if tid and rng.random() < old(c):
                self.fire_coach(tid, "retired")
                if c in self.coaching()["pool"]:
                    self.coaching()["pool"].remove(c)
        for tid, cs in list(lg.__dict__.get("assistants", {}).items()) + list(lg.__dict__.get("medical", {}).items()):
            for c in [c for c in cs if rng.random() < old(c)]:
                cs.remove(c)
                if tid in self.teams:
                    self.transactions.append((self.today, f"{abbr(tid)}'s {self.role_name(c.role).lower()} {c.name} retired", "coach"))
        for tid in list(lg.__dict__.get("front_office", {})):
            gm = lg.gm(tid)
            if gm is not None and tid in self.teams and rng.random() < old(gm):
                self.fire_gm(tid, "retired", retired=True)

    # ----- renewals -----
    def to_pool(self, c, season):
        c.team = 0
        c.ratings["teamID"] = 0
        c.ratings["salary"] = c.ratings["contractEnd"] = 0.0
        c.fired_year = season
        self.coaching()["pool"].append(c)

    def ai_renews_assistant(self, c, tid):
        """An AI team keeps an assistant whose deal is up: the team met expectations and he's fine at his job,
        or he's clearly good at it either way, and the budget has room."""
        head = self.league.coaches.get(tid)
        did_job = head is None or head.__dict__.get("pressure", 0.0) <= 0
        fit = role_fit(c, c.role)
        ok = fit >= STAFF_PAY["keep_good"] or (did_job and fit >= STAFF_PAY["keep_fit"])
        return ok and self.staff_ask(c, c.role, tid) - self.staff_salary(c) <= self.staff_room(tid)

    def extend_staff(self, c, tid, role, from_season=None):
        """A new deal: the raise his reputation earned (never a pay cut), years by job, starting after this one
        (or this season, on July 1 once his old one has run out)."""
        lo, hi = STAFF_PAY["years"].get(role, STAFF_PAY["assistant_years"])
        rng = random.Random(zlib.crc32(f"{c.name}|{tid}|{self.today}|ext".encode()))
        start = from_season if from_season is not None else int(c.r("contractEnd", self.staff_season()) or self.staff_season()) + 1
        c.ratings["salary"] = float(max(self.staff_salary(c), self.staff_ask(c, role, tid)))
        c.ratings["contractEnd"] = float(start + rng.randint(lo, hi) - 1)

    def extension_cost(self, c, tid):
        """What extending him adds to this season's staff spending (his raise, if it kicks in now)."""
        return max(0, max(self.staff_salary(c), self.staff_ask(c, c.role, tid)) - self.staff_salary(c))

    def can_extend(self, c, tid):
        """In his last two seasons, and the raise fits the budget."""
        end = int(c.r("contractEnd", 0) or 0)
        return end <= self.staff_season() + 1 and self.extension_cost(c, tid) <= self.staff_room(tid)

    def my_extend(self, c):
        if self.can_extend(c, self.team):
            self.extend_staff(c, self.team, c.role)
            self.transactions.append((self.today, f"{abbr(self.team)} extended {self.role_name(c.role).lower()} {c.name}", "coach"))

    def season_renewals(self, tid):
        """After his season (coach_review): an AI team extends a head coach who met expectations and is in his last
        two seasons, a year early, so he isn't a lame duck."""
        c = self.league.coaches.get(tid)
        if tid == self.team or c is None or c.__dict__.get("interim"):
            return
        if c.__dict__.get("pressure", 0.0) <= 0 and int(c.r("contractEnd", 0) or 0) <= self.staff_season() + 1:
            self.extend_staff(c, tid, "headCoach")
            if tid in self.teams:
                self.transactions.append((self.today, f"{abbr(tid)} extended head coach {c.name}", "coach"))

    def gm_renewal(self, tid):
        """The owner's verdict is in (gm_owners): a GM he's happy with in his last two seasons gets extended;
        on your team the owner offers you one (a raise with your reputation)."""
        season = self.staff_season()
        if tid == self.team:
            mc = self.my_contract()
            if mc and mc["end"] <= season + 1 and self.owners()[tid]["score"] >= self.owner_line(tid) + STAFF_PAY["you_renew_over_line"]:
                P = STAFF_PAY
                curve = max(P["rep_floor"], min(1.0, ((self.my_rep() - P["rep_from"]) / P["rep_span"]) ** 2))
                mc["salary"] = max(mc["salary"], int(round(self.staff_max(tid) * P["share"]["generalManager"] * curve / 5000) * 5000))
                mc["end"] = mc["end"] + P["you_years"]
                self.transactions.append((self.today, f"{self.owner(tid)['ownership']} extended your contract through {mc['end'] + 1}", "coach"))
            return
        gm = self.league.gm(tid)
        if gm is not None and int(gm.r("contractEnd", 0) or 0) <= season + 1 and self.owners()[tid]["score"] >= STAFF_PAY["gm_keep_score"]:
            self.extend_staff(gm, tid, "generalManager")

    def open_staff_jobs(self):
        """How many assistant jobs are open around the league (placeholders), times STAFF_PAY["pool_cover"]."""
        n = sum(1 for t in self.league.coaches if t
                for c in self.league.team_staff(t) + self.league.scout_staff(t) + self.league.medical_staff(t)
                if getattr(c, "placeholder", False))
        return int(n * STAFF_PAY["pool_cover"])

    def role_name(self, role):
        import gm_staff
        return gm_staff.ROLE_NAMES.get(role, role)

    def player_to_staff(self, p):
        """A player retiring: maybe he goes into coaching (see EX_PLAYER). Returns his staff self, or None."""
        E = EX_PLAYER
        st = lambda k: float(p.s(k)) if k in p.stats else 50.0
        score = sum(st(k) for k in EX_BRAIN) / len(EX_BRAIN)
        chance = E["base"] * max(0.0, (score - E["floor"]) / E["span"]) ** 2
        rng = random.Random(f"ex player|{p.id}")
        if rng.random() >= chance:
            return None
        general = (st("focus") + st("dedication") + st("passion")) / 3
        info = p.info
        row = dict(firstName=p.first, lastName=p.last, teamID="0", role="leadAssistant",
                   birthYear=info.get("birthYear", ""), birthMonth=info.get("birthMonth", ""),
                   birthDay=info.get("birthDay", ""), nationality=info.get("nationality", ""),
                   offensiveCoachingStyle=rng.choice(STYLES_POOL_O), defensiveCoachingStyle=rng.choice(STYLES_POOL_D))
        c = sim.Coach(row)
        for k in sim.STAFF_ATTRS:
            src = EX_SOURCES.get(k)
            if src:
                v = (1 - E["general"]) * sum(st(x) for x in src) / len(src) + E["general"] * general
                curve = 2 ** ((E["mid"] - v) / E["step"])
            elif k in sim.MEDICAL_ATTRS:
                curve = E["medical_p"]
            else:                          # analytics: a different background
                curve = E["analytics_p"]
            c.ratings[k] = float(max(1, round(100 * rng.random() ** curve)))
        c.ratings["reputation"] = float(max(20, min(85, round(E["rep_base"] + E["rep_fame"] * st("fame")
                                                               + rng.gauss(0, E["rep_sd"])))))
        for k in ("birthYear", "birthMonth", "birthDay"):
            try:
                c.ratings[k] = float(info.get(k) or 0)
            except ValueError:
                pass
        assistant = [r for r in sim.STAFF_ROLES if r not in ("headCoach", "generalManager") and r not in sim.FRONT_OFFICE
                     and r not in sim.MEDICAL_ROLES]
        c.role = max(assistant, key=lambda r: role_fit(c, r))       # where he fits best to start
        c.ex_player = p.id
        c.pressure = 0.0
        c.fired_year = self.staff_season()
        self.coaching()["pool"].append(c)
        return c

    def new_assistant(self, rng):
        """A generated assistant: good at one job (his role), unknown at the rest (blank = 0-50)."""
        pools = DR.name_pools(self.league.players)
        role = rng.choice([r for r in sim.STAFF_ROLES if r not in ("headCoach", "generalManager")])
        home = sim.league_nation(sim.top_league()) or "USA"
        abroad = [n for n in pools if n not in ("_all", home)]
        # most international scouts are from abroad (that's how they know it), a few of everyone else
        nation = rng.choice(abroad) if abroad and rng.random() < (0.7 if role == "internationalScout" else 0.12) else home
        firsts, lasts = pools.get(nation, pools["_all"])
        first, last = DR.unique_name(rng, firsts, lasts, DR.taken_names(self))
        age = rng.randint(27, 52)
        row = dict(firstName=first, lastName=last, teamID="0", role=role, birthYear=str(self.today.year - age),
                   nationality=nation, offensiveCoachingStyle=rng.choice(STYLES_POOL_O),
                   defensiveCoachingStyle=rng.choice(STYLES_POOL_D), reputation=str(rng.randint(35, 62)))
        for k in sim.STAFF_ATTRS:          # blank: rolled by what he does (game_sim.BLANK_CURVE)
            row[k] = ""
        for k in sim.STAFF_ROLES[role]:
            row[k] = str(int(max(40, min(92, rng.gauss(66, 9)))))
        c = sim.Coach(row)
        c.ratings["birthYear"] = float(row["birthYear"])
        c.pressure = 0.0
        return c

    # ----- prestige and negotiating -----
    def league_prestige(self, tid):
        lid = sim.team_league(tid)
        v = league_rules._num(league_rules.load()[0].get(lid, {}).get("reputation"))
        return v if v else (100.0 if lid == sim.top_league() else 50.0)

    def job_prestige(self, role, tid):
        return STAFF_PAY["role_prestige"].get(role, 40) * self.league_prestige(tid) / 100

    def standing(self, c):
        head = c.__dict__.get("was_head") or c.role in ("headCoach", "generalManager")
        return c.r("reputation", 50) + (STAFF_PAY["head_bump"] if head else 0)

    def considers(self, c, role, tid):
        """Would he even take this job? Not one far beneath him (an ex head coach won't be a video coordinator)."""
        return self.job_prestige(role, tid) >= self.standing(c) - STAFF_PAY["tolerance"]

    def wanted_years(self, c, role):
        lo, hi = STAFF_PAY["years"].get(role, STAFF_PAY["assistant_years"])
        age = self.coach_age(c) or 50
        return hi if age >= 55 else lo if age < 40 else (lo + hi + 1) // 2

    def staff_want(self, c, role, tid, years=None):
        """What he wants a year for this job (see STAFF_PAY): his ask, more for a job beneath him, less for one above
        him, more for a bad team, and more for years he doesn't want."""
        P = STAFF_PAY
        gap = self.standing(c) - self.job_prestige(role, tid)
        mult = 1 + P["beneath"] * max(0.0, gap - 10) if gap > 0 else max(P["eager_floor"], 1 + P["eager"] * gap)
        if tid in self.teams:
            win = self.expected_wins(tid) / max(1, GAMES_PER_TEAM)
            mult *= 1 - P["appeal"] * (win - 0.5) * 2
        if years is not None:
            mult *= 1 + P["years_off"] * abs(years - self.wanted_years(c, role))
        return int(round(self.staff_ask(c, role, tid) * mult / 5000) * 5000)

    def open_staff_talks(self, c, role):
        """Start talking contract with him for a job on your staff (the negotiation screen)."""
        years = self.wanted_years(c, role)
        want = self.staff_want(c, role, self.team, years)
        self.staff_talk = dict(c=c, role=role, years=years, salary=want, want=want, patience=STAFF_PAY["patience"],
                               reply=f"{c.name}: I'm looking for {C.money(want, True)} a year for {years} years.",
                               back=self.screen)
        self.screen = "stafftalk"

    def staff_talk_room(self, role):
        return self.my_coach_room() if role == "headCoach" else self.staff_room(self.team)

    def talk_adjust(self, salary=0, years=0):
        t = self.staff_talk
        step = max(5000, int(round(t["want"] * 0.02 / 5000) * 5000))
        t["salary"] = max(0, t["salary"] + salary * step)
        lo, hi = 1, 5
        t["years"] = max(lo, min(hi, t["years"] + years))

    def make_staff_offer(self):
        t = self.staff_talk
        c, role, sal, yrs = t["c"], t["role"], t["salary"], t["years"]
        if sal > self.staff_talk_room(role):
            t["reply"] = "That's over your staff budget: the owner won't sign off on it."
            return
        want = self.staff_want(c, role, self.team, yrs)
        if sal >= want:
            if role == "headCoach":
                self.hire_coach(self.team, c)
                self.sign_staff(c, self.team, "headCoach", salary=sal, years=yrs)
            else:
                self.hire_staff(self.team, c, role, salary=sal)
                self.sign_staff(c, self.team, role, salary=sal, years=yrs)
            self.notice = (f"{c.name} signed: {C.money(sal, True)} a year for {yrs} years", self.today)
            self.screen = "staff" if role != "headCoach" else "coachmarket"
            self.staff_talk = None
            return
        if sal >= STAFF_PAY["counter_at"] * want:
            t["reply"] = f"{c.name}: we're close. Get to {C.money(want, True)} a year for {yrs} years and I'm in."
            return
        t["patience"] -= 1
        if t["patience"] <= 0:
            c.walked_until = self.today + datetime.timedelta(days=STAFF_PAY["walk_days"])
            c.walked_from = self.team
            t["reply"] = f"{c.name} isn't interested anymore. He walked away from the table."
            t["done"] = True
            return
        t["reply"] = f"{c.name}: that's not close. I'm worth {C.money(want, True)} a year for {yrs} years."

    def walked(self, c):
        return c.__dict__.get("walked_from") == self.team and self.today < (c.__dict__.get("walked_until") or self.today)

    def draw_staff_talk(self, s, mouse):
        import gm_staff as GS
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        t = self.staff_talk
        if not t:
            self.screen = "staff"
            return
        c, role = t["c"], t["role"]
        back = lambda: setattr(self, "screen", t["back"])
        self.button(s, mouse, (32, 80, 120, 36), "<  Back", back, HEADER_BG, LINE, TEXT, 15)
        card = pygame.Rect(W // 2 - 420, 140, 840, 520)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, team_color(self.team), (card.x + 24, card.y + 22, 8, 32))
        text(s, f"{c.name}", card.x + 44, card.y + 18, 26, TEXT, bold=True)
        age = self.coach_age(c)
        text(s, f"For: {GS.ROLE_NAMES.get(role, role)}   ·   reputation {c.r('reputation', 0):.0f}" + (f"   ·   age {age}" if age else "")
             + f"   ·   fit {role_fit(c, role):.0f}", card.x + 44, card.y + 58, 15, SOFT)
        text(s, f"Job prestige {self.job_prestige(role, self.team):.0f}   ·   his standing {self.standing(c):.0f}   ·   "
                f"room in your staff budget {C.money(self.staff_talk_room(role), True)}", card.x + 44, card.y + 84, 15, SOFT)
        y = card.y + 140
        text(s, "SALARY (a year)", card.x + 44, y, 14, SOFT, bold=True)
        text(s, C.money(t["salary"], True), card.x + 44, y + 26, 34, TEXT, bold=True)
        self.button(s, mouse, (card.x + 260, y + 28, 44, 40), "-", lambda: self.talk_adjust(salary=-1), HEADER_BG, LINE, TEXT, 22)
        self.button(s, mouse, (card.x + 312, y + 28, 44, 40), "+", lambda: self.talk_adjust(salary=1), HEADER_BG, LINE, TEXT, 22)
        text(s, "YEARS", card.x + 460, y, 14, SOFT, bold=True)
        text(s, str(t["years"]), card.x + 460, y + 26, 34, TEXT, bold=True)
        self.button(s, mouse, (card.x + 520, y + 28, 44, 40), "-", lambda: self.talk_adjust(years=-1), HEADER_BG, LINE, TEXT, 22)
        self.button(s, mouse, (card.x + 572, y + 28, 44, 40), "+", lambda: self.talk_adjust(years=1), HEADER_BG, LINE, TEXT, 22)
        y += 120
        pygame.draw.rect(s, HEADER_BG, (card.x + 44, y, card.width - 88, 90), border_radius=8)
        text(s, t["reply"], card.x + 64, y + 30, 17, TEXT)
        y += 120
        if t.get("done"):
            self.button(s, mouse, (card.x + 44, y, 200, 46), "Done", back, BUTTON, BUTTON_HOVER, WHITE, 16)
        else:
            self.button(s, mouse, (card.x + 44, y, 200, 46), "Make offer", self.make_staff_offer, BUTTON, BUTTON_HOVER, WHITE, 16)
            text(s, f"Patience: {t['patience']}", card.x + 270, y, 15, SOFT, h=46)

    # ----- AI teams fill open jobs -----
    def staff_score(self, c, role, tid):
        """How good an AI team thinks he'd be in a job: his fit (through the GM's eye) and a bit of reputation."""
        noise = 0.0
        gm = self.league.gm(tid) if tid in self.teams else None
        if gm is not None:
            z = random.Random(zlib.crc32(f"{gm.name}|{c.name}|{role}".encode())).gauss(0, 1)
            noise = z * 4 * max(0.0, 100 - gm.r("talentEvaluation", 50)) / 50
        return role_fit(c, role, tid) + noise + 0.2 * c.r("reputation", 50)

    def staff_list_key(self, role):
        """Which staff list a job lives in: scouts in the front office, trainers in medical, coaches in assistants."""
        return "front_office" if role in sim.FRONT_OFFICE else "medical" if role in sim.MEDICAL_ROLES else "assistants"

    def employed_staff(self):
        """Everyone working under a head coach or GM: assistants and scouts, every team. [(team, person)]"""
        out = []
        for key in ("assistants", "front_office", "medical"):
            for t, cs in self.league.__dict__.get(key, {}).items():
                out += [(t, c) for c in cs if c.role != "generalManager"]
        return out

    def promotable(self, role, tid):
        """Staff working a lower-prestige job (on another team, or his own) who could be hired into this one: a
        promotion. His team can't block a step up."""
        want = self.job_prestige(role, tid)
        return [c for t, c in self.employed_staff()
                if self.job_prestige(c.role, t) < want and not (t == tid and c.role == role)]

    def hire_candidates(self, role, tid):
        """Who a team can hire for a job: the staff pool, plus staff elsewhere (or on its own staff) a step down."""
        return self.coaching()["pool"] + self.promotable(role, tid)

    def leave_job(self, c):
        """He's leaving his job (hired away / promoted): off his team's staff list, nothing owed."""
        for key in ("assistants", "front_office", "medical"):
            for t, cs in self.league.__dict__.get(key, {}).items():
                if c in cs:
                    cs.remove(c)
                    return t
        return None

    def staff_fill_day(self):
        """Every day: AI teams with open jobs (placeholders) try to hire someone from the pool they can afford."""
        st = self.coaching()
        summer = 7 <= self.today.month <= 9
        chance = STAFF_PAY["fill_chance"] if summer else STAFF_PAY["fill_chance_season"]
        rng = random.Random(hash((self.today.toordinal(), 89)))
        for tid in list(self.league.coaches):
            if not tid or tid == self.team or rng.random() > chance:
                continue
            opens = [c for c in self.league.team_staff(tid) + self.league.scout_staff(tid) + self.league.medical_staff(tid)
                     if getattr(c, "placeholder", False)]
            if not opens:
                continue
            role = opens[0].role
            room = self.staff_room(tid)
            pool = [c for c in self.hire_candidates(role, tid)
                    if self.considers(c, role, tid) and self.staff_want(c, role, tid) <= room]
            if not pool:
                continue
            best = max(pool, key=lambda c: self.staff_score(c, role, tid))
            if role_fit(best, role) < opens[0].r(sim.STAFF_ROLES[role][0], 50) - 5:
                continue                 # nobody better than a placeholder: wait
            self.hire_staff(tid, best, role, salary=self.staff_want(best, role, tid))

    def hire_staff(self, tid, c, role, salary=None):
        """Hire him from the pool into an assistant job."""
        st = self.coaching()
        old_team, old_role = c.team, c.role
        if c in st["pool"]:
            st["pool"].remove(c)
        else:                        # hired away from another team (or promoted on his own): a step up
            self.leave_job(c)
            if old_team and old_team in self.teams + list(self.league.coaches):
                how = "promoted" if old_team == tid else f"hired {c.name} away from {abbr(old_team)}"
                if tid in self.teams or old_team in self.teams:
                    line = (f"{abbr(tid)} promoted {self.role_name(old_role).lower()} {c.name} to {self.role_name(role).lower()}"
                            if old_team == tid else f"{abbr(tid)} {how} ({self.role_name(old_role).lower()}) as {self.role_name(role).lower()}")
                    self.transactions.append((self.today, line, "coach"))
                c.role = role
                c.team = tid
                c.ratings["teamID"] = tid
                self.sign_staff(c, tid, role, salary=salary)
                self.league.__dict__.setdefault(self.staff_list_key(role), {}).setdefault(tid, []).append(c)
                return
        c.role = role
        c.team = tid
        c.ratings["teamID"] = tid
        self.sign_staff(c, tid, role, salary=salary)
        self.league.__dict__.setdefault(self.staff_list_key(role), {}).setdefault(tid, []).append(c)
        if tid in self.teams:
            self.transactions.append((self.today, f"{abbr(tid)} hired {c.name} as {self.role_name(role).lower()}", "coach"))

    def release_staff(self, tid, c):
        """Let an assistant (or scout) go: he's still owed the rest of his deal."""
        cs = self.league.__dict__.get(self.staff_list_key(c.role), {}).get(tid, [])
        if c not in cs:
            return
        cs.remove(c)
        self.owe_staff(tid, c)
        c.team = 0
        c.ratings["teamID"] = 0
        c.fired_year = self.staff_season()
        self.coaching()["pool"].append(c)
        self.transactions.append((self.today, f"{abbr(tid)} let go of {self.role_name(c.role).lower()} {c.name}", "coach"))

    def poachable(self, tid):
        """Other teams' top assistants: an assistant can always leave for a head coach job."""
        out = []
        for t, cs in self.league.__dict__.get("assistants", {}).items():
            if t == tid:
                continue
            out += [c for c in cs if c.r("reputation", 0) >= STAFF_PAY["poach_rep"]]
        return out
