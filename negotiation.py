"""
Free agent signing: you text the player's agent, he tells you what his client wants, you make
offers, he accepts, counters, or gets tired of you and walks.

Money (all 2026-27, NBA numbers):
  - asking price comes from player value: replacement-level players get the minimum, stars get the max
  - what you can offer depends on your payroll: cap space, or an exception (mid-level), or the minimum
Everything here is a baseline meant to be tuned.
"""

import random

import contracts as C

# Minimum salary by years of experience (2026-27)
MINIMUM = [1_357_763, 2_185_116, 2_449_421, 2_537_526, 2_625_627, 2_845_883,
           3_066_143, 3_286_399, 3_506_659, 3_524_115, 3_876_529]
MAXIMUM = [(6, 41_240_250), (9, 49_488_300), (99, 57_736_350)]     # (up to this many years of service, max)

EXCEPTIONS = dict(
    room=9_366_000,          # mid-level for a team under the cap
    nontax=15_044_000,       # non-taxpayer mid-level (hard caps you at the first apron)
    taxpayer=6_064_000,      # taxpayer mid-level
)
EXCEPTION_YEARS = dict(room=3, nontax=4, taxpayer=2, minimum=2, space=4, twoWay=2, bird=5, exhibit10=1)

# The tables above are 2026-27. Each new league year they grow with the cap (the CBA ties the minimums,
# exceptions and two-way salary to the cap; the max is 25/30/35% of it).
_BASE = dict(cap=164_961_000, minimum=list(MINIMUM), maximum=list(MAXIMUM), exceptions=dict(EXCEPTIONS),
             exhibit10=C.EXHIBIT10_BONUS)


# Season -> full money table from the sheet's leagueMoney tab (filled in by league_rules.apply).
TABLES = {}


def set_season(season):
    global TWO_WAY_SALARY
    C.set_season(season)
    t = TABLES.get(season)
    if t:      # a season listed on the sheet: use its numbers
        MINIMUM[:] = list(t["minimum"])
        MAXIMUM[:] = list(t["maximum"])
        EXCEPTIONS.update(t["exceptions"])
        TWO_WAY_SALARY = t["two_way"]
        C.EXHIBIT10_BONUS = t["exhibit10"]
        return
    # past the sheet: everything grows with the cap
    g = C.LEAGUE_MONEY["cap"] / _BASE["cap"]
    MINIMUM[:] = [round(v * g) for v in _BASE["minimum"]]
    MAXIMUM[:] = [(yrs, round(v * g)) for yrs, v in _BASE["maximum"]]
    EXCEPTIONS.update({k: round(v * g) for k, v in _BASE["exceptions"].items()})
    TWO_WAY_SALARY = round(_BASE.get("two_way", MINIMUM[0] / 2) * g)
    C.EXHIBIT10_BONUS = round(_BASE["exhibit10"] * g)


# Bird rights: a team can go over the cap to re-sign its own free agents.
#   full  (3+ seasons with the team): up to the max
#   early (2 seasons): up to 175% of his last salary or 105% of the league's average salary
#   non   (1 season): up to 120% of his last salary (or 120% of the minimum)
# Players already on a team at the start of the save count as full Bird (we don't have their history).
# Until he signs (anywhere) or the team renounces him, he has a cap hold: it eats cap space, so a team
# can't use space on other guys and then go over the cap for him. Holds don't count for the tax or aprons.
BIRD = dict(full=5, early=4, non=4)            # most years on the new deal
HOLD = dict(full_low=1.90, full_high=1.50, early=1.30, non=1.20)   # hold = last salary times this
BIRD_NAMES = dict(full="Bird rights", early="Early Bird rights", non="Non-Bird rights")


def bird_limit(kind, last, exp, average):
    if kind == "full":
        return maximum_for(exp)
    if kind == "early":
        return min(maximum_for(exp), max(int(last * 1.75), int(average * 1.05)))
    return min(maximum_for(exp), int(max(last, minimum_for(exp)) * 1.20))


def cap_hold(kind, last, exp, average):
    if kind == "full":
        mult = HOLD["full_low"] if last < average else HOLD["full_high"]
    else:
        mult = HOLD[kind]
    return min(maximum_for(exp), max(minimum_for(exp), int(last * mult)))
TWO_WAY_SALARY = 678_882     # half the rookie minimum; doesn't count against the cap
TWO_WAY_MAX_EXP = 3          # only players with fewer than 4 years in the league
TWO_WAY_TAKES = 1.10         # he'll take a two-way if what he'd really take is within 10% of his minimum
RAISE = 0.05                 # yearly raise on a new deal with another team

MARKET = dict(
    replacement=76.0,        # player value at (or below) this gets the minimum
    star=95.0,               # player value at (or above) this gets the max
    curve=1.5,               # how fast pay climbs between them (higher = only stars get big money)
                             # (fit to the real 2024-26 veteran deals in the data)
)

TALKS = dict(
    open_ask=1.12,           # agents open 12% above what they'd really take
    patience=4,              # strikes before the agent walks
    lowball=0.80,            # an offer under 80% of what he'd take is insulting (2 strikes)
    year_cost=0.04,          # each year off what he wants: he wants 4% more money
    contender=0.08,          # a top team gets up to 8% off (players want to win)
    role=0.06,               # a real role (would be in the top 8) gets up to 6% off
    market=0.05,             # market size (game_sim.market_size): up to 5% off for the biggest markets, up to 5% more
                             # from the smallest (everyone the same %: a guy already at the minimum can't go lower anyway)
    cooldown=7,              # days before a walked-away agent picks up again
    legit=80.0,              # player value a guy needs before he has a say in how many years (below: any length)
)

AGENTS = ["Marcus Hale", "Dana Whitfield", "Ray Castellano", "Tasha Ellery", "Jordan Vance", "Nico Brandt",
          "Priya Desai", "Omar Sutton", "Leah Morrow", "Calvin Reyes", "Greg Okafor", "Simone Laurent"]


def market_pull(score):
    """How much cheaper (+) or pricier (-) a team's market makes him, from its market size (0-100, 50 = middle)."""
    return TALKS["market"] * max(-1.0, min(1.0, (score - 50) / 50))


def wants_by_age(age):
    """How much winning and a role count for him, by age: young guys want a role (and money), vets want to win."""
    age = age or 27
    if age < 25:
        return 0.6, 1.4
    if age >= 30:
        return 1.6, 0.6
    return 1.0, 1.0


def discount(age, window, role, market_score):
    """Share off his price for this team: contenders, a real role and big markets (TALKS contender/role/market)."""
    win_w, role_w = wants_by_age(age)
    return 1 - TALKS["contender"] * win_w * max(0.0, window) - TALKS["role"] * role_w * role - market_pull(market_score)


def minimum_for(exp):
    return MINIMUM[max(0, min(exp, len(MINIMUM) - 1))]


def maximum_for(exp):
    return next(m for years, m in MAXIMUM if exp <= years)


def market_salary(value, exp):
    """What a player with this (neutral) player value is worth per year on the open market."""
    lo, hi = minimum_for(exp), maximum_for(exp)
    t = (value - MARKET["replacement"]) / (MARKET["star"] - MARKET["replacement"])
    t = max(0.0, min(1.0, t))
    return int(lo + (hi - lo) * t ** MARKET["curve"])


def preferred_years(age):
    if age is None:
        return 2
    if age < 24:
        return 3        # young: bet on himself, hit the market again soon
    if age < 30:
        return 4        # prime: wants security
    if age < 33:
        return 3
    return 1 if age >= 36 else 2


def agent_for(p):
    return AGENTS[(hash(p.name) % len(AGENTS) + len(AGENTS)) % len(AGENTS)]


def contract_salaries(first, years, raise_=None):
    r = RAISE if raise_ is None else raise_
    return [int(first * (1 + r) ** i) for i in range(years)]


def spending_room(payroll, roster_spots, used_mle, two_way_spots=0, exp=0, holds=0, bird=None, camp_spots=0):
    """What a team can offer: list of (kind, max first-year salary, max years).
    holds = cap holds on the books (they only count against cap space).
    bird = (kind, max first-year salary) if the team has his Bird rights.
    camp_spots = Exhibit 10 deals the team can still hand out (offseason only)."""
    M = C.LEAGUE_MONEY
    two = [("twoWay", None, EXCEPTION_YEARS["twoWay"])] if two_way_spots > 0 and exp <= TWO_WAY_MAX_EXP else []
    out = [("minimum", None, EXCEPTION_YEARS["minimum"])]
    if roster_spots <= 0:
        return two
    if camp_spots > 0:
        out.insert(0, ("exhibit10", None, EXCEPTION_YEARS["exhibit10"]))
    if payroll + holds < M["cap"]:
        space = M["cap"] - payroll - holds
        out.append(("space", max(space, EXCEPTIONS["room"]), EXCEPTION_YEARS["space"]))
    elif not used_mle:
        if payroll < M["apron1"]:
            out.append(("nontax", min(EXCEPTIONS["nontax"], M["apron1"] - payroll), EXCEPTION_YEARS["nontax"]))
        elif payroll < M["apron2"]:
            out.append(("taxpayer", min(EXCEPTIONS["taxpayer"], M["apron2"] - payroll), EXCEPTION_YEARS["taxpayer"]))
    if bird:
        out.append(("bird", bird[1], BIRD[bird[0]]))
    return two + out


ROOM_NAMES = dict(twoWay="Two-way contract", exhibit10="Exhibit 10 (camp deal)", minimum="Minimum contract", space="Cap space", nontax="Mid-level exception",
                  taxpayer="Taxpayer mid-level", room="Room exception", bird="Bird rights", extension="Extension")


class Talks:
    """One negotiation with one player's agent."""

    def __init__(self, p, value, age, exp, team_name, window, role, seed=0, cooling=1.0, market=50.0, cap=None):
        self.p = p
        self.agent = agent_for(p)
        self.exp = exp
        self.cooling = cooling      # unsigned for a while with no takers: his price comes down
        self.market = max(minimum_for(exp), int(market_salary(value, exp) * cooling))
        if cap:                     # undrafted, no years in: no leverage (leagues tab undraftedCap)
            self.market = max(minimum_for(exp), min(self.market, cap))
        self.minimum = minimum_for(exp)
        # only real players get to care about length; fringe guys just want a number
        self.years = preferred_years(age) if value >= TALKS["legit"] else None
        # what he'd really take from this team: contenders, real roles and big markets get a discount
        self.floor = max(self.minimum, int(self.market * discount(age, window, role, market)))
        self.ask = max(self.minimum, int(self.floor * TALKS["open_ask"]))
        if cap:
            self.ask = max(self.minimum, min(self.ask, cap))
        self.strikes = TALKS["patience"]
        self.done = None          # "signed" / "walked"
        self.rng = random.Random(seed)
        first = self.p.name.split()[0]
        name = p.name.rstrip(".")      # "Kelly Oubre Jr." shouldn't end up with two periods
        if self.years is None:
            money = "the minimum" if self.ask <= self.minimum else f"{C.money(self.ask, True)} a year"
            pitch = f"Hey, it's {self.agent}, I rep {name}. He's looking for {money}. What are you thinking?"
        elif self.ask <= self.minimum:
            pitch = f"Hey, it's {self.agent}, I rep {name}. He'd sign for the minimum, {self.years} year{'s' if self.years > 1 else ''}. Interested?"
        else:
            pitch = (f"Hey, it's {self.agent}, I rep {name}. {first}'s looking for {self.years} year{'s' if self.years > 1 else ''} "
                     f"at {C.money(self.ask, True)} a year. What are you thinking?")
        self.thread = [("agent", pitch)]

    def wants(self, years, option):
        """The least he'd take per year for this many years and this option."""
        need = self.floor * (1 + (TALKS["year_cost"] * abs(years - self.years) if self.years else 0))
        if option == "player":
            need *= 0.95      # a player option is worth something to him
        elif option == "team":
            need *= 1.06      # a team option costs you
        return max(self.minimum, int(need))

    def offer(self, salary, years, option, kind=None):
        if kind in ("twoWay", "exhibit10"):
            camp = kind == "exhibit10"
            self.thread.append(("you", "Exhibit 10, come to camp and compete." if camp
                                else f"Two-way deal, {years} year{'s' if years > 1 else ''}."))
            if self.floor <= self.minimum * TWO_WAY_TAKES:
                self.done = "signed"
                self.thread.append(("agent", "He'll take it. Get him to camp, he'll show you he belongs." if camp
                                    else f"He'll take it. He just wants a shot, he'll earn the call-up."))
                return True
            self.strikes -= 1
            if self.strikes <= 0:
                self.done = "walked"
                self.thread.append(("agent", "We're going to look at other options. Good luck this season."))
                return False
            self.thread.append(("agent", f"No {'camp deal' if camp else 'two-way'}. He wants a real contract, {C.money(self.ask, True)} a year."))
            return False
        opt = {"player": ", player option", "team": ", team option"}.get(option, "")
        self.thread.append(("you", f"{years} year{'s' if years > 1 else ''}, {C.money(salary, True)} a year{opt}."))
        need = self.wants(years, option)
        if salary >= need:
            self.done = "signed"
            self.thread.append(("agent", f"You've got a deal. {self.p.name.split()[0]}'s fired up, sending it over now."))
            return True
        self.strikes -= 2 if salary < need * TALKS["lowball"] else 1
        if self.strikes <= 0:
            self.done = "walked"
            self.thread.append(("agent", "We're going to look at other options. Good luck this season."))
            return False
        # counter: come down part of the way toward what he'd really take
        self.ask = max(need, int(self.ask - (self.ask - need) * 0.5))
        if salary < need * TALKS["lowball"]:
            msg = f"Come on, that's not a serious offer. {C.money(self.ask, True)} gets it done."
        else:
            msg = self.rng.choice([f"We're close. Get to {C.money(self.ask, True)} and he signs.",
                                   f"Not quite. He'd do it at {C.money(self.ask, True)}.",
                                   f"I hear you, but we need {C.money(self.ask, True)} a year on that."])
        self.thread.append(("agent", msg))
        return False
