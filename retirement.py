"""
Retirement.

Players finish their contracts: nobody walks away from money in the middle of a deal. They decide
when the deal is up:
  - a few days after the Finals: everyone whose contract ends this summer (or whose next year is
    an option) and every unsigned free agent decides. Guys under contract play out the season
    and retire July 1 instead of becoming free agents. If his next year was an option, it's declined.
  - Oct 1 (training camp): free agents nobody signed all summer decide again, and being unwanted
    pushes them hard toward retiring (the Joe Harris way out).

What pushes a player toward retiring (it's a chance, not a rule, so two similar guys can go
different ways):
  - age: the big one, ramps up from the mid 30s
  - not good enough anymore: low player value (nobody's paying him, no role)
  - the body: low athleticism (speed, acceleration, vertical, stamina), low injury resistance
  - drive: passion, dedication and confidence keep guys going (LeBron at 42). Fame doesn't count.
  - unsigned: nobody wanted him this summer
All numbers are a baseline to tune.
"""

import math
import random

import contracts as C

RETIRE = dict(
    min_age=29,          # younger than this: doesn't retire (he'd go play overseas, not in yet)
    base=-2.0,
    age_mid=35,          # each year past 35: more likely, each year under: less
    per_year=0.5,
    value_mid=78.0,      # each point of player value under 78: more likely (and over: less)
    per_value=0.10,
    athletic_mid=65.0,   # each point of athleticism under 65
    per_athletic=0.04,
    durable_mid=65.0,    # each point of injury resistance under 65
    per_durable=0.03,
    drive_mid=80.0,      # each point of drive over 80: less likely
    per_drive=0.06,
    unsigned=1.5,        # Oct 1 and still nobody's signed him
)
ATHLETIC = ("speed", "acceleration", "verticalJump", "stamina")
DRIVE = ("passion", "dedication", "confidence")


def chance(g, p, unsigned=False):
    """Chance he retires now (0..1)."""
    age = g.exact_age(p)
    if age is None or age < RETIRE["min_age"]:
        return 0.0
    R = RETIRE
    athletic = sum(p.s(k) for k in ATHLETIC) / len(ATHLETIC)
    drive = sum(p.s(k) for k in DRIVE) / len(DRIVE)
    z = (R["base"]
         + R["per_year"] * (age - R["age_mid"])
         + R["per_value"] * (R["value_mid"] - g.player_value(p, 0))
         + R["per_athletic"] * (R["athletic_mid"] - athletic)
         + R["per_durable"] * (R["durable_mid"] - p.s("injuryResistance"))
         - R["per_drive"] * (drive - R["drive_mid"])
         + (R["unsigned"] if unsigned else 0.0))
    return 1 / (1 + math.exp(-z))


def contract_ending(g, p):
    """His deal is up this summer: no salary next season, or next season is an option year."""
    c = C.contract(p)
    nxt = g.season_index() + 1
    if c.two_way:
        return g.two_way_through(p) < C.season_of(g.today) + 1
    return c.salary(nxt) == 0 or c.option_in(nxt) is not None


def season_end(g):
    """A few days after the Finals. Returns the announcement text (or None)."""
    rng = random.Random(hash((g.today.toordinal(), 31)))
    leaving, gone = [], []
    for p in list(g.league.players):   # copy: retiring takes him out of the list
        if p.info.get("retired") or p.info.get("retiring"):
            continue
        free = C.is_free_agent(p, g.teams)
        if not free and not contract_ending(g, p):
            continue
        if rng.random() >= chance(g, p):
            continue
        if free:
            g.retire(p)
            gone.append(p)
        else:
            c = C.contract(p)
            if not c.two_way and c.option_in(g.season_index() + 1):
                g.decline_option(p)
            p.info["retiring"] = "1"
            leaving.append(p)
    return announce(g, leaving, gone)


def preseason(g):
    """Oct 1: free agents nobody signed decide whether to keep waiting."""
    rng = random.Random(hash((g.today.toordinal(), 37)))
    gone = []
    for p in list(g.league.players):   # copy: retiring takes him out of the list
        if p.info.get("retired") or not C.is_free_agent(p, g.teams):
            continue
        if rng.random() < chance(g, p, unsigned=True):
            g.retire(p)
            gone.append(p)
    return announce(g, [], gone)


def announce(g, leaving, gone):
    if not leaving and not gone:
        return None
    for p in leaving:
        g.transactions.append((g.today, f"{p.name} ({g.abbr(p.team)}) will retire July 1"))
    for p in gone:
        g.transactions.append((g.today, f"{p.name} retired"))
    age = lambda p: int(g.exact_age(p)) if g.exact_age(p) else "?"
    msg = []
    if leaving:
        msg.append("Retiring July 1 when their deals end: " + ", ".join(f"{p.name} ({g.abbr(p.team)}, {age(p)})" for p in leaving))
    if gone:
        msg.append("Retired: " + ", ".join(f"{p.name} (free agent, {age(p)})" for p in gone))
    mine = [p.name for p in leaving if p.team == g.team]
    return ". ".join(msg) + (f". From your team: {', '.join(mine)}" if mine else "")
