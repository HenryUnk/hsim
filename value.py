"""
Player value: the hidden number management uses to decide who to keep, cut, sign, trade and pay. It's on the
rating scale (like overall), so 90 means "worth as much as a 90 overall in his prime".

Base value (every team agrees on it): overall, made more valuable by being good young.
  value = overall + young - old_rate x years over old_from
  young = room x (1 - e^(-raw / room))             the closer he is to ceiling (100), the less room (a soft brake)
  raw   = youth_base x e^((overall - youth_pivot) / youth_spread) x youth: exponential in how good he is, so a
          weak 17-year-old gets a little, a starter-level one a lot, a 90 is a 100. Same scale in every league.
  youth = youth_max x e^(-(age - 17) / youth_fade) x (1 + tools): huge at 17, fading fast, about gone by 25.
  tools = TOOLS, ranked like scouts rank them: burst (acceleration) > length (wingspan) > size (height) > top speed
          > vertical, between floor and cap.
  (upside() below is the old projection the draft and scouting screens still use for "how good he can get".)

Each team's own take on him (gm_people.player_value) adds to that:
  direction    + how far the team leans x lean x (prime - age): a rebuilder (rebuild_lean 1.0) adds a point for
               every year under 27 and takes one off for every year over, a contender (contend_lean 0.3) the
               other way round, gently (same shape as pick_lean for picks)
  talent shift + (top league level - its league's level): a team's level = the average overall of its top 8, a
               league's = the average of its teams. Only between leagues: a G League team sees an NBA role player
               like an NBA team sees a star, every NBA team gets 0.
  fit          what he adds where the team is below the league average (FIT): skills are the teamCategories tab's
               playerRatings formulas, a team's skill is its best 3 at it among its top 10 healthy players, depth
               is the average overall of its 6th-12th men
  money        his contract against what he's worth, for a team saving money or spending it, at most +-1.5 (gm_people)
  scouting eye a fixed error for the season, bigger for a team with poor talent evaluation on other teams' players (gm_owners.gm_read)
Mentorship stays in development (mentor_boost): veterans make young teammates grow faster, they aren't worth more.
All numbers here are meant to be tuned.
"""

import ast
import csv
import math
import os

import awards as _aw

VALUE = dict(
    upside_share=0.6,    # how much of a young player's upside counts now (the rest might never come; leagues tab upsideShare)
    upside_mid=72.0,     # the overall where half of his upside counts (quality)
    upside_ramp=4.0,     # how fast quality goes from none to all around upside_mid (smaller = sharper)
    ceiling=100.0,       # value can't go past this: the soft brake (a 17-year-old 90 is a 100)
    prime=27,
    old_from=30,         # over 30: old_rate off for every year older (a 35-year-old: -1.75)
    old_rate=0.35,       # checked against real contracts: older stars get paid about like this
    youth_pivot=70.0,    # youth pays more the better he is, exponentially: youth_base at this overall...
    youth_base=1.9,
    youth_spread=8.5,    # ...x e (2.7x) for every this many points better, and less below (a 60 gets a third)... (8.5 matched the mocks a bit better than 6)
    youth_max=3.5,       # ...times this at 17 (x his tools, TOOLS)...
    youth_fade=1.7,      # ...shrinking exponentially after 17, by e (2.7x) every this many years (18: 1.9, 19: 1.1, 21: 0.33, 23: 0.10) (1.7 / 3.5 fit both mocks best)
    youth_fade_young=1.3,  # ...and growing the same way below 17, by e every this many years younger (16: 9.7, 15: 21)
    rebuild_lean=1.0,    # a full rebuilder: + this per year under prime, - this per year over (selling: half)
    contend_lean=0.3,    # a full contender: the other way round (win-now guys a bit up, kids a bit down)
)

FIT = dict(
    rotation=10,         # a team's skills come from its top 10 healthy players...
    best=3,              # ...its best 3 at each skill
    depth=(5, 12),       # depth: average overall of its 6th to 12th men
    depth_weight=3.0,    # depth gaps count 3x (an average of seven overalls barely moves otherwise)
    per_point=0.3,       # player value per point of need he fills
    cap=3.0,             # most fit can add
)

# Tools: the unteachable things that let a young player get better (burst, length, size, speed, vertical, and size with
# guard skills). Only ever a plus: average or worse tools just add nothing. They count twice, both fading with age:
# they scale the youth multiplier, and they add flat upside points that don't care how good he is now (so a raw 19-year-old
# with real tools still climbs). Each: + this per point (or inch) above the bar.
TOOLS = dict(
    burst=0.006,         # acceleration above 75 (85 = +6%)
    length=0.02,         # wingspan beyond height + 2" (per inch: a 7'0" wing on a 6'7" = +10%)
    size=0.015,          # height above 6'7" (per inch: 7'0" = +7.5%)
    speed=0.004,         # speed above 75
    vertical=0.004,      # vertical above 75
    big_guard=0.004,     # size with guard skills: per inch over 6'5" (up to 6'10"), per point his handle/pull-up average is over 70
    big_guard_from=77,   # 6'5" in inches: the bonus starts at 6'6"
    big_guard_to=82,     # 6'10": no more inches count past this
    cap=0.35,            # the most tools can add
    points=45.0,         # flat upside: tools x this many points (0.2 tools = +9; under the same soft ceiling as youth)... (45 matched the mocks best)
    full_to=18.5,        # ...in full up to this age...
    fade=2.0,            # ...then shrinking by e (2.7x) every this many years (20: 47%, 21: 29%, 22: 17%, 23: 10%)
)


def tools(p):
    """His tools, 0 (nothing special) up to cap. Never negative."""
    T = TOOLS
    hi = getattr(p, "height_in", 79.0)
    wing = getattr(p, "wing_in", hi + 2)
    up = lambda x: max(0.0, x)
    t = (T["burst"] * up(p.s("acceleration") - 75) + T["length"] * up(wing - hi - 2) + T["size"] * up(hi - 79)
         + T["speed"] * up(p.s("speed") - 75) + T["vertical"] * up(p.s("verticalJump") - 75))
    inches = min(hi, T["big_guard_to"]) - T["big_guard_from"]
    guard = (p.s("ballHandling") + p.s("shootingOffDribble")) / 2 - 70
    if inches > 0 and guard > 0:
        t += T["big_guard"] * inches * guard
    return min(T["cap"], t)


def upside_points(tool, age):
    """Flat value from his tools, fading with age: full to full_to, then by e every fade years."""
    T = TOOLS
    if age is None:
        return 0.0
    return T["points"] * tool * math.exp(-max(0.0, age - T["full_to"]) / T["fade"])


_DIR = os.path.dirname(os.path.abspath(__file__))


def _skill_formulas():
    """{category id: (name, compiled playerRatings formula)} from the teamCategories tab (the team screen uses the
    same ones). Height and wingspan are in inches."""
    path = os.path.join(_DIR, "data", "teamCategories.csv")
    out = {}
    if not os.path.exists(path):
        return out
    for r in csv.DictReader(open(path, newline="", encoding="utf-8")):
        text = (r.get("playerRatings") or "").strip()
        if not (r.get("categoryID") or "").strip() or not text:
            continue
        tree = ast.parse(text, mode="eval")
        for node in ast.walk(tree):
            if not isinstance(node, _aw._OK):
                raise ValueError(f"teamCategories playerRatings: can't use {type(node).__name__} in: {text}")
        out[r["categoryID"].strip()] = ((r.get("categoryName") or "").strip(), compile(tree, "<skill>", "eval"))
    return out


SKILLS = _skill_formulas()
SKILL_NAMES = {k: v[0] for k, v in SKILLS.items()}


def skill(p, k):
    cache = p.__dict__.setdefault("_skill", {})
    if k not in cache:
        stats = dict(p.stats, height=p.height_in, wingspan=p.wing_in)
        try:
            cache[k] = float(eval(SKILLS[k][1], {"__builtins__": {}, **_aw.FUNCS}, stats))
        except (ZeroDivisionError, NameError, TypeError):
            cache[k] = 50.0
    return cache[k]


# Upside: how good he can get, from things you can't teach (leagues tab, top league: upsideGrowth, upsidePeak,
# upsideAthletic, upsideHeight, upsideLength). Mindset and skills don't count: they show up as he develops.
UPSIDE = dict(
    growth=0.8,          # rating points a year until peak, for average tools
    peak=26,             # the age growth stops
    athletic=0.02,       # + a year for every point of athleticism (speed, acceleration, vertical) over 75
    height=0.03,         # + a year for every inch over 6'7"
    length=0.04,         # + a year for every inch of wingspan over height + 3"
)


def upside_growth(age, ath=75.0, height=79.0, length=3.0):
    """Points still to come: years left to peak x (growth + tools)."""
    U = UPSIDE
    years = max(0.0, U["peak"] - age)
    tools = U["athletic"] * (ath - 75) + U["height"] * (height - 79) + U["length"] * (length - 3)
    return years * (U["growth"] + tools)


def upside(p, age):
    """How good he can get: his overall plus what's still to come (upside_growth) from his tools."""
    ath = (p.s("speed") + p.s("acceleration") + p.s("verticalJump")) / 3
    hi = getattr(p, "height_in", 79.0)
    return p.overall + upside_growth(age, ath, hi, getattr(p, "wing_in", hi + 3) - hi)


def base_value(overall, age, window=0.0, up=None, tool=0.0):
    """Overall, made more valuable by being good young: overall + youth_base x e^((overall - pivot) / spread) x
    youth multiplier (youth_max at 17, fading exponentially by youth_fade), softened near the ceiling; minus the old-age drop; plus
    this team's lean (window -1 rebuilding .. +1 contending). tool: his tools (tools()), which scale the youth
    multiplier and add flat upside points (upside_points). up isn't used any more."""
    if age is None:
        return overall
    V = VALUE
    youth = V["youth_max"] * math.exp(-(age - 17) / V["youth_fade" if age >= 17 else "youth_fade_young"]) * (1 + tool)
    raw = V["youth_base"] * math.exp((overall - V["youth_pivot"]) / V["youth_spread"]) * youth
    room = max(0.5, V["ceiling"] - overall)
    young = room * (1 - math.exp(-(raw + upside_points(tool, age)) / room))
    old = V["old_rate"] * max(0.0, age - V["old_from"])
    lean = V["rebuild_lean"] if window < 0 else V["contend_lean"]
    tilt = -window * lean * (V["prime"] - age)
    return overall + young - old + tilt


def player_value(p, age, experience=None, youth=None, window=0.0, shift=None):
    """Base value (overall, youth and tools), with this team's direction. The same scale in every league, like
    overall. experience, youth and shift aren't used any more."""
    if age is None:
        return p.overall
    return base_value(p.overall, age, window, tool=tools(p))


def team_profile(players):
    """What a team has: {skill: its best 3 among its top 10 healthy players, "depth": its 6th-12th men's average
    overall}, plus its top 10 (for a player who'd join it)."""
    healthy = sorted((q for q in players if not q.injured), key=lambda q: -q.overall)
    rot = healthy[:FIT["rotation"]]
    prof = {}
    for k in SKILLS:
        best = sorted((skill(q, k) for q in rot), reverse=True)[:FIT["best"]]
        prof[k] = sum(best) / len(best) if best else 50.0
    lo, hi = FIT["depth"]
    bench = healthy[lo:hi]
    prof["depth"] = sum(q.overall for q in bench) / len(bench) if bench else 70.0
    prof["_rot"] = rot
    return prof


def league_skills(profiles):
    keys = list(SKILLS) + ["depth"]
    return {k: sum(pr[k] for pr in profiles) / len(profiles) for k in keys}


def needs(profile, league):
    """{skill: gap below the league average} (0 if they're fine there). Depth counts depth_weight x."""
    out = {k: max(0.0, league[k] - profile[k]) for k in SKILLS}
    out["depth"] = FIT["depth_weight"] * max(0.0, league["depth"] - profile["depth"])
    return out


def fit(p, profile, league):
    """How much this player fills what the team lacks (profile = the team WITHOUT him): for each need, how much
    better he is than what they have, up to the need, x per_point. Capped."""
    total = 0.0
    for k in SKILLS:
        gap = max(0.0, league[k] - profile[k])
        if gap > 0:
            total += min(gap, max(0.0, skill(p, k) - profile[k]))
    gap = max(0.0, league["depth"] - profile["depth"])
    if gap > 0:
        total += FIT["depth_weight"] * min(gap, max(0.0, p.overall - profile["depth"]))
    return min(FIT["cap"], FIT["per_point"] * total)


MENTOR = dict(
    weights=dict(leadership=0.5, basketballIQ=0.3, teamWork=0.2),
    floor=75.0,          # mentor score below this teaches nothing
    step=20.0,           # every 20 points above the floor = 1 point of mentor strength
    exp_start=6,         # experience starts to count after 6 seasons...
    exp_full=16,         # ...and is fully counted at 16
    per_strength=0.12,   # each point of mentor strength on the roster: +12% growth for the young guys
    max_boost=0.25,      # at most +25%
    full_age=21,         # full boost at 21 and under, fading to nothing at 25
    none_age=25,
)


def mentor_strength(p, experience):
    """How much a veteran helps the young guys: leadership, IQ and teamwork, but only once he's
    been around (experience)."""
    m = sum(p.s(k) * w for k, w in MENTOR["weights"].items())
    exp_f = max(0.0, min(1.0, (experience - MENTOR["exp_start"]) / (MENTOR["exp_full"] - MENTOR["exp_start"])))
    return max(0.0, (m - MENTOR["floor"]) / MENTOR["step"]) * exp_f


def mentor_boost(age, team_mentoring):
    """Growth multiplier for a young player from the veterans on his team."""
    if age is None or age >= MENTOR["none_age"]:
        return 1.0
    fade = 1.0 if age <= MENTOR["full_age"] else (MENTOR["none_age"] - age) / (MENTOR["none_age"] - MENTOR["full_age"])
    return 1 + min(MENTOR["max_boost"], MENTOR["per_strength"] * team_mentoring) * fade


def age_points(age, overall=75.0):
    """Kept for older callers: the base value's age part (no direction)."""
    return base_value(overall, age) - overall
