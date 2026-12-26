"""
The draft: each year's class of prospects, what scouts say about them, and (later) the lottery and the
picks. For now prospects are generated; when the college game exists, they'll come from there instead
and the rest of this stays the same.

A prospect is a full player (40 ratings, mentals, body) that nobody can see. What you see is what scouts
see: a projection range ("Top 5"), a scouting report in scout language and his college/pro stats. Scouts
read physical tools and current skill well, mentals (work ethic, focus) only a little, and they partly
fall for big stats from older players against weak competition. Work ethic is the biggest thing in how
much a player grows (development.MENTALITY), so the guys scouts miss on it are the steals and the busts.

Every class is different: its overall strength and how many top guys it has are rolled each year.
"""

import csv
import datetime
import os
import math
import re
import random

import game_sim as sim

SHEET_PLAYERS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "players.csv")
import development as D
import value as V

DRAFT = dict(
    day="Jun 23",            # round 1 (2027: a Wednesday); round 2 is the next night
    class_size=75,
    # Day-one overall by consensus rank. Every rank has odds for every overall: a typical value (now_floor +
    # now_top * exp(-(rank-1) / now_spread): #1 about 86, #10 80, #20 76, #30 74, second round 72), then a tail
    # each way. Above it: chance of at least d points better = 0.5 * exp(-(d / up_scale) ** up_shape), so each
    # extra point is rarer than the last (a #1 is 90+ about 3% of the time, 95+ about 1 in 700,000). Lower
    # picks get a wider tail (up_scale grows toward up_scale_low), so second-round steals happen (a 45th-ranked
    # guy is 80+ about 2% of the time). Below it: chance of at least d points worse = 0.5 * exp(-d / down_scale).
    # Rank is where the scouts have him, so the draw is the scouts' miss: a 74 at #4, an 80 at #44.
    now_floor=71.0, now_top=15.0, now_spread=18.0,
    up_scale=1.95, up_scale_low=3.7, up_scale_spread=15.0, up_shape=1.73,
    down_scale=2.5,
    # Draft-night age by rank: normal around age_mid (younger toward #1), sd age_sd, kept to 18-25.
    # #1: about 18.9, under 20 about 90% of the time, 23+ about 1 in 6 million. #30: 21.4. #60: 22.1.
    age_top=18.9, age_rise=3.4, age_spread=22.0, age_sd_top=0.8, age_sd_rise=0.7, age_min=18.0, age_max=25.0,
    # expected overall gained per year until 26 at average work ethic. Better prospects grow faster (the
    # development model does this: a #1 pick gains about 10, a second-rounder 3 or 4)
    growth_base=0.4, growth_slope=0.055, growth_max=1.8,
    peak_age=26.0,
    ethic_sd=5.5,            # prospects' work ethic spread (the league's is about 5.5 around 78)
)

SKILLS = ["threeShooting", "midrangeShooting", "closeShooting", "layup", "postUpFinesse", "postUpPower",
          "shootingOffDribble", "dunkAbility", "freeThrow", "ballHandling", "courtVision", "passAbility",
          "onBallDefense", "offBallDefense", "stealAbility", "blockAbility", "defensePositioning",
          "basketballIQ", "offBallOffense", "reboundIQ", "screenSetting", "foulDrawing"]
ETHIC = ["dedication", "focus", "passion", "confidence"]

# ---------------------------------------------------------------------------
# Players from outside leagues (college: leagueType "college"; overseas pro leagues: any other type that isn't
# "top" or "feeder") join each year's class. Who's eligible (the top league's row on the leagues tab):
#   draftMinAge      19 by Dec 31 of the draft year
#   collegeYears     4: a college player's last year (he's in the draft whether he wants it or not, undrafted =
#                    free agent)
#   autoEligibleAge  22 by Dec 31: an overseas pro is in automatically (undrafted = stays with his club)
#   earlyEntryDay    Apr 26: everyone else decides then
# The scouts put everyone on one board by player value: his upside (where his ratings, age and work ethic say he's
# headed, the same read scouts give the generated class) on the generated class's scale, plus a little miss.
# Where he's projected: his spot on the board (everyone in the class ranked by value), and the band around it
# from the gaps (a clear #1 is "#1 pick"; three guys close together are all "Top 3"). Declaring (each outside
# league's row: declareBar, declareSpread): chance he goes = 1 / (1 + e^((rank - bar) / spread)). Bar 30,
# spread 6: a top-15 guy almost always goes, #30 is a coin flip, #45 about 1 in 13.
OUTSIDE = dict(min_age=19, college_years=4, auto_age=22, entry_day="Apr 26",
               declare_bar=30.0, declare_spread=6.0, scout_sd=1.5)


def _league_row(lid):
    import league_rules
    return league_rules._leagues().get(lid, {})


def outside_kind(lid):
    """'college', 'pro' or None (the top league, its feeders, or no league)."""
    if lid is None:
        return None
    t = (_league_row(lid).get("leagueType") or "").strip().lower()
    if t in ("top", "feeder"):
        return None
    return "college" if t == "college" else "pro"


def _age_on(p, day):
    try:
        b = datetime.date(int(p.info["birthYear"]), int(p.info.get("birthMonth") or 6), int(p.info.get("birthDay") or 15))
    except (KeyError, ValueError):
        return None
    return (day - b).days / 365.25


def committed_recruits(g, year):
    """Recruits who've signed with a school and play there the season before the `year` draft (their class joins
    Aug 1): on the board as soon as the class's mocks start, not only once they get to campus."""
    out = []
    for cls_year, cl in (g.__dict__.get("recruit_classes") or {}).items():
        if cls_year > year - 1:
            continue                      # a later class: his draft is the one after
        out += [p for p in cl if p.__dict__.get("commit") is not None and p not in g.league.players]
    return out


def _school(p):
    """His team, or the school he's signed with if he hasn't got there yet."""
    if p.team is not None and p.team != -1:
        return p.team
    return p.__dict__.get("commit", p.team)


def outside_status(p, year):
    """Is he in the `year` draft: 'final' (college, last year: he's in), 'auto' (overseas, old enough: he's in),
    'early' (can declare), or None."""
    lid = sim.team_league(_school(p))
    kind = outside_kind(lid)
    if not kind or p.info.get("rightsTeam") or p.info.get("retired"):
        return None
    age = _age_on(p, datetime.date(year, 12, 31))
    if age is None or age < OUTSIDE["min_age"]:
        return None
    if kind == "college":
        done = sim.exp_map(p.info.get("experience")).get(lid, 0)
        return "final" if done + 1 >= OUTSIDE["college_years"] else "early"
    return "auto" if age >= OUTSIDE["auto_age"] else "early"


def finish_college_year(p):
    """A college player leaving after the season (drafted, or out of eligibility) gets credit for it now: the
    July 1 count only sees who's still on a college roster."""
    lid = sim.team_league(p.team)
    if outside_kind(lid) == "college":
        years = sim.exp_map(p.info.get("experience"))
        years[lid] = years.get(lid, 0) + 1
        p.info["experience"] = sim.exp_text(years)


def entry_day(year):
    m, d = datetime.datetime.strptime(OUTSIDE["entry_day"], "%b %d").month, datetime.datetime.strptime(OUTSIDE["entry_day"], "%b %d").day
    return datetime.date(year, m, d)


def declare_chance(p):
    row = _league_row(sim.team_league(p.team))
    num = lambda k, d: float(row.get(k)) if (row.get(k) or "").strip() else d
    bar, spread = num("declareBar", OUTSIDE["declare_bar"]), num("declareSpread", OUTSIDE["declare_spread"])
    chance = 1 / (1 + math.exp((p.rank - bar) / max(0.1, spread)))
    # NIL: the money he'd keep by staying vs his first rookie-scale year at his projected pick (leagues tab nilStay)
    nil = nil_now(p)
    stay = num("nilStay", 0.0)
    if nil and stay:
        import contracts as C
        rookie = rookie_salaries(min(max(1, p.rank), 30), C.FIRST_SEASON)[0]
        chance = chance / (chance + (1 - chance) * (1 + stay * nil / rookie))
    return chance


def nil_now(p):
    """His NIL money this season (contractType nil: year1 on the players tab), 0 otherwise."""
    if (p.info.get("contractType") or "").strip() != "nil":
        return 0.0
    try:
        return float(str(p.info.get("year1") or 0).replace(",", ""))
    except ValueError:
        return 0.0


def outside_scout(p):
    """The scouts' read on a real prospect, on the same scale as consensus(): how good he is now plus the growth
    expected at his age (not value.upside, which bunches every young top prospect together near 97)."""
    return p.overall + expected_growth(p.overall + 6, p.age_at_draft)


def add_outside(g, prospects, year, rng):
    """Put every eligible outside player on the class's board (once). Returns the ones added."""
    for q in prospects:          # a class built early (mocks) saw last year's experience: a junior then is a senior now
        if getattr(q, "outside", None) and q in g.league.players:
            now = outside_status(q, year)
            if now:
                q.outside = now
    have = {q.id for q in prospects}
    gen = [q for q in prospects if not getattr(q, "outside", None)]
    offset = (sum(q.scout - outside_scout(q) for q in gen) / len(gen)) if gen else 0.0
    dday = draft_day(year)
    added = []
    for p in list(g.league.players) + committed_recruits(g, year):
        if p.id in have:
            continue
        status = outside_status(p, year)
        if not status:
            continue
        p.outside = status
        p.age_at_draft = _age_on(p, dday)
        p.draft_year = year
        p.college = season_line(g, p)          # his real games, not made up
        p.grade = upside(p)
        p.scout = outside_scout(p) + offset + rng.gauss(0, OUTSIDE["scout_sd"])
        p.red_flag, p.flag_kind = 0.0, None
        prospects.append(p)
        added.append(p)
    if added:
        rank_class(prospects)
        sticks = position_sticks(g.league)
        for p in prospects:
            p.report = scouting_report(p, prospects, sticks)
            p.take = scout_take(p)
        for p in added:
            p.comps = comparisons(p, g.league)
    return added


# Projection bands: label -> worst pick in the band
BANDS = [("#1 pick", 1), ("Top 2", 2), ("Top 3", 3), ("Top 5", 5), ("Top 10", 10), ("Lottery", 14),
         ("Top 20", 20), ("First round", 30), ("Early second", 45), ("Late second", 60), ("Undrafted", 999)]


def draft_day(year):
    """Draft night in June of `year` (leagues tab draftDay, kept on the same weekday every year)."""
    import league_rules
    return league_rules.same_weekday(league_rules._md(DRAFT["day"]) or (6, 24), year - 1)


# ---------------------------------------------------------------------------
# Making a class
# ---------------------------------------------------------------------------
# Countries that share one name pool (North American names look alike), and how much more likely a nations tab
# name is than a name taken from the league's real players (so generated players aren't all real players' names).
NAME_GROUPS = [("USA", "Canada")]
NATIONS_NAME_WEIGHT = 2


def _plain_last(last):
    return " ".join(w for w in last.split() if w.rstrip(".") not in ("Jr", "Sr", "II", "III", "IV"))


def name_pools(players):
    """{nationality: (first names, last names)}: a country's real players' names plus its nations tab names (firstNames /
    lastNames, ";" between names), the nations tab ones NATIONS_NAME_WEIGHT times as likely. Countries in NAME_GROUPS
    share one pool. A country with fewer than 5 names in all uses the whole pool."""
    group_of = {n: grp for grp in NAME_GROUPS for n in grp}
    key = lambda nat: group_of.get(nat, (nat,))[0]
    firsts, lasts = {}, {}
    for p in players:
        last = _plain_last(p.last)
        if not p.first or not last:
            continue
        k = key(p.info.get("nationality") or "USA")
        firsts.setdefault(k, []).append(p.first)
        lasts.setdefault(k, []).append(last)
    import csv as _c, os as _o
    path = _o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "data", "nations.csv")
    if _o.path.exists(path):
        for r in _c.DictReader(open(path, newline="", encoding="utf-8")):
            k = key((r.get("nation") or "").strip())
            fs = [x.strip() for x in (r.get("firstNames") or "").split(";") if x.strip()]
            ls = [x.strip() for x in (r.get("lastNames") or "").split(";") if x.strip()]
            firsts.setdefault(k, []).extend(fs * NATIONS_NAME_WEIGHT)
            lasts.setdefault(k, []).extend(ls * NATIONS_NAME_WEIGHT)
    every = ([f for v in firsts.values() for f in v], [l for v in lasts.values() for l in v])
    pools = {"_all": every}
    for k in firsts:
        enough = len(set(firsts[k])) >= 5 and len(set(lasts.get(k, []))) >= 5
        pools[k] = (firsts[k], lasts[k]) if enough else every
    for grp in NAME_GROUPS:              # every member of a group points at the shared pool
        for n in grp[1:]:
            if grp[0] in pools:
                pools[n] = pools[grp[0]]
    return pools


def name_key(first, last):
    return f"{first} {_plain_last(last)}".lower()


def taken_names(g):
    """Every name in use: the league's players (free agents too), draft classes not picked yet, retired players
    and coaches. A new name can't match any of them."""
    out = {name_key(p.first, p.last) for p in g.league.players if p.first}
    for cls in (getattr(g, "draft_classes", None) or {}).values():
        out |= {name_key(p.first, p.last) for p in cls if p.first}
    for r in getattr(g, "retired", None) or []:
        nm = (r.get("name") or "").split(" ", 1) if isinstance(r, dict) else []
        if len(nm) == 2:
            out.add(name_key(*nm))
    staff = [c for key in ("assistants", "front_office", "medical") for cs in g.league.__dict__.get(key, {}).values() for c in cs]
    for c in list(g.league.coaches.values()) + staff + list(((g.__dict__.get("_coaching") or {}).get("pool")) or []):
        nm = (getattr(c, "name", "") or "").split(" ", 1)
        if len(nm) == 2:
            out.add(name_key(*nm))
    return out


def unique_name(rng, firsts, lasts, taken):
    """A first + last combination nobody has. Adds it to taken."""
    for _ in range(400):
        first, last = rng.choice(firsts), rng.choice(lasts)
        if name_key(first, last) not in taken and first != last:
            break
    taken.add(name_key(first, last))
    return first, last


def pick_weighted(rng, table):
    r = rng.random() * sum(table.values())
    for k, w in table.items():
        r -= w
        if r <= 0:
            return k
    return k


def typical_now(rank):
    """The typical day-one overall for a prospect the scouts have at this rank."""
    D_ = DRAFT
    return D_["now_floor"] + D_["now_top"] * math.exp(-(rank - 1) / D_["now_spread"])


def roll_now(rng, rank):
    """His day-one overall: the rank's typical value plus a tail draw (see DRAFT)."""
    D_ = DRAFT
    u = rng.random()
    if u < 0.5:
        return typical_now(rank) + D_["down_scale"] * math.log(max(2 * u, 1e-300))
    scale = D_["up_scale"] + (D_["up_scale_low"] - D_["up_scale"]) * (1 - math.exp(-(rank - 1) / D_["up_scale_spread"]))
    return typical_now(rank) + scale * math.log(0.5 / max(1 - u, 1e-300)) ** (1 / D_["up_shape"])


def roll_age(rng, rank):
    """His age on draft night: younger the higher he's ranked (see DRAFT)."""
    D_ = DRAFT
    f = 1 - math.exp(-(rank - 1) / D_["age_spread"])
    mid, sd = D_["age_top"] + D_["age_rise"] * f, D_["age_sd_top"] + D_["age_sd_rise"] * f
    for _ in range(1000):
        a = rng.gauss(mid, sd)
        if D_["age_min"] <= a <= D_["age_max"]:
            return a
    return min(D_["age_max"], max(D_["age_min"], mid))


def consensus(rank):
    """What the scouts think a prospect at this rank becomes (rating points, like a projected peak). Falls
    with rank, so the consensus board is the rank order."""
    D_ = DRAFT
    now = typical_now(rank)
    f = 1 - math.exp(-(rank - 1) / D_["age_spread"])
    return now + expected_growth(now + 6, D_["age_top"] + D_["age_rise"] * f) - rank * 1e-3


def player_context(g):
    """What building a new player needs from the league: name pools by nation, names already taken, how common
    each nation is, the body and position models, the sheet's columns."""
    league = g.league
    nations = {}
    for p in league.players:
        n = p.info.get("nationality") or "USA"
        nations[n] = nations.get(n, 0) + 1
    return dict(pools=name_pools(league.players), taken=taken_names(g), nations=nations, model=body_model(league),
                pm=position_model(league), columns=list(league.players[0].info.keys()))


def taken_ids(g):
    """Every player id in use: the league, every draft class and every recruit class (recruits aren't in the league
    until they get to campus, so they have to be counted too)."""
    ids = {p.id for p in g.league.players}
    ids |= {p.id for c in getattr(g, "draft_classes", {}).values() for p in c}
    ids |= {p.id for c in (g.__dict__.get("recruit_classes") or {}).values() for p in c}
    ids |= {q.id for club in (getattr(g.league, "extra_rosters", None) or {}).values() for q in club}
    return ids


def next_free_id(g):
    """A starting point for a batch of new ids: one past the highest in use below the placeholders."""
    return max(i for i in taken_ids(g) if i < 9_000_000) + 1


def new_player(g, rng, ctx, now, age, pid, born_by, contract="draftProspect", team=-1, fame=None, nation=None):
    """A brand new player (draft prospect, G League player...): a name from his nation's pool, a body for his age,
    work ethic of his own, positions from his body and game, and skills fitted to `now` (his overall). He's
    `age` on the day `born_by`."""
    taken = ctx.setdefault("taken_ids", taken_ids(g))      # every new player gets an id nobody has: +1 until it's free
    while pid in taken:
        pid += 1
    taken.add(pid)
    nat = nation or pick_weighted(rng, ctx["nations"])
    firsts, lasts = ctx["pools"].get(nat, ctx["pools"]["_all"])
    first, last = unique_name(rng, firsts, lasts, ctx["taken"])
    born = born_by - datetime.timedelta(days=int(age * 365.25))
    row = dict.fromkeys(ctx["columns"], "")
    row.update(firstName=first, lastName=last, playerID=str(pid), teamID=str(team), nationality=nat,
               birthYear=str(born.year), birthMonth=str(born.month), birthDay=str(born.day),
               number="", preferredNumber=str(rng.choice([0, 1, 2, 3, 4, 5, 7, 8, 10, 11, 12, 13, 14, 15, 20, 21, 22, 23, 24, 25, 30, 33, 34, 35]) if rng.random() < 0.6 else ""),
               experience="", injured="healthy", injuredDays="", contractType=contract,
               optionType="", optionYears="", guaranteed="", signedDate="", waivedBy="", deadMoney="",
               extensionDate="", extensionType="")
    for k in range(1, 7):
        row[f"year{k}"] = ""
    body = make_body(rng, ctx["model"], age)
    for k in ETHIC:
        body.pop(k, None)
    row.update({k: str(v) for k, v in body.items()})
    # mentals: work ethic is his own, nothing to do with how good he is now
    for k in ETHIC:
        row[k] = str(int(max(45, min(99, rng.gauss(78, DRAFT["ethic_sd"] * 1.2)))))
    row["fame"] = str(int(max(20, min(80, (fame if fame is not None else 30) + rng.gauss(0, 6)))))
    row["injuryResistance"] = str(roll_injury_resistance(rng))
    row.update({k: str(v) for k, v in comfort(row, ctx["pm"]).items()})
    import gm_faces                         # (imported here: at the top it would be a circular import)
    row.update(gm_faces.random_look(pid))           # a made-up player gets a random face
    p = sim.Player(row)
    fit_overall(g.league, p, now)
    p.age_at_draft = age
    return p


_IR_POOL = None


def roll_injury_resistance(rng):
    """Pure luck, shaped like the real league: a random real player's injuryResistance (players tab) plus a few
    points either way, never under INJURY_FLOOR. Most come out 60-80, a few are glass, Embiid-level is rare."""
    global _IR_POOL
    if _IR_POOL is None:
        import csv, os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "players.csv")
        with open(path, newline="", encoding="utf-8") as f:
            _IR_POOL = [float(r["injuryResistance"]) for r in csv.DictReader(f) if (r.get("injuryResistance") or "").strip()]
    base = rng.choice(_IR_POOL) if _IR_POOL else 74.0
    return int(round(max(INJURY_FLOOR, min(100.0, base + rng.gauss(0, 4)))))


INJURY_FLOOR = 20


def make_class(g, year, seed=None):
    """Generate the class for the June `year` draft. Returns a list of Player objects (not on any team)."""
    rng = random.Random(seed if seed is not None else year * 7919)
    league = g.league
    ctx = player_context(g)
    next_id = next_free_id(g)
    out = []
    for i in range(DRAFT["class_size"]):
        rank = i + 1
        now = roll_now(rng, rank)
        age = roll_age(rng, rank)
        p = new_player(g, rng, ctx, now, age, next_id + i, draft_day(year),
                       fame=30 + (consensus(rank) - 72) * 1.8)
        peak = p.overall
        for _ in range(4):
            peak = p.overall + expected_growth(peak, age)
        p.grade = peak                  # hidden: where he's headed at average work ethic
        p.draft_year = year
        p.rank_drawn = rank
        out.append(p)
    for p in out:
        p.college = college_line(p, rng)
        p.scout = consensus(p.rank_drawn)
    rank_class(out)
    league._comp_shapes = None      # fresh league shapes for this class's comps
    for p in out:
        p.red_flag, p.flag_kind = 0.0, None
        if rng.random() < PICKING["red_flag"]:
            p.red_flag = rng.uniform(*PICKING["red_flag_cost"])
            if rng.random() < PICKING["red_flag_shown"]:
                p.flag_kind = rng.choice(["Medical concerns", "Interview red flags"])
    sticks = position_sticks(league)
    for p in out:
        p.report = scouting_report(p, out, sticks)
        p.take = scout_take(p)
        p.comps = comparisons(p, league)
    return out


# ---------------------------------------------------------------------------
# Building a body, then the game that goes with it
# ---------------------------------------------------------------------------
GEN = dict(
    # height: 6'5-6'7 most common, every inch past that rarer by these steps (and faster past the breaks)
    tall_step=0.84, tall_break=84, tall_far=0.42,       # above 6'7; past 7'0 each inch is less than half as likely
    short_step=0.65, short_break=72, short_far=0.5,    # below 6'5; under 6'0 each inch halves
    # wingspan minus height (inches), how common each is: the 2013-2026 draft combines (909 prospects, measured
    # barefoot, rounded to the inch). +4 most common, +6/+7 common, +10 or more about 1 in 100 (Mo Bamba +10.75 the most)
    reach_table={-2: 0.1, -1: 0.7, 0: 1.2, 1: 4.7, 2: 6.7, 3: 12.8, 4: 19.4, 5: 16.1, 6: 16.8, 7: 11.1, 8: 6.6,
                 9: 3.0, 10: 0.7, 11: 0.2, 12: 0.05},
    weight_off=-8,           # prospects are a bit lighter than the league at the same height
    group=0.85,              # how much a rating follows its skill family (shooters shoot everything)...
    own=0.5,                 # ...and how much it does its own thing
    # a tall guy's handle, pull-up and passing fall off with every inch over average height, but this much less steeply
    # than the sheet's line: a 6'10" who can put it on the floor and shoot off the dribble is still rare, just
    # not a 1 in 1,000 (KD, Giannis, Wemby). Guards aren't touched.
    tall_soften={"ballHandling": 0.4, "shootingOffDribble": 0.4, "passAbility": 0.4, "courtVision": 0.4},
    # points per inch of height for these, in place of the sheet's line (same average player): shorter guys jump
    # higher (combine verticals: guards high 30s, centers low 30s), even if the sheet's ratings come out flat
    height_slope={"verticalJump": -1.0},
)

# Ratings that come from height and skill families. Each family is one roll per player, so a shooter
# is usually good at every kind of shot. (family, weight) pairs.
FAMILIES = {
    "threeShooting": [("shoot", 1)], "midrangeShooting": [("shoot", 1)], "freeThrow": [("shoot", 1)],
    "offBallOffense": [("shoot", 0.7), ("iq", 0.7)],
    "shootingOffDribble": [("shoot", 0.7), ("handle", 0.7)],
    "ballHandling": [("handle", 1)], "shiftiness": [("handle", 0.8), ("athlete", 0.4)],
    "courtVision": [("pass", 1)], "passAbility": [("pass", 1)], "basketballIQ": [("iq", 0.8), ("pass", 0.5)],
    "closeShooting": [("finish", 1)], "layup": [("finish", 1)], "foulDrawing": [("finish", 0.8), ("handle", 0.4)],
    "postUpFinesse": [("post", 1)], "postUpPower": [("post", 0.8), ("power", 0.6)],
    "onBallDefense": [("perimD", 1)], "offBallDefense": [("perimD", 0.8), ("iq", 0.4)],
    "stealAbility": [("perimD", 1)], "defensePositioning": [("perimD", 0.7), ("iq", 0.6)],
    "blockAbility": [("rim", 1), ("athlete", 0.3)],
    "reboundIQ": [("boards", 1)], "reboundHustle": [("boards", 0.8), ("motor", 0.5)],
    "screenSetting": [("boards", 0.6), ("power", 0.7)],
    "speed": [("athlete", 1)], "acceleration": [("athlete", 1)], "verticalJump": [("athlete", 0.9), ("bounce", 0.5)],
    "dunkAbility": [("athlete", 0.6), ("bounce", 0.8)], "stamina": [("athlete", 0.6), ("motor", 0.6)],
    "strength": [("power", 1)],
    "hustle": [("motor", 1)], "aggressiveness": [("own", 1)], "leadership": [("own", 1)],
    "teamWork": [("own", 1)], "playDiscipline": [("iq", 0.6)],
}


def body_model(league):
    """From the league's players: for each rating, what's typical at each height (a straight line) and
    how far players spread from it. Weight the same way. Cached; it follows the sheet."""
    if getattr(league, "_body_model", None):
        return league._body_model
    ps = [p for p in league.players if p.height_in]
    hs = [p.height_in for p in ps]
    mh = sum(hs) / len(hs)
    vh = sum((h - mh) ** 2 for h in hs)

    def line(vals):
        m = sum(vals) / len(vals)
        b = sum((h - mh) * (v - m) for h, v in zip(hs, vals)) / vh
        a = m - b * mh
        sd = (sum((v - a - b * h) ** 2 for h, v in zip(hs, vals)) / len(vals)) ** 0.5
        return a, b, sd
    model = {k: line([p.s(k) for p in ps]) for k in FAMILIES}
    model["weight"] = line([float(p.info["weight"]) for p in ps])
    model["mean_height"] = mh
    league._body_model = model
    return model


def height_odds(h):
    G = GEN
    if 77 <= h <= 79:
        return 1.0
    if h > 79:
        near = min(h, G["tall_break"]) - 79
        return G["tall_step"] ** near * G["tall_far"] ** max(0, h - G["tall_break"])
    near = 77 - max(h, G["short_break"])
    return G["short_step"] ** near * G["short_far"] ** max(0, G["short_break"] - h)


def reach_odds(d):
    return GEN["reach_table"].get(d, 0.0)


def _two_sided_exp(rng):
    """A random number with spread 1 whose odds fall off exponentially (rare guys are rarer than common
    ones by the same factor every step)."""
    return rng.expovariate(math.sqrt(2)) * (1 if rng.random() < 0.5 else -1)


def make_body(rng, model, age=22.0):
    """Height, then wingspan, then weight, then every rating from what's typical at that height."""
    G = GEN
    h = pick_weighted(rng, {x: height_odds(x) for x in range(62, 98)})
    reach = pick_weighted(rng, {d: reach_odds(d) for d in range(-5, 14)})
    a, b, sd = model["weight"]
    heavy = rng.gauss(0, sd)
    weight = a + b * h + heavy + G["weight_off"]
    fam = {}
    out = {"height": f"{sim.feet_text(h)}", "wingspan": sim.feet_text(h + reach),
           "weight": str(int(round(weight)))}
    for k, parts in FAMILIES.items():
        a, b, sd = model[k]
        mix = sum(w * fam.setdefault(f, _two_sided_exp(rng)) for f, w in parts)
        mix /= math.sqrt(sum(w * w for _, w in parts))
        v = a + b * h + sd * (G["group"] * mix + G["own"] * rng.gauss(0, 1))
        if k in G["height_slope"]:
            v += (G["height_slope"][k] - b) * (h - model["mean_height"])
        if k in G["tall_soften"] and h > model["mean_height"]:
            v -= b * G["tall_soften"][k] * (h - model["mean_height"])      # b is negative: gives some back
        # long arms help on defense and the glass; extra weight is strength and costs a little speed
        if k in ("blockAbility", "stealAbility", "reboundIQ", "onBallDefense"):
            v += (reach - 3.5) * (1.5 if k != "onBallDefense" else 0.8)
        if k == "strength":
            v += heavy * 0.35 - 2.5 * max(0.0, 22 - age)      # teenagers haven't filled out yet
        if k in ("speed", "acceleration"):
            v -= heavy * 0.1
        out[k] = int(round(max(10, min(99, v))))
    return out


# Positions, from the sheet. Two questions:
#   1. How big a player is he? A spot number from PG (1) to C (5): height first, then his big-man skills
#      (rebounding, blocks, screens, post, strength) against his guard skills (passing, handle, shooting off
#      the dribble, quickness), both against his own overall level, so a star isn't pushed anywhere just for
#      being good at everything. Fit to the sheet's players, then stretched a little (a fit pulls everyone
#      toward the middle). Comfort fades with distance from that spot.
#   2. Can he run the point anyway? A big ball handler and passer for his own skill level (Luka, Cade, Black)
#      can play PG even with wing size. Height takes it away again past 6'8" (Jokic passes, he's still a C).
POINT_VS = ("three", "midrange", "offDribble", "finishing", "dunk", "post", "freeThrow", "offBallO", "foulDraw")   # his scoring
POSITION = dict(
    stretch=1.2,         # spot number pulled out from the middle by this much
    width=0.5,           # full comfort within this many spots of his number...
    reach_from=3.0,      # inches of wingspan over his height before it helps him play up (bigger spots only)
    reach_per_inch=0.08,  # extra spots of range upward per inch past that
    reach_strength=0.005,   # extra spots upward per point of strength over 70
    body_push=0.25,      # rebounding and strength-or-bounce (averaged, in standard deviations over average): this many
                         # spots toward the frontcourt per sd (Bridges, Kuminga)
    falloff=70,          # ...then this much comfort lost per spot past it
    anchor_from=75,      # C: blocks, screens and rebounding averaged under this...
    anchor_slope=3,      # ...cost this much C comfort per point
    thin_from=230,       # C: under this many pounds...
    thin_per_lb=1.0,     # ...this much C comfort lost per pound
    point_mix={"handle": 2, "passing": 1, "IQ": 1},   # PG path: these, weighted, against his average skill
    point_vs=POINT_VS,   # PG path: playmaking against his own scoring
    elite_from=90,       # handle, passing and IQ averaged this high: a PG (100) however well he scores...
    elite_slope=10,      # ...this much PG comfort per point under it
    elite_max=115,
    elite_height=79,     # inches; past 6'7" an elite playmaker fades fast as a PG (Luka still is, Tatum and Jokic aren't)
    elite_tall=35,       # PG comfort lost per inch past it
    point_long=4,        # PG comfort lost per inch of wingspan over reach_from, only for score-first guards
                         # (playmaking under point_edge): Mitchell is a 2, Dejounte Murray and Ja stay 1s
    point_small=74,      # inches: up to 6'2" a guard can be a PG from size alone; taller, only through the PG path
    point_edge=9.5,       # PG path: point_mix this far over his average skill = full comfort
    point_slope=8,       # comfort per point of that
    point_height=80,     # inches; past it...
    point_tall=10,       # ...this much PG comfort lost per inch
)
GUARD_FAMILIES = ("passing", "handle", "offDribble", "quickness")
BIG_FAMILIES = ("rebounding", "blocks", "screens", "post", "strength")
SCORE_FAMILIES = ("three", "offDribble", "midrange")
POS_FAMILIES = {
    "passing": ["courtVision", "passAbility"], "handle": ["ballHandling", "shiftiness"], "three": ["threeShooting"],
    "midrange": ["midrangeShooting"], "offDribble": ["shootingOffDribble"], "finishing": ["layup", "closeShooting"],
    "dunk": ["dunkAbility"], "post": ["postUpFinesse", "postUpPower"], "freeThrow": ["freeThrow"],
    "onBallD": ["onBallDefense"], "offBallD": ["offBallDefense", "defensePositioning"], "steals": ["stealAbility"],
    "blocks": ["blockAbility"], "rebounding": ["reboundIQ", "reboundHustle"], "quickness": ["speed", "acceleration"],
    "vertical": ["verticalJump"], "strength": ["strength"], "IQ": ["basketballIQ"], "offBallO": ["offBallOffense"],
    "screens": ["screenSetting"], "foulDraw": ["foulDrawing"],
}


def _solve(rows, ys):
    """Least squares (small, no numpy): coefficients b with rows . b ~ ys."""
    n = len(rows[0])
    a = [[sum(r[i] * r[j] for r in rows) for j in range(n)] + [sum(r[i] * y for r, y in zip(rows, ys))] for i in range(n)]
    for c in range(n):
        piv = max(range(c, n), key=lambda i: abs(a[i][c]))
        a[c], a[piv] = a[piv], a[c]
        for i in range(n):
            if i != c and a[c][c]:
                f = a[i][c] / a[c][c]
                a[i] = [x - f * y for x, y in zip(a[i], a[c])]
    return [a[i][n] / a[i][i] if a[i][i] else 0.0 for i in range(n)]


def _features(row):
    """Raw values for each position family plus wingspan gap and weight."""
    f = {k: sum(float(row[c]) for c in cols) / len(cols) for k, cols in POS_FAMILIES.items()}
    h = sim.inches(row["height"])
    f["wingspan"] = sim.wingspan_in(row) - h
    f["weight"] = float(row["weight"])
    return h, f


def _spot_features(pm, h, f):
    z = {k: (f[k] - m) / sd for k, (m, sd) in pm["norm"].items()}
    own = sum(z[k] for k in GUARD_FAMILIES + BIG_FAMILIES + SCORE_FAMILIES) / (
        len(GUARD_FAMILIES) + len(BIG_FAMILIES) + len(SCORE_FAMILIES))
    big = sum(z[k] for k in BIG_FAMILIES) / len(BIG_FAMILIES) - own
    guard = sum(z[k] for k in GUARD_FAMILIES) / len(GUARD_FAMILIES) - own
    return [1.0, (h - pm["hm"]) / pm["hsd"], big, guard, z["weight"]]


def position_model(league):
    """Fit, once, from the sheet: the spot number (1 PG .. 5 C) from height and skills. Always the sheet's own
    players tab (data/players.csv): in a game, positions are recalculated, so they can't teach the formula."""
    if getattr(league, "_pos_model", None):
        return league._pos_model
    data = []
    with open(SHEET_PLAYERS, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            try:
                y = [float(row[sl]) for sl in sim.SLOTS]
                if max(y) > 0:
                    data.append((_features(row), y))
            except (KeyError, ValueError, TypeError):
                pass
    hs = [h for (h, _), _ in data]
    hm = sum(hs) / len(hs)
    hsd = (sum((h - hm) ** 2 for h in hs) / len(hs)) ** 0.5
    norm = {}
    for k in data[0][0][1]:
        vals = [f[k] for (_, f), _ in data]
        m = sum(vals) / len(vals)
        norm[k] = (m, (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5 or 1.0)
    pm = dict(hm=hm, hsd=hsd, norm=norm, shift=0.0)

    def spot(c):            # the sheet's spot number: his comfortable spots, weighted
        w = [max(0, x - 40) ** 2 for x in c]
        return sum((i + 1) * x for i, x in enumerate(w)) / (sum(w) or 1)
    pm["fit"] = _solve([_spot_features(pm, h, f) for (h, f), _ in data], [spot(y) for _, y in data])
    # generated prospects: same average spot as the sheet's players
    rng = random.Random(12345)
    bm = body_model(league)
    sample = [_features(make_body(rng, bm, 20.0)) for _ in range(1500)]
    want = sum(spot_number(pm, h, f) for (h, f), _ in data) / len(data)
    got = sum(spot_number(pm, h, f) for h, f in sample) / len(sample)
    pm["shift"] = want - got
    league._pos_model = pm
    return pm


def spot_number(pm, h, f):
    raw = sum(a * b for a, b in zip(pm["fit"], _spot_features(pm, h, f)))
    z = lambda k: (f[k] - pm["norm"][k][0]) / pm["norm"][k][1]
    body = POSITION["body_push"] * max(0.0, (z("rebounding") + max(z("strength"), z("vertical"))) / 2)
    return 3 + POSITION["stretch"] * (raw - 3) + body + pm.get("shift", 0.0)


def comfort(row, pm):
    """Position comfort from his size and what he can do. His best spot is 100."""
    P = POSITION
    h, f = _features(row)
    n = spot_number(pm, h, f)
    up = P["width"] + P["reach_per_inch"] * max(0.0, f["wingspan"] - P["reach_from"]) \
        + P["reach_strength"] * max(0.0, f["strength"] - 70)        # long arms and strength: plays up, never down
    c = [100 - P["falloff"] * max(0.0, (i + 1 - n) - up if i + 1 > n else (n - i - 1) - P["width"]) for i in range(5)]
    play = sum(P["point_mix"][k] * f[k] for k in P["point_mix"]) / sum(P["point_mix"].values())
    scoring = sum(f[k] for k in P["point_vs"]) / len(P["point_vs"])
    overall = sum(f[k] for k in POS_FAMILIES if k in f) / len(POS_FAMILIES)
    point = play - max(scoring, overall)      # playmaking has to stand out against his scoring AND everything else
    if h > P["point_small"]:      # past guard size, size alone doesn't make a PG: it takes the playmaking below
        c[0] = min(c[0], c[1] - P["falloff"] * 0.5)
    tall = P["point_tall"] * max(0.0, h - P["point_height"])
    standout = 100 + P["point_slope"] * (point - P["point_edge"]) - tall        # playmaking stands out for him
    elite = sum(f[k] for k in ("handle", "passing", "IQ")) / 3                  # or it's just elite (SGA, Luka)
    elite = 100 + P["elite_slope"] * (elite - P["elite_from"]) - P["elite_tall"] * max(0.0, h - P["elite_height"])
    long = P["point_long"] * max(0.0, f["wingspan"] - P["reach_from"]) if point < P["point_edge"] else 0.0
    # long arms on a scorer: more of a 2 (Mitchell). A real playmaker keeps the 1
    c[0] = max(c[0], min(100.0, standout), min(P["elite_max"], elite)) - long   # an elite PG can go past 100:
    anchor = sum(f[k] for k in ("blocks", "screens", "rebounding")) / 3          # what a center does inside
    c[4] -= P["anchor_slope"] * max(0.0, P["anchor_from"] - anchor)                # short of it: less of a 5 (Boozer)
    c[4] -= P["thin_per_lb"] * max(0.0, P["thin_from"] - f["weight"])             # skinny: pushed around at C (Chet)
    top = max(c)                                     # his other spots drop (Luka: a 1 first)
    return {sl: int(round(max(0.0, min(100.0, v + 100 - top)))) for sl, v in zip(sim.SLOTS, c)}


def current_row(p):
    """His sheet row with today's ratings (development moves p.stats, not p.info)."""
    row = dict(p.info)
    for cols in POS_FAMILIES.values():
        for c in cols:
            if c in p.stats:
                row[c] = p.stats[c]
    return row


def refresh_positions(league, players=None):
    """Positions from the formula for everyone (game start, Jan 1 every year, loading a save): players grow
    into new spots as their ratings change. Re-rates them, since role fits read positions."""
    pm = position_model(league)
    if players is None:
        players = list(league.players) + [q for club in (getattr(league, "extra_rosters", None) or {}).values()
                                          for q in club]
    for p in players:
        try:
            c = comfort(current_row(p), pm)
        except (KeyError, ValueError, TypeError):
            continue
        p.comfort.update({k: float(v) for k, v in c.items()})
        for k, v in c.items():
            p.stats[k] = float(v)
            p.info[k] = str(v)
        league.rate_player(p)


def expected_growth(grade, age):
    D_ = DRAFT
    rate = min(D_["growth_max"], max(D_["growth_base"], D_["growth_base"] + D_["growth_slope"] * (grade - 75)))
    return rate * max(0.0, D_["peak_age"] - age)


def fit_overall(league, p, target):
    """Move his skills up or down together until his overall hits the target."""
    for _ in range(10):
        league.rate_player(p)
        diff = target - p.overall
        if abs(diff) < 0.4:
            break
        step = max(-12.0, min(12.0, diff * 1.5))
        for k in SKILLS:
            p.stats[k] = max(25.0, min(99.0, p.stats[k] + step))
            p.info[k] = str(int(round(p.stats[k])))
    league.rate_player(p)


# ---------------------------------------------------------------------------
# What he did last season (college, or a pro league overseas)
# ---------------------------------------------------------------------------
def college_line(p, rng):
    """Per-game stats from his ratings, shaped by where he played and how old he is. Stats lie a little:
    older players against weaker competition put up bigger numbers."""
    intl = (p.info.get("nationality") or "USA") != "USA" and rng.random() < 0.65
    age = p.age_at_draft
    level = "Pro league (overseas)" if intl else "College"
    mins = rng.uniform(18, 26) if intl else rng.uniform(26, 35)
    old = max(0.0, age - 20) * (0 if intl else 1.0)           # seniors beat up on younger players
    s = lambda k: p.s(k)
    shoot = (s("threeShooting") + s("midrangeShooting") + s("layup") + s("closeShooting")) / 4
    create = (s("shootingOffDribble") + s("ballHandling") + s("shiftiness")) / 3
    pts = mins / 32 * (10 + 0.40 * (p.overall - 68) + 0.15 * (create - 60) + 0.10 * (s("aggressiveness") - 70) + 1.4 * old)
    pts = max(3.0, pts + rng.gauss(0, 2.2))
    reb = mins / 32 * (2 + 0.12 * (s("reboundIQ") + s("reboundHustle") - 100) / 2 + 0.55 * (p.height_in - 76) + 0.3 * old)
    ast = mins / 32 * (0.7 + 0.09 * max(0.0, (s("passAbility") + s("courtVision")) / 2 - 45) + 0.03 * max(0.0, create - 60))
    stl = mins / 32 * (0.5 + 0.03 * (s("stealAbility") - 50))
    blk = mins / 32 * (0.2 + 0.035 * (s("blockAbility") - 40) + 0.08 * max(0, p.height_in - 78))
    three = 0.22 + (s("threeShooting") - 50) * 0.0045 + rng.gauss(0, 0.03)
    tpa = max(0.0, (s("threeShooting") - 55) / 9) * mins / 30 + rng.uniform(0, 1.5)
    fg = 0.40 + (shoot - 60) * 0.003 + 0.004 * max(0, p.height_in - 79) + 0.01 * old + rng.gauss(0, 0.025)
    ft = s("freeThrow") / 100 + rng.gauss(0, 0.04)
    gp = rng.randint(24, 36) if not intl else rng.randint(18, 34)
    return dict(level=level, gp=gp, mpg=round(mins, 1), ppg=round(pts, 1), rpg=round(max(0.8, reb), 1),
                apg=round(max(0.3, ast), 1), spg=round(max(0.1, stl), 1), bpg=round(max(0.0, blk), 1),
                fg=round(max(0.33, min(0.66, fg)), 3), three=round(max(0.18, min(0.46, three)), 3) if tpa >= 0.8 else None,
                tpa=round(tpa, 1), ft=round(max(0.45, min(0.95, ft)), 3))


def season_line(g, p, totals_of=None):
    """An outside player's real numbers: his league's games this season (sim'd like any league), or last season's
    if he hasn't played yet this year. Same shape as college_line; gp 0 = no games yet."""
    lid = sim.team_league(_school(p))
    level = "College" if outside_kind(lid) == "college" else "Pro league (overseas)"
    t = None
    try:
        seasons = [g.other_season(lid)] + list(reversed(g.__dict__.get("other_past", {}).get(lid, [])))
    except Exception:
        seasons = []
    for st in seasons:
        if totals_of is not None:
            if id(st) not in totals_of:
                totals_of[id(st)] = (st, g.player_totals(st.get("games", []))[0])
            totals = totals_of[id(st)][1]
        else:
            totals, _ = g.player_totals(st.get("games", []))
        t = totals.get(p.id)
        if t and t["gp"]:
            break
        t = None
    line = dict(level=level, school=sim.TEAM_NAMES.get(_school(p), ""), gp=0, mpg=0.0, ppg=0.0, rpg=0.0, apg=0.0,
                spg=0.0, bpg=0.0, fg=None, three=None, tpa=0.0, ft=None)
    if t:
        n = t["gp"]
        per = lambda v: round(v / n, 1)
        line.update(gp=n, mpg=per(t["sec"] / 60), ppg=per(t["pts"]), rpg=per(t["orb"] + t["drb"]), apg=per(t["ast"]),
                    spg=per(t["stl"]), bpg=per(t["blk"]), tpa=per(t["tpa"]),
                    fg=round(t["fg"] / t["fga"], 3) if t["fga"] else None,
                    three=round(t["tp"] / t["tpa"], 3) if t["tpa"] else None,
                    ft=round(t["ft"] / t["fta"], 3) if t["fta"] else None)
    return line


def refresh_lines(g, prospects):
    """Outside players' stat lines (and the write-ups that quote them) from their real games, once a day."""
    if getattr(g, "_lines_day", None) == g.today:
        return
    g._lines_day = g.today
    totals_of = {}                     # each league season's totals, added up once for everyone
    for p in prospects:
        if getattr(p, "outside", None):
            p.college = season_line(g, p, totals_of)
            p.take = scout_take(p)


# ---------------------------------------------------------------------------
# What scouts think
# ---------------------------------------------------------------------------
def ethic_of(p):
    return D.work_ethic(p)


def upside(p, age=None):
    """How good he can get (value.upside: overall + years to peak x (growth + tools), things you can't teach), on the
    overall scale (same bend near the top as overall itself)."""
    age = p.age_at_draft if age is None else age
    raw = V.upside(p, age)
    if raw > sim.OVERALL_KNEE:      # same bend as overall itself: near the top every point is harder to reach
        room = 100.0 - sim.OVERALL_KNEE
        raw = sim.OVERALL_KNEE + room * (1 - math.exp(-(raw - sim.OVERALL_KNEE) / room))
    return raw


def rank_class(prospects):
    """Consensus rank and projection band for everyone in the class."""
    order = sorted(prospects, key=lambda p: -p.scout)
    for i, p in enumerate(order):
        p.rank = i + 1
    for i, p in enumerate(order):
        # how sure scouts are: young, raw and overseas guys are harder to read; a clear gap to the next guy helps
        unsure = 1.0 + 0.5 * (p.age_at_draft < 20) + 0.4 * ("Pro" in p.college["level"])
        gap_above = order[i - 1].scout - p.scout if i else 99
        gap_below = p.scout - order[i + 1].scout if i + 1 < len(order) else 99
        spread = max(0, round(unsure * (0.6 + 0.12 * p.rank) - min(gap_above, gap_below) * 0.8))
        best = max(1, p.rank - spread)
        worst = p.rank + spread
        if p.rank == 1 and gap_below > 2.0:
            worst = 1
        p.band_range = (best, worst)
        p.band = next((lbl for lbl, last in BANDS if worst <= last), BANDS[-1][0])     # a huge class: way down is undrafted


# Scout tags: (label, test, strength). Each test sees the player and the class averages.
def _avg(p, *ks):
    return sum(p.s(k) for k in ks) / len(ks)


def _big(p):
    return p.comfort["center"] >= 70 or (p.comfort["powerForward"] >= 90 and p.height_in >= 80)


def _guard(p):
    return p.comfort["pointGuard"] >= 70 or p.comfort["shootingGuard"] >= 70


def _pos_height(p):
    """Typical height for his main position."""
    return {"pointGuard": 75, "shootingGuard": 77, "smallForward": 79, "powerForward": 81, "center": 83}[
        max(sim.SLOTS, key=lambda k: p.comfort[k])]


STRENGTHS = [
    ("Explosive athlete", lambda p: _avg(p, "verticalJump", "acceleration", "speed")),
    ("Sharpshooter", lambda p: p.s("threeShooting") + 2),
    ("Shot creator", lambda p: _avg(p, "shootingOffDribble", "ballHandling", "shiftiness")),
    ("Pull-up shooter", lambda p: _avg(p, "shootingOffDribble", "midrangeShooting") - 2),
    ("Natural playmaker", lambda p: _avg(p, "passAbility", "courtVision", "basketballIQ")),
    ("Tight handle", lambda p: p.s("ballHandling")),
    ("Lockdown defender", lambda p: _avg(p, "onBallDefense", "defensePositioning", "stealAbility")),
    ("Switchable defender", lambda p: _avg(p, "onBallDefense", "speed", "offBallDefense") - 6 * abs(p.height_in - 80) / 2),
    ("Disruptive hands", lambda p: p.s("stealAbility") - 2),
    ("Rim protector", lambda p: p.s("blockAbility") + (p.height_in - 80) * 2),
    ("Elite length", lambda p: 70 + (p.wing_in - p.height_in) * 4),
    ("Positional size", lambda p: 70 + (p.height_in - _pos_height(p)) * 5),
    ("Relentless rebounder", lambda p: _avg(p, "reboundIQ", "reboundHustle") + (p.height_in - 79)),
    ("Stretch big", lambda p: p.s("threeShooting") + (8 if _big(p) else -40)),
    ("Lob threat", lambda p: _avg(p, "verticalJump", "dunkAbility") + (6 if _big(p) else -40)),
    ("High motor", lambda p: p.s("hustle")),
    ("High basketball IQ", lambda p: p.s("basketballIQ")),
    ("Above-the-rim finisher", lambda p: _avg(p, "dunkAbility", "verticalJump", "layup")),
    ("Crafty finisher", lambda p: _avg(p, "layup", "closeShooting", "shiftiness")),
    ("Draws fouls", lambda p: p.s("foulDrawing") - 2),
    ("Moves well off the ball", lambda p: p.s("offBallOffense") - 2),
    ("Fluid mover", lambda p: _avg(p, "shiftiness", "speed") - 2),
    ("NBA-ready body", lambda p: p.s("strength") - 4),
    ("Natural leader", lambda p: p.s("leadership")),
    ("Unselfish", lambda p: _avg(p, "teamWork", "passAbility") - 3),
    ("Plays under control", lambda p: _avg(p, "playDiscipline", "basketballIQ") - 3),
    ("Fearless", lambda p: _avg(p, "confidence", "aggressiveness") - 3),
    ("Knockdown free-throw shooter", lambda p: p.s("freeThrow") - 4),
    ("Post scorer", lambda p: _avg(p, "postUpPower", "postUpFinesse") + 6),
]
WEAKNESSES = [
    ("Lacks burst", lambda p: _avg(p, "acceleration", "speed")),
    ("Plays below the rim", lambda p: p.s("verticalJump") + 4),
    ("Stiff hips", lambda p: p.s("shiftiness") + (0 if not _big(p) else 15)),
    ("Loose handle", lambda p: p.s("ballHandling") + (0 if _guard(p) else 20)),
    ("Can't create his own shot", lambda p: _avg(p, "shootingOffDribble", "ballHandling") + (25 if _big(p) else 0)),
    ("Inconsistent jumper", lambda p: p.s("threeShooting")),
    ("Shaky at the line", lambda p: p.s("freeThrow")),
    ("Thin frame", lambda p: p.s("strength") + 4),
    ("Short arms", lambda p: 60 + (p.wing_in - p.height_in - 1) * 10 if p.wing_in - p.height_in <= 1 else 99),   # +1 or less
    ("Limited defender", lambda p: _avg(p, "onBallDefense", "defensePositioning")),
    ("Slow feet on defense", lambda p: _avg(p, "onBallDefense", "acceleration") + (15 if _big(p) else 0)),
    ("Poor defensive instincts", lambda p: p.s("defensePositioning") + 2),
    ("Soft on the glass", lambda p: _avg(p, "reboundIQ", "reboundHustle") - (p.height_in - 79) * 3 + 6),
    ("Raw", lambda p: _avg(p, "basketballIQ", "playDiscipline") + 3),
    ("Questionable motor", lambda p: p.s("hustle")),
    ("Turnover prone", lambda p: (p.s("ballHandling") + p.s("passAbility")) / 2 - (p.s("aggressiveness") - 70) / 3),
    ("Tunnel vision", lambda p: p.s("passAbility") - (p.s("aggressiveness") - 70) / 2 + 3),
    ("Undersized", lambda p: 70 + (p.height_in - (75 if p.comfort["pointGuard"] >= 70 else 78 if p.comfort["smallForward"] >= 70 else 81)) * 4),
    ("Average passer", lambda p: _avg(p, "passAbility", "courtVision")),
    ("Lacks confidence", lambda p: p.s("confidence") + 4),
]

# How a scout says it in a sentence (what he does, "he" left off)
SAY = {
    "Explosive athlete": "explodes off the floor and gets downhill in a hurry",
    "Sharpshooter": "has a real jumper with range well past the NBA line",
    "Shot creator": "creates his own look whenever he wants one",
    "Pull-up shooter": "is dangerous pulling up off the bounce",
    "Natural playmaker": "sees the floor like a point guard and makes everyone better",
    "Tight handle": "has the ball on a string",
    "Lockdown defender": "can take the other team's best perimeter player",
    "Switchable defender": "can guard three or four spots",
    "Disruptive hands": "has quick hands and lives in passing lanes",
    "Rim protector": "changes shots at the rim",
    "Elite length": "plays bigger than he is thanks to his wingspan",
    "Positional size": "has real size for his position",
    "Relentless rebounder": "cleans the glass on both ends",
    "Stretch big": "stretches the floor as a big",
    "Lob threat": "is a lob threat every time he rolls",
    "High motor": "never stops working",
    "High basketball IQ": "is always in the right spot",
    "Above-the-rim finisher": "finishes above the rim",
    "Crafty finisher": "finds ways to score around the basket",
    "Draws fouls": "lives at the free-throw line",
    "Moves well off the ball": "is always moving and finds open space",
    "Fluid mover": "moves fluidly for his size",
    "NBA-ready body": "already has an NBA body",
    "Natural leader": "is the guy teammates follow",
    "Unselfish": "makes the extra pass every time",
    "Plays under control": "rarely gets sped up",
    "Fearless": "wants the ball in big moments",
    "Knockdown free-throw shooter": "is automatic at the line",
    "Post scorer": "can get buckets with his back to the basket",
    "High ceiling": "has as much upside as anyone in his range",
    "Young for the class": "is one of the youngest players in the class",
    "Gym rat": "draws raves for his work ethic",
}
# The worries, as full thoughts
WORRY = {
    "Lacks burst": "he doesn't have the burst to beat NBA defenders off the dribble",
    "Plays below the rim": "he plays below the rim",
    "Stiff hips": "he looks stiff changing direction",
    "Loose handle": "the handle gets loose under pressure",
    "Can't create his own shot": "he needs others to create for him",
    "Inconsistent jumper": "the jumper is still a work in progress",
    "Shaky at the line": "the free-throw numbers are a red flag for the shot",
    "Thin frame": "he needs to add strength to hold up against NBA bodies",
    "Short arms": "short arms limit him at the rim and on defense",
    "Limited defender": "he'll be a target on defense early on",
    "Slow feet on defense": "quicker guards get by him",
    "Poor defensive instincts": "he's often a step late on rotations",
    "Soft on the glass": "he rebounds below his size",
    "Raw": "the feel for the game is still developing",
    "Questionable motor": "the effort comes and goes",
    "Turnover prone": "he gives the ball away too much",
    "Tunnel vision": "he drives with his head down",
    "Undersized": "he's small for where he plays",
    "Average passer": "he doesn't make others better yet",
    "Lacks confidence": "he can disappear when things go badly",
    "Low ceiling": "there isn't much room left to grow",
    "Older prospect": "at his age, what you see is mostly what you get",
    "Work ethic questions": "some teams have questions about his work habits",
    "Medical concerns": "some teams didn't love what they saw in his medicals",
    "Interview red flags": "a few teams came away from his interviews with questions",
}
POS_WORDS = {"pointGuard": "point guard", "shootingGuard": "guard", "smallForward": "wing",
             "powerForward": "forward", "center": "big"}
ROLE = [  # (best band at most, line)
    (1, "He has the look of a franchise cornerstone if it comes together."),
    (3, "The kind of talent teams build around."),
    (5, "Projects as a long-time starter with a chance at more."),
    (10, "Should start early in his career."),
    (14, "A rotation player right away with starter upside."),
    (20, "Should carve out a real rotation role."),
    (30, "A rotation piece if one part of his game takes a step."),
    (45, "A developmental bet who needs G League time."),
    (60, "A long shot, but the tools are worth a look."),
    (999, "Worth a camp invite and a G League look."),
]


# Scouts judge every tag against the NBA, not the class: the average NBA player at his main position (and how
# spread out they are). A strength is a tag where he's at least `strong` spreads above that average (NBA-plus
# already); everyone gets at least `min_strengths` (his best tools, even if they're not NBA-level yet). A weakness
# is a tag `weak` spreads below. Leagues tab (top league's row): reportStrong, reportWeak.
REPORT = dict(strong=0.5, weak=-1.0, min_strengths=2)
BIG_ONLY = ("Stretch big", "Lob threat")
LENGTH_TAGS = ("Elite length", "Short arms")


def main_slot(p):
    return max(sim.SLOTS, key=lambda k: p.comfort[k])


def position_sticks(league):
    """{position: {tag: (mean, spread)}} over the top league's players at that main position."""
    top = sim.top_league()
    pros = [q for q in league.players if sim.team_league(q.team) == top]
    out = {}
    for slot in sim.SLOTS:
        group = [q for q in pros if main_slot(q) == slot] or pros
        out[slot] = {}
        for lbl, fn in STRENGTHS + WEAKNESSES:
            vals = [fn(q) for q in group]
            m = sum(vals) / len(vals)
            out[slot][lbl] = (m, (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5 or 1.0)
    return out


def scouting_report(p, prospects, sticks):
    """(strengths, weaknesses) in scout language: each tag against the NBA average at his position (sticks, from
    position_sticks). The class only decides the ceiling talk."""
    stick = sticks[main_slot(p)]
    def z(lbl, fn):
        m, sd = stick[lbl]
        return (fn(p) - m) / sd
    def fair(lbl):          # bigs-only tags stay with bigs; no length talk without a measured wingspan
        if lbl in BIG_ONLY and not _big(p):
            return False
        return getattr(p, "wing_known", True) or lbl not in LENGTH_TAGS
    pros = sorted(((z(lbl, fn), lbl) for lbl, fn in STRENGTHS if fair(lbl)), reverse=True)
    cons = sorted((z(lbl, fn), lbl) for lbl, fn in WEAKNESSES if fair(lbl))
    strengths = [lbl for v, lbl in pros if v >= REPORT["strong"]][:4]
    for v, lbl in pros:         # his best tools, even if they're not NBA-level yet
        if len(strengths) >= REPORT["min_strengths"]:
            break
        if lbl not in strengths:
            strengths.append(lbl)
    weaknesses = [lbl for v, lbl in cons if v <= REPORT["weak"]][:3]
    # ceiling talk: how much growth scouts see in him
    ups = sorted(q.scout - q.overall for q in prospects)
    upside = p.scout - p.overall
    if upside >= ups[int(len(ups) * 0.85)]:
        strengths.append("High ceiling")
    elif upside <= ups[int(len(ups) * 0.12)]:
        weaknesses.append("Low ceiling")
    if p.age_at_draft >= 22.5:
        weaknesses.append("Older prospect")
    elif p.age_at_draft < 19.5 and p.rank <= 30:
        strengths.append("Young for the class")
    # mentals scouts sometimes hear about
    e = ethic_of(p)
    rng = random.Random(p.id)
    if e >= 84 and rng.random() < 0.45:
        strengths.append("Gym rat")
    if e <= 71 and rng.random() < 0.45:
        weaknesses.append("Work ethic questions")
    if getattr(p, "flag_kind", None):
        weaknesses.insert(0, p.flag_kind)
    if not strengths:
        strengths = [pros[0][1]]
    if not weaknesses:
        weaknesses = [cons[0][1]]
    return strengths[:6], weaknesses[:5]


def scout_take(p):
    """A few sentences, the way a scout writes them up."""
    rng = random.Random(p.id * 31 + 7)
    pros, cons = p.report
    main = max(sim.SLOTS, key=lambda k: p.comfort[k])
    h = f"{sim.feet_text(p.height_in)}"
    where = "overseas" if "Pro" in p.college["level"] else "in college"
    later = ("Positional size", "Elite length", "NBA-ready body", "Young for the class", "High ceiling", "Gym rat")
    said = [SAY[t] for t in sorted(pros, key=lambda t: t in later) if t in SAY]
    lines = [f"A {h} {POS_WORDS[main]} who {said[0]}." if said else f"A {h} {POS_WORDS[main]} without one standout skill yet."]
    if len(said) > 2:
        lines.append(rng.choice(["He also", "Scouts like that he", "On top of that, he"]) + f" {said[1]}, and {said[2]}.")
    elif len(said) == 2:
        lines.append(rng.choice(["He also", "Scouts like that he"]) + f" {said[1]}.")
    c = p.college
    if c["ppg"] >= 18:
        lines.append(f"Put up {c['ppg']} points a night {where}.")
    elif c["rpg"] >= 10:
        lines.append(f"Averaged {c['rpg']} rebounds {where}.")
    worries = [WORRY[t] for t in cons if t in WORRY]
    if worries:
        lead = rng.choice(["The concern:", "The knock:", "Teams will worry that", "The big question:"])
        lines.append(f"{lead} {worries[0]}.")
        if len(worries) > 1 and rng.random() < 0.6:
            lines.append(rng.choice(["Also,", "And", "Beyond that,"]) + f" {worries[1]}.")
    best = p.band_range[0]
    lines.append(next(line for top, line in ROLE if best <= top))
    return " ".join(lines)


def comparisons(p, league):
    """Pro comps from the league: who he plays like now (shape of his game and size), a ceiling comp
    (same kind of player, as good as he could get) and a floor comp (same kind, a role player)."""
    pool = getattr(league, "_comp_pool", None)
    if pool is None:
        keys = list(POS_FAMILIES)
        vals = {k: [sum(q.s(c) for c in POS_FAMILIES[k]) / len(POS_FAMILIES[k]) for q in league.players] for k in keys}
        sd = {k: (sum((v - sum(vs) / len(vs)) ** 2 for v in vs) / len(vs)) ** 0.5 or 1.0 for k, vs in vals.items()}
        pool = league._comp_pool = (keys, sd)
    keys, sd = pool

    def shape(q):
        v = [sum(q.s(c) for c in POS_FAMILIES[k]) / len(POS_FAMILIES[k]) / sd[k] for k in keys]
        m = sum(v) / len(v)
        return [x - m for x in v]
    me = shape(p)
    # the league's shapes, worked out once per batch of comparisons (cleared when a class is made)
    vets = getattr(league, "_comp_shapes", None)
    if vets is None:
        vets = league._comp_shapes = [(q, shape(q)) for q in league.players
                                      if q.overall >= 68 and q.team in sim.TEAM_NAMES]
    out = []
    for q, sq in vets:
        d = sum((a - b) ** 2 for a, b in zip(me, sq)) + 0.25 * (q.height_in - p.height_in) ** 2
        out.append((d, q))
    out.sort(key=lambda x: x[0])
    near = [q for _, q in out[:60]]
    vets = [q for q in near if sim.exp_map(q.info.get("experience")).get(sim.top_league(), 0) > 1]
    like = next((q for q in vets if q.overall >= max(74, p.scout - 12)), (vets or near or [None])[0])
    ceil = next((q for q in vets if q.overall >= p.scout - 1.5 and q is not like), None)
    if ceil is None and vets:
        ceil = max(vets[:25], key=lambda q: q.overall)
    floor = next((q for q in vets if 68 <= q.overall <= min(p.scout - 6, 80) and q not in (like, ceil)), None)
    return tuple(q.name if q else None for q in (like, ceil, floor))


def positions(p):
    return " / ".join(sim.position_list(p)) or "-"


def stat_line(p, short=False):
    c = p.college
    if not c["gp"]:
        return "hasn't played yet"
    three = f"{c['three'] * 100:.0f}% 3P" if c["three"] is not None else "no 3s"
    pct = lambda v: f"{v * 100:.0f}%" if v is not None else "-"
    if short:
        return f"{c['ppg']} pts  {c['rpg']} reb  {c['apg']} ast"
    return (f"{c['ppg']} PPG, {c['rpg']} RPG, {c['apg']} APG, {c['spg']} STL, {c['bpg']} BLK  |  "
            f"{pct(c['fg'])} FG, {three} ({c['tpa']} att), {pct(c['ft'])} FT  |  {c['gp']} games, {c['mpg']} min")


def class_outlook(prospects):
    """What scouts say about the class as a whole: how many top guys, how deep."""
    sc = sorted((p.scout for p in prospects), reverse=True)
    stars = sum(1 for x in sc if x >= 92)
    if stars >= 3:
        top = f"Loaded at the top: {stars} possible franchise players."
    elif stars == 2:
        top = "Two big names at the top."
    elif stars == 1:
        top = "One clear prize, then a drop." if sc[0] - sc[1] >= 2 else "One star prospect, a few close behind."
    else:
        top = "No sure thing at the top."
    depth = sum(sc[:30]) / min(30, len(sc))
    rest = ("Deep: real players into the 20s." if depth >= 82.5 else
            "Thin after the lottery." if depth <= 80.3 else "Average depth.")
    return f"{top} {rest}"


# ---------------------------------------------------------------------------
# The lottery and the draft order
# ---------------------------------------------------------------------------
# leagues tab: lotteryDay, lotteryOdds (#1 pick odds, worst team first, percent), lotteryPicks (how many
# picks are drawn; the rest of the lottery teams go in order of record)
# The "3-2-1 Lottery" (2027-2029 drafts): lotteryOdds = balls for (teams that missed the play-in, the 9 and
# 10 seeds, the 7/8 play-in losers). 16 teams, all 16 picks drawn. The three worst records are "draft
# relegated": one ball fewer, and they can't fall past lotteryRelegatedFloor. A team's own pick can't be #1
# two drafts in a row, or top 5 three in a row. A longer lotteryOdds list (percent by record, worst first)
# is the old 2019 system instead, with lotteryPicks drawn.
LOTTERY = dict(day="May 9",
               odds=[3, 2, 1],
               picks=16,
               relegated=3, relegated_floor=12, top5_streak=3)


def ball_system():
    return len(LOTTERY["odds"]) == 3


def draw_balls(entries, rng, no_first=(), no_top5=()):
    """entries: [(team, balls, floor)] worst record first. Draws every pick: each pick is a ball drawn from
    the teams still left (more balls, better odds). A team that has hit its floor goes now. no_first /
    no_top5: teams that can't get the #1 / a top-5 pick this year. Returns the teams in pick order."""
    left = list(entries)
    order = []
    for pick in range(1, len(entries) + 1):
        # floors: if the teams that must go by pick F would run out of room, the next one goes now
        forced = None
        for floor in sorted({e[2] for e in left}):
            due = [e for e in left if e[2] <= floor]
            if len(due) >= floor - pick + 1:
                forced = due[0]
                break
        if forced:
            choice = forced
        else:
            ok = [e for e in left if not (pick == 1 and e[0] in no_first) and not (pick <= 5 and e[0] in no_top5)]
            ok = ok or left
            tot = sum(e[1] for e in ok)
            if tot <= 0:
                choice = ok[0]
            else:
                r = rng.random() * tot
                for choice in ok:
                    r -= choice[1]
                    if r <= 0:
                        break
        order.append(choice[0])
        left.remove(choice)
    return order


def ball_odds(entries, no_first=(), no_top5=(), runs=20000):
    """Each lottery team's chance at #1 and at a top-5 pick (simulated)."""
    key = (tuple(entries), tuple(sorted(no_first)), tuple(sorted(no_top5)))
    cache = ball_odds.__dict__.setdefault("cache", {})
    if key not in cache:
        rng = random.Random(7)
        first, top5 = {e[0]: 0 for e in entries}, {e[0]: 0 for e in entries}
        for _ in range(runs):
            o = draw_balls(entries, rng, no_first, no_top5)
            first[o[0]] += 1
            for t in o[:5]:
                top5[t] += 1
        cache[key] = ({t: v / runs for t, v in first.items()}, {t: v / runs for t, v in top5.items()})
    return cache[key]


def lottery_day(year):
    import league_rules
    return league_rules.same_weekday(league_rules._md(LOTTERY["day"]) or (5, 9), year - 1)


def lottery_odds(n):
    """#1 odds for n lottery teams, worst first (the sheet's list; extra teams get none)."""
    odds = list(LOTTERY["odds"][:n]) + [0.0] * max(0, n - len(LOTTERY["odds"]))
    tot = sum(odds) or 1.0
    return [o / tot for o in odds]


def draw_lottery(teams, rng):
    """teams: lottery teams, worst record first. Draws the top `picks` by the odds (a drawn team is out of
    the next draws), the rest keep their order. Returns the lottery order."""
    odds = lottery_odds(len(teams))
    left = list(range(len(teams)))
    drawn = []
    for _ in range(min(LOTTERY["picks"], len(teams))):
        ws = [odds[i] for i in left]
        if sum(ws) <= 0:
            break
        r = rng.random() * sum(ws)
        for i in left:
            r -= odds[i]
            if r <= 0:
                break
        drawn.append(i)
        left.remove(i)
    return [teams[i] for i in drawn + left]


def top_odds(n):
    """For each lottery seed: chance of the #1 pick and of a top-`picks` pick (exact, all draw orders)."""
    odds = lottery_odds(n)
    first = list(odds)
    top = [0.0] * n

    def walk(left, prob, depth):
        if depth == min(LOTTERY["picks"], n):
            return
        tot = sum(odds[i] for i in left)
        if tot <= 0:
            return
        for i in left:
            p = prob * odds[i] / tot
            top[i] += p
            walk([j for j in left if j != i], p, depth + 1)
    walk(list(range(n)), 1.0, 0)
    return first, top


def find_pick(picks, year, rnd, orig):
    return next((k for k in picks if int(k["draftYear"]) == year and int(k["round"]) == rnd
                 and int(k["originalTeamID"]) == orig), None)


def prot_range(text, rnd):
    """A protection as (first, last) pick numbers: "1-4", "31-55" (absolute), or an old-style number
    (top N of that round)."""
    text = str(text or "").strip()
    if not text:
        return None
    if "-" in text:
        a, b = text.split("-", 1)
        return int(a), int(b)
    n = int(float(text))
    return (1, n) if rnd == 1 else (31, 30 + n)


def prot_size(text, rnd):
    r = prot_range(text, rnd)
    return 0 if not r else r[1] - r[0] + 1


# ---- pickRules expressions -------------------------------------------------------------------------
# A rule gives `recipient` the pick(s) an expression picks out, by where the picks land:
#   ATL                   that team's pick        ATL!1-5   ...but not if it lands 1-5 (then it's left out)
#   best(a, b, ...)       the most favorable      worst(...)   the least favorable
#   nth(2, a, b, ...)     the 2nd most favorable  rest(a, b, ...)   every one of them no rule has taken yet
#   held(PHI)             every pick PHI has right now (this year and round)
#   swap:<expr>           the recipient gives up its worst pick for that one, if it's better
# Rules run in order. condition: "MIN in 1-5", "DEN notin 1-5" (that team's pick in this round), "MIN1 in 1-5"
# (its 1st). protect + ifProtected on a rule: if the pick lands in that range it goes to that team instead.
def _split_args(text):
    out, depth, cur = [], 0, ""
    for ch in text:
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
            continue
        depth += ch == "("
        depth -= ch == ")"
        cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


def _eval(expr, ctx):
    """-> list of pick keys (round, team id)."""
    expr = expr.strip()
    pos, rnd, by_abbr, claimed, owner = ctx["pos"], ctx["round"], ctx["ids"], ctx["claimed"], ctx["owner"]
    m = re.match(r"^(\w+)\((.*)\)$", expr)
    if m:
        fn, args = m.group(1), _split_args(m.group(2))
        if fn == "held":
            t = by_abbr[args[0]]
            return sorted((k for k in pos if k[0] == rnd and owner.get(k) == t), key=pos.get)
        if fn == "nth":
            n, args = int(args[0]), args[1:]
        items = []
        for a in args:
            for k in _eval(a, ctx):
                if k not in items:
                    items.append(k)
        items.sort(key=pos.get)
        if fn == "best":
            return items[:1]
        if fn == "worst":
            return items[-1:]
        if fn == "nth":
            return items[n - 1:n]
        if fn == "rest":
            return [k for k in items if k not in claimed]
        raise ValueError(f"unknown pick rule function {fn}")
    m = re.match(r"^([A-Z]{3})(?:!(\d+)(?:-(\d+))?)?$", expr)
    if not m:
        raise ValueError(f"bad pick rule: {expr}")
    k = (rnd, by_abbr[m.group(1)])
    if k not in pos:
        return []
    if m.group(2):
        lo, hi = int(m.group(2)), int(m.group(3) or m.group(2))
        if lo <= pos[k] <= hi:
            return []
    return [k]


def _cond(text, ctx, slot):
    text = (text or "").strip()
    if not text:
        return True
    m = re.match(r"^([A-Z]{3})(1|2)? (in|notin) (\d+)(?:-(\d+))?$", text)
    if not m:
        raise ValueError(f"bad pick rule condition: {text}")
    rnd = int(m.group(2)) if m.group(2) else ctx["round"]
    p = slot.get((rnd, ctx["ids"][m.group(1)]))
    lo, hi = int(m.group(4)), int(m.group(5) or m.group(4))
    inside = p is not None and lo <= p <= hi
    return inside if m.group(3) == "in" else not inside


def resolve_picks(picks, year, order, abbr, rules=()):
    """The order is set: settle protections, swaps and pick pools. order: [(round, original team)] in pick
    order. Changes owners in `picks` and returns [dict(pick, round, orig, owner, note)]."""
    slot = {(rnd, orig): n for n, (rnd, orig) in enumerate(order, 1)}
    ids = {abbr(t): t for _, t in order}
    rows = {(int(k["round"]), int(k["originalTeamID"])): k for k in picks if int(k["draftYear"]) == year}
    notes = {}

    def own(k):
        return int(rows[k]["ownerTeamID"]) if k in rows else k[1]

    def give(k, t):
        if k in rows:
            rows[k]["ownerTeamID"] = str(t)

    # 1) protections (and their fallbacks: void / toSeconds / rollover / to:TEAM / pick:YEAR ROUND TEAM / noswap)
    for k, row in rows.items():
        rng = prot_range(row.get("protectedTop"), k[0])
        if not rng or k not in slot:
            continue
        rnd, orig = k
        owner = own(k)
        chain = [c.strip() for c in (row.get("ifProtected") or "void").split(">")]
        if rng[0] <= slot[k] <= rng[1]:
            swap_row = bool((row.get("swapTeamID") or "").strip())
            if not swap_row:
                give(k, orig)
            said = []
            for tok in [t.strip() for t in chain[0].split("+")]:
                if tok == "noswap":
                    row["swapTeamID"] = ""
                elif tok == "toSeconds":
                    second = find_pick(picks, year, 2, orig)
                    if second:
                        second["ownerTeamID"] = str(owner)
                        notes[(2, orig)] = f"to {abbr(owner)}: {abbr(orig)}'s 1st was protected"
                    said.append(f"{abbr(owner)} gets the 2nd instead")
                elif tok.startswith("rollover"):
                    nxt = find_pick(picks, year + 1, rnd, orig)
                    if nxt and int(nxt["ownerTeamID"]) == orig:
                        nxt["ownerTeamID"] = str(owner)
                        nxt["protectedTop"] = tok.split(":", 1)[1] if ":" in tok else ""
                        nxt["ifProtected"] = " > ".join(chain[1:])
                        nxt["notes"] = f"Rolled over from {year}"
                    said.append(f"rolls to {year + 1}")
                elif tok.startswith("to:"):
                    give(k, ids.get(tok[3:], orig))
                    said.append(f"goes to {tok[3:]}")
                elif tok.startswith("pick:"):
                    y2, r2, t2 = tok[5:].split()
                    other = next((x for x in picks if int(x["draftYear"]) == int(y2) and int(x["round"]) == int(r2)
                                  and abbr(int(x["originalTeamID"])) == t2), None)
                    if other:
                        other["ownerTeamID"] = str(owner)
                    said.append(f"{abbr(owner)} gets {t2}'s {y2} {'1st' if r2 == '1' else '2nd'}")
            notes[k] = f"protected {rng[0]}-{rng[1]}" + (": " + ", ".join(said) if said else "")
        else:
            notes[k] = f"protection ({rng[0]}-{rng[1]}) didn't hit"
        row["protectedTop"] = ""
        row["ifProtected"] = ""
    # 2) swap rights: the team with the right takes the better of the two
    for k, row in sorted(rows.items(), key=lambda x: slot.get(x[0], 99)):
        s = (row.get("swapTeamID") or "").strip()
        if not s or k not in slot:
            continue
        s = int(s)
        mine = (k[0], s)
        if mine in slot and slot[k] < slot[mine] and mine in rows:
            a, b = own(k), own(mine)
            give(k, b)
            give(mine, a)
            notes[k] = f"{abbr(s)} swapped into this pick"
            notes[mine] = f"{abbr(s)} swapped out"
        else:
            notes[k] = f"{abbr(s)} kept its own pick"
        row["swapTeamID"] = ""
    # 3) pick pools
    claimed = set()
    for r in rules:
        if int(r["draftYear"]) != year:
            continue
        rnd = int(r["round"])
        owner = {k: own(k) for k in slot}
        ctx = dict(pos=slot, round=rnd, ids=ids, claimed=claimed, owner=owner)
        if not _cond(r.get("condition"), ctx, slot):
            continue
        who = ids[r["recipient"].strip()]
        expr = r["expression"].strip()
        if expr.startswith("swap:"):
            got = _eval(expr[5:], ctx)
            mine = [k for k in slot if k[0] == rnd and owner.get(k) == who]
            if got and mine and got[0] not in mine:
                worst = max(mine, key=slot.get)
                if slot[got[0]] < slot[worst]:
                    give(worst, owner[got[0]])
                    give(got[0], who)
                    notes[got[0]] = f"{abbr(who)} swapped into this pick"
                    claimed.update((got[0], worst))
            continue
        rng = prot_range(r.get("protect"), rnd)
        for k in _eval(expr, ctx):
            to = who
            if rng and rng[0] <= slot[k] <= rng[1]:
                to = ids.get((r.get("ifProtected") or "").strip(), k[1])
            give(k, to)
            claimed.add(k)
            notes.setdefault(k, (r.get("notes") or f"pick pool: {r['expression']}")[:90])
    out = []
    for n, (rnd, orig) in enumerate(order, 1):
        k = (rnd, orig)
        o = own(k)
        if o < 0:
            continue          # forfeited
        out.append(dict(pick=n, round=rnd, orig=orig, owner=o, note=notes.get(k, "")))
    for i, r in enumerate(out, 1):     # renumber around forfeited picks
        r["pick"] = i
    return out


# ---------------------------------------------------------------------------
# Draft night: how teams pick, and rookie contracts
# ---------------------------------------------------------------------------
PICKING = dict(
    prospect_see=1.5,    # a team's scouts misreading a prospect's value (sd, value points) x (100 - its college or
                         # international scouting) / 50: about 1 for a good department, 2 for a bad one
    board_noise=0.4,     # each team's own taste on top of that (sd, value points)...
    style_range=(0.6, 1.8),   # ...times its front office style, rolled per save (by the book .. wild card)
    crush=0.01,          # chance a team falls in love with a given prospect...
    crush_boost=(2.0, 5.0),   # ...and how much higher he goes on its board
    crush_intl=2.0,      # young overseas guys and high-ceiling gambles get crushes more often
    crush_upside=1.6,
    red_flag=0.08,       # chance a prospect has a concern most teams hold against him (medicals, interviews)...
    red_flag_cost=(3.0, 7.0),   # ...how far it drops him on their boards...
    red_flag_ignore=0.3,       # ...and the share of teams that don't care
    red_flag_shown=0.5,  # chance it leaks into his scouting report
    need=0.4,            # mock drafts only (gm_mock): how much a hole counts in the media's guess
    choose_spread=0.8,   # how often a team takes someone other than its top guy (lower = more by the book)
)

# 2026-27 rookie scale (what first-rounders sign for, 120% of scale) and four-year totals, by pick.
# Later years move with the cap.
ROOKIE_SCALE = [
    (15_200_000, 69_000_000), (13_600_000, 61_800_000), (12_200_000, 55_500_000), (11_000_000, 50_000_000),
    (10_000_000, 45_300_000), (9_100_000, 41_200_000), (8_300_000, 37_600_000), (7_600_000, 34_500_000),
    (7_000_000, 31_700_000), (6_600_000, 30_100_000), (6_300_000, 29_000_000), (6_000_000, 27_900_000),
    (5_700_000, 26_800_000), (5_400_000, 25_800_000), (5_100_000, 24_800_000), (4_900_000, 23_500_000),
    (4_600_000, 22_400_000), (4_400_000, 21_300_000), (4_200_000, 20_300_000), (4_000_000, 19_500_000),
    (3_900_000, 18_900_000), (3_700_000, 18_400_000), (3_600_000, 17_900_000), (3_400_000, 17_300_000),
    (3_300_000, 16_800_000), (3_200_000, 16_300_000), (3_100_000, 15_800_000), (3_100_000, 15_700_000),
    (3_000_000, 15_600_000), (3_000_000, 15_500_000),
]
ROOKIE_RAISE = 0.045     # years 2 and 3; year 4 takes the rest of the four-year total


def rookie_salaries(pick, season):
    """Four salaries for a first-round pick signing in `season` (the scale moves with the cap)."""
    import contracts as C
    y1, total = ROOKIE_SCALE[min(pick, len(ROOKIE_SCALE)) - 1]
    g = C.money_for(season)["cap"] / C.money_for(C.SCALE_SEASON)["cap"]
    y1, total = y1 * g, total * g
    y2 = y1 * (1 + ROOKIE_RAISE)
    y3 = y2 * (1 + ROOKIE_RAISE)
    return [round(y1), round(y2), round(y3), round(total - y1 - y2 - y3)]


def team_board(g, tid, prospects, year, pick=30):
    """How team tid ranks the prospects left: its player value for each (gm_people.player_value: age, ability and
    upside, its direction and fit, its scouts' eye), plus its own read (board_noise x its front office style), a
    crush now and then, and red flags. [(score, player)] best first."""
    P = PICKING
    styles = getattr(g, "draft_style", None)
    if styles is None:
        r = random.Random()
        styles = g.draft_style = {t: r.uniform(*P["style_range"]) for t in g.teams}
    style = styles.get(tid, 1.0)
    ups = sorted(upside(p) - p.overall for p in prospects) or [0.0]
    high = ups[int(len(ups) * 0.8)]
    out = []
    for p in prospects:
        rng = random.Random(year * 100003 + tid * 1009 + p.id)
        own = rng.gauss(0, P["board_noise"] * style)
        # a crush: this team is sold on him
        odds = P["crush"]
        if "Pro" in p.college["level"] and p.age_at_draft < 21:
            odds *= P["crush_intl"]
        if upside(p) - p.overall >= high:
            odds *= P["crush_upside"]
        if rng.random() < odds:
            # a top-5 pick is too valuable to gamble on a crush: the higher the pick, the less it counts
            own += rng.uniform(*P["crush_boost"]) * min(1.0, (pick + 4) / 20)
        # a red flag most teams hold against him
        flag = getattr(p, "red_flag", 0.0)
        if flag and rng.random() >= P["red_flag_ignore"]:
            own -= flag
        # its scouts' read: college scouts for college guys, international scouts for overseas ones (not the pro
        # scouts' gm_read), a fixed misread per prospect that's small for a good department (prospect_see)
        if tid in g.teams and tid != g.team:
            dept = "intlTalent" if "Pro" in p.college["level"] else "localTalent"
            talent = g.scout_score(tid, dept)
            read = rng.gauss(0, 1) * P["prospect_see"] * max(0.0, 100 - talent) / 50
            value = g.player_value(p, tid) - g.gm_read(p, tid) + read
        else:
            value = g.player_value(p, tid)
        out.append((value + own, p))
    out.sort(key=lambda x: -x[0])
    return out


def choose(g, tid, prospects, year, rng, pick=30):
    """The pick: usually the top of the team's board, sometimes the next guy."""
    board = team_board(g, tid, prospects, year, pick)[:4]
    best = board[0][0]
    ws = [math.exp((s - best) / PICKING["choose_spread"]) for s, _ in board]
    r = rng.random() * sum(ws)
    for w, (_, p) in zip(ws, board):
        r -= w
        if r <= 0:
            return p
    return board[0][1]
