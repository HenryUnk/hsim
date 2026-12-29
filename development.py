"""
Player development.

What decides how good a player becomes:
  1. His body (see CURVES, PHYS_ROOM). Physicals are mostly genetic: each player has a hidden ceiling
     for each physical, rolled from his age. Speed, acceleration and vertical can only add a few points
     as a teenager and nothing after about 23; strength is the most trainable (into the late 20s, and
     work ethic decides how much of it he reaches); stamina is in between. Then they decline with age,
     slowly at first and steeply after the early 30s (a hidden per-player decline factor, and hard
     workers' bodies hold up a bit longer).
  2. His mentality (see MENTALITY): dedication, focus and passion multiply all skill growth, from about
     0.3x for the league's least driven to 1.9x for the most, and slow his decline as he ages.
  3. What he does (see SKILL_REPS): in season, each skill grows with how much he actually does it in
     games (threes taken, post touches, plays run, passes, screens...). Skills used every possession
     (defense, rebounding) grow with minutes. A skill he never uses only gets practice growth.
  4. His summers (see SUMMER_SKILLS, FOCUS): when his season ends he works on 1-3 of the real things
     players at his position train (drawn at random from the ones well below his average); everything else
     gets general work.
  5. His body fit (see body_fit): post moves, dunking, blocks and screens need the frame for them.
  6. Injuries (see INJURY_DAMAGE, LONG_INJURY): every injury costs injury resistance, longer ones cost
     athleticism (part comes back in rehab). Major and season-ending injuries also leave rust on his
     touch and a mental hit (strong minds get most of it back), and rarely change a career: a broken
     jumper, lost confidence, or a body that's never the same. Repeat injuries make it all worse.

Every skill also has an age curve (points per year at each age for an average player), which the
things above multiply. Late growth (height) at 18-19 follows real growth charts. Confidence moves
with how he's shooting and how big his role is. Mentals grow with minutes and age.

Ratings change as decimals behind the scenes (88.4), the screens show them rounded (88).
All the numbers below are meant to be tuned. potential.py projects careers forward to estimate
each player's peak (hidden in the game).
"""

import math
import random

# The physical ratings this covers (sheet column names)
PHYSICAL = ["speed", "acceleration", "verticalJump", "strength", "stamina", "injuryResistance"]

# Rating points per year at each age, for an average player with average minutes.
# Ages between the listed ones are blended; below the first or above the last uses the end value.
# Age only takes the body, and not drastically: mostly the bounce (vertical), then some burst and speed, a little
# stamina, strength holds into the 30s. Injuries (more of them as he ages, see injuryResistance) do the rest.
CURVES = {
    #               19    21    23    25    27    29     31    33    35    37
    "speed":        [1.5,  1.0,  0.5,  0.0,  0.0, -0.4,  -1.0,  -1.6,  -2.5, -3.5],
    "acceleration": [1.5,  1.0,  0.5,  0.0,  0.0, -0.6,  -1.25, -1.9,  -2.75, -4.0],
    "verticalJump": [1.5,  1.0,  0.5,  0.0, -0.4, -1.1,  -2.0,  -2.85, -3.85, -5.25],
    "strength":     [4.0,  3.0,  2.0,  1.0,  0.5,  0.0,  0.0,  -0.25, -0.75, -1.5],
    "stamina":      [2.5,  2.0,  1.0,  0.5,  0.0,  0.0,  -0.6,  -1.25, -1.9,  -2.75],
    "injuryResistance": [0.0, 0.0, 0.0, 0.0, -0.25, -1.0, -2.0, -3.0, -4.5, -6.0],   # an old body breaks down more
}

# Physicals are mostly genetic (speed and explosiveness the most). Each player has a hidden ceiling for
# each physical, rolled once from his age: how many points he can still add. Speed, acceleration and
# vertical barely move after the early 20s (a 60 speed guy is never a 75); strength is the most
# trainable and keeps building into the late 20s; stamina is in between. (age, (low, high) points left)
PHYS_ROOM = {
    "fast":     [(19, (1.0, 6.0)), (20, (0.5, 4.5)), (21, (0.0, 3.0)), (22, (0.0, 2.0)), (23, (0.0, 1.0)), (24, (0.0, 0.0))],
    "strength": [(19, (6.0, 16.0)), (21, (4.0, 12.0)), (23, (2.0, 8.0)), (25, (1.0, 5.0)), (27, (0.0, 2.0)), (29, (0.0, 0.0))],
    "stamina":  [(19, (3.0, 8.0)), (21, (2.0, 6.0)), (23, (1.0, 4.0)), (25, (0.0, 2.0)), (27, (0.0, 0.0))],
}
PHYS_KIND = {"speed": "fast", "acceleration": "fast", "verticalJump": "fast", "strength": "strength", "stamina": "stamina"}
CURVE_AGES = [19, 21, 23, 25, 27, 29, 31, 33, 35, 37]

DEV = dict(
    minutes_full=30.0,     # minutes per game that count as "playing a full role"
    decline_spread=0.25,   # each player's hidden decline factor (genetics): 1 +/- this (some age better)
    gym_strength=1.0,      # strength and stamina growth lean on work ethic (x mentality ** this)
    gym_decline=1.0,       # conditioning: a hard worker's body declines slower (x decline_mult ** this)
    daily_noise=0.02,      # random wobble per rating per day (about +/-0.4 over a year)
    headroom=15.0,         # growth slows near 99: full speed until 15 points from the top, then tapers to 0
    floor=25.0,
    ceiling=99.0,          # physicals: genetic limits top out here
    max=100.0,             # skills: 100 is the most anyone can be (the best ever), see DIFFICULTY
    decline_shift=0.0,     # decline curves are read this many years older (0: his real age)
)


# Late growth, from CDC growth charts and growth-velocity studies:
#  - Typical boys are nearly done by 18. The CDC median only goes from about 176.1 cm at 18 to
#    176.5 at 19 and 176.8 at 20, so the usual late growth is a few millimeters a year.
#  - Late maturers (delayed puberty, roughly 3% of boys) are still growing at 18, often 2-4 cm
#    that year and less at 19.
# Each player rolls once whether he's a late maturer, then his growth for the year he's 18 and
# the year he's 19 comes from the matching numbers below (in centimeters).
GROWTH_AGES = (18, 19)
LATE_MATURER = 0.03
TYPICAL_CM = {18: 0.4, 19: 0.3}                 # average cm grown that year (most grow less, a few more)
LATE_CM = {18: (3.0, 1.2), 19: (1.5, 0.8)}      # late maturers: average cm and spread
GROWTH_DAYS = 365          # the year's growth comes in gradually over this many days
WINGSPAN_PER_INCH = 1.0    # wingspan grows about the same as height
POUNDS_PER_INCH = 5.0      # and he fills out a bit


# ---------------- shooting ----------------
# Points per year at each age (same ages as CURVE_AGES) for a player with average work ethic.
# Skill peaks come later than physical ones. Skills don't fade with age: a guy who keeps playing keeps his touch
# (Curry at 37, LeBron's passing). What does fade leans on the body: dunking (the bounce), and finishing through
# contact a little (layups, power post moves) late. Not playing (rust) and injuries take skills, age doesn't.
SHOOTING = {
    #                    19    21    23    25    27    29     31     33     35     37
    "threeShooting":     [2.5,  2.5,  2.0,  1.25, 0.5,  0.0,   0.0,   0.0,   0.0,   0.0],
    "midrangeShooting":  [2.5,  2.5,  2.0,  1.25, 0.5,  0.0,   0.0,   0.0,   0.0,   0.0],
    "freeThrow":         [2.5,  2.5,  2.0,  1.25, 0.75, 0.25,  0.0,   0.0,   0.0,   0.0],
    "shootingOffDribble":[2.5,  2.5,  2.0,  1.0,  0.25, 0.0,   0.0,   0.0,   0.0,   0.0],
    "closeShooting":     [2.5,  2.0,  1.5,  0.75, 0.25, 0.0,   0.0,   0.0,   0.0,   0.0],
    "postUpFinesse":     [2.0,  2.0,  1.75, 1.25, 0.5,  0.25,  0.0,   0.0,   0.0,   0.0],
    "layup":             [2.5,  2.0,  1.5,  0.75, 0.25, 0.0,   0.0,  -0.25,  -0.5,  -1.0],
    "postUpPower":       [2.5,  2.0,  1.5,  0.75, 0.25, 0.0,   0.0,  -0.25,  -0.5,  -1.0],
    "dunkAbility":       [2.0,  1.5,  1.0,  0.0, -0.25, -0.75, -1.25, -1.75, -2.5,  -3.5],
}
JUMP_SHOTS = {"threeShooting", "midrangeShooting", "freeThrow", "shootingOffDribble"}

# Work ethic out of 99: dedication, focus, passion and discipline, an even split. Jump shots also lean on
# confidence (you have to keep shooting them).
ETHIC_WEIGHTS = dict(dedication=0.25, focus=0.25, passion=0.25, playDiscipline=0.25)
JUMP_SHOT_WEIGHTS = dict(dedication=0.1875, focus=0.1875, passion=0.1875, playDiscipline=0.1875, confidence=0.25)

# Mentality is the biggest thing in how good a player becomes: a focused gym rat who loves the game
# grows far faster (and holds his game longer) than a guy who coasts and goes out. Measured against
# the league (the sheet's work ethic averages about 76, spread about 5.4), so it's a wide range:
# bottom of the league ~0.3x, average 1x, the most driven ~1.9x.
MENTALITY = dict(
    avg=76.0,
    spread=5.4,
    per_spread=0.45,       # each spread above/below average: +/- 0.45x growth
    low=0.3,
    high=1.9,
    decline_per_spread=0.25, # and he declines 25% slower/faster per spread (holds his game)...
    decline_low=0.5,
    decline_high=1.6,
    age_shift=0.8,           # ...and ages as if 0.8 years younger/older per spread (LeBron's body at 41 is
    max_shift=2.5,           # a younger man's; a guy who doesn't take care of himself is done at 30)
    fade_from=35.0,          # but only so far: from 35 the edge fades, and by 39 the body gives out
    fade_to=39.0,            # the same for everyone
)


# ---------------- when it happens: summer jumps, slower in-season growth ----------------
# Most of a year's skill growth (and of the body's slide) shows up over the summer: players come back
# from offseason work different. In season it's slower and comes from playing (reps, minutes).
SEASONS = dict(
    summer_share=0.65,     # share of the year's skill growth and physical decline that lands in the offseason
    summer_days=165,       # about how long an offseason is (late April to late October)
)

# Young players grow faster than the base curves: x this on growth by age (blended between ages). Tuned with
# SUMMER, OPPORTUNITY and decline_shift on a 5-season sim so the league's age groups stay close to the sheet's.
YOUTH = {19: 1.8, 21: 1.6, 23: 1.0, 25: 1.0, 27: 1.0}

# Summers are driven by mentality (focus, dedication, passion): driven guys come back better, coasters come back
# rusty and worse (dicked around all summer). A little luck, and a young guy can break out.
SUMMER = dict(
    tilt=0.2,              # summer growth x (1 + this per spread of work ethic above the league)...
    noise=0.25,            # ...plus a little luck
    points=0.6,            # points on his skills over the summer per spread of work ethic (negative for coasters: they come back rusty)...
    points_noise=0.6,      # ...plus a little luck
    breakout=0.05,         # a young guy's breakout summer (more likely for driven guys, see roll_swing)
    breakout_mult=(2.5, 3.6),
    breakout_age=24.0,
    vet_gain={29: 1.0, 32: 0.4, 35: 0.2},   # a vet's good summer keeps him sharp more than it adds (x the gain)
)
# Opportunity: you get better by playing against NBA talent. Last season's minutes scale his summer too, and a
# guy who barely plays (or has no team) gets rusty on his skills.
OPPORTUNITY = dict(
    full_mpg=28.0,         # this many minutes last season: the most summer growth...
    low=0.7,               # ...no minutes: this much (x)...
    high=1.25,             # ...a full role: this much (a bench role, 15 minutes, is about 0.99)
    bench_mpg=10.0,        # in season: under this many minutes he gets rusty...
    bench_rust=0.5,        # ...up to this many points a year on his skills (at 0 minutes)
    unsigned_rust=1.5,     # no team: points a year off his skills
    old_rust_from=31,      # from this age rust bites harder (an old guy out of the rotation goes stale fast)...
    old_rust_per_year=0.3, # ...+30% a year past it (x2.5 at 36)
)
SWING_STATS = [k for k in SHOOTING if k != "dunkAbility"] + ["ballHandling", "passAbility", "courtVision", "onBallDefense",
                                "offBallDefense", "stealAbility", "defensePositioning", "reboundIQ"]


def season_mult(off):
    s = SEASONS
    if off:
        return s["summer_share"] * 365 / s["summer_days"]
    return (1 - s["summer_share"]) * 365 / (365 - s["summer_days"])


def by_age(table, age):
    ages = sorted(table)
    if age <= ages[0]:
        return table[ages[0]]
    if age >= ages[-1]:
        return table[ages[-1]]
    for a0, a1 in zip(ages, ages[1:]):
        if a0 <= age <= a1:
            return table[a0] + (table[a1] - table[a0]) * (age - a0) / (a1 - a0)


def mind_weight(age):
    """How much mentality still changes his aging: full until 35, nothing by 39."""
    a, b = MENTALITY["fade_from"], MENTALITY["fade_to"]
    return max(0.0, min(1.0, (b - age) / (b - a)))

SKILL = dict(
    ethic_avg=80.0,        # work ethic that gets exactly the curve above
    ethic_step=20.0,       # every 20 points above/below average: +/- 1x the curve
    min_growth=0.1,        # even a guy who doesn't care picks up a little
    max_growth=1.8,        # a gym rat grows at most this much faster than average
    ethic_decline=0.5,     # decline: a 99 work ethic ages about half as fast as a 60
    athletic_ethic=0.4,    # dunks lean on the body: work ethic counts this much there
    headroom=12.0,         # growth tapers once within 12 of 99
    daily_noise=0.015,
    floor=1.0,             # skills can be really low (a center who never shoots threes)
)

# Minutes below the NBA (the G League): they don't build much, but playing keeps him sharp. Each part of development
# counts a lower-league minute as this much of an NBA minute.
LOWER = dict(
    growth=0.15,           # skills, mentals, summer role: barely (you get better playing against NBA talent)
    confidence=0.6,        # confidence: a real lift from playing and making shots, if not the full NBA one
    rust=1.0,              # rust: playing anywhere keeps him from going stale on the bench
)


def blend(mpg, lower_min, weight):
    """His NBA minutes plus lower-league minutes counted at weight (None stays None if he has neither)."""
    if not lower_min:
        return mpg
    return (mpg or 0.0) + weight * lower_min


# Confidence: drifts toward a target set by how he's shooting (true shooting % vs the league)
# and how big his role is, compared with where he started. Moves a little each day.
CONFIDENCE = dict(
    per_ts_point=0.5,      # each point of TS% above/below league: +/- 0.5 confidence target
    shooting_cap=10.0,     # shooting alone moves the target at most +/- 10
    full_sample=150,       # shot attempts before his shooting counts fully
    per_minute=0.15,       # each minute per game above/below 20: +/- 0.15
    role_cap=6.0,          # a big role builds it, being buried drains it
    carry=0.35,            # each summer, this much of how far it moved sticks (a lost season stays with him)
    pull=0.02,             # moves 2% of the way to the target each day
)


def skill_rate(stat, age):
    pts = SHOOTING[stat]
    if age <= CURVE_AGES[0]:
        return pts[0]
    if age >= CURVE_AGES[-1]:
        return pts[-1]
    for i in range(len(CURVE_AGES) - 1):
        a0, a1 = CURVE_AGES[i], CURVE_AGES[i + 1]
        if a0 <= age <= a1:
            return pts[i] + (pts[i + 1] - pts[i]) * (age - a0) / (a1 - a0)
    return 0.0


_ETHIC_ON = False
_ETHIC = {}   # (player id, jump_shot) -> work ethic, cleared at the start of each development day


def work_ethic(p, jump_shot=False):
    key = (p.id, jump_shot)
    v = _ETHIC.get(key) if _ETHIC_ON else None
    if v is None:
        w = JUMP_SHOT_WEIGHTS if jump_shot else ETHIC_WEIGHTS
        v = sum(p.s(k) * v for k, v in w.items())
        if _ETHIC_ON:
            _ETHIC[key] = v
    return v


def ethic_growth(ethic):
    """Growth multiplier from work ethic (see MENTALITY): about 0.3x for the league's worst, 1.9x for the best."""
    z = (ethic - MENTALITY["avg"]) / MENTALITY["spread"]
    return max(MENTALITY["low"], min(MENTALITY["high"], 1 + MENTALITY["per_spread"] * z))


def ethic_decline(ethic):
    """Decline multiplier from work ethic: hard workers hold their game longer."""
    z = (ethic - MENTALITY["avg"]) / MENTALITY["spread"]
    return max(MENTALITY["decline_low"], min(MENTALITY["decline_high"], 1 - MENTALITY["decline_per_spread"] * z))


def body_age(p, age):
    """The age his body and game decline at: younger for a driven player who takes care of himself
    (everyone reads the decline curves DEV["decline_shift"] years older)."""
    z = (work_ethic(p) - MENTALITY["avg"]) / MENTALITY["spread"]
    shift = max(-MENTALITY["max_shift"], min(MENTALITY["max_shift"], MENTALITY["age_shift"] * z))
    return age + DEV["decline_shift"] - shift * mind_weight(age)


def drive(p):
    """Work ethic (focus, dedication, passion) in league spreads: +1 = a spread more driven than average."""
    return (work_ethic(p) - MENTALITY["avg"]) / MENTALITY["spread"]


_LABELS = None


def ethic_label(p):
    """The workEthic tab's word for his work ethic: the first row (highest min first) his ethic reaches."""
    global _LABELS
    if _LABELS is None:
        import csv, os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "workEthic.csv")
        rows = list(csv.DictReader(open(path, newline="", encoding="utf-8"))) if os.path.exists(path) else []
        _LABELS = sorted(((float(r["min"]), r["label"].strip()) for r in rows if (r.get("min") or "").strip()),
                         reverse=True)
    e = work_ethic(p)
    for lo, word in _LABELS:
        if e >= lo:
            return word
    return _LABELS[-1][1] if _LABELS else "Average"


def role_mult(mpg):
    """Summer growth from last season's role (None: no NBA minutes to go on, e.g. a rookie)."""
    if mpg is None:
        return 1.0
    o = OPPORTUNITY
    return o["low"] + (o["high"] - o["low"]) * min(1.0, mpg / o["full_mpg"])


def aging_rate(table_rate, age, old):
    """Growth by his real age, decline by his body age (see body_age)."""
    grow = table_rate(age)
    if grow > 0 and table_rate(old) >= 0:
        return grow
    return min(0.0, table_rate(old))


def mentality(p):
    """The player's overall growth multiplier from his mentality (dedication, focus, passion)."""
    return ethic_growth(work_ethic(p))


# ---------------- passing ----------------
# Court vision is feel: basketball IQ decides how much a player can grow, and reps with the ball
# (minutes times how pass-first he is) decide how much he actually does. It grows slowly, peaks
# late and never really goes away. Passing ability is the execution part: trainable like shooting
# (work ethic), and it holds almost all the way.
PASSING = {
    #                19    21    23    25    27    29    31    33    35    37
    "courtVision":  [1.5,  1.5,  1.5,  1.25, 1.0,  0.75, 0.5,  0.25, 0.0,  0.0],
    "passAbility":  [1.5,  1.5,  1.0,  0.75, 0.5,  0.25, 0.0,  0.0,  0.0,  0.0],
}
PASS = dict(
    feel_iq=0.8,            # feel = 80% basketball IQ, 20% focus
    feel_avg=85.0,          # feel that gets exactly the curve
    feel_step=20.0,         # 65 feel -> 0x, 85 -> 1x, 95 -> 1.5x
    max_feel=1.7,
    reps_min=0.3,           # never on the floor with the ball: 0.3x
    reps_max=1.3,           # big minutes as a pass-first creator: 1.3x
    vision_headroom=4.0,    # vision only slows right at the top, so the best keep pulling away
    ethic=dict(dedication=0.45, focus=0.35, passion=0.15, confidence=0.05),
    headroom=12.0,
    iq_avg=74.0,            # the sheet's average basketball IQ
    iq_step=40.0,
)


def passing_rate(stat, age):
    pts = PASSING[stat]
    if age <= CURVE_AGES[0]:
        return pts[0]
    if age >= CURVE_AGES[-1]:
        return pts[-1]
    for i in range(len(CURVE_AGES) - 1):
        a0, a1 = CURVE_AGES[i], CURVE_AGES[i + 1]
        if a0 <= age <= a1:
            return pts[i] + (pts[i + 1] - pts[i]) * (age - a0) / (a1 - a0)
    return 0.0


def feel_growth(p):
    """Vision growth from basketball IQ (and some focus): the smart guys keep getting better."""
    feel = PASS["feel_iq"] * p.s("basketballIQ") + (1 - PASS["feel_iq"]) * p.s("focus")
    m = 1 + (feel - PASS["feel_avg"]) / PASS["feel_step"]
    return max(0.0, min(PASS["max_feel"], m))


def iq_growth(p):
    """Passing growth from basketball IQ (smart players learn to pass better): 54 IQ 0.5x, 74 1x, 94+ 1.5x."""
    return max(0.5, min(1.5, 1 + (p.s("basketballIQ") - PASS["iq_avg"]) / PASS["iq_step"]))


def reps(p, mpg):
    """How much he has the ball in his hands to learn from: minutes times how much of a passer he is."""
    if mpg is None:
        return 1.0
    share = max(0.0, min(1.0, mpg / DEV["minutes_full"]))
    r = PASS["reps_min"] + share * (p.s("courtVision") + p.s("passAbility")) / 2 / 80.0
    return max(PASS["reps_min"], min(PASS["reps_max"], r))


# ---------------- mentals ----------------
# The body goes, the mind keeps growing. Two kinds:
#  - learned: basketball IQ, discipline, focus and leadership grow by playing. Minutes are the
#    main driver and dedication speeds it up. They keep creeping up late and basically never drop.
#    Leadership comes with a real role and levels off in the early 30s.
#  - personality: dedication, teamwork, passion, aggressiveness and hustle mature with age the way
#    people do (more professional and team-first in your 20s, a bit less fire late, hustle barely fades),
#    the same for everyone. Events (contracts, trades, coaches) can move these later.
# Confidence is handled with shooting (it follows results). Fame stays fixed for now.
MENTALS = {
    #                   19     21     23     25     27     29     31     33     35     37
    "basketballIQ":   [1.5,   1.5,   1.25,  1.0,   0.75,  0.5,   0.5,   0.25,  0.25,  0.25],
    "playDiscipline": [1.5,   1.5,   1.0,   0.75,  0.5,   0.25,  0.25,  0.25,  0.0,   0.0],
    "focus":          [0.75,  0.75,  0.75,  0.5,   0.5,   0.25,  0.25,  0.25,  0.0,   0.0],
    "leadership":     [0.5,   0.75,  0.75,  0.75,  0.75,  0.5,   0.25,  0.0,   0.0,   0.0],
    "dedication":     [1.0,   1.0,   0.75,  0.5,   0.5,   0.25,  0.25,  0.0,   0.0,  -0.25],
    "teamWork":       [1.0,   1.0,   1.0,   0.75,  0.5,   0.5,   0.5,   0.25,  0.25,  0.0],
    "passion":        [0.25,  0.25,  0.0,   0.0,   0.0,   0.0,  -0.25, -0.5,  -0.75, -1.0],
    "aggressiveness": [0.0,   0.0,   0.0,   0.0,   0.0,  -0.25, -0.5,  -0.5,  -0.75, -1.0],
    "hustle":         [0.0,   0.0,   0.0,   0.0,   0.0,   0.0,  -0.25, -0.25, -0.5,  -0.5],
}
LEARNED = {"basketballIQ", "playDiscipline", "focus", "leadership"}
MIND = dict(
    minutes_min=0.4,        # learned mentals with no minutes: 0.4x
    minutes_max=1.3,        # at full minutes: 1.3x
    leader_min=0.2,         # leadership needs a role even more: 0.2x on the bench
    ded_avg=80.0,           # dedication that gets exactly the curve
    ded_step=40.0,          # 60 -> 0.5x, 80 -> 1x, 99 -> about 1.5x
    headroom=8.0,           # growth tapers once within 8 of 99
)


def mental_rate(stat, age):
    pts = MENTALS[stat]
    if age <= CURVE_AGES[0]:
        return pts[0]
    if age >= CURVE_AGES[-1]:
        return pts[-1]
    for i in range(len(CURVE_AGES) - 1):
        a0, a1 = CURVE_AGES[i], CURVE_AGES[i + 1]
        if a0 <= age <= a1:
            return pts[i] + (pts[i + 1] - pts[i]) * (age - a0) / (a1 - a0)
    return 0.0


# ---------------- defense ----------------
# Defense is mostly the body, so each defensive rating follows the physicals it depends on (when
# speed drops 3, on-ball drops 60% of that). The rest is learned: effort and IQ (hustle,
# aggressiveness, basketball IQ, discipline, focus), grown with minutes. The learned part grows
# young and holds; any decline comes through the body.
DEFENSE = {
    # rating:              body share, which physicals (weights),                    mind weights
    "onBallDefense":      (0.6, dict(speed=0.35, acceleration=0.35, strength=0.3), dict(hustle=1.0)),
    "offBallDefense":     (0.1, dict(speed=0.5, acceleration=0.5),                 dict(hustle=1.0)),
    "defensePositioning": (0.1, dict(speed=0.5, acceleration=0.5),                 dict(hustle=1.0)),
    "stealAbility":       (0.3, dict(acceleration=1.0),                            dict(hustle=1.0)),
    "blockAbility":       (0.45, dict(verticalJump=1.0),                            dict(hustle=1.0)),
}
# Learned part, points per year at each age for an average defender's mind with full minutes.
DEFENSE_LEARNED = {
    #                      19    21    23    25    27    29    31    33    35    37
    "onBallDefense":      [1.0,  1.0,  0.75, 0.5,  0.25, 0.0,  0.0,  0.0,  0.0,  0.0],
    "offBallDefense":     [1.5,  1.5,  1.25, 1.0,  0.75, 0.5,  0.5,  0.25, 0.25, 0.0],
    "defensePositioning": [1.5,  1.5,  1.25, 1.0,  0.75, 0.5,  0.5,  0.25, 0.25, 0.0],
    "stealAbility":       [1.0,  1.0,  0.75, 0.5,  0.5,  0.25, 0.25, 0.0,  0.0,  0.0],
    "blockAbility":       [1.0,  1.0,  0.75, 0.75, 0.5,  0.5,  0.25, 0.0,  0.0,  0.0],     # timing and positioning
}
DEF = dict(
    mind_avg=80.0,          # mind score that gets exactly the curve
    mind_step=20.0,         # 60 -> 0x, 80 -> 1x, 95 -> 1.75x
    max_mind=1.75,
    minutes_min=0.4,        # no minutes: 0.4x, full minutes: 1.3x
    minutes_max=1.3,
    headroom=10.0,
)


def defense_rate(stat, age):
    pts = DEFENSE_LEARNED[stat]
    if age <= CURVE_AGES[0]:
        return pts[0]
    if age >= CURVE_AGES[-1]:
        return pts[-1]
    for i in range(len(CURVE_AGES) - 1):
        a0, a1 = CURVE_AGES[i], CURVE_AGES[i + 1]
        if a0 <= age <= a1:
            return pts[i] + (pts[i + 1] - pts[i]) * (age - a0) / (a1 - a0)
    return 0.0


# ---------------- everything else ----------------
# Same idea as defense: an optional body part (follows today's physical changes) plus a learned
# part (age curve x mind x reps). Reps are minutes, except drawing fouls, which grows with how
# much of the offense runs through you: stars learn to get to the line, role players don't.
#  - ball handling: very slow to develop as a pro, holds well
#  - shiftiness: mostly the body, so it fades as he slows down
#  - rebounding: improves a little, barely drops
#  - off-ball offense, screens, drawing fouls: grow like the learned mentals
OTHER = {
    # rating:          body share, physicals,                          mind weights
    "ballHandling":   (0.2, dict(acceleration=0.5, speed=0.5),        dict(dedication=0.5, focus=0.3, basketballIQ=0.2)),
    "shiftiness":     (0.8, dict(acceleration=0.6, speed=0.4),        dict(dedication=0.5, basketballIQ=0.5)),
    "reboundIQ":      (0.0, {},                                       dict(basketballIQ=0.7, focus=0.3)),
    "reboundHustle":  (0.25, dict(verticalJump=0.5, strength=0.5),    dict(hustle=1.0)),
    "offBallOffense": (0.0, {},                                       dict(basketballIQ=0.6, teamWork=0.2, dedication=0.2)),
    "screenSetting":  (0.1, dict(strength=1.0),                       dict(teamWork=0.5, basketballIQ=0.3, hustle=0.2)),
    "foulDrawing":    (0.0, {},                                       dict(basketballIQ=0.4, aggressiveness=0.4, confidence=0.2)),
}
OTHER_LEARNED = {
    #                  19    21    23    25    27    29    31    33    35    37
    "ballHandling":   [1.0,  0.75, 0.5,  0.5,  0.25, 0.0,  0.0,  0.0,  0.0,  0.0],
    "shiftiness":     [0.5,  0.5,  0.25, 0.0,  0.0,  0.0,  0.0,  0.0,  0.0,  0.0],
    "reboundIQ":      [0.75, 0.75, 0.5,  0.5,  0.25, 0.25, 0.25, 0.0,  0.0,  0.0],
    "reboundHustle":  [0.5,  0.5,  0.25, 0.25, 0.0,  0.0,  0.0,  0.0,  0.0,  0.0],
    "offBallOffense": [1.5,  1.5,  1.25, 1.0,  0.75, 0.5,  0.5,  0.25, 0.25, 0.0],
    "screenSetting":  [1.0,  1.0,  0.75, 0.75, 0.5,  0.5,  0.25, 0.25, 0.0,  0.0],
    "foulDrawing":    [1.0,  1.0,  1.0,  0.75, 0.75, 0.5,  0.25, 0.25, 0.0,  0.0],
}

def other_rate(stat, age):
    pts = OTHER_LEARNED[stat]
    if age <= CURVE_AGES[0]:
        return pts[0]
    if age >= CURVE_AGES[-1]:
        return pts[-1]
    for i in range(len(CURVE_AGES) - 1):
        a0, a1 = CURVE_AGES[i], CURVE_AGES[i + 1]
        if a0 <= age <= a1:
            return pts[i] + (pts[i + 1] - pts[i]) * (age - a0) / (a1 - a0)
    return 0.0


# ---------------- reps: in season you get better at what you do ----------------
# Each skill grows with how much he actually does it in games (per game, this season), counted by the
# sim (game_sim Line.reps). A guy who does it as much as a typical starter gets 1x, double that up to
# REP["cap"], and a skill he never uses only gets the practice share. Skills not listed here
# (defense, rebounding) are practiced every possession, so they use minutes.
SKILL_REPS = {
    "threeShooting": "three", "midrangeShooting": "mid", "shootingOffDribble": "pull",
    "freeThrow": "fta", "foulDrawing": "fta", "closeShooting": "close", "layup": "layup",
    "dunkAbility": "dunk", "postUpFinesse": "post", "postUpPower": "post",
    "ballHandling": "create", "shiftiness": "create", "passAbility": "pass", "courtVision": "pass",
    "offBallOffense": "catch", "screenSetting": "screen",
    "blockAbility": "blk", "stealAbility": "stl", "reboundIQ": "reb", "reboundHustle": "reb",
}
REP_FULL = {"three": 5.0, "mid": 2.0, "pull": 3.0, "fta": 4.0, "close": 1.0, "layup": 4.0, "dunk": 1.5,
            "post": 3.0, "create": 5.0, "pass": 6.0, "catch": 8.0, "screen": 5.0,
            "blk": 1.0, "stl": 1.2, "reb": 7.0}
REP = dict(
    practice=0.3,          # a skill he never uses in games still gets this much (practice)
    cap=2.5,               # doing it every night (a rim protector blocking 3 a game): up to this much...
    soften=0.8,            # ...and it softens the climb at the top: difficulty ** (1 / (1 + this x reps above normal))
    min_games=5,           # until he's played this many games, no game reps yet (1x)
)

# ---------------- offseason: summer work ----------------
# When a player's season ends (see the league calendar in hoops_game), he picks what to work on all
# summer from the real, trainable things players at his position work on (SUMMER_SKILLS). Every skill
# on his lists that's well below his own average, or well below the league average, goes in a hat, all
# equal, and he draws: deep on 1 skill,
# medium on 2, or lighter on 3 (FOCUS["split"]).
# Positions map to groups by the sheet's position ratings: PG -> guard, SG -> half guard/half wing,
# SF -> wing, PF -> half wing/half big, C -> big.
SUMMER_SKILLS = {
    "guard": ["threeShooting", "closeShooting", "layup", "shootingOffDribble", "freeThrow", "ballHandling",
              "passAbility", "onBallDefense", "strength"],
    "wing":  ["threeShooting", "closeShooting", "layup", "shootingOffDribble", "freeThrow", "ballHandling",
              "onBallDefense", "strength"],
    "big":   ["threeShooting", "closeShooting", "layup", "postUpFinesse", "freeThrow", "onBallDefense", "strength"],
}
POSITION_GROUPS = {
    "pointGuard": {"guard": 1.0},
    "shootingGuard": {"guard": 0.5, "wing": 0.5},
    "smallForward": {"wing": 1.0},
    "powerForward": {"wing": 0.5, "big": 0.5},
    "center": {"big": 1.0},
}
POSITIONS = list(POSITION_GROUPS)
FOCUS = dict(
    split=[(1, 0.30, 3.0), (2, 0.45, 2.0), (3, 0.25, 1.5)],   # (skills, chance, summer growth on each)
    general=0.5,           # summer growth on everything else (general workouts)
    below=3.0,             # a skill goes in the hat if it's at least this far below his own average on his lists,
                           # or this far below the league average
    min_group=0.5,         # use a position group's list if he plays it at least this much (PF 100 -> wing and big)
    strength_mult=1.0,     # a strength summer: the gym rate is x the focus growth (still capped by his genetics)
)


# ---------------- body fit ----------------
# Some skills need the body: a 6'1" guard can't become a real post scorer however hard he works.
# Growth on these is scaled by how well his body fits (about 0.2x to 1.2x). Heights in inches.
def body_fit(p, stat):
    h = getattr(p, "height_in", 78.0)
    s = p.s
    if stat == "postUpPower":
        x = 0.5 * (s("strength") - 70) / 12 + 0.5 * (h - 80) / 3
    elif stat == "postUpFinesse":
        x = (h - 79) / 3
    elif stat == "dunkAbility":
        x = 0.6 * (s("verticalJump") - 70) / 12 + 0.4 * (h - 78) / 4
    elif stat == "blockAbility":
        x = 0.5 * (s("verticalJump") - 70) / 12 + 0.5 * (h - 80) / 3
    elif stat == "screenSetting":
        x = (s("strength") - 65) / 15
    else:
        return 1.0
    return max(0.2, min(1.2, 1 + 0.4 * x))


# ---------------- injuries ----------------
# Injuries leave a mark, scaled by how long he's out. Each injury rolls inside its ranges (rating
# points lost): (up to this many days out, injury resistance, speed/acceleration/vertical,
# strength/stamina, share of the physical loss that comes back during rehab).
# Shiftiness and the body-based defense follow the physical loss through their body links.
INJURY_DAMAGE = [
    (4,    (0.1, 0.3), (0.0, 0.0), (0.0, 0.0), 0.0),   # day-to-day
    (14,   (0.5, 1.0), (0.0, 0.5), (0.0, 0.0), 0.0),   # short
    (42,   (1.5, 3.0), (1.0, 2.5), (0.0, 0.5), 0.0),   # medium
    (120,  (3.0, 5.0), (3.0, 6.0), (0.5, 1.5), 0.5),   # major
    (9999, (5.0, 8.0), (5.0, 11.0), (1.0, 3.0), 0.5),  # season-ending (ACL, Achilles): this is what takes the bounce
]
FAST = ["speed", "acceleration", "verticalJump"]
SLOW = ["strength", "stamina"]
INJ = dict(
    age_young=22, age_old=32,   # damage 0.7x at 22 and under, 1.5x at 32, 1x at 27...
    young_mult=0.7, old_mult=1.5,
    older_per_year=0.15,        # ...and +0.15x a year past 32 (2.25x at 37): an old body doesn't bounce back
    older_cap=2.25,
    rehab_days=270,             # the part that comes back returns over about 9 months
    skills_while_out=0.0,       # nothing grows while hurt, it all waits until he's back (declines still happen)
    window_min_days=14,         # coming back from 2+ weeks out: re-injury window
    window_days=21,             # risk starts at window_risk and fades to normal over this many days
    window_risk=2.0,
)

# Long injuries hurt more than the body. Beyond the physical loss above, a major (6+ weeks) or
# season-ending injury leaves:
#  - rust: touch and timing (shooting, finishing, handle) drop, and come back during rehab, more of it for
#    a strong-minded player (his mentality decides the share that returns)
#  - a mental hit: confidence, passion and focus drop; strong minds get most of it back, weak ones don't
#  - rarely, a career changer (Fultz's shot, Simmons' confidence, a body that's never the same). The odds
#    go up with every earlier long injury, and every earlier long injury makes the damage worse.
LONG_INJURY = {
    # tier: (rust range on touch skills, confidence range, passion/focus range, career-changer chance)
    "major":  ((1.0, 3.0), (4.0, 8.0),  (0.0, 2.0), 0.02),
    "season": ((2.0, 5.0), (6.0, 12.0), (1.0, 4.0), 0.05),
}
TOUCH = ["threeShooting", "midrangeShooting", "shootingOffDribble", "freeThrow", "closeShooting", "layup", "ballHandling"]
INJ2 = dict(
    major_days=43,          # out this long or more: a long injury
    season_days=121,        # this long or more: season-ending
    repeat_damage=0.25,     # each earlier long injury: +25% damage...
    repeat_damage_cap=2.0,
    repeat_odds=0.5,        # ...and +50% odds of a career changer
    back_low=0.4,           # share of rust and mental hit that comes back: 40% for the weakest mind...
    back_high=0.9,          # ...90% for the strongest
    career_shot=(8.0, 15.0),        # the jumper breaks: off all jump shots (only a small part ever comes back)
    career_shot_back=0.25,
    career_mind=(10.0, 20.0),       # his confidence goes: and passion/dedication take a hit too
    career_body=(4.0, 8.0),         # the body's never the same: extra speed, burst, bounce lost for good
)


def injury_age_mult(age):
    if age is None:
        return 1.0
    if age <= INJ["age_young"]:
        return INJ["young_mult"]
    if age >= INJ["age_old"]:
        return min(INJ["older_cap"], INJ["old_mult"] + INJ["older_per_year"] * (age - INJ["age_old"]))
    mid = (INJ["age_young"] + INJ["age_old"]) / 2
    if age <= mid:
        return INJ["young_mult"] + (1 - INJ["young_mult"]) * (age - INJ["age_young"]) / (mid - INJ["age_young"])
    return 1 + (INJ["old_mult"] - 1) * (age - mid) / (INJ["age_old"] - mid)


def curve_rate(stat, age):
    """Points per year for this rating at this age (blended between the listed ages)."""
    pts = CURVES[stat]
    if age <= CURVE_AGES[0]:
        return pts[0]
    if age >= CURVE_AGES[-1]:
        return pts[-1]
    for i in range(len(CURVE_AGES) - 1):
        a0, a1 = CURVE_AGES[i], CURVE_AGES[i + 1]
        if a0 <= age <= a1:
            t = (age - a0) / (a1 - a0)
            return pts[i] + (pts[i + 1] - pts[i]) * t
    return 0.0


# Every point is harder than the last, all the way from 1 to 100: a skill comes quickly at first (a big man
# learning a usable jumper), then each step costs more (a good shooter getting elite takes years), and 99 to 100
# is the hardest jump there is. `anchor` is the rating that grows at exactly the age curve's speed (a typical
# NBA skill), below it faster (at most `fastest` x), above it slower: ((100.5 - rating) / (100.5 - anchor)) ** power.
# No cap: a player who keeps doing something every night (game reps) and works at it can still get there.
# Some skills are harder at the top than others.
DIFFICULTY = dict(anchor=75.0, power=1.5, fastest=1.6)
TRAIN = {
    "shiftiness":  dict(rate=0.3),                 # mostly natural: quickness and handle, you have it or you don't
    "dunkAbility": dict(rate=0.4),                 # mostly the body: vertical, strength, size
    "freeThrow":   dict(anchor=70.0, power=2.0),   # very trainable early, really hard to get elite
}


def difficulty(rating, stat=None):
    """Growth multiplier at this rating, every point harder than the last (anchor 75: 65 or lower 1.6x, the fastest,
    70: ~1.3, 75: 1, 80: ~0.72, 85: ~0.52, 90: ~0.3, 95: ~0.13, 99: ~0.02)."""
    t = TRAIN.get(stat, {})
    anchor, power = t.get("anchor", DIFFICULTY["anchor"]), t.get("power", DIFFICULTY["power"])
    m = max(0.0, (DEV["max"] + 0.5 - rating) / (DEV["max"] + 0.5 - anchor)) ** power
    return min(DIFFICULTY["fastest"], m)


def trainable(stat):
    return TRAIN.get(stat, {}).get("rate", 1.0)


def top_cap(old, new, growth, stat=None):
    """The new rating, never past 100. Near the top the daily wobble shrinks both ways (an elite skill is
    steady); real growth (already slowed by difficulty) and real decline (aging, rust) count in full."""
    wobble = (new - old - growth) * min(1.0, difficulty(old, stat))
    return min(DEV["max"], old + growth + wobble)


def headroom(rating):
    """Growth multiplier near the top: a 95 speed guy is close to his natural limit and gains little."""
    return max(0.0, min(1.0, (DEV["ceiling"] - rating) / DEV["headroom"]))


def pick_weighted(rng, weights):
    total = sum(weights.values())
    r = rng.random() * total
    for k, w in weights.items():
        r -= w
        if r <= 0:
            return k
    return k


def phys_room(stat, age):
    """(low, high) points this physical can still grow at this age."""
    table = PHYS_ROOM[PHYS_KIND[stat]]
    if age <= table[0][0]:
        return table[0][1]
    for (a0, r0), (a1, r1) in zip(table, table[1:]):
        if a0 <= age <= a1:
            t = (age - a0) / (a1 - a0)
            return tuple(x + (y - x) * t for x, y in zip(r0, r1))
    return table[-1][1]


class Development:
    def __init__(self, players, seed=None):
        rng = random.Random(seed)
        self.rng = rng
        # hidden per-player traits, rolled once per save
        self.decline = {p.id: 1 + rng.uniform(-DEV["decline_spread"], DEV["decline_spread"]) for p in players}
        self.ceiling = {}     # player id -> {physical: the most it can ever reach} (rolled the first day we see him)
        self.focus = {}       # player id -> {skill: summer growth} he's working on this summer
        self._league_avg = None
        # where each player started the save, to show changes on the player page
        self.start = {p.id: {k: p.s(k) for k in PHYSICAL + list(SHOOTING) + list(PASSING) + list(MENTALS) + list(DEFENSE) + list(OTHER) + ["confidence"]} for p in players}
        self.start_height = {p.id: p.height_in for p in players}
        self.growth_rolled = {p.id: set() for p in players}   # ages already rolled for a growth spurt
        self.growing = {}                                      # player id -> [inches left to add, days left]
        self.late = {}                                         # player id -> late maturer (still growing at 18)?
        self.rehab = {}       # player id -> [ {stat: points per day coming back}, days left ]
        self.layoff = {}      # player id -> days out for his current injury (starts the re-injury window on return)
        self.window = {}      # player id -> days left in the re-injury window
        self.injuries = {}    # player id -> list of (days out) for every injury this save
        self.events = {}      # player id -> career-changing injury outcomes ("his jumper is broken", ...)
        self.last_event = None
        self.conf_base = {}   # player id -> where his confidence settles, once an injury has moved it
        self.skill_mult = 1.0
        self.staff = {}
        self.dt = 1             # days this step covers (1 = a normal day; more for a once-in-a-while catch-up)
        self.noise = 1.0
        self.swing = {}       # player id -> (summer growth x, points over the summer) for this offseason
        self.reports = {}     # player id -> [{label, change, reasons}] why he went up or down (newest last)
        self.marks = {}       # player id -> where he was at the last checkpoint (overall, confidence, injuries)
        self.date = None      # today (set by the game each day, for report labels)
        self.summer_of = {}   # player id -> (year, focus, swing, start day, reported?) his summer this year (one per year)
        self.grow_mult = 1.0
        self.decline_mult = 1.0

    def roll_ceilings(self, p, age):
        """His genetic limits: how far each physical can still go from today."""
        rng = self.rng
        self.ceiling[p.id] = {stat: min(DEV["ceiling"], p.s(stat) + rng.uniform(*phys_room(stat, age))) for stat in PHYS_KIND}
        self.decline.setdefault(p.id, 1 + rng.uniform(-DEV["decline_spread"], DEV["decline_spread"]))

    def day(self, players, age_of, mpg_of, shooting_of=None, shots_of=None, reps_of=None, offseason_of=None, dt=1,
            lower_of=None):
        """One day of development. age_of(p) -> age in years (decimal), mpg_of(p) -> minutes per game or None,
        shooting_of(p) -> (his TS% minus league TS%, shot attempts) this season, or None,
        reps_of(p) -> {rep: per game} this season (see SKILL_REPS), or None before he's played,
        offseason_of(p) -> True when his season is over (summer work instead of game reps).
        shots_of is no longer used (foul drawing grows with free throw trips now).
        dt: how many days this covers (a catch-up for players outside your league, see gm_gleague).
        lower_of(p) -> (lower-league minutes per game of his team's schedule, (TS% vs that league, attempts) or None),
        or None: G League minutes, counted at LOWER's weights."""
        rng = self.rng
        self.dt = max(1, int(dt))
        self._league_avg = None
        global _ETHIC_ON
        _ETHIC.clear()
        _ETHIC_ON = True
        try:
            self._day(players, age_of, mpg_of, shooting_of, reps_of, offseason_of, rng, lower_of)
        finally:
            _ETHIC_ON = False
            self.dt = 1

    def _day(self, players, age_of, mpg_of, shooting_of, reps_of, offseason_of, rng, lower_of=None):
        for p in players:
            age = age_of(p)
            if age is None:
                continue
            if p.id not in self.ceiling:
                self.roll_ceilings(p, age)
            if p.id not in self.marks:
                self.mark(p)
            for _ in range(self.dt):
                self.grow_taller(p, age)
            hurt = getattr(p, "injured", False)
            for _ in range(self.dt):
                self.recovery_window(p, hurt)
            # hurt, or a free agent with no team: nothing improves (age declines still happen)
            frozen = hurt or getattr(p, "unsigned", False)
            # skills and mentals (not the body): a coach who develops players speeds young guys up (mentor_boost)
            self.skill_mult = INJ["skills_while_out"] if frozen else getattr(p, "mentor_boost", 1.0)
            self.staff = {} if frozen else (getattr(p, "coach_skill", None) or {})   # his coaching staff's specialties
            self.noise = 0.0 if frozen else math.sqrt(self.dt)   # no random bumps up while he's out either
            off = bool(offseason_of(p)) if offseason_of else False
            low = lower_of(p) if lower_of else None
            low_min = low[0] if low else 0.0
            nba_mpg = mpg_of(p)
            mpg = blend(nba_mpg, low_min, LOWER["growth"])
            if not off:
                done = self.summer_of.get(p.id)
                # summer's over (not just the playoffs starting after the regular season): how did it go?
                if p.id in self.focus and done and not done[4] and self.date and (self.date - done[3]).days > 60:
                    self.report_summer(p, age)
                    self.summer_of[p.id] = done[:4] + (True,)
                self.focus.pop(p.id, None)
                self.swing.pop(p.id, None)
            elif p.id not in self.focus and not frozen:
                year = self.date.year if self.date else None
                done = self.summer_of.get(p.id)
                if done and done[0] == year:                # already had this year's summer: pick it back up
                    self.focus[p.id], self.swing[p.id] = done[1], done[2]
                else:
                    # the season's over: how did it go? (his real minutes, wherever he played them)
                    self.report_season(p, age, nba_mpg if nba_mpg else (low_min or nba_mpg))
                    self.focus[p.id] = self.pick_focus(p, players)
                    self.swing[p.id] = self.roll_swing(p, age, mpg)
                    self.summer_of[p.id] = (year, self.focus[p.id], self.swing[p.id], self.date, False)
                    base = self.conf_base_of(p)             # part of a season's confidence swing sticks
                    self.conf_base[p.id] = base + (p.s("confidence") - base) * CONFIDENCE["carry"]
            # summer jumps: growth and decline are bunched into the offseason, young players grow faster,
            # and this summer's swing (mentality, luck, last season's role) scales what he adds
            sw = self.swing.get(p.id, (1.0, 0.0, "")) if off else (1.0, 0.0, "")
            self.grow_mult = by_age(YOUTH, age) * season_mult(off) * sw[0]
            self.decline_mult = season_mult(off)
            if off and sw[1] and not (frozen and sw[1] > 0):
                step = sw[1] / SEASONS["summer_days"] * self.dt
                for stat in SWING_STATS:
                    st = step * difficulty(p.s(stat), stat) if step > 0 else step     # gains get harder near the top
                    p.stats[stat] = max(SKILL["floor"], top_cap(p.s(stat), p.s(stat) + st, st, stat))
            rust = self.rust(p, off, blend(nba_mpg, low_min, LOWER["rust"]), age)
            if rust:
                for stat in SWING_STATS:
                    p.stats[stat] = max(SKILL["floor"], p.s(stat) - rust * self.dt / 365)
            self.today = dict(off=off, reps=None if off or not reps_of else reps_of(p), mpg=mpg)
            ment = mentality(p)
            before = {k: p.s(k) for k in PHYSICAL}
            back = {}
            if not hurt:                                # getting his legs back starts once he's playing again
                for _ in range(self.dt):
                    for k, v in self.rehab_step(p).items():
                        back[k] = back.get(k, 0.0) + v
            ceil = self.ceiling[p.id]
            old = body_age(p, age)
            self.old = old
            for stat in PHYSICAL:
                rate = aging_rate(lambda a: curve_rate(stat, a), age, old)
                top = ceil.get(stat, DEV["ceiling"])
                if rate > 0:
                    gym = ment ** DEV["gym_strength"] if stat in ("strength", "stamina") else 1.0
                    if stat == "strength" and off:
                        gym *= self.focus.get(p.id, {}).get("strength", FOCUS["general"]) * FOCUS["strength_mult"]
                    room = max(0.0, min(1.0, (top - p.s(stat)) / 2.0))     # slows right before his genetic limit
                    rate *= 0.0 if frozen else gym * room * by_age(YOUTH, age) * season_mult(off) * self.staff.get(stat, 1.0)
                else:
                    held = 1 + (ethic_decline(work_ethic(p)) ** DEV["gym_decline"] - 1) * mind_weight(age)
                    held *= max(0.5, 2 - self.staff.get(stat, 1.0))     # a good conditioning staff slows the slide
                    rate *= self.decline[p.id] * held * self.decline_mult
                new = p.s(stat) + rate * self.dt / 365 + back.get(stat, 0.0) + rng.gauss(0, DEV["daily_noise"]) * self.noise
                if new > p.s(stat):
                    new = min(new, max(top, p.s(stat)))        # never past his genetic limit
                p.stats[stat] = max(DEV["floor"], min(DEV["ceiling"] if p.s(stat) <= DEV["ceiling"] else p.s(stat), new))
            for stat, v in back.items():          # rust and the mental hit coming back
                if stat not in PHYSICAL:
                    p.stats[stat] = top_cap(p.s(stat), p.s(stat) + v, v, stat)
            self.develop_skills(p, age, mpg)
            self.develop_passing(p, age, mpg)
            self.develop_mind(p, age, mpg)
            body_change = {k: p.s(k) - before[k] for k in PHYSICAL}
            self.develop_defense(p, age, mpg, body_change)
            self.develop_other(p, age, mpg, body_change)
            if not frozen and not off:
                shooting = shooting_of(p) if shooting_of else None
                if low and low[1]:          # G League shooting counts too, at the confidence weight
                    lts, latt = low[1][0], low[1][1] * LOWER["confidence"]
                    nts, natt = shooting if shooting else (0.0, 0.0)
                    shooting = ((nts * natt + lts * latt) / (natt + latt), natt + latt) if natt + latt else None
                self.update_confidence(p, blend(nba_mpg, low_min, LOWER["confidence"]), shooting)

    def roll_swing(self, p, age, mpg=None):
        """How this summer went: (growth multiplier, points up or down on his skills, what kind of summer).
        Mentality drives it (driven guys come back better, coasters come back rusty), last season's role
        scales the growth, and there's a little luck. A young guy can break out (driven guys more often)."""
        rng, S = self.rng, SUMMER
        z = drive(p)
        if age < S["breakout_age"] and rng.random() < S["breakout"] * max(0.3, 1 + 0.5 * z):
            return rng.uniform(*S["breakout_mult"]) * role_mult(mpg), max(0.0, S["points"] * z), "breakout"
        mult = max(0.1, 1.0 + S["tilt"] * z + rng.gauss(0, S["noise"])) * role_mult(mpg)
        pts = S["points"] * z + rng.gauss(0, S["points_noise"])     # a lazy summer (negative): he comes back rusty
        if pts > 0:
            pts *= by_age(S["vet_gain"], age)
        kind = ("great" if pts >= 1.0 and mult >= 1.1 else "good" if pts >= 0.3 else "bad" if pts <= -1.0
                else "slow" if pts <= -0.3 else "")
        return mult, pts, kind

    def rust(self, p, off, mpg, age=None):
        """Points a year he's losing on his skills from not playing: no team, or buried on the bench. Worse with age."""
        o = OPPORTUNITY
        old = 1 + o["old_rust_per_year"] * max(0.0, (age or 0) - o["old_rust_from"])
        if getattr(p, "unsigned", False) and not p.info.get("rightsTeam") and not p.info.get("retired"):
            return o["unsigned_rust"] * old
        if not off and mpg is not None and mpg < o["bench_mpg"]:
            return o["bench_rust"] * (1 - mpg / o["bench_mpg"]) * old
        return 0.0

    # ----- why he went up or down (shown on the player page) -----
    def mark(self, p):
        self.marks[p.id] = dict(ovr=p.overall, conf=p.s("confidence"), inj=sum(self.injuries.get(p.id, [])))

    def add_report(self, p, label, reasons):
        m = self.marks.get(p.id)
        if m is not None:
            out = self.reports.setdefault(p.id, [])
            out.append(dict(label=label, change=round(p.overall - m["ovr"], 1), reasons=reasons[:3]))
            del out[:-6]
        self.mark(p)

    def report_season(self, p, age, mpg):
        """End of his season: the biggest reasons for how it went (role, injuries, confidence, rust, age). mpg: his
        real minutes, wherever he played them (the notes go by minutes, not by how much they count for growth)."""
        self.__dict__.setdefault("season_mpg", {})[p.id] = mpg       # for his summer note
        m = self.marks.get(p.id)
        why = []
        if getattr(p, "unsigned", False) and not p.info.get("rightsTeam"):
            why.append((3, "- No team (rusty)"))
        elif mpg is not None:
            if mpg >= 28:
                why.append((2, f"+ Big role ({mpg:.0f} mpg)"))
            elif mpg < OPPORTUNITY["bench_mpg"]:
                why.append((3, f"- Barely played ({mpg:.0f} mpg)"))
            elif mpg < 18:
                why.append((1, f"- Small role ({mpg:.0f} mpg)"))
        if m:
            hurt = sum(self.injuries.get(p.id, [])) - m["inj"]
            if hurt >= 14:
                why.append((2.5 + hurt / 60, f"- Hurt ({hurt // 7} weeks out)"))
            conf = p.s("confidence") - m["conf"]
            if abs(conf) >= 3:
                why.append((abs(conf) / 3, f"{'+ Confidence up' if conf > 0 else '- Confidence down'} ({conf:+.0f})"))
        if age >= 31:
            why.append((1.5, f"- Age {int(age)}"))
        why.sort(key=lambda x: -x[0])
        y = self.date.year if self.date else 0
        self.add_report(p, f"{y - 1}-{str(y)[2:]} season", [w for _, w in why])

    def report_summer(self, p, age):
        """Start of the season: how his summer went (mentality, the summer itself, last season's role, age)."""
        sw = self.swing.get(p.id, (1.0, 0.0, ""))
        z = drive(p)
        why = []
        if sw[2] == "breakout":
            why.append((4, "+ Breakout summer"))
        elif sw[2] == "great":
            why.append((2, "+ Great summer"))
        elif sw[2] == "bad":
            why.append((2.5, "- Came back out of shape"))
        elif sw[2] == "good":
            why.append((1.2, "+ Good summer"))
        elif sw[2] == "slow":
            why.append((1.2, "- Slow summer"))
        if z >= 1:
            why.append((1 + z, "+ Gym rat (focus, dedication, passion)"))
        elif z <= -1:
            why.append((1 - z, "- Coasted (focus, dedication, passion)"))
        mpg = self.__dict__.get("season_mpg", {}).get(p.id)
        if mpg is not None and mpg < 18 and sw[2] != "bad":       # last season's real minutes
            why.append((1.5, f"- Little to build on (small role, {mpg:.0f} mpg)"))
        if age >= 31:
            why.append((1.5, f"- Age {int(age)}"))
        elif age < 23:
            why.append((0.5, f"+ Young ({int(age)})"))
        why.sort(key=lambda x: -x[0])
        self.add_report(p, f"{self.date.year if self.date else ''} summer", [w for _, w in why])

    # ----- how much he's working on each skill today -----
    def practice(self, p, stat, minutes_reps):
        """Growth multiplier from what he's doing: summer focus / general workouts in the offseason,
        game reps in season (or minutes for skills used every possession)."""
        t = self.today
        if t["off"]:
            return self.focus.get(p.id, {}).get(stat, FOCUS["general"])
        key = SKILL_REPS.get(stat)
        if key is None:
            return minutes_reps
        reps = t["reps"]
        if reps is None:      # no game reps to go on yet: before anyone's played, normal; a guy who isn't getting in, little
            if t["mpg"] is None:
                return 1.0
            return REP["practice"] + (1 - REP["practice"]) * min(1.0, t["mpg"] / DEV["minutes_full"])
        r = reps.get(key, 0.0) / REP_FULL[key]
        return REP["practice"] + (1 - REP["practice"]) * min(REP["cap"], r)

    def room(self, p, stat):
        """How hard his next point is (difficulty), softened when he does it every night in games: the guy
        protecting the rim 3 times a night keeps getting better at it, even near the top."""
        d = difficulty(p.s(stat), stat)
        t = self.today
        key = SKILL_REPS.get(stat)
        if t["off"] or key is None or not t["reps"] or d >= 1.0:
            return d
        r = t["reps"].get(key, 0.0) / REP_FULL[key]
        return d ** (1.0 / (1.0 + REP["soften"] * max(0.0, min(REP["cap"] * 2, r) - 1.0)))

    def minutes_reps(self, mpg):
        share = 0.5 if mpg is None else max(0.0, min(1.0, mpg / DEV["minutes_full"]))
        return DEF["minutes_min"] + (DEF["minutes_max"] - DEF["minutes_min"]) * share

    def groups(self, p):
        """His position groups (guard/wing/big) weighted by his position ratings."""
        out = {}
        for pos, gs in POSITION_GROUPS.items():
            w = float(p.info.get(pos) or 0) / 100
            for g, share in gs.items():
                out[g] = max(out.get(g, 0.0), w * share)
        return out

    def league_avg(self, players):
        """League average of each summer skill (players on a team), cached for the day."""
        if self._league_avg is None:
            on = [q for q in players if not getattr(q, "unsigned", False)]
            keys = {k for ks in SUMMER_SKILLS.values() for k in ks}
            self._league_avg = {k: sum(q.s(k) for q in on) / len(on) for k in keys} if on else {}
        return self._league_avg

    def pick_focus(self, p, players):
        """Summer plan: the skills from his position lists that are well below his own average on those
        lists, or well below the league average, go in a hat (no weighting), and he draws 1-3 of them.
        Returns {skill: summer growth multiplier}."""
        rng = self.rng
        skills = []
        for g, gw in self.groups(p).items():
            if gw >= FOCUS["min_group"]:
                skills += [k for k in SUMMER_SKILLS[g] if k not in skills]
        top = self.ceiling.get(p.id, {}).get("strength", DEV["ceiling"])
        skills = [k for k in skills if not (k == "strength" and p.s(k) >= top - 0.5)]   # nothing left to build
        if not skills:
            return {}
        game = [k for k in skills if k != "strength"]          # his average is his skills (strength is the body)
        avg = sum(p.s(k) for k in game) / len(game) if game else 0.0
        league = self.league_avg(players)
        hat = [k for k in skills if p.s(k) <= avg - FOCUS["below"] or p.s(k) <= league.get(k, 0.0) - FOCUS["below"]]
        hat = hat or skills                                                      # nothing stands out: anything goes
        r = rng.random()
        for n, chance, mult in FOCUS["split"]:
            if r < chance:
                break
            r -= chance
        return {k: mult for k in rng.sample(hat, min(n, len(hat)))}

    def develop_skills(self, p, age, mpg):
        """Shooting and finishing: age curve x mentality x what he's doing (game reps / summer work) x body fit."""
        rng = self.rng
        for stat in SHOOTING:
            ethic = work_ethic(p, stat in JUMP_SHOTS)
            rate = aging_rate(lambda a: skill_rate(stat, a), age, self.old)
            if rate > 0:
                g = ethic_growth(ethic)
                if stat == "dunkAbility":
                    g = 1 + (g - 1) * SKILL["athletic_ethic"]
                room = self.room(p, stat)
                rate *= g * self.practice(p, stat, 1.0) * body_fit(p, stat) * room * self.skill_mult * self.staff.get(stat, 1.0) * self.grow_mult * trainable(stat)
            else:
                d = 1 + (ethic_decline(ethic) - 1) * mind_weight(age)
                if stat == "dunkAbility":
                    d = 1 + (d - 1) * SKILL["athletic_ethic"]
                if stat in self.focus.get(p.id, ()):
                    d *= 0.5              # working on it slows the slide
                rate *= d * self.decline_mult
            new = p.s(stat) + rate * self.dt / 365 + rng.gauss(0, SKILL["daily_noise"]) * self.noise
            p.stats[stat] = max(SKILL["floor"], top_cap(p.s(stat), new, rate * self.dt / 365, stat))

    def develop_passing(self, p, age, mpg):
        rng = self.rng
        # court vision: IQ (feel) and reps with the ball, slows only right at 99
        rate = aging_rate(lambda a: passing_rate("courtVision", a), age, self.old)
        if rate > 0:
            room = self.room(p, "courtVision")
            rate *= feel_growth(p) * mentality(p) * self.practice(p, "courtVision", 1.0) * room * self.skill_mult * self.staff.get("courtVision", 1.0) * self.grow_mult
        # passing ability: work ethic, like shooting
        rate2 = aging_rate(lambda a: passing_rate("passAbility", a), age, self.old)
        ethic = sum(p.s(k) * v for k, v in PASS["ethic"].items())
        if rate2 > 0:
            room = self.room(p, "passAbility")
            rate2 *= ethic_growth(ethic) * iq_growth(p) * self.practice(p, "passAbility", 1.0) * room * self.skill_mult * self.staff.get("passAbility", 1.0) * self.grow_mult
        else:
            rate2 *= ethic_decline(ethic) * self.decline_mult
        for stat, r in (("courtVision", rate), ("passAbility", rate2)):
            new = p.s(stat) + r * self.dt / 365 + rng.gauss(0, SKILL["daily_noise"]) * self.noise
            p.stats[stat] = max(SKILL["floor"], top_cap(p.s(stat), new, r * self.dt / 365, stat))

    def develop_mind(self, p, age, mpg):
        """Mentals: learned ones grow with minutes and dedication, personality matures with age."""
        rng = self.rng
        share = 0.5 if mpg is None or self.today["off"] else max(0.0, min(1.0, mpg / DEV["minutes_full"]))
        ded = max(0.5, min(1.5, 1 + (p.s("dedication") - MIND["ded_avg"]) / MIND["ded_step"]))
        for stat in MENTALS:
            rate = mental_rate(stat, age)
            if rate > 0:
                rate *= self.skill_mult * self.staff.get(stat, 1.0)
                if stat in LEARNED:
                    low = MIND["leader_min"] if stat == "leadership" else MIND["minutes_min"]
                    rate *= (low + (MIND["minutes_max"] - low) * share) * ded
                rate *= difficulty(p.s(stat), stat)
            new = p.s(stat) + rate * self.dt / 365 + rng.gauss(0, SKILL["daily_noise"] * 0.5) * self.noise
            p.stats[stat] = max(SKILL["floor"], top_cap(p.s(stat), new, rate * self.dt / 365, stat))

    def develop_defense(self, p, age, mpg, body_change):
        """Defense: the body part follows today's physical changes, the learned part grows with hustle x
        mentality (focus, dedication, passion) x minutes (or summer work)."""
        rng = self.rng
        reps_f = self.minutes_reps(mpg)
        ment = mentality(p)
        for stat, (body, phys, mind) in DEFENSE.items():
            change = body * sum(body_change[k] * w for k, w in phys.items())
            score = sum(p.s(k) * w for k, w in mind.items())
            m = max(0.0, min(DEF["max_mind"], 1 + (score - DEF["mind_avg"]) / DEF["mind_step"]))
            room = self.room(p, stat)
            r = defense_rate(stat, age)
            r *= self.grow_mult if r > 0 else self.decline_mult
            change += (r * m * ment * self.practice(p, stat, reps_f) * body_fit(p, stat)
                       * room * self.skill_mult * (self.staff.get(stat, 1.0) if r > 0 else 1.0) * self.dt / 365)
            new = p.s(stat) + change + rng.gauss(0, SKILL["daily_noise"]) * self.noise
            p.stats[stat] = max(SKILL["floor"], top_cap(p.s(stat), new, change, stat))

    def develop_other(self, p, age, mpg, body_change):
        rng = self.rng
        reps_f = self.minutes_reps(mpg)
        ment = mentality(p) ** 0.5
        for stat, (body, phys, mind) in OTHER.items():
            change = body * sum(body_change[k] * w for k, w in phys.items())
            score = sum(p.s(k) * w for k, w in mind.items())
            m = max(0.0, min(DEF["max_mind"], 1 + (score - DEF["mind_avg"]) / DEF["mind_step"]))
            room = self.room(p, stat)
            r = other_rate(stat, age)
            r *= self.grow_mult * trainable(stat) if r > 0 else self.decline_mult
            change += (r * m * ment * self.practice(p, stat, reps_f) * body_fit(p, stat)
                       * room * self.skill_mult * (self.staff.get(stat, 1.0) if r > 0 else 1.0) * self.dt / 365)
            new = p.s(stat) + change + rng.gauss(0, SKILL["daily_noise"] * 0.5) * self.noise
            p.stats[stat] = max(SKILL["floor"], top_cap(p.s(stat), new, change, stat))

    # ----- injuries -----
    def injure(self, p, days, age, resist_mult=1.0):
        """He just got hurt for `days` days: roll the damage for this kind of injury, scaled by age. resist_mult: his
        medical staff's rehab (game_sim.MEDICAL), how much of the injuryResistance hit he takes."""
        rng = self.rng
        self.injuries.setdefault(p.id, []).append(days)
        self.layoff[p.id] = max(days, self.layoff.get(p.id, 0))
        tier = next(t for t in INJURY_DAMAGE if days <= t[0])
        _, ir, fast, slow, comes_back = tier
        mult = injury_age_mult(age)
        how_bad = rng.random()                      # one roll for how bad this one is...
        def hit(lo, hi):                            # ...with a little wobble per rating
            return (lo + (hi - lo) * how_bad) * rng.uniform(0.8, 1.2) * mult
        before = {k: p.s(k) for k in PHYSICAL}
        loss = {}
        for k in FAST:
            loss[k] = hit(*fast)
        for k in SLOW:
            loss[k] = hit(*slow)
        for k, v in loss.items():
            p.stats[k] = max(DEV["floor"], p.s(k) - v)
        p.stats["injuryResistance"] = max(DEV["floor"], p.s("injuryResistance") - hit(*ir) * resist_mult)
        # the body-based ratings take their share (shiftiness, on-ball defense, blocks...)
        change = {k: p.s(k) - before[k] for k in PHYSICAL}
        for table in (DEFENSE, OTHER):
            for stat, (body, phys, _) in table.items():
                d = body * sum(change[k] * w for k, w in phys.items())
                p.stats[stat] = max(SKILL["floor"], p.s(stat) + d)
        # part of the physical loss comes back during rehab
        if comes_back > 0:
            per_day = {k: v * comes_back / INJ["rehab_days"] for k, v in loss.items() if v > 0}
            old = self.rehab.get(p.id)
            if old:
                for k, v in old[0].items():
                    per_day[k] = per_day.get(k, 0.0) + v * old[1] / INJ["rehab_days"]
            self.rehab[p.id] = [per_day, INJ["rehab_days"]]
        if days >= INJ2["major_days"]:
            self.long_injury(p, days, age)
        return loss

    def long_injury(self, p, days, age):
        """Rust, a mental hit and the rare career changer from a major or season-ending injury."""
        rng = self.rng
        tier = "season" if days >= INJ2["season_days"] else "major"
        rust, conf, mind, odds = LONG_INJURY[tier]
        earlier = sum(1 for d in self.injuries.get(p.id, [])[:-1] if d >= INJ2["major_days"])
        worse = min(INJ2["repeat_damage_cap"], 1 + INJ2["repeat_damage"] * earlier) * injury_age_mult(age)
        # how much of it he gets back: his mentality (strong minds bounce back)
        m = (mentality(p) - MENTALITY["low"]) / (MENTALITY["high"] - MENTALITY["low"])
        back_share = INJ2["back_low"] + (INJ2["back_high"] - INJ2["back_low"]) * m
        hits = {}
        for k in TOUCH:
            hits[k] = rng.uniform(*rust) * worse
        hits["confidence"] = rng.uniform(*conf) * worse
        for k in ("passion", "focus"):
            hits[k] = rng.uniform(*mind) * worse
        event = None
        extra_back = {}
        if rng.random() < odds * (1 + INJ2["repeat_odds"] * earlier):
            kind = rng.choice(["shot", "mind", "body"])
            if kind == "shot":
                event = "his jumper is broken"
                lost = rng.uniform(*INJ2["career_shot"])
                for k in JUMP_SHOTS:
                    p.stats[k] = max(SKILL["floor"], p.s(k) - lost)
                    extra_back[k] = lost * INJ2["career_shot_back"]      # only a small part ever comes back
            elif kind == "mind":
                event = "he's lost his confidence"
                lost = rng.uniform(*INJ2["career_mind"])
                p.stats["confidence"] = max(SKILL["floor"], p.s("confidence") - lost)
                self.conf_base[p.id] = self.conf_base_of(p) - lost       # where his confidence settles, for good
                for k, f in (("passion", 0.5), ("dedication", 0.3)):
                    p.stats[k] = max(SKILL["floor"], p.s(k) - lost * f)
            else:
                event = "his body is never the same"
                lost = rng.uniform(*INJ2["career_body"])
                before = {k: p.s(k) for k in PHYSICAL}
                for k in FAST:
                    p.stats[k] = max(DEV["floor"], p.s(k) - lost * rng.uniform(0.8, 1.2))
                p.stats["injuryResistance"] = max(DEV["floor"], p.s("injuryResistance") - lost)
                ceil = self.ceiling.get(p.id, {})
                for k in FAST:
                    if k in ceil:
                        ceil[k] = min(ceil[k], p.s(k))
                change = {k: p.s(k) - before[k] for k in PHYSICAL}
                for table in (DEFENSE, OTHER):
                    for stat, (body, phys, _) in table.items():
                        p.stats[stat] = max(SKILL["floor"], p.s(stat) + body * sum(change[k] * w for k, w in phys.items()))
            self.events.setdefault(p.id, []).append(event)
        # take the hits now; the share that comes back returns over the rehab (stacking with any rehab already going)
        per_day = {}
        for k, v in hits.items():
            p.stats[k] = max(SKILL["floor"], p.s(k) - v)
            if k == "confidence":     # confidence finds its own way back as he plays; the part that doesn't stays lost
                self.conf_base[p.id] = self.conf_base_of(p) - v * (1 - back_share)
            else:
                per_day[k] = v * back_share / INJ["rehab_days"]
        for k, v in extra_back.items():
            per_day[k] = per_day.get(k, 0.0) + v / INJ["rehab_days"]
        old = self.rehab.get(p.id)
        if old:
            for k, v in old[0].items():
                per_day[k] = per_day.get(k, 0.0) + v * old[1] / INJ["rehab_days"]
        self.rehab[p.id] = [per_day, INJ["rehab_days"]]
        self.last_event = (p, event) if event else None
        return event

    def rehab_step(self, p):
        """Today's share of the physical loss that's coming back."""
        r = self.rehab.get(p.id)
        if not r:
            return {}
        r[1] -= 1
        if r[1] <= 0:
            del self.rehab[p.id]
        return r[0]

    def recovery_window(self, p, hurt):
        """Back from 2+ weeks out: double the injury risk at first, fading to normal over 3 weeks."""
        if hurt:
            p.reinjury = 1.0
            return
        if p.id in self.layoff:
            if self.layoff.pop(p.id) >= INJ["window_min_days"]:
                self.window[p.id] = INJ["window_days"]
        left = self.window.get(p.id, 0)
        if left > 0:
            p.reinjury = 1 + (INJ["window_risk"] - 1) * left / INJ["window_days"]
            self.window[p.id] = left - 1
        else:
            self.window.pop(p.id, None)
            p.reinjury = 1.0

    def conf_base_of(self, p):
        """Where his confidence settles with an average role and average shooting (lowered by bad injuries)."""
        return self.conf_base.get(p.id, self.start.get(p.id, {}).get("confidence", p.s("confidence")))

    def update_confidence(self, p, mpg, shooting):
        """Confidence follows results: shooting well in a big role builds it, missing in a small one drains it."""
        target = self.conf_base_of(p)
        if shooting:
            ts_diff, attempts = shooting
            weight = min(1.0, attempts / CONFIDENCE["full_sample"])
            cap = CONFIDENCE["shooting_cap"]
            target += max(-cap, min(cap, ts_diff * 100 * CONFIDENCE["per_ts_point"])) * weight
        if mpg is not None:
            cap = CONFIDENCE["role_cap"]
            target += max(-cap, min(cap, (mpg - 20) * CONFIDENCE["per_minute"]))
        target = max(DEV["floor"], min(DEV["ceiling"], target))
        pull = 1 - (1 - CONFIDENCE["pull"]) ** self.dt
        p.stats["confidence"] = p.s("confidence") + (target - p.s("confidence")) * pull

    def grow_taller(self, p, age):
        """At 18 and at 19, roll how much he grows that year (realistic: usually millimeters),
        then add it a bit each day. Screens only ever show whole inches."""
        year = int(age)
        if year in GROWTH_AGES and year not in self.growth_rolled.setdefault(p.id, set()):
            self.growth_rolled[p.id].add(year)
            if p.id not in self.late:
                self.late[p.id] = self.rng.random() < LATE_MATURER
            if self.late[p.id]:
                mean, sd = LATE_CM[year]
                cm = max(0.0, self.rng.gauss(mean, sd))
            else:
                cm = self.rng.expovariate(1 / TYPICAL_CM[year])
            left = self.growing.get(p.id, [0.0, 0])[0]
            self.growing[p.id] = [left + cm / 2.54, GROWTH_DAYS]
        plan = self.growing.get(p.id)
        if plan and plan[1] > 0:
            step = plan[0] / plan[1]
            plan[0] -= step
            plan[1] -= 1
            p.height_in += step
            p.wing_in += step * WINGSPAN_PER_INCH
            p.stats["height"] = p.height_in * 4.0
            p.stats["wingspan"] = p.wing_in * 3.0
            p.stats["weight"] = p.stats.get("weight", 0.0) + step * POUNDS_PER_INCH * 0.4

    def height_change(self, p):
        """Full inches grown since the save started. Partial inches don't count until they add up."""
        return int(p.height_in - self.start_height.get(p.id, p.height_in) + 1e-9)

    def shown_height(self, p):
        """Height for the screens: sheet height plus full inches grown."""
        return round(self.start_height.get(p.id, p.height_in)) + self.height_change(p)

    def shown_wingspan(self, p):
        """Wingspan for the screens: sheet wingspan plus full inches grown."""
        start = self.start_height.get(p.id, p.height_in)
        grown_wing = (p.height_in - start) * WINGSPAN_PER_INCH
        return round(p.wing_in - grown_wing) + int(grown_wing + 1e-9)

    def new_season(self, players):
        """His league's season starts: the +/- on his ratings start over from here."""
        marks = self.__dict__.setdefault("season_start", {})
        for p in players:
            marks[p.id] = {k: p.s(k) for k in self.start.get(p.id) or
                           PHYSICAL + list(SHOOTING) + list(PASSING) + list(MENTALS) + list(DEFENSE) + list(OTHER) + ["confidence"]}

    def change(self, p, stat):
        """How much a rating has moved this season (since his league's opening night, or since the save started)."""
        base = self.__dict__.get("season_start", {}).get(p.id) or self.start.get(p.id, {})
        return p.s(stat) - base.get(stat, p.s(stat))
