"""
Basketball game sim prototype.

Reads three files exported from the Google Sheet:
  data/players.csv     the "players" tab
  data/statImpact.csv  the "statImpact" tab (++, +, - map)
  data/staff.csv       the "staff" tab (coaches for now: styles, reputation; older saves: coaches.csv)

Every effect in the game goes through the statImpact map, so changing a
cell in that tab changes how the sim plays. The numbers in TUNING below
control how strong each effect is.

Usage:
  python game_sim.py                 one game, play-by-play + box score
  python game_sim.py --seed 7        same game every time with the same seed
  python game_sim.py --many 500      average stats over many games (for tuning)
  python game_sim.py --home 2 --away 1
"""

import argparse
import itertools
import copy
import csv
import math
import locker as _LK
import sys
import statistics
import os
import random
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
TEAM_NAMES = {}  # team id -> city, filled from the teams tab (load_teams)
TEAMS = {}       # team id -> row from the teams tab (teamName, locationID, teamDirection, ...)
LOCATIONS = {}   # location id -> row from the locations tab (location, greaterPopulation, ...)
CONFERENCES = {} # conference id -> row from the conferences tab (name, fullName, order, playoffTeams)
DIVISIONS = {}   # division id -> row from the divisions tab (name, conferenceID)


def load_teams(path):
    """The sheet's teams tab (and the locations tab next to it): fills TEAM_NAMES with each team's
    city where it's filled in."""
    import csv
    folder = os.path.dirname(path)
    loc_path = os.path.join(folder, "locations.csv")
    if os.path.exists(loc_path):
        for row in csv.DictReader(open(loc_path, newline="", encoding="utf-8")):
            LOCATIONS[(row.get("locationID") or "").strip()] = row
    for name, table, key in (("conferences.csv", CONFERENCES, "conferenceID"), ("divisions.csv", DIVISIONS, "divisionID")):
        p = os.path.join(folder, name)
        if os.path.exists(p):
            for row in csv.DictReader(open(p, newline="", encoding="utf-8")):
                i = _int_or_none(row.get(key))
                if i is not None:
                    table[i] = row
    if not os.path.exists(path):
        return
    for row in csv.DictReader(open(path, newline="", encoding="utf-8")):
        try:
            tid = int(row.get("teamID") or 0)
        except ValueError:
            continue
        TEAMS[tid] = row
        # the team's own city if it's filled in (Brooklyn), otherwise its market's name (New York)
        city = ((row.get("city") or "").strip()
                or (LOCATIONS.get((row.get("locationID") or "").strip(), {}).get("location") or row.get("location") or "").strip())
        TEAM_NAMES[tid] = city or (row.get("teamName") or "").strip() or f"Team {tid}"


def add_missing_teams(path):
    """Clubs on a teams tab (and their locations) that aren't loaded yet, added without touching the ones that
    are: an older save gets clubs added to the sheet since (a new league), keeping its own rules for the rest."""
    import csv
    have, locs = set(TEAMS), set(LOCATIONS)
    folder = os.path.dirname(path)
    loc_path = os.path.join(folder, "locations.csv")
    if os.path.exists(loc_path):
        for row in csv.DictReader(open(loc_path, newline="", encoding="utf-8")):
            k = (row.get("locationID") or "").strip()
            if k not in locs:
                LOCATIONS[k] = row
    if not os.path.exists(path):
        return
    for row in csv.DictReader(open(path, newline="", encoding="utf-8")):
        tid = _int_or_none(row.get("teamID"))
        if tid is None or tid in have:
            continue
        TEAMS[tid] = row
        city = ((row.get("city") or "").strip()
                or (LOCATIONS.get((row.get("locationID") or "").strip(), {}).get("location") or "").strip())
        TEAM_NAMES[tid] = city or (row.get("teamName") or "").strip() or f"Team {tid}"


def top_league():
    """The top league's id (leagues tab: leagueType "top")."""
    import league_rules
    return league_rules.top_league()


TEAM_TYPES = ("senior", "affiliate", "reserve", "youth")


def team_type(tid):
    """What kind of team this is (teams tab teamType): senior (a club's first team), affiliate (another club's farm
    team: the G League), reserve (a club's B team) or youth (a club's academy squad). Non-senior teams point at their
    parent with affiliateID. Blank: an affiliate if it plays in a feeder league, otherwise senior."""
    v = (TEAMS.get(tid, {}).get("teamType") or "").strip().lower()
    if v in TEAM_TYPES:
        return v
    return "affiliate" if team_league(tid) in feeder_leagues() else "senior"


def feeder_leagues():
    """Feeder league ids (leagueType "feeder"): assignments, two-ways, call-ups."""
    import league_rules
    return league_rules.feeder_leagues()


def exp_map(text):
    """The players tab's experience cell -> {leagueID: years}. "years:leagueID" pairs, comma between them
    ("4:1, 1:2" = 4 years in league 1, 1 in league 2); blank = no years anywhere. (A plain number, from an older
    sheet, counts as years in the top league.)"""
    out = {}
    for part in str(text or "").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        yrs, _, lid = part.partition(":")
        try:
            lid = int(float(lid)) if lid.strip() else top_league()
            out[lid] = out.get(lid, 0) + int(float(yrs))
        except ValueError:
            continue
    return out


def exp_text(years):
    """{leagueID: years} -> the experience cell ("4:1, 1:2"; blank for a rookie everywhere)."""
    return ", ".join(f"{n}:{lid}" for lid, n in sorted(years.items()) if n > 0)


def team_league(team_id):
    """Which league a club plays in (the teams tab's leagueID), or None (a national team, or not a team)."""
    return _int_or_none(TEAMS.get(team_id, {}).get("leagueID"))


_LEAGUE_NATION = {}


def league_nation(league_id):
    """The country a league is based in: where most of its clubs are (locations tab nation). Worked out once."""
    if league_id not in _LEAGUE_NATION:
        _LEAGUE_NATION[league_id] = _league_nation(league_id)
    return _LEAGUE_NATION[league_id]


def _league_nation(league_id):
    count = {}
    for t, row in TEAMS.items():
        if team_league(t) == league_id:
            n = (LOCATIONS.get((row.get("locationID") or "").strip(), {}).get("nation") or "").strip()
            if n:
                count[n] = count.get(n, 0) + 1
    return max(count, key=count.get) if count else ""


def scout_home_edge(c, role, tid):
    """A scout's edge from where he's from: someone from outside the league's country knows the world better (an
    international scout gets SCOUTING["home_edge"]), someone from inside it knows its own local game (a local
    scout does). 0 for every other job."""
    if role not in ("internationalScout", "localScout"):
        return 0.0
    nat, home = (getattr(c, "nationality", "") or "").strip(), league_nation(team_league(tid))
    if not nat or not home:
        return 0.0
    foreign = nat != home
    return SCOUTING["home_edge"] if (role == "internationalScout") == foreign else 0.0


def league_clubs(league_id=None):
    """Every club team on the teams tab (national teams aren't clubs), or just one league's."""
    return sorted(t for t, row in TEAMS.items() if team_league(t) is not None
                  and (league_id is None or team_league(t) == league_id))


def team_coords(team_id):
    """(latitude, longitude) of a team's city from the locations tab, or None if it isn't filled in."""
    loc = LOCATIONS.get((TEAMS.get(team_id, {}).get("locationID") or "").strip(), {})
    try:
        return float(loc.get("latitude")), float(loc.get("longitude"))
    except (TypeError, ValueError):
        return None


def _int_or_none(v):
    try:
        return int(float(str(v or "").strip()))
    except ValueError:
        return None


def team_division(tid):
    """The team's division id (teams tab, divisionID), or None."""
    d = _int_or_none(TEAMS.get(tid, {}).get("divisionID"))
    return d if d in DIVISIONS else None


def team_conference(tid):
    """The team's conference id: its division's conference if it has a division, otherwise the teams
    tab's conferenceID. None if the sheet doesn't put it in one."""
    d = team_division(tid)
    if d is not None:
        c = _int_or_none(DIVISIONS[d].get("conferenceID"))
        if c in CONFERENCES:
            return c
    c = _int_or_none(TEAMS.get(tid, {}).get("conferenceID"))
    return c if c in CONFERENCES else None


def _number(v):
    try:
        return float(str(v or "").replace(",", "").replace("%", "").strip() or 0)
    except ValueError:
        return 0.0


def metro_gdp(tid):
    """The team's metro economy (locations tab, metroGDP): 2024 GDP in billions of US dollars (BEA metro areas;
    Toronto from Statistics Canada). Population and wealth in one number: how much money is around the team. Teams
    sharing a city get the whole city (the Nets and Clippers are big-market teams too)."""
    loc = LOCATIONS.get((TEAMS.get(tid, {}).get("locationID") or "").strip(), {})
    return _number(loc.get("metroGDP")) or None


RECORD = False     # gm_watch turns this on for the one game you watch: games then keep a record of every play

# Home court. Real NBA home teams win about 54.5% (2024-25: .544, most of the last five seasons in the .540s).
# The 2020 bubble (no fans, no travel) showed it's mostly the visitors playing worse, not the home team better,
# mostly on 2-pointers. So: the road team's shots go in a bit less often, `edge` (make chance, tuned so home teams
# win about 54.5%). Altitude is the x factor: Denver (5,280 ft) and Utah (4,226) have the NBA's biggest home edges
# (Denver's is about 40% above average since 2000). Every 1,000 ft above `altitude_from` adds `altitude` to the
# edge as a percentage: Denver about +43%, Utah +32%, everyone else close to nothing (locations tab, altitude).
HOME = dict(edge=0.012, altitude=0.10, altitude_from=1000)    # 0.010: about +2 points a game, 54-55% home wins


def home_edge(tid):
    """How much harder it is for visitors to make shots in this team's building."""
    loc = LOCATIONS.get((TEAMS.get(tid, {}).get("locationID") or "").strip(), {})
    feet = _number(loc.get("altitude"))
    return HOME["edge"] * (1 + HOME["altitude"] * max(0.0, feet - HOME["altitude_from"]) / 1000)


# Market size, 0-100 across the league (biggest market 100, smallest 0). Each part on a log scale (New York isn't 17x
# Salt Lake City, real revenue gaps are more like 2-3x), then weighted:
#   population  locations tab greaterPopulation    how many people
#   gdp         locations tab metroGDP              how much money they have
#   brand       teams tab instagramFollowers        how big the team is beyond its city (Lakers, Celtics, Warriors)
# Teams sharing a city share its population and GDP; brand splits them (Knicks above Nets).
MARKET_WEIGHTS = dict(population=0.4, gdp=0.4, brand=0.2)
_MARKET = {}


def market_size(tid):
    if not _MARKET:
        parts = {}
        for t, row in TEAMS.items():
            loc = LOCATIONS.get((row.get("locationID") or "").strip(), {})
            vals = (_number(loc.get("greaterPopulation")), _number(loc.get("metroGDP")), _number(row.get("instagramFollowers")))
            if all(v > 0 for v in vals):
                parts[t] = [math.log(v) for v in vals]
        if not parts:
            return 50.0
        w = (MARKET_WEIGHTS["population"], MARKET_WEIGHTS["gdp"], MARKET_WEIGHTS["brand"])
        lo = [min(v[i] for v in parts.values()) for i in range(3)]
        hi = [max(v[i] for v in parts.values()) for i in range(3)]
        for t, v in parts.items():
            _MARKET[t] = 100 * sum(w[i] * (v[i] - lo[i]) / ((hi[i] - lo[i]) or 1) for i in range(3))
    return _MARKET.get(tid, 50.0)


SLOTS = ["pointGuard", "shootingGuard", "smallForward", "powerForward", "center"]
SLOT_LABELS = ("PG", "SG", "SF", "PF", "C")


def position_list(p, at=70):
    """Positions he can play (comfort at least `at`), his best one first, then the rest best to worst."""
    order = sorted(range(5), key=lambda i: (-p.comfort[SLOTS[i]], i))
    return [SLOT_LABELS[i] for i in order if p.comfort[SLOTS[i]] >= at]

# ---------------------------------------------------------------------------
# Shot types. baseline = make % for an average player vs an average defender.
# freq = how often the shot gets picked before player stats move it.
# ---------------------------------------------------------------------------
# make % bases and block chances recalibrated Oct 2026 to 2025-26 league averages (FG% ~.47, 3P% ~.36, ~5 blocks)
SHOTS = {
    "three":  dict(pct="3P%",    att="3PA",    base=0.384, freq=0.34, pts=3, desc="3-pt jump shot", ft=(23, 29),
                   catch=0.86, foul=0.015, block=0.009, height=0.002),
    "mid":    dict(pct="Mid%",   att="MidA",   base=0.452, freq=0.13, pts=2, desc="2-pt jump shot", ft=(10, 21),
                   catch=0.48, foul=0.04, block=0.035, height=0.003),
    "close":  dict(pct="Close%", att="CloseA", base=0.452, freq=0.13, pts=2, desc="2-pt floater", ft=(4, 9),
                   catch=0.45, foul=0.08, block=0.058, height=0.005),
    "layup":  dict(pct="Layup%", att="LayupA", base=0.52, freq=0.22, pts=2, desc="2-pt layup", ft=(0, 4),
                   catch=0.64, foul=0.16, block=0.07, height=0.005),
    "fade":   dict(pct="Fade%",  att="FadeA",  base=0.335, freq=0.025, pts=2, desc="2-pt fadeaway", ft=(9, 16),
                   catch=0.10, foul=0.05, block=0.035, height=0.008),
    "hook":   dict(pct="Hook%",  att="HookA",  base=0.42, freq=0.035, pts=2, desc="2-pt hook shot", ft=(2, 8),
                   catch=0.45, foul=0.12, block=0.092, height=0.008),
    "dunk":   dict(pct="Dunk%",  att="DunkA",  base=0.88, freq=0.04, pts=2, desc="2-pt dunk", ft=(0, 2),
                   catch=0.82, foul=0.12, block=0.046, height=0.002),
}

TUNING = dict(
    position_floor=0.80,     # what a player's still worth to his coach at a spot he has 0 comfort at (100 comfort = all of him)
    shooter_strength=0.20,   # how much the shooter's composite moves make % (jumpers)
    inside_strength=0.30,    # same for shots in close (floaters, layups, hooks, fades): touch and finishing vary a lot more
    # Threes and midrange. The shooter is measured against a typical jump shooter (jumper_center rating points
    # above the whole league's average, since the guys who take jumpers are better shooters than the league).
    # Being worse than that costs a lot (bad shooters just miss); being better helps less (great shooters
    # still draw the best defenders and the toughest looks). The "three"/"mid" base is that typical shooter.
    jumper_center=12.0,
    # Pull-ups vs catch-and-shoot. Off the dribble is a harder shot (NBA: ~34% on pull-up threes vs ~37-38%
    # catching). Creators also take a lot of their jumpers off the bounce: on a catch, a guy who can create
    # (shooting off the dribble, handle, shiftiness, plus how much he looks for his shot) may put it on the
    # floor and pull up instead. Chance = pull_cap / (1 + exp(-(creator - pull_mid) / pull_k)).
    pullup={"three": -0.088, "mid": -0.03},  # cost for an average off-the-dribble shooter (see pullup_cost)
    mid_pullup=0.85,        # share of caught midrange looks that turn into a pull-up anyway (elbow catches, screens are the rest)
    # Size near the basket (in-game only, overall ratings don't see it). size = 0 at 6'6", 1 at 7'0" and up.
    size_pull_three=0.65,    # bigs take fewer threes: x exp(-this * size)
    size_pull_mid=0.30,      # ...and fewer midrange jumpers
    size_pull_inside=0.35,   # ...and more layups, floaters/push shots and hooks: x (1 + this * size)
    size_pop=0.4,            # pick-and-pop share drops this much for a 7-footer (rolls instead)
    size_rim_make=0.05,      # make % added to layups, floaters/push shots and hooks for a 7-footer
    pullup_skill=0.7,       # how much shootingOffDribble shrinks the pull-up cost (0.7: a 99 pays 30% of it)
    pull_cap=0.6,
    pull_mid=30.0,
    pull_k=7.0,
    pull_assist=0.4,         # a pull-up after a catch is still assisted this share of the time (one quick dribble)
    jumper_up=1.2,           # (threes)
    jumper_up_mid=1.35,      # midrange: elite midrange scorers separate more from the pack (rating points above the typical shooter count this much x shooter_strength)
    jumper_down=3.2,         # ...and points below count this much
    defender_strength=0.30,  # how much the primary defender lowers make %
    help_strength=0.10,      # the other four defenders
    attempt_spread=18.0,     # lower = attempt stats push shot choice harder
    iq_selection=0.6,        # how hard basketballIQ steers players to their best shots
    iq_floor=40.0,           # IQ at or below this gets no steering
    closeout=0.15,           # how hard defenses run elite shooters off the 3-pt line
    closeout_start=78.0,     # threeShooting above this starts getting closed out
    sag=0.55,                # the other way around: defenses sag off guards and wings who can't shoot and pack the
    sag_start=62.0,          # paint, so some of their drives become open jumpers (threeShooting below sag_start)
    sag_wing_from=84,        # (only perimeter players: none at 7'0", fading in until full at sag_wing_full and
    sag_wing_full=76,        # under; a big who can't shoot just stays near the rim)
    sag_rim=0.06,            # ...and his shots at the rim face a packed paint: make % lower by this much at full sag
    tall_hook_max=0.8,       # most of a 7-footer's close looks are hooks/push shots, not floaters
    both_routes=0.35,        # a big with a guard's speed too (Giannis): extra rim attempts
    usage_spread=13.0,       # lower = stars take more of the shots (rating points): top scorers ~19-21 shots
    share_cap=0.35,          # shot share (while on court) where the taper starts
    share_taper=9.0,         # how hard the taper bites past the cap
    turnover_rate=0.138,
    steal_share=0.58,
    off_foul_rate=0.075,      # non-shooting fouls per possession
    oreb_rate=0.29,
    team_rebound=0.10,      # misses that go out of bounds / team rebounds (nobody gets credit)
    long_reb_spread=1.9,     # missed threes: rebounds spread this much wider (guards and wings get more)
    reb_spread=17.0,         # how much the best rebounder on the floor grabs (lower = bigs get more)
    score_effect=0.003,      # make % shift per point of lead past the start (leader relaxes, trailer presses)
    score_effect_start=8,
    score_effect_cap=0.03,
    game_pace_sd=0.02,       # some games are just faster than others, for both teams
    pace_scale=1.03,          # all possession lengths (lower = faster league): about 100 possessions a game (2025-26)
    skill_scale=0.75,       # how much skill (shooter, defenders, spacing, plays) moves make %: 1 = full, real team gaps ~0.85
    league_make=0.035,      # nudge to every shot's make % (overall league scoring): 2025-26 is about 47% FG, 36% from three, 115 a game
    spacing_rim=0.03,      # make % per unit of teammate spacing on layups, floaters, dunks, post shots
    spacing_mid=0.012,     # same for midrange
    spacing_three=0.008,      # same for threes (fewer help defenders crowding the kickout)
    spacing_oreb=0.06,       # spaced-out lineups crash the glass less (per unit of lineup spacing)
    screen_effect=0.0012,    # make % per rating point of teammates' screens / passing / teamwork
    foul_scale=1.21,        # overall how often fouls get called: 2025-26 is about 23-24 free throws a game
    ft_make=0.015,          # free throws: rating + this (league about 78%, the guys who get to the line most aren't the best shooters)
    help_weights=(0.45, 0.30, 0.15, 0.10),   # at the rim, the best help defender counts most, then the next (two bigs help)
    foul_drawing=150.0,      # extra boost from foulDrawing alone (lower = bigger effect)
    confidence_effect=0.035,
    fatigue_effect=0.07,
    tired_weight=0.35,       # how much tiredness counts when the coach picks who plays
    drain=1.8,              # energy lost per possession on court
    recover=1.8,             # energy gained per possession on bench
    sub_margin=3.0,
    min_stint=300.0,         # seconds a player stays in after checking in (unless foul trouble)
    min_rest=120.0,          # seconds a player sits before he can come back
    return_energy=70.0,      # energy a bench player needs to check back in
    rotation_size=10,        # coach sticks to his top N players unless foul trouble forces more
)

# Fast breaks
FASTBREAK = dict(
    steal=0.55,              # chance a steal turns into a fast break
    dreb=0.14,               # ...a defensive rebound
    long_dreb=0.22,          # ...a defensive rebound off a missed three (long rebound)
    ft_dreb=0.04,            # ...a rebound off a missed free throw (defense is set)
    speed_k=10.0,            # how much the running team's speed matters (lower = more)
    getback_k=12.0,          # how much the other team's speed + hustle getting back matters
    rim_bonus=0.02,          # make % boost on transition layups / dunks (numbers advantage)
    three_bonus=0.0,        # make % boost on trail threes
    runner_shoots=0.45,      # after a steal, how often the player who stole it finishes
    foul_mult=0.7,           # shooting fouls on transition finishes vs. the same shot in the half court
    turnover_mult=0.5,       # fewer turnovers (no set defense to pressure)
    help_gone=0.5,           # share of help defense missing in transition
    defender_gone=0.25,      # share of the on-ball defender's effect missing
    dunk_share=0.15,          # base share of transition finishes that are dunks
    speed_pick_k=14.0,       # who gets the transition shot: speed (lower = the fastest guy gets more of them)...
    usage_pick=0.6,          # ...and how much the team's scorers still get the ball (share of the half-court lean)
)

# Play types (half court). base = how often a team with average personnel runs it.
PLAYS = {
    "pnr_handler": dict(name="P&R ball handler", base=0.24),
    "pnr_roll":    dict(name="P&R roll man",     base=0.10),
    "iso":         dict(name="Isolation",        base=0.09),
    "post":        dict(name="Post-up",          base=0.07),
    "spot":        dict(name="Spot-up",          base=0.27),
    "cut":         dict(name="Cut",              base=0.11),
    "off_screen":  dict(name="Off-screen",       base=0.12),
}
PLAY_TUNING = dict(
    personnel_k=20.0,        # how much the lineup's best fit for a play changes how often it's run (lower = more)
    actor_k=24.0,            # how much fit decides WHO runs the play (lower = more)
    actor_usage=0.85,        # how much usage still matters once the play picks its actor (1 = fully)
    kickout=0.25,            # P&R: how often the handler kicks it out instead of shooting
    star_pull=1.0,           # teams call post-ups and rolls for their scoring bigs: each point of the big's usage
                             # counts like this many points of fit when picking the play
    screen_effect=0.0008,    # make % per point of the screener's screenSetting above 70
    cut_bonus=0.0,           # extra make % on cuts
    post_assist=0.25,        # share of made post-ups credited to the entry pass
    iso_assist=0.0,
    # Playmaking: a player a play is run for decides whether to shoot or create for a teammate.
    # How often he gives it up: the play's base rate, scaled by how pass-first he is (pass_first) and basketballIQ.
    hub_pass={"post": 0.22, "iso": 0.08},   # average player (P&R handlers use "kickout" above the same way)
    hub_pf_k=18.0,           # each 18 points of pass_first above average: e x more passes
    hub_iq_k=40.0,           # IQ helps too, less
    assist_rate=0.985,       # share of made catch shots that get an assist, overall (league ~26.6 a team)
    assist_credit_k=11.0,    # spot-ups and cuts: who gets the assist, by passing (lower = more to the best passer)
    hub_knee=0.35,           # pass chances (P&R kickouts, post/iso passes) count in full up to here...
    hub_cap=0.65,            # ...then flatten toward this, so elite passers still pass more but even Jokic keeps plenty
    pass_quality=0.0008,     # make % on the shot he sets up, per point of his passing composite ("Assists")
    pass_turnover=0.035,     # chance a pass gets picked off / thrown away for an average passer...
    pass_turnover_k=25.0,    # ...less for great passers, more for bad ones
)
PLAY_CENTER = {"pnr_handler": 92, "screener": 82, "pnr_roll": 82, "iso": 88, "post": 82,
               "spot": 80, "cut": 80, "off_screen": 86}
# make % by play: defenses load up on the ball handler and isolations, cuts and rolls are cleaner looks
# (jumpers skip this: a three or midrange shot gets TUNING["pullup"] if it comes off the dribble instead)
PLAY_MAKE = {"pnr_handler": -0.045, "iso": -0.045, "post": -0.035, "spot": 0.0, "cut": -0.06, "pnr_roll": -0.03, "off_screen": 0.0}
# what each play's shots look like (multiplied by the shooter's own shot preferences)
PLAY_SHOTS = {
    "pnr_handler": {"mid": 0.30, "three": 0.30, "layup": 0.25, "close": 0.15},
    "kickout":     {"three": 0.60, "mid": 0.14, "close": 0.10, "layup": 0.10},
    "roll":        {"dunk": 0.40, "layup": 0.40, "close": 0.20},
    "pop":         {"three": 0.70, "mid": 0.30},
    "iso":         {"mid": 0.30, "three": 0.25, "layup": 0.22, "close": 0.10, "fade": 0.13},
    "post":        {"hook": 0.40, "fade": 0.22, "close": 0.15, "layup": 0.18, "dunk": 0.05},
    "spot":        {"three": 0.50, "mid": 0.18, "close": 0.12, "layup": 0.12},
    "cut":         {"layup": 0.60, "dunk": 0.30, "close": 0.10},
    "off_screen":  {"three": 0.50, "mid": 0.40, "close": 0.10},
}
# offensive styles: which plays they lean on
STYLE_PLAYS = {
    "dynamic": {},
    "driveandkick": {"pnr_handler": 1.3, "spot": 1.25, "iso": 0.8, "post": 0.7, "cut": 1.1},
    "paceandspace": {"spot": 1.35, "pnr_handler": 1.2, "post": 0.5, "iso": 0.9},
    "postheavy":    {"post": 2.2, "pnr_roll": 1.1, "spot": 0.85, "iso": 0.8},
    "heliocentric": {"iso": 1.8, "pnr_handler": 1.4, "spot": 1.1, "cut": 0.7, "off_screen": 0.6},
    "motion":       {"cut": 1.6, "off_screen": 1.6, "spot": 1.1, "iso": 0.5, "pnr_handler": 0.8},
}
# defensive styles: make % change for each play they face (their strengths and weaknesses)
STYLE_COUNTERS = {
    "dynamic": {},
    "dropcoverage":     {"pnr_handler": 0.025, "pnr_roll": -0.04},   # gives up pull-ups, walls off the roll
    "blitzandhustle":   {"pnr_handler": -0.03, "pnr_roll": 0.05},    # traps the handler, 4-on-3 for the roller
    "switcheverything": {"post": 0.03, "iso": 0.015, "pnr_roll": -0.03, "off_screen": -0.02},
    "zone":             {"spot": 0.02, "post": -0.03, "iso": -0.02, "cut": 0.01},
    "packline":         {"spot": 0.015, "pnr_roll": -0.02, "cut": -0.025},
}

# In-game injuries. Rates roughly follow NBA injury studies: with off-court absences (game_common.OFF_COURT)
# a team has about 17-20 a season, most of them a few days, a few of them the season.
INJURY = dict(
    rate=6.8e-6,             # chance per second on the floor for an average player (75 injuryResistance, fresh)
    resist_scale=40.0,       # every 40 points of injuryResistance below 75 multiplies the risk by e (~2.7x)
    tired=1.0,               # extra risk at 0 energy (+100%), scaled by how tired he is
    severity_scale=100.0,    # low resistance also means longer layoffs (22 resistance ~1.7x the days)
    worn=1.5,                # extra risk from low condition (season wear): +1.5% per point under 100
)
# Season load: injuries pile up as the season goes on. The game sets this before each game:
# 1.0 on opening night, rising to 1 + INJURY_LOAD by the last day of the regular season (playoffs stay there).
INJURY_LOAD = 0.5
SEASON_LOAD = 1.0
# player id -> rating points his coach adds when picking lineups (young guys on rebuilding teams; the game sets it
# before each game, see gm_season.youth_bonus). Your own team's plan ignores it.
YOUTH_BONUS = {}

# Condition (season wear, 0-100, kept by the game between games). A worn-down player starts the game
# below full energy and can't get all the way back on the bench: his energy tops out at
# 100 - cap_k * (100 - condition), so 90 condition = 94 energy at most.
CONDITION = dict(cap_k=0.6)

# Match importance (0-100, set by the game: playoffs, races, nothing to play for). Past 50, coaches
# shorten the bench and ride their starters, and both teams defend harder (slower, lower scoring).
# Each value is the full effect at importance 100.
BIG_GAME = dict(rotation=2,     # fewer players in the rotation
                minutes=4.0,    # higher minutes ceiling
                tired=0.35,     # less likely to sit a tired starter
                pace=0.03,      # longer possessions
                make=-0.008)    # tougher looks
# how long they're out: (chance, min days, max days)
INJURY_DAYS = [
    (0.38, 1, 4),       # day-to-day: bruises, minor sprains
    (0.28, 5, 14),      # sprained ankle, strained muscle
    (0.17, 15, 42),     # bad sprain, hamstring, broken finger
    (0.13, 43, 120),    # fracture, meniscus, high ankle sprain
    (0.04, 150, 330),   # ACL, Achilles: done for the season
]

# Game-day roster limits
ROSTER = dict(min_dressed=8, max_dressed=15)

# Your coaching plan (set in the game's Coaching screen): how much your bench order counts when
# the coach picks subs. The first guy off the bench gets this many rating points, then it shrinks
# down the list (the 6th guy and later get nothing extra). Energy still matters, so tired guys sit.
PLAN_BENCH_BONUS = 8.0

# Matchups: who guards whom, and what mismatches do
MATCHUP = dict(
    size_post=1.0,           # danger per inch a scorer is taller than his defender (x his inside skill)
    size_perim=0.5,          # danger per inch a defender is taller than a quick perimeter scorer
    quick_gap=0.3,           # danger per point a scorer is quicker than his defender
    star_weight=10.0,        # stars count more when assigning defenders (lower = more)
    quick_effect=0.0012,     # make % per point of quickness edge on drives (layups, floaters, dunks, pull-ups)
    quick_cap=0.05,          # max make % swing from quickness
    hunt=0.03,               # how hard offenses go at their best matchup (x team IQ)
    switch_rate=0.3,         # switching defenses end up in a different matchup this often
)

# End-of-game behavior (4th quarter and overtime only)
CRUNCH = dict(
    closing_time=300.0,      # last 5 minutes...
    closing_margin=10,       # ...within 10 points: coaches go to their closing five
    # Garbage time (4th quarter): the lead it takes to empty the bench shrinks as the clock runs down:
    # 15 + 1.5 per minute left: 33 to start the 4th, 27 with 8 left, 24 with 6, 21 with 4, 18 with 2
    garbage_base=15.0,
    garbage_per_min=1.5,
    garbage_back=8,          # once the bench is in, the starters only come back if the lead shrinks this much
    hold_time=35.0,          # tied or down 1-3 with this much left: hold for the last shot (and foul if behind)
    milk_time=120.0,         # leading in the last 2 minutes: run the clock down
    hurry_deficit=4,         # trailing by this much or more in the last 2 minutes: play fast
    foul_time=60.0,          # trailing by 4-10 in the last minute: foul on purpose
    foul_min=4,
    foul_max=10,
    timeout_time=60.0,       # trailing teams use timeouts in the last minute to set up plays
    star_last_shot=3.0,      # how much more likely the star takes the last shot
    heave_time=4.0,          # a possession starting with this little time left is a desperation heave
)

def ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


OT_SEC = 300.0       # overtimes: 5 minutes everywhere
NBA_THREE_LINE = 23.75   # feet (top of the arc): the line every shooter rating is built on


def period_length(q, periods=4, minutes=48.0):
    """Regulation periods split the game's minutes (NBA 4 x 12, college 2 x 20, FIBA 4 x 10), overtimes 5."""
    return minutes * 60.0 / periods if q <= periods else OT_SEC


def period_short(q, periods=4):
    """'1st Q' ... '4th Q' (or '1st H', '2nd H'), then '1st OT', '2nd OT' (Basketball Reference headers)."""
    return f"{ordinal(q)} {'H' if periods == 2 else 'Q'}" if q <= periods else f"{ordinal(q - periods)} OT"


def period_long(q, periods=4):
    """'1st quarter' ... '4th quarter' (or '1st half', '2nd half'), then '1st overtime', '2nd overtime'."""
    return f"{ordinal(q)} {'half' if periods == 2 else 'quarter'}" if q <= periods else f"{ordinal(q - periods)} overtime"


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------
def inches(text):
    feet, inch = text.replace('"', "").split("'")
    return int(feet) * 12 + int(inch or 0)


WINGSPAN_GUESS = 3      # a blank wingspan (never measured): his height + this many inches


def wingspan_in(row):
    """His wingspan in inches: the players tab's, or height + WINGSPAN_GUESS when it's blank."""
    w = (row.get("wingspan") or "").strip()
    return inches(w) if w else inches(row["height"]) + WINGSPAN_GUESS


def feet_text(n):
    """6'4 from inches (rounded to a whole inch: a player who's grown part of an inch shows the nearest one)."""
    n = int(round(n))
    return f"{n // 12}'{n % 12}"


def fill_birthday(row):
    """A known birth year with the month or day blank: filled the same way every time (from his name and year),
    so his age is about right and stays put."""
    y = (row.get("birthYear") or "").strip()
    if not y or ((row.get("birthMonth") or "").strip() and (row.get("birthDay") or "").strip()):
        return
    rng = random.Random(f"{row.get('firstName', '')} {row.get('lastName', '')}|{y}")
    if not (row.get("birthMonth") or "").strip():
        row["birthMonth"] = str(rng.randint(1, 12))
    if not (row.get("birthDay") or "").strip():
        row["birthDay"] = str(rng.randint(1, 28))


# ----- "-90" in a rating: we only roughly know it -----
# Rolled once when a new save starts (the save keeps the roll): his number is the most likely result, and each step
# away (up or down, same odds either way) is a bit less likely than the last (the draft's two-sided exponential).
# A roll past 0 or 100 is rolled again, so nobody piles up at the ends. Spread: leagues tab ratingSpread (6).
RATING_SPREAD = None

APPEARANCE = ("skinTone", "head", "eyes", "mouth", "hair", "hairColor", "beard", "nose", "accessory")     # players tab, for faces


def rating_columns(row):
    keys = list(row)
    try:
        return keys[keys.index("threeShooting"):keys.index("stamina") + 1]
    except ValueError:
        return []


def rating_spread():
    global RATING_SPREAD
    if RATING_SPREAD is None:
        RATING_SPREAD = 6.0
        try:
            import league_rules
            for r in league_rules.load()[0].values():
                v = (r.get("ratingSpread") or "").strip()
                if v:
                    RATING_SPREAD = float(v)
                    break
        except Exception:
            pass
    return RATING_SPREAD


def roll_rating(center, rng):
    center = min(100.0, max(0.0, center))
    spread = rating_spread()
    while True:
        v = round(center + rng.expovariate(math.sqrt(2) / spread) * (1 if rng.random() < 0.5 else -1))
        if 0 <= v <= 100:
            return float(v)


class Player:
    roster_version = 0      # goes up whenever anyone changes teams (League.team keeps rosters until then)

    @property
    def team(self):
        return self._team

    @team.setter
    def team(self, tid):
        self._team = tid
        Player.roster_version += 1

    def __init__(self, row):
        self.first, self.last = row_name(row, "playerName")
        self.name = f"{self.first} {self.last}".strip()
        self.id = int(row["playerID"])
        self.team = int(row["teamID"])
        self.number = row["number"]
        self.info = dict(row)    # every column as text from the sheet (nationality, birth date, ...) for player pages
        fill_birthday(self.info)
        self.height_in = inches(row["height"])
        self.wing_in = wingspan_in(row)
        self.wing_known = bool((row.get("wingspan") or "").strip())      # measured, not the +3 guess
        if not (row.get("wingspan") or "").strip():
            self.info["wingspan"] = feet_text(self.wing_in)
        self.stats = {}
        for k, v in row.items():
            try:
                self.stats[k] = float(v)
            except (TypeError, ValueError):
                pass
        self.stats.pop("overall", None)     # the sheet's overall column is for reading; the game works his out
        for k in APPEARANCE:                # what he looks like (gm_faces), not ratings
            self.stats.pop(k, None)
        unknown = [k for k in rating_columns(row) if self.stats.get(k, 0) < 0]
        if unknown:                 # "-90": about 90, rolled once when a new save starts (the save keeps the roll)
            rng = random.Random()
            for k in unknown:
                self.stats[k] = roll_rating(-self.stats[k], rng)
                self.info[k] = f"{self.stats[k]:.2f}".rstrip("0").rstrip(".")
        # physical stats on a rating-like scale so they can sit in the map
        self.stats["height"] = self.height_in * 4.0
        self.stats["wingspan"] = self.wing_in * 3.0
        self.stats["weight"] = float(row["weight"]) * 0.4
        self.comfort = {s: self.stats.get(s, 0.0) for s in SLOTS}
        # "healthy" (or blank) = available; anything else is the injury and he's out
        self.injury = (row.get("injured") or "").strip()
        self.injured = self.injury.lower() not in ("", "healthy")
        self.score = {}   # column -> composite, filled in by League

    def s(self, stat):
        return self.stats.get(stat, 0.0)


class Impact:
    """The statImpact tab: column -> list of (stat, weight)."""

    def __init__(self, path):
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        header = rows[0]
        self.columns = [c for c in header[1:] if c and c != "Notes"]
        self.links = {c: [] for c in self.columns}
        for r in rows[1:]:
            if not r or not r[0]:
                continue
            stat = r[0].strip()
            for c, cell in zip(header[1:], r[1:]):
                cell = cell.strip().replace("'", "").replace("−", "-")
                if c in self.links and cell:
                    sign = 1 if cell[0] == "+" else -1
                    self.links[c].append((stat, sign, len(cell)))


class League:
    def __init__(self, players_path, impact_path, coaches_path=None):
        self.coaches, self.assistants, self.front_office = load_staff(coaches_path or staff_file(os.path.dirname(players_path)))
        self.medical = {k[1]: v for k, v in list(self.front_office.items()) if isinstance(k, tuple)}
        self.front_office = {k: v for k, v in self.front_office.items() if not isinstance(k, tuple)}
        load_teams(os.path.join(os.path.dirname(players_path), "teams.csv"))
        with open(players_path, newline="", encoding="utf-8") as f:
            # a save's players tab also holds players the league doesn't (draft prospects...: pool = extra)
            self.players = [Player(r) for r in csv.DictReader(f)
                            if has_name(r) and (r.get("pool") or "league") == "league"]
        self.impact = Impact(impact_path)
        stat_names = {s for links in self.impact.links.values() for s, _, _ in links}
        self.mean = {s: sum(p.s(s) for p in self.players) / len(self.players) for s in stat_names}
        for p in self.players:
            self.rate_player(p)
        self.run_mean = sum(run_speed(p) for p in self.players) / len(self.players)
        self.quick_mean = sum(quickness(p) for p in self.players) / len(self.players)
        self.foot_mean = sum(foot_speed(p) for p in self.players) / len(self.players)
        self.back_mean = sum(getback(p) for p in self.players) / len(self.players)
        self.set_two_way()

    def team_staff(self, tid):
        """Everyone on a team's staff under the head coach: its assistants, then placeholders holding the open
        jobs up to the league's maxStaff (leagues tab)."""
        import league_rules
        cap, fill = league_rules.staff_rules(team_league(tid))
        real = list(self.__dict__.setdefault("assistants", {}).get(tid, []))
        key = (tid, cap, fill, tuple(id(c) for c in real), tuple(c.role for c in real))
        cache = self.__dict__.setdefault("_staff_cache", {})
        if cache.get(tid, (None,))[0] != key:
            need = max(0, cap - 1 - len(real))           # the head coach is one of the slots
            taken = [c.role for c in real]
            fills = []
            for i, role in enumerate(STAFF["fill_order"]):
                if len(fills) >= need:
                    break
                if role in taken:
                    taken.remove(role)
                    continue
                fills.append(staff_placeholder(tid, i, role, fill))
            cache[tid] = (key, real + fills)
        return cache[tid][1]

    def scout_staff(self, tid):
        """A team's scouting department (everyone in the front office but the GM), then placeholders holding the open
        jobs up to the league's maxScouts (leagues tab). Paid out of the same staff budget as the coaches."""
        import league_rules
        cap = league_rules.scout_cap(team_league(tid))
        fill = league_rules.staff_rules(team_league(tid))[1]
        real = [c for c in self.__dict__.get("front_office", {}).get(tid, []) if c.role != "generalManager"]
        key = (tid, cap, fill, tuple(id(c) for c in real), tuple(c.role for c in real))
        cache = self.__dict__.setdefault("_scout_cache", {})
        if cache.get(tid, (None,))[0] != key:
            taken = [c.role for c in real]
            fills = []
            for i, role in enumerate(SCOUTING["fill_order"]):
                if len(real) + len(fills) >= cap:
                    break
                if role in taken:
                    taken.remove(role)
                    continue
                fills.append(staff_placeholder(tid, 100 + i, role, fill))
            cache[tid] = (key, real + fills)
        return cache[tid][1]

    def scout_dept(self, tid):
        """The scouting department's score in each area (SCOUT_AREAS), before the GM."""
        staff = self.scout_staff(tid)
        out = {}
        for area, (stat, jobs) in SCOUT_AREAS.items():
            num = den = 0.0
            for c in staff:
                if c.role == "directorOfScouting":
                    w = SCOUTING["director_say"]
                else:
                    covers = [a for a, (_, js) in SCOUT_AREAS.items() if c.role in js]
                    if area not in covers:
                        continue
                    w = STAFF["spread"].get(len(covers), 0.6)
                num += (c.r(stat, 50) + (scout_home_edge(c, c.role, tid) if c.role in jobs else 0.0)) * w
                den += w
            out[area] = num / den if den else 50.0
        return out

    def medical_staff(self, tid):
        """A team's medical staff, then placeholders holding the open jobs up to the league's maxMedical."""
        import league_rules
        cap = league_rules.medical_cap(team_league(tid))
        fill = league_rules.staff_rules(team_league(tid))[1]
        real = list(self.__dict__.setdefault("medical", {}).get(tid, []))
        key = (tid, cap, fill, tuple(id(c) for c in real), tuple(c.role for c in real))
        cache = self.__dict__.setdefault("_medical_cache", {})
        if cache.get(tid, (None,))[0] != key:
            taken = [c.role for c in real]
            fills = []
            for i, role in enumerate(MEDICAL["fill_order"]):
                if len(real) + len(fills) >= cap:
                    break
                if role in taken:
                    taken.remove(role)
                    continue
                fills.append(staff_placeholder(tid, 300 + i, role, fill))
            cache[tid] = (key, real + fills)
        return cache[tid][1]

    def medical_scores(self, tid):
        """The medical staff's injuryPrevention and rehab (see medical_scores_of)."""
        return medical_scores_of(self.medical_staff(tid))

    def medical_mults(self, tid):
        """(injury odds, injury days, injuryResistance lost) multipliers from a team's medical staff (see MEDICAL)."""
        return medical_mults_of(self.medical_scores(tid))

    def gm(self, tid):
        """The team's general manager (front office), or None."""
        return next((c for c in self.__dict__.get("front_office", {}).get(tid, []) if c.role == "generalManager"), None)

    def staff_ratings(self, tid):
        """A team's coaching ratings by area (head coach + staff), what the game and development read."""
        return staff_areas(self.coaches.get(tid), self.team_staff(tid))

    def rate_player(self, p):
        """Everything the sim reads off a player's ratings: composites, shot lean, usage, role fits, overall."""
        for c in self.impact.columns:
            p.score[c] = self.composite(p, c)
        for c, skill in (("3P%", "threeShooting"), ("Mid%", "midrangeShooting")):
            for how, (prim, sec) in JUMPER_SPLIT.items():
                p.score[f"{c} {how}"] = self.mix(p, [skill if s == "shot" else s for s in prim], sec)
        p.lean = self.shot_lean(p)
        p.usage = shot_creation(p, self.mean)
        p.foul_draw = p.s("foulDrawing") - self.mean["foulDrawing"]
        # how much a player spaces the floor for teammates (1 unit = 10 points of threeShooting above average)
        p.spacing = (p.s("threeShooting") - self.mean["threeShooting"]) / 10
        # what he does for teammates besides shooting: screens, passing, teamwork (statImpact "Teammate scoring")
        p.helps = self.composite(p, "Teammate scoring", exclude={"threeShooting"})
        p.fit = play_fit(p)
        # overall keeps the original (perimeter) creation, so adding post scoring to usage doesn't re-rate anyone
        p.off_comp = shooting_quality(p) + 0.5 * creation_for_overall(p, self.mean)
        w = shot_weights(p)
        tot = sum(w.values())
        p.jump_share = sum(w[k] / tot * (1 - RIM_SHARE[k]) for k in w)   # how much of his game is jumpers
        p.def_comp = -(DEF_BLEND * p.score["Opp jumper %"] + (1 - DEF_BLEND) * p.score["Opp rim %"])
        p.overall = self.overall(p)

    def set_two_way(self):
        """Offense vs defense lean, relative to the league (0 = balanced like an average player)."""
        def z(vals):
            m = sum(vals) / len(vals)
            sd = (sum((x - m) ** 2 for x in vals) / len(vals)) ** 0.5 or 1.0
            return m, sd
        om, osd = z([p.off_comp for p in self.players])
        dm, dsd = z([p.def_comp for p in self.players])
        for p in self.players:
            p.two_way = (p.def_comp - dm) / dsd - (p.off_comp - om) / osd   # + = defense-first

    def refresh(self):
        """Re-rate everyone after ratings change (development). League averages stay fixed at
        what they were when the save started, so players aging or improving actually shows."""
        for p in self.players:
            self.rate_player(p)
        self.set_two_way()

    def composite(self, p, column, exclude=()):
        """Rating points above/below league average for one game outcome.
        ++ stats count for 70%, + and - stats share the other 30%."""
        prim, sec = [], []
        for stat, sign, size in self.impact.links[column]:
            if stat in exclude:
                continue
            dev = sign * (p.s(stat) - self.mean[stat])
            (prim if size >= 2 else sec).append(dev)
        avg = lambda xs: sum(xs) / len(xs)
        if prim and sec:
            return 0.7 * avg(prim) + 0.3 * avg(sec)
        if prim:
            return avg(prim)
        if sec:
            return avg(sec)
        return 0.0

    def mix(self, p, prim, sec):
        """Same 70/30 blend as composite(), for a hand-picked set of stats."""
        dev = lambda stat: p.s(stat) - self.mean[stat]
        return 0.7 * sum(map(dev, prim)) / len(prim) + 0.3 * sum(map(dev, sec)) / len(sec)

    def skill_edge(self, p, column):
        """How far above league average a player is at the core (++) skill for a shot."""
        devs = [sign * (p.s(stat) - self.mean[stat])
                for stat, sign, size in self.impact.links[column] if size >= 2]
        return sum(devs) / len(devs) if devs else 0.0

    def shot_lean(self, p):
        """basketballIQ: smart players lean into the shots they're best at.
        Uses each shot's ++ skill vs league average, so an average player keeps
        the league shot mix and a high-IQ specialist leans hard into his strengths."""
        iq = max(p.s("basketballIQ") - TUNING["iq_floor"], 0) / (100 - TUNING["iq_floor"])
        return {k: TUNING["iq_selection"] * iq * self.skill_edge(p, v["pct"]) / 10
                for k, v in SHOTS.items()}

    def overall(self, p):
        """His overall: only his own ratings and size (see overall_of)."""
        return overall_of(p)

    def team(self, team_id):
        """Everyone on a team. Rosters are kept between calls and rebuilt (one pass) only after someone
        changes teams or the player list changes."""
        key = (Player.roster_version, len(self.players), id(self.players))
        if getattr(self, "_rosters_key", None) != key:
            rosters = {}
            for p in self.players:
                rosters.setdefault(p.team, []).append(p)
                club = p.__dict__.get("assigned")      # on assignment: on his G League club's roster too
                if club:
                    rosters.setdefault(club, []).append(p)
            for club, extra in (self.__dict__.get("extra_rosters") or {}).items():
                rosters.setdefault(club, []).extend(extra)     # G League placeholders (gm_assign)
            self._rosters, self._rosters_key = rosters, key
        return list(self._rosters.get(team_id, ()))


# ----- overall: a judgment of his skill set, from his own ratings only -----
# Scoring (56 parts): five ways to score, graded 0-100. His best way counts 50%, then 25%, 15%, 5%, 5%, so a big
# isn't marked down for threes he never takes. Everything else (47 parts) is the same for everyone.
# Each grade is a weighted average of ratings; physical tools count inside the grades where they help.
OVERALL_SCORING = {
    "three":  {"threeShooting": .8, "freeThrow": .2},
    "pullup": {"midrangeShooting": .45, "shootingOffDribble": .45, "freeThrow": .1},
    "drive":  {"layup": .25, "speed": .15, "acceleration": .2, "verticalJump": .1, "foulDrawing": .15, "strength": .15},
    "inside": {"dunkAbility": .35, "closeShooting": .35, "verticalJump": .15, "strength": .15},   # + size, below
    "post":   {"postUpPower": .35, "postUpFinesse": .35, "strength": .15, "closeShooting": .15},
}
OVERALL_INSIDE_SIZE = 2.0          # finishing inside: + this per inch over 6'8"
OVERALL_RANKS = (.50, .25, .15, .05, .05)
OVERALL_SCORING_SHARE = 56
OVERALL_REST = {                   # (ratings, share)
    "playmaking":     ({"ballHandling": .30, "passAbility": .30, "courtVision": .25, "shiftiness": .15}, 16),
    "off ball":       ({"offBallOffense": .7, "screenSetting": .3}, 5),
    "perimeter D":    ({"onBallDefense": .5, "offBallDefense": .3, "stealAbility": .2}, 6),
    "interior D":     ({"blockAbility": .55, "defensePositioning": .45}, 5),
    "rebounding":     ({"reboundIQ": .5, "reboundHustle": .5}, 5),
    "mental":         ({"basketballIQ": .45, "teamWork": .20, "hustle": .15, "confidence": .10, "leadership": .10}, 7),
    "stamina":        ({"stamina": 1.0}, 3),
}
OVERALL_SCALE, OVERALL_BASE = 1.41, -22.07     # set once so the league's average and spread match the old overalls


def _grade(p, weights):
    return sum(p.s(k) * w for k, w in weights.items()) / sum(weights.values())


def scoring_grades(p):
    """{way to score: 0-100 grade}."""
    g = {k: _grade(p, w) for k, w in OVERALL_SCORING.items()}
    g["inside"] += OVERALL_INSIDE_SIZE * (p.height_in - 80)
    return g


def overall_of(p):
    """overall = OVERALL_SCALE x (56 parts scoring, best ways first + 47 parts the rest) / 103 + OVERALL_BASE,
    then the top bends (past OVERALL_KNEE each point counts for less, so 100 is only for an all-time great)."""
    ways = sorted(scoring_grades(p).values(), reverse=True)
    scoring = sum(w * g for w, g in zip(OVERALL_RANKS, ways))
    rest = sum(share * _grade(p, wts) for wts, share in OVERALL_REST.values())
    total = OVERALL_SCORING_SHARE + sum(share for _, share in OVERALL_REST.values())
    raw = OVERALL_SCALE * (OVERALL_SCORING_SHARE * scoring + rest) / total + OVERALL_BASE
    if raw > OVERALL_KNEE:
        room = 100.0 - OVERALL_KNEE
        raw = OVERALL_KNEE + room * (1 - math.exp(-(raw - OVERALL_KNEE) / room))
    return raw


def run_speed(p):
    return (p.s("speed") + p.s("acceleration")) / 2


def getback(p):
    return (p.s("speed") + p.s("acceleration") + p.s("hustle")) / 3


def play_fit(p):
    """How good a player is at each role (rating scale)."""
    s = p.s
    return {
        "pnr_handler": (s("ballHandling") + s("shootingOffDribble") + s("courtVision")) / 3,
        "screener": s("screenSetting"),
        "roll": (s("screenSetting") + s("verticalJump") + s("dunkAbility") + s("layup") + s("offBallOffense")) / 5,
        "pop": (s("screenSetting") + 2 * s("threeShooting")) / 3,
        "iso": (quickness(p) + s("shootingOffDribble") + s("shiftiness")) / 3,
        "post": (max(s("postUpPower"), s("postUpFinesse")) + s("strength")) / 2,
        "spot": (2 * s("threeShooting") + s("offBallOffense")) / 3,
        "cut": (s("offBallOffense") + s("speed") + s("basketballIQ")) / 3,
        "off_screen": (s("threeShooting") + s("offBallOffense")) / 2,
    }


def quickness(p):
    """Getting past a defender: speed, burst, shake, handle."""
    return (p.s("speed") + p.s("acceleration") + p.s("shiftiness") + p.s("ballHandling")) / 4


def foot_speed(p):
    """Staying in front: speed, burst, and on-ball defense."""
    return (p.s("speed") + p.s("acceleration")) / 2 + (p.s("onBallDefense") - 75) * 0.3


def inside_skill(p):
    return max(p.s("postUpPower"), p.s("postUpFinesse"), p.s("closeShooting"))


def big_size(p):
    """0 at 6'6" and under, 1 at 7'0" and up: how much his size changes things around the basket."""
    return max(0.0, min(1.0, (p.height_in - 78) / 6))


def tall_share(p):
    """0 at 6'4" and under, up to tall_hook_max at 7'0"+: how much a player plays like a big in close."""
    return max(0.0, min(TUNING["tall_hook_max"], (p.height_in - 76) / 10))


def layup_attempts(p):
    """Two ways to the rim: speed (guards, slashers) and size and strength (bigs bulling in, sealing,
    dump-offs). The size route counts more the taller he is (none at 6'4", fully at 7'0").
    He uses whichever route is better, and a big who also has the speed (Giannis) gets a bonus for both."""
    speed = p.score["LayupA"]
    size = p.score["BigLayupA"]
    t = max(0.0, min(1.0, (p.height_in - 76) / 8))
    blend = (1 - t) * speed + t * size
    return max(speed, blend) + TUNING["both_routes"] * t * max(0.0, min(speed, size))


def sag_share(p):
    """How much defenses sag off him (0..1): a guard or wing who can't shoot gets dared to. Defenders sit in the
    paint, so some of his drives and cuts turn into the open jumpers they're giving him, and the ones that still
    get to the rim run into more bodies. Bigs who can't shoot are left alone (they live near the rim anyway)."""
    short = max(0.0, TUNING["sag_start"] - p.s("threeShooting"))
    wing = max(0.0, min(1.0, (TUNING["sag_wing_from"] - p.height_in) / (TUNING["sag_wing_from"] - TUNING["sag_wing_full"])))
    return wing * (1 - math.exp(-TUNING["sag"] * short / 10)) if short and wing else 0.0


def shot_weights(p):
    sp = TUNING["attempt_spread"]
    att = {k: p.score[v["att"]] for k, v in SHOTS.items()}
    # getting to the rim: small players get there with speed, bigs with strength and power (bulling in,
    # sealing, dump-offs, putbacks). The taller he is, the more it's the big man's way.
    att["layup"] = layup_attempts(p)
    tall = tall_share(p)
    w = {k: v["freq"] * math.exp(att[k] / sp + p.lean.get(k, 0.0))
         for k, v in SHOTS.items()}
    # Closeouts: defenders run elite shooters off the line, so some of their
    # threes turn into drives (layups, floaters, pull-up midrange).
    edge = max(0.0, p.s("threeShooting") - TUNING["closeout_start"])
    if edge:
        moved = w["three"] * (1 - math.exp(-TUNING["closeout"] * edge / 10))
        w["three"] -= moved
        drive = {"layup": 0.45, "close": 0.30, "mid": 0.25}
        for k, share in drive.items():
            w[k] += moved * share
    # Floaters are a small man's shot. In close, the taller the player, the more of those looks
    # become hooks and push shots over the top instead (none at 6'4", half at 6'9", most at 7'0" and up).
    if tall:
        moved = w["close"] * tall
        w["close"] -= moved
        w["hook"] += moved
    return w


INSIDE_SHOTS = ("close", "layup", "hook", "fade")
# Defense has two sides: perimeter D ("Opp jumper %": staying in front, closing out, contesting jumpers) and
# rim D ("Opp rim %": help, size, verticality, shot-blocking threat). How much of each a shot faces:
DEF_BLEND = 0.5     # overall / defensive rating: half perimeter D, half rim D
RIM_SHARE = {"three": 0.0, "mid": 0.0, "fade": 0.3, "close": 0.7, "hook": 0.7, "layup": 1.0, "dunk": 1.0}


def shot_defense(d, kind):
    """A defender's effect on this kind of shot (rating points, negative = lowers make %)."""
    r = RIM_SHARE[kind]
    return r * d.score["Opp rim %"] + (1 - r) * d.score["Opp jumper %"]


def reach(p):
    """Standing reach, roughly: height and wingspan together (inches)."""
    return (p.height_in + p.wing_in) / 2
# Putbacks: after an offensive rebound, the rebounder sometimes goes straight back up instead of resetting.
# How often: statImpact "PutbackA" (rebounding, size, bounce, aggressiveness). How well: "Putback%".
PUTBACK = dict(
    base=0.30,       # chance an average player goes right back up after his offensive rebound
    spread=20.0,     # how much PutbackA moves that (rating points)
    cap=0.75,
    long=0.35,       # long rebounds (off threes) are out on the floor: much less often
    dunk=0.30,       # share of putbacks that are dunks for an average dunker
    make=-0.12,      # off-balance, in traffic, defense already there: harder than a normal look at the rim
)
# a layup or dunk out of a post-up is a power move, not a drive: it uses its own composite (no speed)
POST_FINISH = {"layup": "PostLayup%", "dunk": "PostDunk%"}


def jumper_score(kind, score):
    """Threes and midrange: the shooter's rating vs a typical jump shooter, worse counting more than better
    (see jumper_center / jumper_up / jumper_down in TUNING). Other shots pass straight through."""
    if kind not in JUMPERS:
        return score
    score -= TUNING["jumper_center"]
    up = TUNING["jumper_up_mid"] if kind == "mid" else TUNING["jumper_up"]
    return score * (up if score > 0 else TUNING["jumper_down"])


JUMPERS = ("three", "mid")


def pull_chance(p, mean):
    """On a catch, the chance a creator puts it on the floor and pulls up instead (see TUNING pull_*)."""
    dev = lambda stat: p.s(stat) - mean[stat]
    creator = (0.5 * dev("shootingOffDribble") + 0.25 * dev("ballHandling") + 0.25 * dev("shiftiness")
               + 0.5 * max(0.0, p.usage))
    return TUNING["pull_cap"] / (1 + math.exp(-(creator - TUNING["pull_mid"]) / TUNING["pull_k"]))


def shot_strength(kind):
    return TUNING["inside_strength"] if kind in INSIDE_SHOTS else TUNING["shooter_strength"]


def post_shot_weights(p):
    """What a player looks for once he has the ball on the block: hooks and push shots, fadeaways,
    floaters, and going all the way to the rim (layup or dunk) if he's strong enough to get there."""
    sp = TUNING["attempt_spread"]
    w = {k: math.exp(p.score[SHOTS[k]["att"]] / sp + p.lean.get(k, 0.0)) for k in ("hook", "fade", "close")}
    for k, col in POST_FINISH.items():
        w[k] = math.exp(p.score[col] / sp)
    return w


def make_chance_open(p, kind):
    v = SHOTS[kind]
    return v["base"] + shot_strength(kind) * p.score[v["pct"]] / 100


def expected_points(p):
    w = shot_weights(p)
    tot = sum(w.values())
    return sum(w[k] / tot * make_chance_open(p, k) * SHOTS[k]["pts"] for k in w)


def shooting_quality(p):
    """How far above baseline a player shoots, over his own shot mix (rating points)."""
    w = shot_weights(p)
    tot = sum(w.values())
    # inside shots count by how much they really move make % (inside_strength vs shooter_strength)
    return sum(w[k] / tot * p.score[SHOTS[k]["pct"]] * shot_strength(k) / TUNING["shooter_strength"] for k in w)


# Jumpers (threes and midrange) split by how the shot comes. ("++" stats, "+" stats); "shot" = the shot's own rating.
#   catch: a spot-up. Pure shooting, plus moving without the ball and nerve.
#   pull:  off the dribble. Shooting off the bounce counts as much as the shot itself, and the handle,
#          shiftiness and burst to create space help.
# No basketballIQ here: IQ already picks which shots a player takes (shot_lean), it doesn't make them go in.
JUMPER_SPLIT = {
    "catch": (["shot"], ["offBallOffense", "confidence"]),
    "pull":  (["shot", "shootingOffDribble"], ["ballHandling", "shiftiness", "speed", "acceleration", "confidence"]),
}

OVERALL_KNEE = 93.0    # overall above this gets squeezed toward 100 (see League.overall)
INSIDE_CREATE = 1.0     # how much post scoring counts toward creating your own shot (1 = same as off the dribble)


def pass_first(p, mean):
    """How much more than average he'd rather pass than shoot (rating points, 0 = average).
    Comes from his skills, not a tendency rating: how good his passes are, against how good his own
    shot is (a great passer who's a so-so scorer gives it up most), plus teamWork for unselfishness."""
    dev = lambda stat: p.s(stat) - mean[stat]
    passing = (dev("courtVision") + dev("passAbility")) / 2
    scoring = (dev("threeShooting") + dev("midrangeShooting") + dev("closeShooting") + dev("layup")
               + dev("shootingOffDribble")) / 5
    return 0.35 * dev("teamWork") + 0.65 * passing - 0.35 * scoring


def soft_cap(x):
    """Pass chance with a soft ceiling: full value up to hub_knee, then it bends toward hub_cap.
    A hard cap made every great passer the same; this keeps a 99 passer ahead of a 90 one."""
    k, c = PLAY_TUNING["hub_knee"], PLAY_TUNING["hub_cap"]
    if x <= k:
        return x
    return k + (c - k) * (1 - math.exp(-(x - k) / (c - k)))


def creation_for_overall(p, mean):
    """The old usage formula, kept only so overall ratings don't move when usage is retuned."""
    create = (p.s("shootingOffDribble") + p.s("ballHandling") + p.s("shiftiness")) / 3
    create_mean = (mean["shootingOffDribble"] + mean["ballHandling"] + mean["shiftiness"]) / 3
    return (0.55 * shooting_quality(p) + 0.25 * (create - create_mean)
            + 0.20 * (p.s("confidence") - mean["confidence"]) - 0.25 * pass_first(p, mean))


def shot_creation(p, mean):
    """Usage: how much a player looks for his own shot (rating points above average).
    Three questions: can he get a shot (handle and pull-up, or post moves for bigs), is he good at
    making it (shooting quality), and does he want to (aggressiveness, confidence). Pass-first players
    (great passers, high teamWork) give some of it back."""
    create = (p.s("shootingOffDribble") + p.s("ballHandling") + p.s("shiftiness")) / 3
    create_mean = (mean["shootingOffDribble"] + mean["ballHandling"] + mean["shiftiness"]) / 3
    inside = (max(p.s("postUpPower"), p.s("postUpFinesse")) + p.s("closeShooting")) / 2
    inside_mean = (max(mean["postUpPower"], mean["postUpFinesse"]) + mean["closeShooting"]) / 2
    return (0.35 * shooting_quality(p)
            + 0.35 * max(create - create_mean, INSIDE_CREATE * (inside - inside_mean))
            + 0.30 * (p.s("aggressiveness") - mean["aggressiveness"])
            + 0.10 * (p.s("confidence") - mean["confidence"])
            - 0.25 * pass_first(p, mean))


# ---------------------------------------------------------------------------
# Coaching
# ---------------------------------------------------------------------------
# Offensive styles. shot = multipliers on how often each shot gets picked.
# Anything left out is 1.0 (no change), so Dynamic is the plain baseline.
OFFENSE_STYLES = {
    # Balanced (Oct 2026) for a modern league: every team tried every style against the league's real coaches.
    # Averaged over all 13 teams, Dynamic, Drive and Kick, Pace and Space, Heliocentric and Motion land within
    # about half a point a game of each other. Inside Out trails by about a point and a half on purpose (too
    # few threes for today's game) but still pays off for a team built around a great post big.
    # Past that, what a style is worth comes from fit: Motion for smart passers and cutters, Heliocentric for
    # one star who can carry it, and so on.
    "dynamic": {},
    # more drives and kickout threes, more assists / more turnovers, needs shooters
    "driveandkick": dict(transition=1.1, shot={"layup": 1.2, "close": 1.15, "dunk": 1.2, "mid": 0.75, "three": 1.1},
                         kick_to_shooters=0.4, catch=1.1, turnover=1.08, foul=1.05),
    # fast, lots of threes / fewer offensive rebounds, lives and dies by the three
    "paceandspace": dict(transition=1.35, pace=12.5, shot={"three": 1.3, "mid": 0.75, "fade": 0.6, "hook": 0.6},
                         oreb=0.85),
    # feeds the bigs, hooks, fades, free throws / slow, doubles cause turnovers, few threes
    "postheavy": dict(transition=0.6, pace=13.4, feed_bigs=1.1, shot={"hook": 1.7, "fade": 1.5, "close": 1.15, "three": 0.68},
                      turnover=1.16, foul=1.12, oreb=1.1),
    # everything through the star / star tires faster, role players colder, fewer assists
    "heliocentric": dict(transition=0.9, usage=0.8, share_cap=0.04, star_drain=1.2, role_make=-0.003, catch=0.85),
    # shots spread out, more assists, fewer turnovers / fewer free throws, stars shoot less,
    # deeper into the clock (more late-clock misses and shot clock violations)
    "motion": dict(transition=0.85, pace=13.4, usage=1.12, share_cap=-0.02, catch=1.15, turnover=0.93, foul=0.9,
                   shot_clock=0.006),
}

# Defensive styles. opp_shot / opp_make change what the OTHER team gets.
DEFENSE_STYLES = {
    # Balanced (Oct 2026) the same way as the offenses, but for a modern league on purpose not dead even:
    # Dynamic, Switch, Blitz and Drop (today's main schemes) land within about half a point a game of each
    # other on average, Pack Line about a point worse (modern spacing punishes it) and a full-time Zone about
    # two points worse. Both still pay off against teams that can't shoot.
    "dynamic": {},
    # fewer open threes / bigs caught on guards (and guards on bigs) after switches
    "switcheverything": dict(opp_shot={"three": 0.95}, opp_make={"three": -0.005}, switch=True),
    # traps the ball: more steals and turnovers / more fouls, open shots when it fails
    "blitzandhustle": dict(opp_turnover=1.15, steal_share=0.05, foul=1.1, opp_make_all=0.006),
    # protects the rim / gives up midrange
    "dropcoverage": dict(opp_shot={"mid": 1.3, "layup": 0.9, "dunk": 0.9},
                         opp_make={"layup": -0.015, "close": -0.012, "dunk": -0.015, "mid": 0.025}),
    # packs the paint / gives up threes
    "packline": dict(opp_shot={"layup": 0.85, "close": 0.85, "dunk": 0.85, "three": 1.25},
                     opp_make={"layup": -0.02, "close": -0.02, "three": 0.015}),
    # fewer drives and post-ups / more threes allowed, worse rebounding
    "zone": dict(opp_shot={"layup": 0.8, "hook": 0.75, "fade": 0.75, "three": 1.2},
                 opp_make={"three": 0.005, "layup": -0.01}, opp_oreb=1.1),
}

COACH_TUNING = dict(
    ato_bonus=0.02,          # extra make % on the first shot after a timeout
    timeout_lift=0.5,        # how much a timeout snaps slumping players out of it (0..1)
)

# Coaching attributes (the staff tab, 0-100). Each one works off (rating - neutral) / span: 50 is an average
# coach (no effect), 80 gives the full effect below, 20 the same the other way. NBA head coaches are the best in
# the world (mostly 65-95), so their teams get real boosts, and a bum (30s, 40s) hurts.
# A blank cell is a random 0-50 (we don't know much about him, so assume he's not good at it).
COACH_HEAD = ("offensiveKnowledge", "defensiveKnowledge", "gamePrep", "development", "lockerRoomManagement",
              "motivating", "demanding", "adaptability", "conditioning")
COACH_ASSISTANT = ("shotCoaching", "skillsCoaching", "bigManCoaching")
COACH_ATTRS = COACH_HEAD + COACH_ASSISTANT
# front office (GMs, later scouts): talent evaluation, business (contracts, trades, the cap), risk taking (a tendency:
# Morey-style big swings vs sitting tight)
FRONT_ATTRS = ("talentEvaluation", "characterEvaluation", "analytics", "business", "riskTaking")
# medical (the medical staff): keeping players healthy, and getting them back
MEDICAL_ATTRS = ("injuryPrevention", "rehab")
STAFF_ATTRS = COACH_ATTRS + FRONT_ATTRS + MEDICAL_ATTRS
COACH = dict(
    neutral=50.0, span=30.0, floor=-2.0,
    blank_low=0, blank_high=50,      # (old: a blank rating was 0-50; now see BLANK_CURVE)
    made_below_rep=5, made_spread=7,  # a coach the game makes (new assistants): skills around reputation - 5
    # offensiveKnowledge / defensiveKnowledge: make % for his team's shots / taken off the other team's
    offense_make=0.003, defense_make=0.003,
    scheme=0.3,           # defensiveKnowledge: his scheme's strengths get this much stronger, its holes this much smaller
    # gamePrep: he's watched their film. On D, the plays the other team's offensive style leans on are taken away
    # (make % per unit of lean, e.g. motion leans 0.6 on cuts). On O, he attacks the other scheme's holes and
    # dodges its strengths. Counts more in big games (playoffs, Finals).
    prep_style=0.015, prep_scheme=0.3, prep_big=1.0,
    dev=0.10, dev_young=24, dev_old=0.5,   # development: growth +-10% per 30 points, half for players 24 and older
    locker=0.01,          # lockerRoomManagement: slumps fade this much faster per stretch
    motivate_timeout=0.5,  # motivating: timeouts lift slumping players this much more
    motivate_trail=0.004,  # ...make % when behind in the 4th / OT
    motivate_big=0.004,    # ...make % at importance 100
    demand_hustle=1.0,     # demanding: getting back on D (rating points)
    demand_oreb=0.01, demand_steal=0.002,   # ...offensive rebounds, steals
    demand_minutes=1.0, demand_rotation=0.6, demand_tired=0.05,  # ...rides his starters
    demand_drain=0.04,     # ...and wears them down a bit faster
    adapt_hot=3.0,         # adaptability: rides the hot hand (value per point of confidence, above 50 only)
    adapt_run=2,           # ...calls timeout this many points sooner into a run (9-0 at 50)
    adapt_half=0.015,       # ...at halftime takes away the other team's best play type (make %, above 50 only)
    adapt_lead=0.5,        # ...his team doesn't relax with a big lead
    conditioning=0.10,     # conditioning: energy drain on the floor (recovery isn't changed)
)

# A blank staff rating is rolled: 100 x U^p (U uniform 0..1, the same roll every time for him; saved after that).
# p by what he does (his role's group) and what's missing (the stat's group): 0.6 = commonly decent (avg 62, 38% 75+),
# 0.8 = a scout's front office stats (avg 56, 30% 75+), 1 = coin flip (avg 50), 1.3 = a head coach's specialties (avg 43, 20% 75+, 8% 90+), 2 = rare (avg 33, 13% 75+), 3 = very rare (9% 75+), 50 = almost never (1.4% 50+, 0.6% 75+).
BLANK_CURVE = {
    "head":      {"head": 0.6, "specialty": 1.3, "front": 2.0, "medical": 50.0},
    "assistant": {"head": 1.0, "specialty": 0.8, "front": 3.0, "medical": 50.0},
    "front":     {"head": 2.0, "specialty": 2.5, "front": 0.6, "medical": 50.0},
    "scout":     {"head": 2.5, "specialty": 3.0, "front": 0.8, "medical": 80.0},
    "medical":   {"head": 50.0, "specialty": 50.0, "front": 50.0, "medical": 0.6},
}
ROLE_GROUP = {"headCoach": "head", "generalManager": "front", "directorOfScouting": "scout", "localScout": "scout",
              "internationalScout": "scout", "proScout": "scout", "analyst": "scout",
              "headTrainer": "medical", "physicalTherapist": "medical", "sportsScientist": "medical"}


def blank_roll(name, role, stat):
    """A blank staff rating (see BLANK_CURVE)."""
    group = ROLE_GROUP.get(role, "assistant")
    kind = ("front" if stat in FRONT_ATTRS else "specialty" if stat in COACH_ASSISTANT else
            "medical" if stat in MEDICAL_ATTRS else "head")
    p = BLANK_CURVE.get(group, BLANK_CURVE["assistant"])[kind]
    if stat == "riskTaking":          # a personality, not a skill: anyone can be a gambler
        p = 1.0
    u = random.Random(f"{name}|{stat}|blank").random()
    return float(round(100 * u ** p))


# Staff. Every coach has the same ratings; his role (the staff tab's role column) is the job he holds right now,
# and decides which areas he works. A team's rating in an area blends its head coach with the assistants working
# it: quality over quantity (a bad second guy drags the area down), and a coach spread over more areas has less say
# in each. The head coach also covers anything nobody else does.
# front office roles (GM and the scouting department): not part of the coaching staff
FRONT_OFFICE = ("generalManager", "directorOfScouting", "localScout", "internationalScout", "proScout", "analyst")
STAFF_ROLES = {
    "generalManager": (),
    "headCoach": (),
    "leadAssistant": ("adaptability", "gamePrep", "lockerRoomManagement"),
    "offensiveCoordinator": ("offensiveKnowledge",),
    "defensiveCoordinator": ("defensiveKnowledge",),
    "playerDevelopment": ("development", "skillsCoaching"),
    "shootingCoach": ("shotCoaching",),
    "skillsCoach": ("skillsCoaching",),
    "bigsCoach": ("bigManCoaching",),
    "videoCoordinator": ("gamePrep",),
    "strengthConditioning": ("conditioning",),
    # the scouting department (front office): what each job uses (see gm_staffmarket.role_fit)
    "directorOfScouting": ("talentEvaluation", "characterEvaluation", "analytics"),
    "localScout": ("talentEvaluation", "characterEvaluation"),
    "internationalScout": ("talentEvaluation", "characterEvaluation"),
    "proScout": ("talentEvaluation",),
    "analyst": ("analytics",),
    # the medical staff: what each job uses
    "headTrainer": ("injuryPrevention", "rehab"),
    "physicalTherapist": ("rehab",),
    "sportsScientist": ("injuryPrevention",),
}
MEDICAL_ROLES = ("headTrainer", "physicalTherapist", "sportsScientist")

# The medical staff: the head trainer is the base (head_say), the physical therapists add to rehab, the sports
# scientists to injury prevention. Open jobs (up to the leagues tab's maxMedical) are placeholders at staffFill.
# Paid out of the same staff budget. Effects use (score - 50) / 30 like coaching (100 = +1.67, 20 = -1):
#   injury odds x (1 - prevent x e), injury days x (1 - length x e), the injuryResistance an injury costs x (1 - resist x e)
MEDICAL = dict(head_say=2.0, prevent=0.12, length=0.10, resist=0.25, floor=0.4,
               fill_order=["headTrainer", "physicalTherapist", "sportsScientist", "physicalTherapist", "sportsScientist"])

# The scouting department. A team's score in each area = its director (the base, say director_say) blended with the
# scouts whose JOB covers that area (a scout only helps the areas his job covers: an international scout great at
# analytics doesn't help analytics, an analyst does). The GM then decides off that: final = dept x (1 - gm_share) +
# GM x gm_share. Open jobs (up to the leagues tab's maxScouts) are placeholders at the league's staffFill. Scouts are
# paid out of the same staff budget as the coaches.
SCOUT_AREAS = {      # area: (the stat it uses, the jobs that work it)
    "localTalent": ("talentEvaluation", ("localScout",)),
    "intlTalent": ("talentEvaluation", ("internationalScout",)),
    "proTalent": ("talentEvaluation", ("proScout",)),
    "character": ("characterEvaluation", ("localScout", "internationalScout")),
    "analytics": ("analytics", ("analyst",)),
}
SCOUTING = dict(director_say=2.0, gm_share=0.25,
                home_edge=5.0,      # a foreign international scout / a home-grown local scout: + this to his work
                fill_order=["directorOfScouting", "localScout", "internationalScout", "proScout", "analyst",
                            "localScout", "internationalScout", "proScout", "analyst"])
STAFF = dict(
    spread={1: 1.0, 2: 0.85, 3: 0.7},   # an assistant's say in each area: working 1 / 2 / 3 areas
    # the head coach's own say in an area next to an assistant's 1.0 (motivating and demanding are his alone)
    head_say=dict(offensiveKnowledge=2.0, defensiveKnowledge=2.0, gamePrep=2.0, development=1.5,
                  lockerRoomManagement=3.0, adaptability=3.0, conditioning=1.0,
                  shotCoaching=0.25, skillsCoaching=0.25, bigManCoaching=0.25),
    # the jobs a short staff fills with placeholders (in this order, up to the league's maxStaff)
    fill_order=["leadAssistant", "playerDevelopment", "videoCoordinator", "strengthConditioning",
                "defensiveCoordinator", "offensiveCoordinator", "shootingCoach", "playerDevelopment", "bigsCoach",
                "skillsCoach", "videoCoordinator"],
    fill_spread=6,       # a placeholder's ratings in his areas: the league's staffFill +- this (sd)
    # development: the skills each area grows. Growth is +-dev_skill per 30 points of the team's rating in the area
    # against the top league's average staff (conditioning also slows the body's decline with age)
    dev_skill=0.12,
)
STAFF_SKILLS = {
    "shotCoaching": ("threeShooting", "midrangeShooting", "freeThrow", "shootingOffDribble", "closeShooting"),
    "skillsCoaching": ("ballHandling", "shiftiness", "passAbility", "courtVision", "layup", "foulDrawing"),
    "bigManCoaching": ("postUpFinesse", "postUpPower", "reboundIQ", "reboundHustle", "blockAbility", "screenSetting"),
    "defensiveKnowledge": ("onBallDefense", "offBallDefense", "defensePositioning", "stealAbility"),
    "offensiveKnowledge": ("basketballIQ", "offBallOffense"),
    "conditioning": ("strength", "stamina", "speed", "acceleration", "verticalJump"),
}



ROTATION_SIZES = {"tight": 8, "short": 9, "normal": 10, "deep": 11, "verydeep": 12}
ROTATION_TIRED = {"tight": 0.5, "short": 0.75, "normal": 1.0, "deep": 1.2, "verydeep": 1.4}
# Soft minutes ceiling: a short rotation means fewer bench guys, not 44-minute nights. Once a player is
# ahead of this pace (with some slack early in the game, none by the end) the coach starts looking to sit him.
MINUTES_CAP = {"tight": 40, "short": 38, "normal": 38, "deep": 36, "verydeep": 34}
MINUTES_SLACK = 8.0       # minutes of leeway at tip-off, shrinking to 0 at the end of regulation
MINUTES_OVER = 6.0        # value lost per minute over the allowed pace


# sheet dropdown names that differ from the sim's names
STYLE_ALIASES = {"heliocentricisolation": "heliocentric", "insideout": "postheavy",
                 "paintprotection": "packline", "zoneheavy": "zone",
                 "veryshort": "tight", "shorter": "short", "verydeep": "verydeep"}


def style_key(text):
    key = (text or "").replace(" ", "").replace("_", "").replace("-", "").lower()
    return STYLE_ALIASES.get(key, key)


def row_name(row, old_key):
    """(first, last) from a row's firstName / lastName columns (falls back to an old one-column name)."""
    first, last = (row.get("firstName") or "").strip(), (row.get("lastName") or "").strip()
    if not (first or last):
        parts = (row.get(old_key) or "").strip().split(" ", 1)
        first, last = parts[0], parts[1] if len(parts) > 1 else ""
    return first, last


def has_name(row):
    return bool((row.get("firstName") or "").strip() or (row.get("lastName") or "").strip()
                or (row.get("playerName") or row.get("coachName") or "").strip())


# old coach attribute columns, ignored if an older save still has them
DROPPED_COACH_COLUMNS = {"defensiveBias", "guardBias", "wingBias", "bigManBias", "rotationPreference", "intensity",
                         "friendliness", "starBias", "playerDevelopment", "playCallingSkill", "inspireAbility",
                         "restPreference"}


class Coach:
    def __init__(self, row=None):
        row = row or {}
        self.first, self.last = row_name(row, "coachName")
        self.name = f"{self.first} {self.last}".strip() or "Default coach"
        self.team = int(row.get("teamID") or 0)
        self.role = (row.get("role") or "").strip() or "headCoach"
        self.role = {"collegeScout": "localScout"}.get(self.role, self.role)      # renamed (old saves)
        self.nationality = (row.get("nationality") or "").strip()
        if self.role not in STAFF_ROLES:
            print(f"Unknown staff role '{self.role}' for {self.name}, using headCoach")
            self.role = "headCoach"
        self.offense = style_key(row.get("offensiveCoachingStyle") or "Dynamic")
        self.defense = style_key(row.get("defensiveCoachingStyle") or "Dynamic")
        if self.offense not in OFFENSE_STYLES:
            print(f"Unknown offensive style '{row.get('offensiveCoachingStyle')}' for {self.name}, using Dynamic")
            self.offense = "dynamic"
        if self.defense not in DEFENSE_STYLES:
            print(f"Unknown defensive style '{row.get('defensiveCoachingStyle')}' for {self.name}, using Dynamic")
            self.defense = "dynamic"
        self.rotation = "normal"
        self.ratings = {}
        for k, v in row.items():
            if k in DROPPED_COACH_COLUMNS:
                continue
            try:
                self.ratings[k] = float(v)
            except (TypeError, ValueError):
                pass
        self.fill_ratings(row)
        self.fill_birthday()
        self.o = OFFENSE_STYLES[self.offense]
        self.d = DEFENSE_STYLES[self.defense]

    def fill_birthday(self):
        """A birth year with no month or day gets one made up (the same one every time; saved after that)."""
        if not self.ratings.get("birthYear"):
            return
        rng = random.Random(f"{self.name}|birthday")
        if not self.ratings.get("birthMonth"):
            self.ratings["birthMonth"] = float(rng.randint(1, 12))
        if not self.ratings.get("birthDay"):
            self.ratings["birthDay"] = float(rng.randint(1, 28))

    def fill_ratings(self, row):
        """Blank ratings: rolled by BLANK_CURVE (what he does vs what's missing). A row without the columns at all (an old save, or a coach the
        game made): the staff tab's numbers if he's there, otherwise made up around his reputation. A stand-in
        (no name) is average at everything."""
        if self.name == "Default coach":
            for k in STAFF_ATTRS:
                self.ratings.setdefault(k, COACH["neutral"])
            return
        rng = random.Random(f"{self.name}|{row.get('birthYear', '')}")
        sheet = None
        for k in STAFF_ATTRS:
            if k in self.ratings:
                continue
            if k in row:                                   # blank cell: rolled (BLANK_CURVE)
                self.ratings[k] = blank_roll(self.name, self.role, k)
                continue
            if sheet is None:
                sheet = staff_sheet_row(self.first, self.last)
            v = (sheet or {}).get(k, "")
            try:
                self.ratings[k] = float(v)
            except (TypeError, ValueError):
                if sheet is None and k in COACH_HEAD:      # made by the game: skills around his reputation
                    mid = self.r("reputation", 60) - COACH["made_below_rep"]
                    self.ratings[k] = float(round(max(30, min(90, rng.gauss(mid, COACH["made_spread"])))))
                else:
                    self.ratings[k] = blank_roll(self.name, self.role, k)

    def e(self, stat, ratings=None):
        """A coaching rating as an effect size: 0 at 50, +1 at 80, -1 at 20 (+1.67 at 100, -1.67 at 0).
        ratings: a team's staff ratings by area (League.staff_ratings) instead of his own."""
        v = (ratings or self.ratings).get(stat, COACH["neutral"])
        return max(COACH["floor"], (v - COACH["neutral"]) / COACH["span"])

    def r(self, stat, default=50.0):
        return self.ratings.get(stat, default)

    def c(self, stat):
        """Rating as -1 (0) .. 0 (50) .. +1 (100)."""
        return (self.r(stat) - 50) / 50


def staff_file(folder):
    """The staff tab's file in a data or save folder (staff.csv; saves from before the rename have coaches.csv)."""
    new = os.path.join(folder, "staff.csv")
    return new if os.path.exists(new) or not os.path.exists(os.path.join(folder, "coaches.csv")) else \
        os.path.join(folder, "coaches.csv")


_STAFF_SHEET = None


def staff_sheet_row(first, last):
    """His row in the game's own staff tab (data/staff.csv), or None."""
    global _STAFF_SHEET
    if _STAFF_SHEET is None:
        _STAFF_SHEET = {}
        path = staff_file(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))
        if os.path.exists(path):
            with open(path, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    _STAFF_SHEET[(row.get("firstName", "").strip(), row.get("lastName", "").strip())] = row
    return _STAFF_SHEET.get((first.strip(), last.strip()))


def load_staff(path):
    """The staff tab: each team's head coach {team: coach}, its assistants {team: [coaches]} and its front office
    {team: [people]} (the GM first)."""
    coaches, assistants, front = {}, {}, {}
    if path and os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if has_name(row):
                    coach = Coach(row)
                    if coach.role in FRONT_OFFICE and coach.team:
                        front.setdefault(coach.team, []).append(coach)
                    elif coach.role in MEDICAL_ROLES and coach.team:
                        front.setdefault(("medical", coach.team), []).append(coach)
                    elif coach.role == "headCoach" or not coach.team:
                        coaches[coach.team] = coach
                    else:
                        assistants.setdefault(coach.team, []).append(coach)
    return coaches, assistants, front


def load_coaches(path):
    return load_staff(path)[0]


def staff_placeholder(team_id, slot, role, fill):
    """A made-up staff member holding an open job (not a real coach: you can't click or hire him)."""
    rng = random.Random(f"staff|{team_id}|{slot}|{role}")
    c = Coach({"teamID": team_id, "role": role, "firstName": "Staff", "lastName": "member"})
    for k in COACH_ATTRS:
        c.ratings[k] = float(rng.randint(COACH["blank_low"], COACH["blank_high"]))
    for k in STAFF_ROLES[role]:
        c.ratings[k] = float(round(max(1, min(99, rng.gauss(fill, STAFF["fill_spread"])))))
    c.placeholder = True
    return c


def medical_scores_of(staff):
    """A medical staff's injuryPrevention and rehab: the head trainer is the base, the others add to their area."""
    out = {}
    for stat in MEDICAL_ATTRS:
        num = den = 0.0
        for c in staff:
            if c.role == "headTrainer":
                w = MEDICAL["head_say"]
            elif stat in STAFF_ROLES.get(c.role, ()):
                w = 1.0
            else:
                continue
            num += c.r(stat, 50) * w
            den += w
        out[stat] = num / den if den else 50.0
    return out


def medical_mults_of(sc):
    """(injury odds, injury days, injuryResistance lost) multipliers from medical scores (see MEDICAL)."""
    e = lambda k: max(COACH["floor"], (sc[k] - 50) / 30)
    M = MEDICAL
    return (max(M["floor"], 1 - M["prevent"] * e("injuryPrevention")),
            max(M["floor"], 1 - M["length"] * e("rehab")),
            max(M["floor"], 1 - M["resist"] * e("rehab")))


def staff_areas(head, staff):
    """A team's rating in each coaching area (see STAFF): its head coach blended with the assistants working it."""
    out = {}
    for k in COACH_ATTRS:
        hv = head.r(k, COACH["neutral"]) if head is not None else COACH["neutral"]
        hw = STAFF["head_say"].get(k, 1.0) if head is not None else 0.0
        num, den = hv * hw, hw
        for c in staff:
            areas = STAFF_ROLES.get(c.role, ())
            if k in areas:
                w = STAFF["spread"].get(len(areas), 0.6)
                num += c.r(k, COACH["neutral"]) * w
                den += w
        out[k] = num / den if den else COACH["neutral"]
    return out


def archetype(p):
    """How much a player is a guard / wing / big, from position comfort (sums to 1)."""
    g = max(p.comfort["pointGuard"], p.comfort["shootingGuard"])
    w = p.comfort["smallForward"]
    b = p.comfort["center"]
    total = g + w + b or 1.0
    return g / total, w / total, b / total


# ---------------------------------------------------------------------------
# Game
# ---------------------------------------------------------------------------
RIM_SHOTS = ("layup", "dunk")     # shots at the rim (rim protection; "close" is a floater)


CLUTCH = dict(time=300.0, margin=5)      # the NBA's clutch: last 5:00 of the 4th quarter or overtime, within 5 points
_CLUTCH_FROM = dict(cpts="pts", cfg="fg", cfga="fga", ctp="tp", ctpa="tpa", cft="ft", cfta="fta", cast="ast",
                    ctov="tov", cstl="stl", cblk="blk")


class Line:
    FIELDS = ["sec", "fg", "fga", "tp", "tpa", "ft", "fta", "orb", "drb", "ast", "stl", "blk", "tov", "pf", "pts", "pm",
              # defense: shots he defended (primary defender) and makes, the same at the rim, and while he was on
              # the floor the other team's possessions and points (his on-court defensive rating)
              "dfga", "dfg", "rfga", "rfg", "dposs", "dpts",
              "afga", "afg",      # shots he defended away from the rim (primary defender), and makes
              "astd", "pbm",      # his made shots that were assisted, and putbacks he made (neither is creating his own shot)
              "gs",       # started the game
              # clutch (last 5 minutes of the 4th or OT, score within 5): his stats in those minutes, whether he
              # played in clutch time this game (cgame) and whether his team won it (cwin)
              "cpts", "cfg", "cfga", "ctp", "ctpa", "cft", "cfta", "cast", "ctov", "cstl", "cblk", "creb", "cgame", "cwin"]


    def __init__(self):
        for f in self.FIELDS:
            setattr(self, f, 0)
        # what he actually did, for development (reps): shots by type, plays he created,
        # passes into shots, screens. See development.SKILL_REPS.
        self.reps = defaultdict(int)


class Side:
    def __init__(self, team_id, players, rng, coach=None, big=0.0):
        self.id = team_id
        self.big = big        # how big the game is, 0 (regular) .. 1 (Finals), see BIG_GAME
        self.name = TEAM_NAMES.get(team_id, f"Team {team_id}")
        self.coach = coach or Coach({"teamID": team_id})
        self.adjusted = None  # the other team's play type he took away at halftime (adaptability)
        self.roster = sorted(players, key=lambda p: -p.overall)
        self.coach_bonus = {p.id: YOUTH_BONUS.get(p.id, 0.0) for p in self.roster}
        self.stars = set(p.id for p in sorted(self.roster, key=lambda p: -p.usage)[:2])
        self.star = max(self.roster, key=lambda p: p.usage)
        self.tired_mult = self.coach_tired(big)
        self.ato = False      # next possession comes out of a timeout
        self.last_timeout = -1e9
        self.box = {p.id: Line() for p in self.roster}
        self.hurt = {}         # player id -> days out, for players hurt in this game
        # worn-down players start below 100 and can't recover past their cap
        self.max_energy = {p.id: 100.0 - CONDITION["cap_k"] * (100.0 - getattr(p, "condition", 100.0)) for p in self.roster}
        self.energy = dict(self.max_energy)
        self.conf = {p.id: 0.0 for p in self.roster}
        # free throw "feel" for the night, so a 93 shooter can have a 83 or 100 night
        self.ft_day = {p.id: rng.gauss(0, 0.035) for p in self.roster}
        self.score = 0
        self.team_fouls = 0
        self.timeouts = 7
        self.run = 0          # unanswered points by the other team
        self.lineup = self.best_five(self.roster)
        self.starters = list(self.lineup)
        self.rotation = self.pick_rotation()
        # game time (seconds) of each player's last check-in or check-out
        self.since = {p.id: (0.0 if p in self.lineup else -1e9) for p in self.roster}

    foul_out = 6            # set by the Game (the league's foulOut)
    game_min = 48.0         # regulation minutes (the league's gameMinutes)

    def can_play(self, p):
        return self.box[p.id].pf < self.foul_out and p.id not in self.hurt

    def apply_plan(self, plan):
        """Your coaching choices: starters (PG, SG, SF, PF, C), bench order, offense and defense."""
        coach = copy.copy(self.coach)
        if plan.get("offense") in OFFENSE_STYLES:
            coach.offense = plan["offense"]
            coach.o = OFFENSE_STYLES[coach.offense]
        if plan.get("defense") in DEFENSE_STYLES:
            coach.defense = plan["defense"]
            coach.d = DEFENSE_STYLES[coach.defense]
        self.coach = coach
        self.coach_bonus = {p.id: 0.0 for p in self.roster}
        by_id = {p.id: p for p in self.roster}

        # starters: your five; if one of them can't play today, the best fit fills that spot
        lineup = [by_id.get(pid) for pid in plan.get("starters", [])][:5]
        lineup += [None] * (5 - len(lineup))
        for slot in range(5):
            if lineup[slot] is None:
                pool = [p for p in self.roster if p not in lineup]
                lineup[slot] = max(pool, key=lambda p: self.value(p, slot, True))
        self.lineup = lineup
        self.starters = list(lineup)

        # bench in your order (anyone you didn't list goes after, best first)
        bench = [by_id[pid] for pid in plan.get("bench", []) if pid in by_id and by_id[pid] not in lineup]
        bench += sorted((p for p in self.roster if p not in lineup and p not in bench), key=lambda p: -p.overall)
        for i, p in enumerate(bench):
            self.coach_bonus[p.id] += PLAN_BENCH_BONUS * max(0.0, 1 - i / 5)
        size = self.rotation_size()
        self.rotation = set(p.id for p in lineup + bench[:size - 5])
        self.tired_mult = self.coach_tired(self.big)
        self.since = {p.id: (0.0 if p in self.lineup else -1e9) for p in self.roster}

    @property
    def ce(self):
        """Coaching effects (see COACH): the team's staff ratings (head coach + assistants) if the game gave them,
        otherwise just whoever is coaching this side."""
        c, staff = self.coach, self.__dict__.get("staff_r")
        key = (id(c), id(staff))
        if self.__dict__.get("_ce_for") != key:
            self._ce = {k: c.e(k, staff) for k in COACH_ATTRS}
            self._ce_for = key
        return self._ce

    def coach_tired(self, big):
        """How much a tired player's value drops for the coach: a demanding coach rides his starters."""
        demand = max(0.0, 1 - COACH["demand_tired"] * self.ce["demanding"])
        return ROTATION_TIRED[self.coach.rotation] * (1 - BIG_GAME["tired"] * big) * demand

    def value(self, p, slot, fresh=False):
        fl = TUNING["position_floor"]
        fit = fl + (1 - fl) * p.comfort[SLOTS[slot]] / 100
        tired = hot = 0
        if not fresh:
            tired = (100 - self.energy[p.id]) * TUNING["tired_weight"] * self.tired_mult
            tired += self.over_minutes(p)
            hot = COACH["adapt_hot"] * max(0.0, self.ce["adaptability"]) * self.conf[p.id]   # rides the hot hand
        return p.overall * fit + self.coach_bonus[p.id] - tired + hot

    def over_minutes(self, p):
        """How far past the coach's minutes ceiling (for this point in the game) he's played, as lost value."""
        now = getattr(self, "clock", 0) / 60.0
        if now <= 0:
            return 0.0
        cap = (MINUTES_CAP[self.coach.rotation] + BIG_GAME["minutes"] * self.big
               + COACH["demand_minutes"] * self.ce["demanding"])
        allowed = cap * now / 48 + MINUTES_SLACK * max(0.0, 1 - now / self.game_min)
        played = self.box[p.id].sec / 60.0
        return max(0.0, played - allowed) * MINUTES_OVER

    def rotation_size(self):
        """The coach's rotation, shorter in big games."""
        return max(7, ROTATION_SIZES[self.coach.rotation] - round(BIG_GAME["rotation"] * self.big)
                   - round(COACH["demand_rotation"] * self.ce["demanding"]))

    def pick_rotation(self):
        """Starters plus the coach's best bench players, making sure there's a
        backup center and a backup point guard if the roster has them."""
        size = self.rotation_size()
        bench = sorted((p for p in self.roster if p not in self.starters),
                       key=lambda p: -(p.overall + self.coach_bonus[p.id]))
        chosen = []
        for slot_name in ("center", "pointGuard"):
            backups = [p for p in bench if p.comfort[slot_name] >= 60 and p not in chosen]
            if backups and len(chosen) < size - 5:
                chosen.append(backups[0])
        for p in bench:
            if len(chosen) >= size - 5:
                break
            if p not in chosen:
                chosen.append(p)
        return set(p.id for p in self.starters + chosen)

    def best_five(self, pool):
        """The five (and where each plays) that add up to the most total value.
        Looks at every way to fill PG, SG, SF, PF, C at once, so a guy who can play
        two spots slides over to make room for someone who can only play one."""
        best = {0: (0.0, ())}   # filled-slots mask -> (total value, ((slot, player), ...))
        for p in pool:
            vals = [self.value(p, slot, True) for slot in range(5)]
            nxt = dict(best)
            for mask, (total, picks) in best.items():
                for slot in range(5):
                    if mask & (1 << slot):
                        continue
                    m = mask | (1 << slot)
                    cand = total + vals[slot]
                    if m not in nxt or cand > nxt[m][0]:
                        nxt[m] = (cand, picks + ((slot, p),))
            best = nxt
        lineup = [None] * 5
        for slot, p in best[31][1]:
            lineup[slot] = p
        return lineup

    def on_court(self, p):
        return any(q.id == p.id for q in self.lineup)


def clock(sec):
    sec = max(0.0, sec)
    m = int(sec // 60)
    return f"{m}:{sec - m * 60:04.1f}"


def pick(rng, items, weights):
    total = sum(weights)
    r = rng.random() * total
    for item, w in zip(items, weights):
        r -= w
        if r <= 0:
            return item
    return items[-1]


class Game:
    def __init__(self, league, home_id, away_id, seed=None, plans=None, rest=None, importance=None, edge=None, fmt=None):
        """plans: optional {team id: coaching plan} for a team you're coaching (see Side.apply_plan).
        rest: player ids sitting out to rest. importance: {team id: 0-100}, how much the game matters.
        edge: home court (None: the home team's building, 0: neutral site).
        fmt: {periods, minutes, foul_out} (None: the home team's league, leagues tab)."""
        self.rng = random.Random(seed)
        import league_rules
        f = dict(league_rules.game_format(team_league(home_id)), **(fmt or {}))
        self.periods, self.game_min, self.foul_out = int(f["periods"]), float(f["minutes"]), int(f["foul_out"])
        # a closer three-point line is a little easier: threePerFoot points of make % per foot inside the NBA's 23.75
        self.three_bonus = league_rules.three_per_foot() / 100 * (NBA_THREE_LINE - float(f.get("three_line", NBA_THREE_LINE)))
        self.period_sec = self.game_min * 60.0 / self.periods
        self.edge = home_edge(home_id) if edge is None else edge
        plans = plans or {}
        rest = set(rest or ())
        importance = importance or {}
        self.importance = importance
        big = {tid: max(0.0, min(1.0, (importance.get(tid, 40) - 50) / 50)) for tid in (home_id, away_id)}
        dressed = {}
        for tid in (home_id, away_id):
            dressed[tid] = self.dress(league, tid, league.coaches.get(tid), plans.get(tid), rest)
        self.home = Side(home_id, dressed[home_id][0], self.rng, league.coaches.get(home_id), big[home_id])
        self.away = Side(away_id, dressed[away_id][0], self.rng, league.coaches.get(away_id), big[away_id])
        if hasattr(league, "team_staff"):
            for side in (self.home, self.away):
                side.staff_r = league.staff_ratings(side.id)
        self.big = (big[home_id] + big[away_id]) / 2
        for side in (self.home, self.away):
            side.foul_out, side.game_min = self.foul_out, self.game_min
        for side in (self.home, self.away):
            if side.id in plans:
                side.apply_plan(plans[side.id])
        for side in (self.home, self.away):
            side.out = [p for p in league.team(side.id) if p.injured]
            side.rested = [p for p in league.team(side.id) if p.id in rest and not p.injured]
            side.inactive = dressed[side.id][1]
            side.fbp = 0           # fast break points
            side.plays = {k: [0, 0] for k in PLAYS}   # play type -> [times run, points]
            side.breaks = 0        # fast break possessions
        self.league = league
        self.matchup_cache = {}
        self.last_oreb = None      # (player, long rebound?) right after an offensive rebound: putback chance
        self.last_oreb_by = None
        self.pending_break = None  # (team, source, runner) set when a possession ends in a way that can start a break
        self.log = []          # (quarter, time, side or None, text, points)
        # watching your game (gm_watch): each log line also gets a record of who did what. Off for every other game.
        self.events = [] if RECORD else None
        self._tag = {}
        self.pace_factor = max(0.85, min(1.15, self.rng.gauss(1.0, TUNING["game_pace_sd"])))
        self.pace_factor *= 1 + BIG_GAME["pace"] * self.big
        import league_rules      # the league's own pace (leagues tab): faster leagues have shorter possessions
        self.pace_factor /= league_rules.pace(team_league(home_id))
        self.quarter = 1
        self.t = self.plen(1)

    def plen(self, q):
        return period_length(q, self.periods, self.game_min)

    def qeq(self):
        """Where we are in NBA-quarter terms (1-4 in regulation, 5+ in overtime): foul-trouble habits scale to any format."""
        if self.quarter > self.periods:
            return 4 + self.quarter - self.periods
        return min(4, 1 + int(self.elapsed() / (self.game_min * 15.0)))

    @staticmethod
    def available(league, team_id, rest=()):
        """Healthy players only. Injured players (and anyone resting) don't dress."""
        healthy = [p for p in league.team(team_id) if not p.injured and p.id not in rest]
        if len(healthy) < ROSTER["min_dressed"]:
            name = TEAM_NAMES.get(team_id, f"Team {team_id}")
            raise ValueError(f"{name} only has {len(healthy)} healthy players, needs at least {ROSTER['min_dressed']} to play")
        return healthy

    @staticmethod
    def dress(league, team_id, coach, plan=None, rest=()):
        """Game-day roster: at least 8 healthy players, at most 15 dress. The coach
        keeps the players he values most, with a backup big and ball handler.
        With your plan, your starters and bench order decide who dresses."""
        healthy = Game.available(league, team_id, rest)
        if len(healthy) <= ROSTER["max_dressed"]:
            return healthy, []
        if plan:
            order = list(plan.get("starters", [])) + list(plan.get("bench", []))
            ranked = [p for pid in order for p in healthy if p.id == pid]
            ranked += sorted((p for p in healthy if p not in ranked), key=lambda p: -p.overall)
            return ranked[:ROSTER["max_dressed"]], ranked[ROSTER["max_dressed"]:]
        side = Side(team_id, healthy, random.Random(0), coach)
        ranked = sorted(healthy, key=lambda p: -(p.overall + side.coach_bonus[p.id]))
        keep = ranked[:ROSTER["max_dressed"]]
        for slot in ("center", "pointGuard"):
            if sum(1 for p in keep if p.comfort[slot] >= 60) < 2:
                extra = next((p for p in ranked if p not in keep and p.comfort[slot] >= 60), None)
                if extra:
                    drop = next(p for p in reversed(keep) if p.comfort[slot] < 60)
                    keep[keep.index(drop)] = extra
        return keep, [p for p in ranked if p not in keep]

    # ----- logging -------------------------------------------------------
    def add(self, side, text, pts=0):
        self.log.append((self.quarter, self.t, side, text, pts, self.away.score, self.home.score))
        if self.events is not None:
            self.events.append(dict(self._tag, q=self.quarter, t=self.t, side=side.id if side else None, text=text,
                                    pts=pts, score=(self.away.score, self.home.score),
                                    five=([p.id for p in self.away.lineup], [p.id for p in self.home.lineup])))
            self._tag = {}

    def tag(self, **kw):
        """What the next log line was (for watching a game): who shot, passed, screened, what kind of shot..."""
        if self.events is not None:
            self._tag = kw

    def elapsed(self):
        """Seconds of game time played so far (overtimes included)."""
        if self.quarter <= self.periods:
            return (self.quarter - 1) * self.period_sec + (self.period_sec - self.t)
        return self.game_min * 60.0 + (self.quarter - self.periods - 1) * OT_SEC + (OT_SEC - self.t)

    def other(self, side):
        return self.away if side is self.home else self.home

    # ----- helpers -------------------------------------------------------
    def conf_bonus(self, side, p):
        return TUNING["confidence_effect"] * side.conf[p.id]

    def fatigue(self, side, p):
        return TUNING["fatigue_effect"] * (100 - side.energy[p.id]) / 100

    def boost_conf(self, side, p, amount):
        if amount < 0:
            # high confidence shrugs off misses, leadership on the floor helps too
            lead = max(q.s("leadership") for q in side.lineup)
            amount *= (1.6 - p.s("confidence") / 100) * (1.15 - lead / 400)
        side.conf[p.id] = max(-1.0, min(1.0, side.conf[p.id] + amount))

    def run_clock(self, seconds, offense):
        seconds = min(max(1.0, round(seconds)), self.t)
        self.t -= seconds
        for side in (self.home, self.away):
            for p in side.lineup:
                side.box[p.id].sec += seconds
        poss_share = seconds / 14.0
        for side in (self.home, self.away):
            for p in side.lineup:
                self.injury_check(side, p, seconds)
        for side in (self.home, self.away):
            for p in side.roster:
                if side.on_court(p):
                    drain = TUNING["drain"] * (1.5 - p.s("stamina") / 100)
                    drain *= (1 - COACH["conditioning"] * side.ce["conditioning"]) * (1 + COACH["demand_drain"] * side.ce["demanding"])
                    if p is side.star:
                        drain *= side.coach.o.get("star_drain", 1.0)
                    side.energy[p.id] = max(0.0, side.energy[p.id] - drain * poss_share)
                else:
                    side.energy[p.id] = min(side.max_energy[p.id], side.energy[p.id] + TUNING["recover"] * poss_share)
                side.conf[p.id] *= 0.985
                if side.conf[p.id] < 0:          # a good locker room gets guys out of slumps sooner
                    side.conf[p.id] *= 1 - COACH["locker"] * side.ce["lockerRoomManagement"]

    def injury_check(self, side, p, seconds):
        """Small chance every stretch on the floor that he gets hurt. Low injuryResistance
        and being tired raise it."""
        if p.id in side.hurt:
            return
        I = INJURY
        resist = p.s("injuryResistance")
        risk = I["rate"] * seconds * math.exp((75 - resist) / I["resist_scale"])
        risk *= 1 + I["tired"] * (100 - side.energy[p.id]) / 100
        risk *= 1 + I["worn"] * (100 - getattr(p, "condition", 100.0)) / 100
        risk *= getattr(p, "reinjury", 1.0)      # just back from an injury: higher risk for a few weeks
        risk *= SEASON_LOAD                      # later in the season, bodies are more beat up
        med = side.__dict__.get("_med")
        if med is None:                          # once a game: the staff doesn't change mid-game
            med = side._med = self.league.medical_mults(side.id) if hasattr(self.league, "medical_mults") else (1.0, 1.0, 1.0)
        risk *= med[0]                           # a good medical staff keeps him healthier
        if self.rng.random() >= risk:
            return
        tier = pick(self.rng, INJURY_DAYS, [w for w, _, _ in INJURY_DAYS])
        days = self.rng.uniform(tier[1], tier[2]) * math.exp((75 - resist) / I["severity_scale"]) * med[1]
        days = max(1, round(days))
        side.hurt[p.id] = days
        self.add(side, f"{p.name} is hurt and leaves the game (out {days} day{'s' if days > 1 else ''})")

    def danger(self, d, a):
        """How much trouble defender d is in guarding scorer a (rating points, higher = worse)."""
        M = MATCHUP
        js = a.jump_share     # a shooter needs a perimeter defender, a post scorer a rim protector
        v = js * d.score["Opp jumper %"] + (1 - js) * d.score["Opp rim %"]
        dh = a.height_in - d.height_in
        edge = (quickness(a) - self.league.quick_mean) - (foot_speed(d) - self.league.foot_mean)
        if dh > 0:      # smaller defender: the scorer can go inside
            v += dh * M["size_post"] * inside_skill(a) / 80
        elif dh < 0:    # bigger defender: a quick scorer can blow by
            v += -dh * M["size_perim"] * max(0.0, quickness(a)) / 80 * (1 if edge > 0 else 0.3)
        v += max(0.0, edge) * M["quick_gap"]
        return v

    def assign(self, defense, offense):
        """Defense picks the matchups that give up the least, weighting stars more."""
        key = (tuple(p.id for p in defense.lineup), tuple(p.id for p in offense.lineup))
        cache = self.matchup_cache
        if key in cache:
            return cache[key]
        threat = {a.id: 1 + max(0.0, a.usage) / MATCHUP["star_weight"] for a in offense.lineup}
        d_of = {(d.id, a.id): self.danger(d, a) for d in defense.lineup for a in offense.lineup}
        best, best_cost = None, None
        for perm in itertools.permutations(defense.lineup):
            cost = sum(threat[a.id] * d_of[(d.id, a.id)] for d, a in zip(perm, offense.lineup))
            if best_cost is None or cost < best_cost:
                best, best_cost = perm, cost
        mapping = {a.id: d for a, d in zip(offense.lineup, best)}
        cache[key] = mapping
        return mapping

    def matchup(self, defense, offense, p):
        return self.assign(defense, offense)[p.id]

    # ----- substitutions -------------------------------------------------
    def lineup_mode(self, side):
        """'closing' in a close game late, 'garbage' in a late blowout, else 'normal'."""
        if self.quarter < self.periods:
            return "normal"
        margin = abs(side.score - self.other(side).score)
        if self.t <= CRUNCH["closing_time"] and margin <= CRUNCH["closing_margin"]:
            return "closing"
        if self.quarter == self.periods:
            needed = CRUNCH["garbage_base"] + CRUNCH["garbage_per_min"] * self.t / 60
            if getattr(side, "garbage", False):
                side.garbage = margin >= needed - CRUNCH["garbage_back"]     # comeback: starters go back in
            else:
                side.garbage = margin >= needed
            if side.garbage:
                return "garbage"
        return "normal"

    def set_lineup(self, side, target):
        """Swap in a whole target five at once (dead ball)."""
        outs = [p for p in side.lineup if p not in target]
        ins = [p for p in target if p not in side.lineup]
        if not ins:
            return
        now = self.elapsed()
        for o, n in zip(outs, ins):
            side.since[o.id] = side.since[n.id] = now
            self.add(side, f"{n.name} enters the game for {o.name}")
        side.lineup = list(target)

    def caution(self, side, p):
        """0 = playing free, 1 = one foul from fouling out and playing scared."""
        pf = side.box[p.id].pf + 6 - self.foul_out       # in NBA terms (five fouls in college = six in the NBA)
        if pf >= 5:
            return 1.0
        if pf >= 4 and self.qeq() <= 3:
            return 0.6
        if pf >= 3 and self.qeq() <= 2:
            return 0.3
        return 0.0

    def remove_fouled_out(self, side):
        """Six fouls or hurt and you're done, right now, even if the replacement is tired."""
        for slot in range(5):
            cur = side.lineup[slot]
            if side.can_play(cur):
                continue
            options = [p for p in side.roster if not side.on_court(p) and side.can_play(p)]
            if not options:
                continue   # nobody left: he stays (NBA rule), very rare
            best = max(options, key=lambda p: side.value(p, slot))
            side.lineup[slot] = best
            side.since[cur.id] = side.since[best.id] = self.elapsed()
            self.add(side, f"{best.name} enters the game for {cur.name}")

    def subs(self, side):
        """Only called on dead balls. Players stay in for a real stint and sit for real rest,
        unless foul trouble forces a change. Late in close games the coach goes to his
        closing five; in late blowouts he empties the bench."""
        self.remove_fouled_out(side)
        mode = self.lineup_mode(side)
        eligible = [p for p in side.roster if side.can_play(p)]
        if mode == "closing" and len(eligible) >= 5:
            self.set_lineup(side, side.best_five(eligible))
            return
        if mode == "garbage":
            # empty the bench from the bottom up: the end of the bench plays, rotation guys only fill gaps
            ranked = sorted(eligible, key=lambda p: -(p.overall + side.coach_bonus[p.id]))
            deep = ranked[8:]
            for p in reversed(ranked[:8]):
                if len(deep) >= 5:
                    break
                deep.append(p)
            if len(deep) >= 5 and set(deep[:5]) != set(side.lineup):
                self.set_lineup(side, side.best_five(deep))
            return
        now = self.elapsed()
        side.clock = now
        just_out = set()
        for slot in range(5):
            cur = side.lineup[slot]
            fouls = side.box[cur.id].pf + 6 - self.foul_out      # in NBA terms
            qe = self.qeq()
            foul_trouble = (fouls >= 6 or (fouls >= qe + 2 and qe < 4)
                            or (fouls >= 5 and qe == 4 and self.elapsed() < self.game_min * 52.5))   # 5 early in the 4th: sit
            if not foul_trouble and now - side.since[cur.id] < TUNING["min_stint"]:
                continue
            cur_val = side.value(cur, slot) - (50 if foul_trouble else 0)
            bench = [p for p in side.roster if not side.on_court(p) and p.id not in just_out
                     and side.can_play(p) and side.energy[p.id] > TUNING["return_energy"]
                     and now - side.since[p.id] >= TUNING["min_rest"]]
            in_rotation = [p for p in bench if p.id in side.rotation]
            if in_rotation or not foul_trouble:
                bench = in_rotation   # only go deep into the bench when foul trouble forces it
            if not bench:
                continue
            best = max(bench, key=lambda p: side.value(p, slot))
            if side.value(best, slot) > cur_val + TUNING["sub_margin"]:
                side.lineup[slot] = best
                just_out.add(cur.id)
                side.since[cur.id] = side.since[best.id] = now
                self.add(side, f"{best.name} enters the game for {cur.name}")

    # ----- one possession ------------------------------------------------
    def late_state(self, off):
        """What the end of the game calls for, from the offense's point of view."""
        de = self.other(off)
        margin = off.score - de.score
        last = self.quarter >= self.periods
        t = self.t
        return dict(
            margin=margin,
            hold=last and t <= CRUNCH["hold_time"] and -3 <= margin <= 0,
            clutch=last and t <= CRUNCH["hold_time"] and abs(margin) <= 3,
            milk=last and t <= CRUNCH["milk_time"] and margin > 0,
            hurry=last and t <= CRUNCH["milk_time"] and margin <= -CRUNCH["hurry_deficit"],
            force_three=last and t <= CRUNCH["hold_time"] and margin == -3,
            want_three=last and t <= 60 and -9 <= margin <= -4,
        )

    def possession_length(self, off, shot_clock, late):
        rng = self.rng
        pace = off.coach.o.get("pace", 13.0)
        length = rng.gauss(pace * self.pace_factor * TUNING["pace_scale"], 4.5)
        if late.get("heave"):
            length = max(self.t - 0.5, 1.0)                   # race up the floor and throw it up
        elif late["hold"]:
            length = self.t - rng.uniform(1.5, 5.0)           # last shot with a few seconds left
        elif late["milk"]:
            length = rng.gauss(20.0, 1.5)                     # bleed the shot clock
        elif late["hurry"]:
            length = rng.gauss(7.0, 2.0)                      # quick shot
        return min(max(length, 1.0 if late["hold"] or late["hurry"] or late.get("heave") else 3.0), shot_clock - 0.5)

    def take_foul(self, off, de):
        """Trailing late, the defense fouls right away to stop the clock. The offense
        tries to get the ball to its best free throw shooter, the defense tries to foul
        its worst one."""
        rng = self.rng
        lead = off.score - de.score
        if self.quarter < self.periods or self.t <= 1.0:
            return False
        # down 4-10 in the last minute, or down 1-3 once the other team can run out the clock
        chasing = CRUNCH["foul_min"] <= lead <= CRUNCH["foul_max"] and self.t <= CRUNCH["foul_time"]
        last_chance = 1 <= lead <= 3 and self.t <= 24.0   # shot clock off: they could run it out
        if not (chasing or last_chance) or rng.random() < 0.1:
            return False
        self.run_clock(rng.choice([1, 2, 2, 3, 4]), off)
        if rng.random() < 0.7:
            fouled = pick(rng, off.lineup, [math.exp((p.s("freeThrow") - 75) / 8) for p in off.lineup])
        else:
            fouled = pick(rng, off.lineup, [math.exp((75 - p.s("freeThrow")) / 8) for p in off.lineup])
        fouler = pick(rng, de.lineup, [(0.3 if p is de.star else 1.0) / (1 + de.box[p.id].pf)
                                       * (0.02 if de.box[p.id].pf >= self.foul_out - 1 else 1.0) for p in de.lineup])
        self.foul(de, fouler)
        de.team_fouls += 1
        self.tag(ev="foul", who=fouler.id, drawn=fouled.id)
        self.add(de, f"Personal take foul by {fouler.name} (drawn by {fouled.name})")
        self.free_throws(off, de, fouled, 2)    # last 2 minutes: always in the penalty
        return True

    def break_chance(self, off, de, source):
        """How likely a change of possession turns into a fast break."""
        fb = FASTBREAK
        base = {"steal": fb["steal"], "dreb": fb["dreb"], "long_dreb": fb["long_dreb"], "ft_dreb": fb["ft_dreb"]}[source]
        run = sum(run_speed(p) for p in off.lineup) / 5 - self.league.run_mean
        back = sum(getback(p) for p in de.lineup) / 5 - self.league.back_mean + COACH["demand_hustle"] * de.ce["demanding"]
        chance = base * math.exp(run / fb["speed_k"] - back / fb["getback_k"]) * off.coach.o.get("transition", 1.0)
        late = self.late_state(off)
        if (late["milk"] or late["hold"]) and source != "steal":
            chance *= 0.15     # protecting a lead / holding for the last shot: walk it up
        return min(chance, 0.9)

    def fast_break(self, off, de, runner):
        """Push it before the defense is set: quick, easy shots."""
        rng = self.rng
        before = off.score
        off.breaks += 1
        self.run_clock(min(rng.uniform(2.0, 7.0), max(self.t - 0.5, 1.0)), off)
        if self.t <= 0.5:
            return
        handler = runner or pick(rng, off.lineup, [math.exp(p.score["Assists"] / 12) for p in off.lineup])
        p_to = TUNING["turnover_rate"] * FASTBREAK["turnover_mult"] * math.exp(handler.score["Turnovers"] / 30)
        if rng.random() < p_to:
            self.turnover(off, de, handler)
            return
        late = self.late_state(off)
        late.update(transition=True, runner=runner, heave=False)
        result = self.shot(off, de, late)
        off.fbp += off.score - before
        if result == "oreb":
            self.possession(off, carry=True)

    def possession(self, off, carry=False):
        de = self.other(off)
        rng = self.rng
        if not carry:
            brk, self.pending_break = self.pending_break, None
            if brk and brk[0] is off and self.t > CRUNCH["heave_time"]:
                if rng.random() < self.break_chance(off, de, brk[1]):
                    self.fast_break(off, de, brk[2])
                    return
        shot_clock = 24.0 if not carry else 14.0
        heave = self.t <= CRUNCH["heave_time"]    # full court with a couple seconds left
        while True:
            if self.take_foul(off, de):   # checked at every reset, offensive rebounds included
                return
            late = self.late_state(off)
            late["heave"] = heave
            length = self.possession_length(off, shot_clock, late)
            if self.t <= 1.0:
                self.run_clock(self.t, off)
                return
            self.run_clock(length, off)
            shot_clock -= length

            # turnover?
            handler = pick(rng, off.lineup, [math.exp(p.score["Assists"] / 12) + math.exp(p.score["3PA"] / 20)
                                             for p in off.lineup])
            press = sum(q.score["Opp turnovers"] + q.score["Steals"] for q in de.lineup) / 5    # the five's average pressure
            p_to = TUNING["turnover_rate"] * math.exp(handler.score["Turnovers"] / 30 + press / 45)   # good defenders force more
            p_to *= off.coach.o.get("turnover", 1.0) * de.coach.d.get("opp_turnover", 1.0)
            p_to *= math.exp(-_LK.LOCKER["court_tov"] * self.chem(off))      # relationships on the floor
            p_to += off.coach.o.get("shot_clock", 0.0)
            if rng.random() < p_to:
                self.turnover(off, de, handler)
                return

            # off-ball / reach-in foul?
            if rng.random() < TUNING["off_foul_rate"] * self.foul_mult(de) * TUNING["foul_scale"]:
                fouler = pick(rng, de.lineup, [math.exp(q.score["Fouls committed"] / 15) * (1 - 0.7 * self.caution(de, q))
                                               for q in de.lineup])
                drawn = pick(rng, off.lineup, [math.exp(q.score["FTA"] / 15) for q in off.lineup])
                self.foul(de, fouler)
                de.team_fouls += 1
                self.tag(ev="foul", who=fouler.id, drawn=drawn.id)
                self.add(de, f"Personal foul by {fouler.name} (drawn by {drawn.name})")
                if de.team_fouls >= ((5 if self.periods == 4 else 7) if self.quarter <= self.periods else 4):
                    # penalty: 5th foul a quarter (7th a half), 4th in OT
                    self.free_throws(off, de, drawn, 2)
                    return
                self.subs(de)
                shot_clock = max(shot_clock, 14.0)
                continue

            result = self.shot(off, de, late)
            while result == "oreb" and self.putback_try(off):
                result = self.shot(off, de, dict(self.late_state(off), putback=self.last_oreb_by, heave=False))
            if result == "oreb":
                shot_clock = 14.0
                continue
            return

    def putback_try(self, off):
        """The player who just got the offensive rebound: does he go straight back up?"""
        p, long = self.last_oreb or (None, False)
        self.last_oreb = None
        if p is None or not off.on_court(p) or self.t <= 1.0:
            return False
        chance = PUTBACK["base"] * math.exp(p.score["PutbackA"] / PUTBACK["spread"]) * (PUTBACK["long"] if long else 1.0)
        if self.rng.random() < min(PUTBACK["cap"], chance):
            self.last_oreb_by = p
            return True
        return False

    def turnover(self, off, de, handler):
        rng = self.rng
        off.box[handler.id].tov += 1
        self.boost_conf(off, handler, -0.08)
        if rng.random() < (TUNING["steal_share"] + de.coach.d.get("steal_share", 0.0)
                           + COACH["demand_steal"] * de.ce["demanding"]):
            thief = pick(rng, de.lineup, [math.exp(q.score["Steals"] / 25) * (1 - 0.5 * self.caution(de, q))
                                          for q in de.lineup])
            de.box[thief.id].stl += 1
            self.pending_break = (de, "steal", thief)
            kind = rng.choice(["bad pass", "bad pass", "lost ball"])
            self.tag(ev="tov", who=handler.id, thief=thief.id, kind=kind)
            self.add(off, f"Turnover by {handler.name} ({kind}; steal by {thief.name})")
        else:
            kind = pick(rng, ["bad pass", "lost ball", "offensive foul", "traveling", "out of bounds lost ball",
                              "step out of bounds", "shot clock"], [30, 20, 15, 12, 10, 6, 7])
            if kind == "offensive foul":
                drawn = pick(rng, de.lineup, [1 + max(0, q.score["Opp shot %"] * -1) for q in de.lineup])
                self.tag(ev="foul", who=handler.id, drawn=drawn.id, offensive=True)
                self.add(off, f"Offensive foul by {handler.name} (drawn by {drawn.name})")
                self.foul(off, handler)
            self.tag(ev="tov", who=handler.id, kind=kind)
            self.add(off, f"Turnover by {handler.name} ({kind})")
            self.subs(off)    # dead ball: coaches can sub (not after a steal, the ball is live)
            self.subs(de)

    def foul(self, side, p):
        side.box[p.id].pf += 1

    def foul_mult(self, defense):
        """How foul-happy a defense is (blitzing)."""
        return defense.coach.d.get("foul", 1.0)

    def team_shot_weights(self, off, de, p):
        """A player's shot mix, bent by his coach's offense and the other coach's defense."""
        w = shot_weights(p)
        size = big_size(p)
        if size:
            w["three"] *= math.exp(-TUNING["size_pull_three"] * size)
            w["mid"] *= math.exp(-TUNING["size_pull_mid"] * size)
            for k in ("layup", "close", "hook"):
                w[k] *= 1 + TUNING["size_pull_inside"] * size
        o, d = off.coach.o, de.coach.d
        for k in w:
            w[k] *= o.get("shot", {}).get(k, 1.0) * d.get("opp_shot", {}).get(k, 1.0)
        if "kick_to_shooters" in o:
            # kickouts go to shooters; bad shooters get fewer of them
            edge = max(-1.0, min(1.0, (p.s("threeShooting") - 70) / 25))
            w["three"] *= 1 + o["kick_to_shooters"] * edge
        return w

    def share_taper(self, side, p):
        """Defenses key on whoever is taking all the shots, so the ball moves.
        Once a player's share of his team's shots (per minute on court) passes
        the cap, his chance of shooting next drops off."""
        team_fga = sum(b.fga for b in side.box.values())
        if team_fga < 8:
            return 1.0
        b = side.box[p.id]
        team_sec = sum(x.sec for x in side.box.values()) / 5
        on_share = b.sec / max(team_sec, 1)          # how much of the game he's played
        share = b.fga / team_fga / max(on_share, 0.3)   # shot share while on court (0.20 = even split)
        over = share - (TUNING["share_cap"] + side.coach.o.get("share_cap", 0.0))
        return math.exp(-over * TUNING["share_taper"]) if over > 0 else 1.0

    def quick_make(self, shooter, defender, kind):
        """A quicker scorer gets cleaner looks off the dribble against a slower defender."""
        if kind not in ("layup", "close", "dunk", "mid"):
            return 0.0
        edge = (quickness(shooter) - self.league.quick_mean) - (foot_speed(defender) - self.league.foot_mean)
        cap = MATCHUP["quick_cap"]
        return max(-cap, min(cap, MATCHUP["quick_effect"] * edge))

    def lineup_spacing(self, side, exclude=None):
        players = [p for p in side.lineup if p is not exclude]
        return sum(p.spacing for p in players) / len(players)

    def teammate_make(self, off, shooter, kind):
        """Spacing and screens from the four teammates on the floor, against the defense on the floor: a weak defense
        (slow closeouts, lost on screens) gives the same spacing and screens more room, a strong one less."""
        mates = [p for p in off.lineup if p is not shooter]
        de = self.away if off is self.home else self.home
        weak = sum(q.score["Opp jumper %"] + q.score["Opp rim %"] for q in de.lineup) / (2 * len(de.lineup))
        space = sum(p.spacing for p in mates) / 4 + weak / 6       # defense ratings spread less than shooting ones
        helps = sum(p.helps for p in mates) / 4 + weak
        bonus = TUNING["screen_effect"] * helps
        if kind in ("layup", "close", "dunk", "hook", "fade"):
            bonus += TUNING["spacing_rim"] * space
        elif kind == "mid":
            bonus += TUNING["spacing_mid"] * space
        elif kind == "three":
            bonus += TUNING["spacing_three"] * space
        return bonus

    def choose_play(self, off, de, base_w, late):
        """Pick a half-court play type, who runs it, and what kind of shot comes out of it.
        base_w: each player's usual chance to be the shooter (usage, hot hand, mismatches)."""
        rng = self.rng
        T = PLAY_TUNING
        lineup = off.lineup
        w_of = {p.id: w for p, w in zip(lineup, base_w)}
        best = lambda key: max(p.fit[key] for p in lineup)
        top3 = lambda key: sum(sorted((p.fit[key] for p in lineup), reverse=True)[:3]) / 3
        # post-ups and rolls: a big who's also a go-to scorer (Embiid) gets plays called for him, a great
        # screener who doesn't look for his shot (Hartenstein) doesn't
        starred = lambda key: max(p.fit[key] + T["star_pull"] * max(0.0, p.usage) for p in lineup)
        k = T["personnel_k"]
        c = PLAY_CENTER    # what a typical lineup's best fit looks like, so only standouts shift the mix
        fit = {
            "pnr_handler": (best("pnr_handler") - c["pnr_handler"]) / k + (best("screener") - c["screener"]) / (2 * k),
            "pnr_roll": (max(starred("roll"), starred("pop")) - c["pnr_roll"]) / k,
            "iso": (best("iso") - c["iso"]) / k,
            "post": (starred("post") - c["post"]) / k,
            "spot": (top3("spot") - c["spot"]) / k,
            "cut": (top3("cut") - c["cut"]) / k,
            "off_screen": (best("off_screen") - c["off_screen"]) / k,
        }
        style = STYLE_PLAYS.get(off.coach.offense, {})
        plays = list(PLAYS)
        pw = [PLAYS[p]["base"] * math.exp(fit[p]) * style.get(p, 1.0) for p in plays]
        if late.get("clutch"):
            pw = [w if p in ("iso", "pnr_handler") else 0.0 for p, w in zip(plays, pw)]   # star gets the ball
        play = pick(rng, plays, pw)

        def actor(role, extra=None):
            ws = [w_of[p.id] ** T["actor_usage"] * math.exp((p.fit[role] - 75) / T["actor_k"]) * (extra(p) if extra else 1.0) for p in lineup]
            return pick(rng, lineup, ws)

        passer, assist = None, 0.0
        screener = None
        if play == "pnr_handler":
            handler = actor("pnr_handler")
            screener = pick(rng, [p for p in lineup if p is not handler],
                            [math.exp((p.fit["screener"] - 70) / 10) for p in lineup if p is not handler])
            if rng.random() < soft_cap(T["kickout"] * self.pass_tendency(handler)):
                shooter = actor("spot", lambda p: 0.0 if p is handler else 1.0)
                shots, catch, passer, assist = PLAY_SHOTS["kickout"], True, handler, 0.95
            else:
                shooter, shots, catch = handler, PLAY_SHOTS["pnr_handler"], False
        elif play == "pnr_roll":
            handler = actor("pnr_handler")
            shooter = actor("roll", lambda p: 0.0 if p is handler else 1 + archetype(p)[2])
            screener = shooter
            pop = max(0.0, min(0.8, (shooter.s("threeShooting") - 55) / 45))
            pop *= 1 - TUNING["size_pop"] * big_size(shooter)   # true centers roll and post more than they pop
            shots = PLAY_SHOTS["pop"] if rng.random() < pop else PLAY_SHOTS["roll"]
            catch, passer, assist = True, handler, 0.9
        elif play == "iso":
            shooter, shots, catch = actor("iso"), PLAY_SHOTS["iso"], False
        elif play == "post":
            shooter = actor("post", lambda p: 1 + archetype(p)[2])
            shots, catch, assist = PLAY_SHOTS["post"], False, T["post_assist"]
        elif play == "spot":
            shooter, shots, catch, assist = actor("spot"), PLAY_SHOTS["spot"], True, 0.86
        elif play == "cut":
            shooter, shots, catch, assist = actor("cut"), PLAY_SHOTS["cut"], True, 0.95
        else:   # off_screen
            shooter = actor("off_screen")
            screener = pick(rng, [p for p in lineup if p is not shooter],
                            [math.exp((p.fit["screener"] - 70) / 10) for p in lineup if p is not shooter])
            shots, catch, assist = PLAY_SHOTS["off_screen"], True, 0.85

        runner = handler if play in ("pnr_handler", "pnr_roll") else shooter if play in ("iso", "post") else None
        # playmaking: on a post-up or isolation the man with the ball may create for someone else instead
        make_key = play
        if play in T["hub_pass"] and passer is None:
            hub = shooter
            if rng.random() < soft_cap(T["hub_pass"][play] * self.pass_tendency(hub)):
                if rng.random() < T["pass_turnover"] * math.exp(-hub.score["Assists"] / T["pass_turnover_k"]):
                    return dict(play=play, turnover=hub)
                mates = [p for p in lineup if p is not hub]
                looks = lambda p: max(p.fit["spot"], p.fit["cut"], p.fit["off_screen"])
                shooter = pick(rng, mates, [w_of[p.id] ** T["actor_usage"] * math.exp((looks(p) - 75) / T["actor_k"]) for p in mates])
                lw = {"spot": math.exp((shooter.fit["spot"] - 75) / 10),
                      "cut": 0.6 * math.exp((shooter.fit["cut"] - 75) / 10),
                      "off_screen": 0.6 * math.exp((shooter.fit["off_screen"] - 75) / 10)}
                make_key = pick(rng, list(lw), list(lw.values()))
                shots = PLAY_SHOTS["kickout" if make_key == "spot" else make_key]
                catch, passer, assist = True, hub, (0.9 if make_key == "off_screen" else 0.95)
        # reps for development: who ran the play, who passed, who screened
        if runner is not None:
            off.box[runner.id].reps["post" if play == "post" else "create"] += 1
        if passer is not None:
            off.box[passer.id].reps["pass"] += 1
        if screener is not None:
            off.box[screener.id].reps["screen"] += 1
        # shot type: the play's shots, bent toward what this shooter is good at
        post_shot = play == "post" and passer is None
        own = post_shot_weights(shooter) if post_shot else self.team_shot_weights(off, de, shooter)
        avg = sum(own.values()) / len(own)
        mix = {kk: share * math.sqrt(own.get(kk, avg) / avg) for kk, share in shots.items()}
        sag = sag_share(shooter) if not post_shot else 0.0
        if sag:                              # they're daring him to shoot: some drives and cuts become jumpers
            moved = sum(mix.get(kk, 0.0) for kk in ("layup", "dunk")) * sag
            for kk in ("layup", "dunk"):
                if kk in mix:
                    mix[kk] *= 1 - sag
            for kk, share in (("mid", 0.5), ("three", 0.35), ("close", 0.15)):
                mix[kk] = mix.get(kk, 0.0) + moved * share
        bonus = (self.scheme_counter(off, de, STYLE_COUNTERS.get(de.coach.defense, {}).get(make_key, 0.0))
                 + self.prep_take(off, de, make_key) + PLAY_MAKE.get(make_key, 0.0))
        if passer is not None and play in ("pnr_handler", "post", "iso"):
            bonus += T["pass_quality"] * passer.score["Assists"]      # a great passer sets up a better look
        if screener is not None:
            bonus += T["screen_effect"] * (screener.s("screenSetting") - 70)
        if play == "cut":
            bonus += T["cut_bonus"]
        return dict(play=play if passer is None or play not in T["hub_pass"] else make_key, shooter=shooter, mix=mix,
                    catch=catch, passer=passer, assist=assist, bonus=bonus, play_make=PLAY_MAKE.get(make_key, 0.0),
                    screener=screener, called=play, handler=runner)

    def pass_tendency(self, p):
        """How much more (or less) than average a player looks to pass instead of shoot."""
        m = self.league.mean
        T = PLAY_TUNING
        return math.exp(pass_first(p, m) / T["hub_pf_k"]
                        + (p.s("basketballIQ") - m["basketballIQ"]) / T["hub_iq_k"])

    def prep_mult(self):
        """gamePrep counts more in big games (more film, more at stake)."""
        return 1 + COACH["prep_big"] * self.big

    def scheme_counter(self, off, de, c):
        """A defensive scheme's strength (c < 0) or hole (c > 0) on a play: a smart defensive coach makes the
        strengths stronger and covers the holes, a well-prepped offense attacks the holes and dodges the strengths."""
        if not c:
            return 0.0
        d = COACH["scheme"] * de.ce["defensiveKnowledge"]
        o = COACH["prep_scheme"] * off.ce["gamePrep"] * self.prep_mult()
        return c * max(0.0, 1 + d) * max(0.0, 1 - o) if c < 0 else c * max(0.0, 1 - d) * max(0.0, 1 + o)

    def prep_take(self, off, de, play):
        """Make % the defense takes off a play: what the other team's style leans on (gamePrep), and the play he
        took away at halftime (adaptability)."""
        lean = STYLE_PLAYS.get(off.coach.offense, {}).get(play, 1.0) - 1
        take = -COACH["prep_style"] * max(0.0, lean) * de.ce["gamePrep"] * self.prep_mult()
        if getattr(de, "adjusted", None) == play:
            take -= COACH["adapt_half"] * max(0.0, de.ce["adaptability"])
        return take

    def halftime_adjust(self):
        """Each coach looks at what the other team ran best in the first half (points per time, run 4+ times)."""
        for side in (self.home, self.away):
            plays = [(pts / n, k) for k, (n, pts) in self.other(side).plays.items() if n >= 4]
            side.adjusted = max(plays)[1] if plays and side.ce["adaptability"] > 0 else None

    def chem(self, side):
        """On-court chemistry of this side's five (relationships tab, locker.py)."""
        key = tuple(sorted(p.id for p in side.lineup))
        got = side.__dict__.get("_chem")
        if got is None or got[0] != key:
            got = side._chem = (key, _LK.chemistry(side.lineup, _LK.league_relations(self.league)))
        return got[1]

    def coach_make(self, off, de, shooter, defender, kind):
        """Make % change from both coaches: styles, timeouts, switching."""
        o, d = off.coach.o, de.coach.d
        bonus = o.get("make", 0.0) + d.get("opp_make_all", 0.0) + d.get("opp_make", {}).get(kind, 0.0)
        bonus += COACH["offense_make"] * off.ce["offensiveKnowledge"] - COACH["defense_make"] * de.ce["defensiveKnowledge"]
        bonus += COACH["motivate_big"] * off.ce["motivating"] * self.big
        # relationships on the floor (locker.py): friends and family help, enemies hurt, at both ends
        bonus += _LK.LOCKER["court_make"] * (self.chem(off) - self.chem(de))
        # score effects: big leads make teams relax, big deficits make them press
        lead = off.score - de.score
        extra = abs(lead) - TUNING["score_effect_start"]
        if extra > 0:
            relax = min(TUNING["score_effect_cap"], extra * TUNING["score_effect"])
            if lead > 0:                     # an adaptable coach keeps his team from coasting
                relax *= max(0.0, 1 - COACH["adapt_lead"] * off.ce["adaptability"])
            bonus -= math.copysign(relax, lead)
        if lead < 0 and self.quarter >= self.periods:   # a motivator gets them going when they're behind late
            bonus += COACH["motivate_trail"] * off.ce["motivating"]
        if "role_make" in o and shooter is not off.star:
            bonus += o["role_make"]
        if off.ato:
            bonus += COACH_TUNING["ato_bonus"]
            off.ato = False
        return bonus

    def pullup_cost(self, p, kind):
        """Pulling up is harder than catching, but much less so for great off-the-dribble shooters:
        the cost shrinks to 30% of pullup at a 99 shootingOffDribble and grows for poor ones."""
        m = self.league.mean["shootingOffDribble"]
        edge = (p.s("shootingOffDribble") - m) / (99 - m)          # 1 at a 99, 0 at league average
        return TUNING["pullup"][kind] * max(0.3, min(1.4, 1 - TUNING["pullup_skill"] * edge))

    def shot(self, off, de, late=None):
        """One shot attempt. Also tracks how often each play type is run and what it scores."""
        before = off.score
        self._play_used = None
        result = self._shot(off, de, late)
        if self._play_used:
            rec = off.plays[self._play_used]
            rec[0] += 1
            rec[1] += off.score - before
        return result

    def _shot(self, off, de, late=None):
        rng = self.rng
        T = TUNING
        # who shoots
        oc = off.coach
        spread = T["usage_spread"] * oc.o.get("usage", 1.0)
        weights = [math.exp(p.usage / spread + 0.25 * off.conf[p.id]) * self.share_taper(off, p)
                   * (1 + oc.o.get("feed_bigs", 0.0) * archetype(p)[2])
                   for p in off.lineup]
        # hunt mismatches: smart teams go at whoever has the worst defender on him
        mapping = self.assign(de, off)
        dangers = [self.danger(mapping[p.id], p) for p in off.lineup]
        avg = sum(dangers) / 5
        iq = sum(p.s("basketballIQ") for p in off.lineup) / 500
        weights = [w * math.exp(MATCHUP["hunt"] * iq * (dg - avg)) for w, dg in zip(weights, dangers)]
        late = late or {}
        if late.get("clutch"):
            # last shot: the ball goes to the star (best scorer on the floor)
            star = max(off.lineup, key=lambda p: p.usage)
            weights = [w * (CRUNCH["star_last_shot"] if p is star else 1.0) for p, w in zip(off.lineup, weights)]
        transition = late.get("transition", False)
        if transition:
            runner = late.get("runner")
            if runner is not None and rng.random() < FASTBREAK["runner_shoots"]:
                weights = [1.0 if p is runner else 0.0 for p in off.lineup]
            else:
                # whoever beats everyone down the floor, but the ball still finds the scorers: a fast role player
                # gets more than his share of breaks, not all of them
                weights = [math.exp((run_speed(p) - 75) / FASTBREAK["speed_pick_k"]
                                    + FASTBREAK["usage_pick"] * p.usage / spread) for p in off.lineup]
        play = None
        putback = late.get("putback")
        if putback is not None:
            shooter = putback
            mix = {"layup": 1.0, "dunk": PUTBACK["dunk"] * math.exp((shooter.s("dunkAbility") - 70) / 12)}
        elif not transition and not late.get("heave"):
            play = self.choose_play(off, de, weights, late)
            self._play_used = play["play"]
            if play.get("turnover") is not None:      # the playmaker's pass got picked off
                self.turnover(off, de, play["turnover"])
                return "turnover"
            shooter, mix = play["shooter"], dict(play["mix"])
        else:
            shooter = pick(rng, off.lineup, weights)
            mix = self.team_shot_weights(off, de, shooter)
        if transition and putback is None:
            mix = {"layup": 0.55 * math.exp((shooter.s("layup") - 70) / 20),
                   "dunk": FASTBREAK["dunk_share"] * math.exp((shooter.s("dunkAbility") - 70) / 12),
                   "three": 0.15 * math.exp((shooter.s("threeShooting") - 70) / 12)}
        if late.get("want_three"):
            mix["three"] = mix.get("three", 0.15) * 2.5
        kind = pick(rng, list(mix), list(mix.values()))
        if late.get("force_three") and rng.random() < 0.9:
            kind = "three"
        if late.get("heave"):
            kind = "three" if late.get("margin", 0) < 0 or rng.random() < 0.7 else kind
        v = SHOTS[kind]
        defender = self.matchup(de, off, shooter)
        if de.coach.d.get("switch") and not transition and rng.random() < MATCHUP["switch_rate"]:
            defender = rng.choice([q for q in de.lineup if q is not defender])   # switched onto him
        helpers = [q for q in de.lineup if q is not defender]
        caution = self.caution(de, defender)

        catch = rng.random() < min(0.97, v["catch"] * oc.o.get("catch", 1.0) * (0.5 if late.get("clutch") else 1.0))
        if transition:
            catch = rng.random() < (0.25 if shooter is late.get("runner") else 0.7)   # outlet / hit-ahead passes
        if play is not None:
            catch = play["catch"]
        dribble = False
        if catch and kind in JUMPERS and putback is None and not transition and not late.get("heave"):
            # midrange jumpers are almost always off the dribble in today's game; threes depend on the shooter
            pull = TUNING["mid_pullup"] if kind == "mid" else pull_chance(shooter, self.league.mean)
            if rng.random() < pull:
                catch, dribble = False, True     # caught it, put it on the floor, pulled up
        col = v["pct"]
        desc = v["desc"]
        post = play is not None and play["play"] == "post"
        if post and kind in POST_FINISH:
            col = POST_FINISH[kind]
        if putback is not None:
            col, post, catch = "Putback%", True, False      # no quickness edge, no assist
            desc = desc.replace("2-pt ", "2-pt putback ")
        score = shooter.score.get(f"{col} {'catch' if catch else 'pull'}", shooter.score[col])
        # length: the shooter's release point (rising up on jumpers) vs the defender's reach
        release = reach(shooter)
        if kind in ("three", "mid", "fade"):
            release += (shooter.s("verticalJump") - self.league.mean["verticalJump"]) / 10
        dh = release - reach(defender)
        # help defense matters at the rim; a rotation can't do much against a jumper
        # help: on jumpers the four count the same; at the rim the best rim protector counts most, then the second
        # (a second big still helps), weighted by how much of the shot is at the rim
        hd = sorted(shot_defense(q, kind) for q in helpers)            # lowest = best
        even = sum(hd) / len(hd)
        heavy = sum(w * d for w, d in zip(T["help_weights"], hd)) / sum(T["help_weights"][:len(hd)])
        r = RIM_SHARE[kind]
        help_d = (r * heavy + (1 - r) * even) * (0.3 + 0.7 * r)
        d_make = (T["defender_strength"] * shot_defense(defender, kind) / 100 * (1 - 0.7 * caution)
                  + T["help_strength"] * help_d / 100)                  # what the defense does to his make %
        if kind in JUMPERS:
            # a jumper is the shooter against the defense in front of him: the defense moves him along the
            # shooter curve (a poor shooter left open by poor defenders looks like an average one), so a league of
            # weaker shooters and weaker defenders shoots like any other league
            d_pts = d_make * 100 / (shot_strength(kind) * TUNING["jumper_up"])
            shoot = shot_strength(kind) * jumper_score(kind, score + d_pts) / 100
        else:
            shoot = shot_strength(kind) * score / 100 + d_make
        p_make = (v["base"] + T["league_make"] + BIG_GAME["make"] * self.big
                  + shoot
                  + 0.02 * caution                                      # soft contest in foul trouble
                  + v["height"] * dh
                  + (TUNING["size_rim_make"] * big_size(shooter) if kind in ("layup", "close", "hook") else 0.0)
                  + self.conf_bonus(off, shooter)
                  - self.fatigue(off, shooter)
                  + self.coach_make(off, de, shooter, defender, kind)
                  + self.teammate_make(off, shooter, kind)
                  + (0.0 if post else self.quick_make(shooter, defender, kind))
                  + (play["bonus"] - (play["play_make"] if kind in JUMPERS else 0.0) if play else 0.0)
                  + (self.pullup_cost(shooter, kind) if kind in JUMPERS and not catch else 0.0)
                  + (PUTBACK["make"] if putback is not None else 0.0)
                  - (TUNING["sag_rim"] * sag_share(shooter) if kind in ("layup", "dunk", "close") and putback is None else 0.0))
        # how far skill moves a shot from the league's typical make %: below 1 squeezes the gap between the best and
        # worst teams (good teams still shoot better, just not by more than real teams do)
        typical = v["base"] + T["league_make"]
        p_make = typical + T["skill_scale"] * (p_make - typical)
        p_make -= self.edge if off is self.away else 0.0              # home court (not squeezed: it's not skill)
        if kind == "three":
            p_make += self.three_bonus                                # the line's distance (college, FIBA: closer)
        if late.get("heave"):
            p_make *= 0.3          # contested, off-balance, from way out
        if transition:
            if kind in ("layup", "dunk"):
                # defense isn't set at the rim: no help, defender often trailing the play
                p_make -= (T["help_strength"] * help_d / 100) * FASTBREAK["help_gone"]
                p_make -= (T["defender_strength"] * shot_defense(defender, kind) / 100) * FASTBREAK["defender_gone"]
                p_make += FASTBREAK["rim_bonus"]
            else:
                p_make += FASTBREAK["three_bonus"]
        p_make = min(max(p_make, 0.02), 0.97)

        # shooting foul
        # a defender who gets beat (worse at this kind of defense) ends up fouling more
        p_foul = v["foul"] * math.exp(shooter.score["FTA"] / 50 + defender.score["Fouls committed"] / 50
                                      + shooter.foul_draw / T["foul_drawing"] + shot_defense(defender, kind) / 40)
        p_foul *= self.foul_mult(de) * oc.o.get("foul", 1.0) * T["foul_scale"] * (1 - 0.7 * caution)
        if transition:
            p_foul *= FASTBREAK["foul_mult"]
        fouled = rng.random() < p_foul
        if fouled:
            p_make *= 0.45
        made = rng.random() < p_make
        dist = rng.randint(*v["ft"]) if not (late.get("heave") and kind == "three") else rng.randint(30, 60)
        where = "at rim" if dist == 0 else f"from {dist} ft"

        if self.events is not None:
            shot_tag = dict(ev="shot", shooter=shooter.id, kind=kind, dist=dist, defender=defender.id,
                            play=("putback" if putback is not None else "transition" if transition
                                  else "heave" if late.get("heave") else play["play"] if play else "other"),
                            called=play["called"] if play else None,
                            handler=play["handler"].id if play and play.get("handler") else None,
                            screener=play["screener"].id if play and play.get("screener") else None,
                            passer=play["passer"].id if play and play.get("passer") else None,
                            catch=catch, fouled=fouled)
        dl = de.box[defender.id]            # the primary defender's line
        dl.dfga += 1
        dl.dfg += made
        if kind not in RIM_SHOTS:
            dl.afga += 1
            dl.afg += made
        rl = None
        if kind in RIM_SHOTS:               # at the rim it's the rim protector's shot (usually the big, as help)
            rl = de.box[min(de.lineup, key=lambda q: shot_defense(q, kind)).id]   # lowest = best (it lowers make %)
            rl.rfga += 1
            rl.rfg += made
        line = off.box[shooter.id]
        line.fga += 1
        if v["pts"] == 3:
            line.tpa += 1
        if not late.get("heave") and not (post and putback is None):   # post-ups count as a post touch (choose_play)
            line.reps["post" if kind in ("hook", "fade") else kind] += 1
            if kind in JUMPERS and not catch:
                line.reps["pull"] += 1
            elif catch and putback is None:
                line.reps["catch"] += 1

        if made:
            line.fg += 1
            line.pts += v["pts"]
            if v["pts"] == 3:
                line.tp += 1
            if putback is not None:
                line.pbm += 1
            self.score_points(off, v["pts"])
            text = f"{shooter.name} makes {desc} {where}"
            assist_chance = (play["assist"] if play else (0.88 if catch else 0.0)) * PLAY_TUNING["assist_rate"]
            if dribble:
                assist_chance *= T["pull_assist"]
            if rng.random() < assist_chance:
                passer = play["passer"] if play and play["passer"] is not None else None
                if passer is None:
                    passer = pick(rng, [q for q in off.lineup if q is not shooter],
                                  [math.exp(q.score["Assists"] / PLAY_TUNING["assist_credit_k"]) for q in off.lineup if q is not shooter])
                    off.box[passer.id].reps["pass"] += 1
                off.box[passer.id].ast += 1
                line.astd += 1
                text += f" (assist by {passer.name})"
            if self.events is not None:
                self.tag(**dict(shot_tag, made=True, passer=passer.id if "assist by" in text else shot_tag["passer"]))
            self.add(off, text, v["pts"])
            self.boost_conf(off, shooter, 0.14 if kind != "dunk" else 0.2)
            if fouled:
                self.foul(de, defender)
                de.team_fouls += 1
                self.tag(ev="foul", who=defender.id, drawn=shooter.id, shooting=True, and_one=True)
                self.add(de, f"Shooting foul by {defender.name} (drawn by {shooter.name})")
                self.free_throws(off, de, shooter, 1)
            return "made"

        text = f"{shooter.name} misses {desc} {where}"
        blocked = False
        if not fouled:
            blocker = defender if rng.random() < 0.6 else pick(rng, helpers, [math.exp(q.score["Blocks"] / 20) for q in helpers])
            p_blk = 1.4 * v["block"] * math.exp(blocker.score["Blocks"] / 30 - dh * 0.03) / max(1 - p_make, 0.2)
            p_blk *= 1 - 0.5 * self.caution(de, blocker)
            if transition:
                p_blk *= 0.6       # only chase-down blocks
            if rng.random() < p_blk:
                blocked = True
                de.box[blocker.id].blk += 1
                text += f" (block by {blocker.name})"
        if self.events is not None:
            self.tag(**dict(shot_tag, made=False, blocker=blocker.id if blocked else None))
        self.add(off, text)
        self.boost_conf(off, shooter, -0.1)
        if fouled:
            line.fga -= 1   # fouled misses aren't counted as attempts
            dl.dfga -= 1    # (or as shots he defended)
            if kind not in RIM_SHOTS:
                dl.afga -= 1
            if rl is not None:
                rl.rfga -= 1
            if v["pts"] == 3:
                line.tpa -= 1
            self.foul(de, defender)
            de.team_fouls += 1
            self.log.pop()
            if self.events is not None:
                self.events.pop()
                self.tag(ev="foul", who=defender.id, drawn=shooter.id, shooting=True, shot=shot_tag)
            self.add(de, f"Shooting foul by {defender.name} (drawn by {shooter.name})")
            self.free_throws(off, de, shooter, v["pts"])
            return "fouled"
        return self.rebound(off, de, blocked, long=(kind == "three"))

    def rebound(self, off, de, blocked=False, ft=False, long=False):
        rng = self.rng
        T = TUNING
        self.last_oreb = None
        if rng.random() < T["team_rebound"]:
            side = off if rng.random() < 0.3 else de
            self.tag(ev="reb", who=None, offensive=side is off)
            self.add(side, f"{'Offensive' if side is off else 'Defensive'} rebound by Team")
            return "oreb" if side is off else "dreb"
        o = sum(p.score["Off reb"] for p in off.lineup) / 5
        d = sum(p.score["Def reb"] for p in de.lineup) / 5
        rate = (0.13 if ft else T["oreb_rate"]) * math.exp((o - d) / 25) * (0.8 if blocked else 1)
        rate *= off.coach.o.get("oreb", 1.0) * de.coach.d.get("opp_oreb", 1.0)
        rate *= 1 + COACH["demand_oreb"] * (off.ce["demanding"] - de.ce["demanding"])
        rate *= math.exp(-TUNING["spacing_oreb"] * self.lineup_spacing(off))   # shooters stay outside
        if rng.random() < rate:
            spread = TUNING["reb_spread"] * (TUNING["long_reb_spread"] if long else 1.0)
            p = pick(rng, off.lineup, [math.exp(q.score["Off reb"] / spread) for q in off.lineup])
            off.box[p.id].orb += 1
            self.tag(ev="reb", who=p.id, offensive=True)
            self.add(off, f"Offensive rebound by {p.name}")
            self.last_oreb = (p, long)
            self.run_clock(rng.choice([0, 0, 1, 2, 3]), off)
            return "oreb"
        # long rebounds off missed threes bounce out to the guards and wings, not just the bigs
        spread = TUNING["reb_spread"] * (TUNING["long_reb_spread"] if long else 1.0)
        p = pick(rng, de.lineup, [math.exp(q.score["Def reb"] / spread) for q in de.lineup])
        de.box[p.id].drb += 1
        self.tag(ev="reb", who=p.id, offensive=False)
        self.add(de, f"Defensive rebound by {p.name}")
        self.pending_break = (de, "ft_dreb" if ft else ("long_dreb" if long else "dreb"), None)
        return "dreb"

    def free_throws(self, off, de, shooter, n):
        rng = self.rng
        self.subs(de)
        self.subs(off)
        line = off.box[shooter.id]
        base = shooter.s("freeThrow") / 100 + TUNING["ft_make"] + off.ft_day[shooter.id]
        for i in range(1, n + 1):
            p = min(max(base, 0.2), 0.99)   # FT% = rating, plus the night-to-night ft_day swing
            line.fta += 1
            if rng.random() < p:
                line.ft += 1
                line.pts += 1
                self.score_points(off, 1)
                self.tag(ev="ft", who=shooter.id, i=i, n=n, made=True)
                self.add(off, f"{shooter.name} makes free throw {i} of {n}", 1)
            else:
                self.tag(ev="ft", who=shooter.id, i=i, n=n, made=False)
                self.add(off, f"{shooter.name} misses free throw {i} of {n}")
                if i == n:
                    if self.rebound(off, de, ft=True) == "oreb":
                        self.possession_continue = True
        return

    def score_points(self, side, pts):
        other = self.other(side)
        side.score += pts
        other.run += pts
        side.run = 0
        for p in side.lineup:
            side.box[p.id].pm += pts
        for p in other.lineup:
            other.box[p.id].pm -= pts
            other.box[p.id].dpts += pts

    def run_timeout(self, side):
        """Stop the other team's run (saving the last two for crunch time)."""
        late = self.quarter >= self.periods and self.t <= 180
        need = 9 - round(COACH["adapt_run"] * side.ce["adaptability"])     # adaptable coaches stop runs sooner
        return side.run >= need and self.t > 30 and not (late or side.timeouts <= 2 and self.quarter >= self.periods)

    def late_timeout(self, side):
        """Trailing or tied in the last minute, about to get the ball: set up a play."""
        if self.quarter < self.periods or self.t > CRUNCH["timeout_time"] or self.t <= 1.0:
            return False
        behind = self.other(side).score - side.score
        if not (0 <= behind <= 8) or self.elapsed() - side.last_timeout < 20:
            return False
        return self.rng.random() < 0.5

    def inspire(self, side):
        """Timeouts snap slumping players out of it, and lift the whole group when they're behind."""
        insp = max(0.0, min(1.0, COACH_TUNING["timeout_lift"] * (1 + COACH["motivate_timeout"] * side.ce["motivating"])))
        for p in side.roster:
            if side.conf[p.id] < 0:
                side.conf[p.id] *= 1 - insp
        if side.score < self.other(side).score:
            for p in side.lineup:
                side.conf[p.id] = min(1.0, side.conf[p.id] + 0.15 * insp)

    # ----- game flow -----------------------------------------------------
    def jump_ball(self):
        a, h = self.away.lineup[4], self.home.lineup[4]
        ja = a.height_in * 2 + a.s("verticalJump") / 10
        jh = h.height_in * 2 + h.s("verticalJump") / 10
        winner = self.home if self.rng.random() < 1 / (1 + math.exp((ja - jh) / 3)) else self.away
        getter = self.rng.choice([p for p in winner.lineup if p is not winner.lineup[4]])
        self.tag(ev="jump", who=getter.id, gets=winner.id)
        self.add(None, f"Jump ball: {a.name} vs. {h.name} ({getter.name} gains possession)")
        return winner

    def start_overtime(self):
        """Coaches put their best available five out for OT (no fouled-out players),
        each team gets 2 timeouts, and the period starts with a jump ball."""
        for side in (self.home, self.away):
            side.timeouts = 2
            for p in side.roster:
                side.energy[p.id] = min(side.max_energy[p.id], side.energy[p.id] + 8)
            old = list(side.lineup)
            eligible = [p for p in side.roster if side.can_play(p)]
            if len(eligible) < 5:      # not five left who can play: the fouled-out ones stay on (NBA rule), very rare
                eligible += [p for p in old if p not in eligible][:5 - len(eligible)]
            side.lineup = side.best_five(eligible)
            outs = [p for p in old if p not in side.lineup]
            ins = [p for p in side.lineup if p not in old]
            for o, n in zip(outs, ins):
                side.since[o.id] = side.since[n.id] = self.elapsed()
                self.add(side, f"{n.name} enters the game for {o.name}")
        return self.jump_ball()

    def play(self):
        first = None
        q = 0
        for side in (self.home, self.away):     # who started (games started, Sixth Man eligibility)
            for p in side.lineup:
                side.box[p.id].gs = 1
        P = self.periods
        half = P // 2 + 1                       # the period after halftime (3rd quarter, 2nd half)
        while q < P or self.home.score == self.away.score:
            q += 1
            self.quarter = q
            self.t = self.plen(q)
            self.home.team_fouls = self.away.team_fouls = 0
            self.pending_break = None
            if q > 1:
                self.add(None, f"Start of {period_long(q, P)}")
            if q > P:
                off = self.start_overtime()
            elif q in (1, half):
                if q == half:
                    self.halftime_adjust()
                for side in (self.home, self.away):
                    rest = 25 if q == half else 0
                    for p in side.roster:
                        side.energy[p.id] = min(side.max_energy[p.id], side.energy[p.id] + rest)
                    if q == half:
                        old = list(side.lineup)
                        side.lineup = [p if side.box[p.id].pf < self.foul_out - 1 and p.id not in side.hurt else old[i]
                                       for i, p in enumerate(side.starters)]
                        for o, n in zip(old, side.lineup):
                            if o is not n:
                                side.since[o.id] = side.since[n.id] = self.elapsed()
                                self.add(side, f"{n.name} enters the game for {o.name}")
            else:
                for side in (self.home, self.away):
                    for p in side.roster:
                        side.energy[p.id] = min(side.max_energy[p.id], side.energy[p.id] + 8)
            if q == 1:
                first = self.jump_ball()
                off = first
            elif q <= P:
                off = first if (P == 4 and q == 4) else self.other(first)
            while self.t > 0.5:
                self.possession_continue = False
                de = self.other(off)
                for p in de.lineup:              # a possession against him (on-court defensive rating)
                    de.box[p.id].dposs += 1
                clutch = self.quarter >= P and self.t <= CLUTCH["time"] and \
                    abs(self.home.score - self.away.score) <= CLUTCH["margin"]
                if clutch:
                    before = self.clutch_snapshot()
                self.possession(off)
                if clutch:
                    self.clutch_add(before)
                for side in (self.home, self.away):
                    if any(p.id in side.hurt for p in side.lineup):
                        self.remove_fouled_out(side)
                if self.possession_continue:
                    continue
                # timeout when the other team is on a run
                de = self.other(off)
                if de.timeouts > 0 and (self.run_timeout(de) or self.late_timeout(de)):
                    de.timeouts -= 1
                    de.run = 0
                    de.last_timeout = self.elapsed()
                    self.add(de, f"{de.name} full timeout")
                    self.inspire(de)
                    de.ato = True
                    for side in (self.home, self.away):
                        for p in side.lineup:
                            side.energy[p.id] = min(side.max_energy[p.id], side.energy[p.id] + 4)
                    self.subs(self.home)
                    self.subs(self.away)
                off = self.other(off)
            self.t = 0.0
            self.add(None, f"End of {period_long(q, self.periods)}")
        for side in (self.home, self.away):
            won = int(side.score > self.other(side).score)
            for b in side.box.values():
                if b.cgame:
                    b.cwin = won
        return self

    def clutch_snapshot(self):
        snap = {}
        for side in (self.home, self.away):
            for p in side.lineup:
                side.box[p.id].cgame = 1
            for pid, b in side.box.items():
                snap[(side.id, pid)] = [getattr(b, f) for f in _CLUTCH_FROM.values()] + [b.orb + b.drb]
        return snap

    def clutch_add(self, before):
        """Stats from a clutch possession go on the clutch lines too."""
        for side in (self.home, self.away):
            for pid, b in side.box.items():
                old = before.get((side.id, pid))
                if old is None:
                    continue
                for (cf, f), o in zip(_CLUTCH_FROM.items(), old):
                    d = getattr(b, f) - o
                    if d:
                        setattr(b, cf, getattr(b, cf) + d)
                b.creb += b.orb + b.drb - old[-1]

    # ----- output --------------------------------------------------------
    def print_pbp(self):
        w = 74
        last_q = 0
        for q, t, side, text, pts, a, h in self.log:
            if q != last_q:
                if q > 1:
                    print()
                print(period_short(q, self.periods))
                print(f"{'Time':<8} {self.away.name:<{w}} {'':>3} {'Score':^7} {'':<3} {self.home.name}")
                last_q = q
            score = f"{a}-{h}"
            mark = f"+{pts}" if pts else ""
            if side is None:
                print(f"{clock(t):<8} {text}")
            elif side is self.away:
                print(f"{clock(t):<8} {text:<{w}} {mark:>3} {score:^7}")
            else:
                print(f"{clock(t):<8} {'':<{w}} {'':>3} {score:^7} {mark:<3} {text}")

    def print_box(self):
        for side in (self.away, self.home):
            print(f"\n{side.name} {side.score}")
            print(f"{'Player':<27}{'MP':>6}{'FG':>4}{'FGA':>5}{'3P':>4}{'3PA':>5}{'FT':>4}{'FTA':>5}"
                  f"{'ORB':>5}{'DRB':>5}{'TRB':>5}{'AST':>5}{'STL':>5}{'BLK':>5}{'TOV':>5}{'PF':>4}{'PTS':>5}{'+/-':>5}")
            for p in sorted(side.roster, key=lambda p: -side.box[p.id].sec):
                b = side.box[p.id]
                if b.sec < 1:
                    print(f"{p.name:<27}  Did Not Play")
                    continue
                mp = f"{int(b.sec // 60)}:{int(b.sec % 60):02d}"
                print(f"{p.name:<27}{mp:>6}{b.fg:>4}{b.fga:>5}{b.tp:>4}{b.tpa:>5}{b.ft:>4}{b.fta:>5}"
                      f"{b.orb:>5}{b.drb:>5}{b.orb + b.drb:>5}{b.ast:>5}{b.stl:>5}{b.blk:>5}{b.tov:>5}{b.pf:>4}"
                      f"{b.pts:>5}{b.pm:>+5}")
            for p in side.inactive:
                print(f"{p.name:<27}  Inactive")
            for p in getattr(side, "rested", []):
                print(f"{p.name:<27}  Rest")
            for p in side.out:
                print(f"{p.name:<27}  Out ({p.injury})")
            for pid, days in side.hurt.items():
                name = next(p.name for p in side.roster if p.id == pid)
                print(f"Injured: {name}, out {days} day{'s' if days > 1 else ''}")
            print(f"Fast break points: {side.fbp}")


def many(league, home, away, n, seed):
    tot = defaultdict(lambda: defaultdict(float))
    team = defaultdict(lambda: defaultdict(float))
    names = {p.id: p.name for p in league.players}
    wins = defaultdict(int)
    plays = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    hurt = []
    for i in range(n):
        g = Game(league, home, away, seed=None if seed is None else seed + i).play()
        wins[g.home.name if g.home.score > g.away.score else g.away.name] += 1
        for side in (g.home, g.away):
            team[side.name]["pts"] += side.score
            hurt.extend(side.hurt.values())
            for k, (c, pts) in side.plays.items():
                plays[side.name][k][0] += c
                plays[side.name][k][1] += pts
            for pid, b in side.box.items():
                for f in Line.FIELDS:
                    tot[pid][f] += getattr(b, f)
                    team[side.name][f] += getattr(b, f) if f != "pts" else 0
                tot[pid]["gp"] += 1 if b.sec > 0 else 0
    print(f"{n} games. Wins: " + ", ".join(f"{k} {v}" for k, v in wins.items()))
    print(f"\n{'Team':<16}{'PTS':>6}{'FG%':>7}{'3PA':>6}{'3P%':>7}{'FTA':>6}{'FT%':>7}{'ORB':>6}{'DRB':>6}"
          f"{'AST':>6}{'STL':>6}{'BLK':>6}{'TOV':>6}{'PF':>6}")
    for name, t in team.items():
        g = n
        print(f"{name:<16}{t['pts']/g:>6.1f}{t['fg']/t['fga']:>7.3f}{t['tpa']/g:>6.1f}{t['tp']/max(t['tpa'],1):>7.3f}"
              f"{t['fta']/g:>6.1f}{t['ft']/max(t['fta'],1):>7.3f}{t['orb']/g:>6.1f}{t['drb']/g:>6.1f}"
              f"{t['ast']/g:>6.1f}{t['stl']/g:>6.1f}{t['blk']/g:>6.1f}{t['tov']/g:>6.1f}{t['pf']/g:>6.1f}")
    if hurt:
        print(f"\nIn-game injuries: {len(hurt)/n/2:.2f} per team per game, median {statistics.median(hurt):.0f} days out, "
              f"{sum(d > 42 for d in hurt)/len(hurt):.0%} longer than 6 weeks")
    print(f"\nPlay types (half court): share of plays, points per play")
    for name, pl in plays.items():
        total = sum(c for c, _ in pl.values()) or 1
        print(f"  {name:<14}" + "  ".join(f"{PLAYS[k]['name']} {pl[k][0]/total:.0%} ({pl[k][1]/max(pl[k][0],1):.2f})"
                                       for k in PLAYS if k in pl))
    print(f"\n{'Player':<27}{'OVR':>5}{'MIN':>6}{'PTS':>6}{'FGA':>6}{'FG%':>7}{'3PA':>6}{'3P%':>7}{'FT%':>7}"
          f"{'TRB':>6}{'AST':>6}{'STL':>6}{'BLK':>6}{'TOV':>6}")
    for p in sorted(league.players, key=lambda p: (p.team, -tot[p.id]["sec"])):
        if p.team not in (home, away):
            continue
        t = tot[p.id]
        print(f"{names[p.id]:<27}{p.overall:>5.0f}{t['sec']/60/n:>6.1f}{t['pts']/n:>6.1f}{t['fga']/n:>6.1f}"
              f"{t['fg']/max(t['fga'],1):>7.3f}{t['tpa']/n:>6.1f}{t['tp']/max(t['tpa'],1):>7.3f}"
              f"{t['ft']/max(t['fta'],1):>7.3f}{(t['orb']+t['drb'])/n:>6.1f}{t['ast']/n:>6.1f}"
              f"{t['stl']/n:>6.1f}{t['blk']/n:>6.1f}{t['tov']/n:>6.1f}")


def ask_matchup(league, a):
    """Run with no options (like hitting play in an editor): ask which teams play."""
    teams = sorted({p.team for p in league.players if p.team in TEAM_NAMES})
    print("Teams: " + ", ".join(f"{t} {TEAM_NAMES[t]}" for t in teams))

    def ask(prompt, default):
        while True:
            text = input(f"{prompt} [{default}]: ").strip()
            if not text:
                return default
            if text.isdigit() and int(text) in teams:
                return int(text)
            print("Pick one of: " + ", ".join(str(t) for t in teams))

    a.home = ask("Home team", a.home)
    a.away = ask("Away team", a.away)
    while a.home == a.away:
        print("Pick two different teams")
        a.away = ask("Away team", a.away)
    games = input("How many games? (Enter for 1 game with play-by-play) [1]: ").strip()
    if games.isdigit() and int(games) > 1:
        a.many = int(games)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", type=int, default=1)
    ap.add_argument("--away", type=int, default=2)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--many", type=int)
    ap.add_argument("--players", default=os.path.join(HERE, "data", "players.csv"))
    ap.add_argument("--impact", default=os.path.join(HERE, "data", "statImpact.csv"))
    a = ap.parse_args()
    league = League(a.players, a.impact)
    if len(sys.argv) == 1:
        ask_matchup(league, a)
    if a.many:
        many(league, a.home, a.away, a.many, a.seed)
        return
    g = Game(league, a.home, a.away, a.seed).play()
    g.print_pbp()
    g.print_box()


if __name__ == "__main__":
    main()
