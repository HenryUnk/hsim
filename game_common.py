"""Shared by the game files: imports, league rules and calendar constants, colors, and small helpers.
Every gm_*.py file and hoops_game.py does `from game_common import *`."""

import calendar
import datetime
import os
import math
import random
import sys

import pygame

import game_sim as sim
import contracts as C
import value as V
import negotiation as N
import trades as T
import free_agency as FA
import ai_trades as AT
import draft as DR
import retirement as R
import csv as _csv
from development import Development, PHYSICAL, SHOOTING, PASSING, MENTALS, DEFENSE, OTHER
import development as D
from box_score_app import (App as BoxScore, W, H, FPS, text, font, team_color, abbr, fit, to_canvas, hex_color,
                           PAGE_BG, CARD, HEADER_BG, LINE, TEXT, SOFT, TOP_BAR, BUTTON, BUTTON_HOVER,
                           ACCENT, ACCENT_HOVER, WHITE, LIGHT)

# Apple Calendar look
TODAY_RED = hex_color("EB4D3D")
WIN = hex_color("1E9E4A")
LOSS = hex_color("D0302F")

# Coaching styles you can pick: (sim key, name, what it does / the catch)
OFFENSE_MENU = [
    ("dynamic", "Dynamic", "Balanced, no lean"),
    ("driveandkick", "Drive and Kick", "Drives and kickout threes, more assists / more turnovers"),
    ("paceandspace", "Pace and Space", "Fast, lots of threes / fewer offensive boards, lives and dies by the three"),
    ("postheavy", "Inside Out", "Feeds the bigs, draws fouls / slow, few threes, doubles cause turnovers"),
    ("heliocentric", "Heliocentric", "Everything through the star / he tires, role players colder"),
    ("motion", "Motion", "Cuts and ball movement, shots spread out / fewer free throws"),
]
DEFENSE_MENU = [
    ("dynamic", "Dynamic", "Balanced, no lean"),
    ("switcheverything", "Switch Everything", "Takes away threes / bigs get posted up by guards"),
    ("blitzandhustle", "Blitz and Hustle", "Traps, steals, turnovers / more fouls, roll man open"),
    ("dropcoverage", "Drop Coverage", "Protects the rim / gives up pull-up mid-range"),
    ("packline", "Pack Line", "Walls off the paint / gives up threes"),
    ("zone", "Zone", "Packs the paint, stops post-ups / gives up threes"),
]

# Player page: rating colors (at or above GOOD is green, below BAD is red, black in between)
GOOD, BAD = 80, 65


def rating_color(v):
    return WIN if v >= GOOD else (LOSS if v < BAD else TEXT)


# Player page rating groups, four columns: (group title, [(sheet column, label), ...])
RATING_COLUMNS = [
    [("SHOOTING", [("threeShooting", "Three-point"), ("midrangeShooting", "Mid-range"), ("closeShooting", "Close"),
                   ("layup", "Layup"), ("dunkAbility", "Dunk"), ("shootingOffDribble", "Off the dribble"),
                   ("postUpFinesse", "Post finesse"), ("postUpPower", "Post power"), ("freeThrow", "Free throw")]),
     ("PLAYMAKING", [("ballHandling", "Ball handling"), ("courtVision", "Court vision"), ("passAbility", "Passing")])],
    [("DEFENSE", [("onBallDefense", "On-ball"), ("offBallDefense", "Off-ball"), ("stealAbility", "Steals"),
                  ("blockAbility", "Blocks"), ("defensePositioning", "Positioning")]),
     ("REBOUNDING", [("reboundIQ", "Rebound IQ"), ("reboundHustle", "Rebound hustle")]),
     ("OFF THE BALL", [("offBallOffense", "Off-ball offense"), ("screenSetting", "Screens"),
                       ("foulDrawing", "Drawing fouls")])],
    [("ATHLETIC", [("speed", "Speed"), ("acceleration", "Acceleration"), ("verticalJump", "Vertical"),
                   ("shiftiness", "Shiftiness"), ("strength", "Strength"), ("stamina", "Stamina"),
                   ("injuryResistance", "Injury resistance")]),
     ("POSITIONS", [("pointGuard", "Point guard"), ("shootingGuard", "Shooting guard"), ("smallForward", "Small forward"),
                    ("powerForward", "Power forward"), ("center", "Center")])],
    [("MENTAL", [("basketballIQ", "Basketball IQ"), ("confidence", "Confidence"), ("focus", "Focus"),
                 ("leadership", "Leadership"), ("teamWork", "Teamwork"), ("hustle", "Hustle"),
                 ("aggressiveness", "Aggressiveness"), ("passion", "Passion"), ("playDiscipline", "Discipline"),
                 ("dedication", "Dedication"), ("fame", "Fame")])],
]

# Schedule: for now just the first month, one game every few days
GAMES_PER_TEAM = 82
SEASON_END = datetime.date(2027, 4, 11)            # real last day of the 2026-27 regular season
OFF_DAYS = {datetime.date(2026, 11, 3),            # Election Day (no games league-wide)
            datetime.date(2026, 11, 26),           # Thanksgiving
            datetime.date(2027, 4, 10)}            # the day before the last day
ALL_STAR_BREAK = (datetime.date(2027, 2, 18), datetime.date(2027, 2, 23))   # All-Star weekend in Phoenix, Feb 19-21
PLAYOFFS_START = datetime.date(2027, 4, 17)       # real 2027 playoff start
# Playoff and schedule format. Defaults only: the leagues and conferences tabs (league_rules.py) set these.
PLAYOFF_SPOTS = 4                                  # per conference unless the conferences tab says otherwise (use 2, 4, 8, 16)
RERATE_DAYS = 7     # how often everyone's overall is recalculated from their (slowly changing) ratings
PLAY_IN = 4         # play-in teams per conference (leagues tab playInTeams): the last two playoff seeds and the two
                    # teams after them (7-10 with 8 spots). 7 hosts 8 (winner is the 7 seed), 9 hosts 10 (loser is out),
                    # then the 7/8 loser hosts the 9/10 winner for the 8 seed. 0 = no play-in.
SERIES_LENGTHS = [7]                               # best of, by round (the last one repeats)
SERIES_GAP = 2                                    # days between games in a series
ROUND_GAP = 2                                     # days between one round ending and the next starting
HOME_PATTERN_TEXT = "2-2-1-1-1"                   # games at the higher seed, then the lower seed, then the higher...
RESEED = True                                     # each round: best seed left plays the worst (False = fixed bracket)
FINALS_HOME = "record"                            # Finals home court: better record, or a conference name that always hosts
MATCHUP_WEIGHTS = dict(division=4.0, conference=3.5, other=2.0)   # how often you meet each team, scaled to GAMES_PER_TEAM
# How the regular-season calendar is laid out (leagues tab; see league_rules.py)
SCHEDULE = dict(opening_games=2,      # games on opening night
                christmas_games=5,    # games on Christmas Day (0 = no Christmas games)
                last_day_games=15,    # games on the last day of the regular season
                back_to_backs=14,     # about how many back-to-backs each team plays
                max_trip=6,           # longest road trip / home stand
                rematch_days=7)       # the same two teams don't meet again within this many days

# Condition: season wear, 0-100 (leagues tab). Every game costs condition (minutes, stamina, age),
# every day off gives some back. Low condition = less energy in games and more injuries.
WEAR = dict(per_minute=0.4,      # condition lost per minute played (average stamina, under 30)
            recovery=0.35,       # share of the missing condition that comes back each day
            rest_threshold=80)   # AI coaches start resting a player below about this (see rest_line)

# Off-court absences during the season (illness, practice tweaks, personal reasons): chance per rostered
# player per day (times the season load, see game_sim.INJURY_LOAD), and how long: (chance, min days, max days).
OFF_COURT = dict(rate=0.0016,
                 days=[(0.60, 1, 2), (0.30, 3, 6), (0.10, 7, 14)])

# Team direction (leagues tab). Each team re-decides twice a year: midseason (check_days before the trade
# deadline) and when its season ends. Wins are an 82-game pace; core age is the top 8 players' age,
# weighted toward the best of them.
#                 bad (< rebuild_wins)  average      good (>= buy_wins)  great (>= contend_wins)
#   young core    rebuilding            rebuilding   buying              contending
#   average core  rebuilding            no direction buying              contending
#   old core      selling               selling      contending          contending
DIRECTION = dict(contend_wins=50, buy_wins=42, rebuild_wins=35,
                 young_age=26.0, old_age=29.0,   # core age at or under young_age is young, at or over old_age is old
                 check_days=14)
DIRECTION_COLORS = {"contending": WIN, "buying": hex_color("2B7BD6"), "nodirection": hex_color("6C6D6F"),
                    "selling": hex_color("D98A00"), "rebuilding": LOSS}
DIRECTION_NAMES = {"contending": "Contending", "buying": "Buying", "nodirection": "No direction",
                   "selling": "Selling", "rebuilding": "Rebuilding"}

# Rebuilding and selling teams lean a little toward their young guys when the coach sets the lineup and the
# rotation: rating points added to his value (full at full_age and younger, fading to nothing at none_age).
# Small on purpose: the best players still play. Playoff games: none.
YOUTH_MINUTES = dict(bonus=2.5, full_age=21.0, none_age=24.0, directions=("rebuilding", "selling"))

# Match importance, 0-100 (leagues tab). Decides who gets rested and how hard teams go.
IMPORTANCE = dict(regular=40,        # a normal regular-season game
                  race=65,           # the last race_days of the season, still playing for something
                  locked=25,         # the last race_days, playoff spot clinched or out of it
                  race_days=30,
                  playoffs=[80, 85, 90, 100],   # by round (the last one repeats)
                  elimination=10,    # added when a loss ends someone's season
                  no_rest=75)        # nobody rests at or above this


def series_length(rnd):
    return SERIES_LENGTHS[min(rnd, len(SERIES_LENGTHS)) - 1]


def home_pattern(length):
    """[True, True, False, ...]: is the higher seed home in game 1, 2, 3...? From HOME_PATTERN_TEXT ("2-2-1-1-1"),
    cut to the series length; if the pattern is too short it keeps alternating one game at a time."""
    out, high = [], True
    for chunk in HOME_PATTERN_TEXT.replace(" ", "").split("-"):
        if chunk.isdigit():
            out += [high] * int(chunk)
            high = not high
    while len(out) < length:
        out.append(high)
        high = not high
    return out[:length]


def bracket_order(n):
    """Seeds (1-based) in bracket order, paired off two at a time: 4 -> 1,4,2,3; 8 -> 1,8,4,5,2,7,3,6.
    Keeps 1 and 2 apart until the last round of the bracket."""
    order = [1]
    while len(order) < n:
        m = len(order) * 2
        order = [x for s in order for x in (s, m + 1 - s)]
    return order if len(order) == n else list(range(1, n + 1))
OPENING_NIGHT = datetime.date(2026, 10, 20)        # real 2026-27 NBA opening night
SAVE_START = datetime.date(2026, 10, 20)          # the save starts on opening night (rosters as of the real Oct 20)


DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def _start_date():
    """gameState tab, key startDate (Oct 20 2026): the day a new save starts. The sheet's rosters and contracts
    are as of this day (year1 = the season it's in); real games before it come from the schedule tab (scores and
    box columns), the rest are simmed."""
    path = os.path.join(DATA_DIR, "gameState.csv")
    if os.path.exists(path):
        for r in _csv.DictReader(open(path, newline="", encoding="utf-8")):
            if (r.get("key") or "").strip() == "startDate":
                text = (r.get("value") or "").strip().strip('"').replace(",", "")
                for fmt in ("%b %d %Y", "%Y-%m-%d", "%m/%d/%Y", "%B %d %Y"):
                    try:
                        return datetime.datetime.strptime(text, fmt).date()
                    except ValueError:
                        pass
    return SAVE_START


SAVE_START = _start_date()
C.FIRST_SEASON = C.START_SEASON = C.season_of(SAVE_START)
ROSTER_DEADLINE = datetime.date(2026, 10, 19)     # real 2026 deadline: rosters down to 15 standard + 3 two-way

# Each league's calendar (month, day), by leagueID: when its regular season starts and ends. A team is
# "onSeason" from opening night until its season ends (regular season over and not in the playoffs, knocked
# out, or the Finals are done), and "offSeason" the rest of the year (summer and training camp).
# Development uses this: game reps in season, summer work in the offseason. Add a line for a new league.
LEAGUE_CALENDAR = {
    1: dict(opening=(10, 20), regular_end=(4, 11)),     # NBA
}
STANDARD_MAX = 15
STANDARD_MIN = 14     # after cut day: under this, the league signs the best guys who'll take the minimum
TWO_WAY_MAX = 3
OFFSEASON_MAX = 21    # offseason and camp: everyone on the roster, standard and two-way
TWO_WAY_UP_BELOW = 0    # AI two-way sent down: he still comes up for a game when the team has fewer healthy standard players than
                        # this (0 = never: the weekly top-13 check already counts injuries; 15 had nearly every two-way at 50 games)
TWO_WAY_GAMES = 50    # a two-way player can be active for this many regular-season games (leagues tab twoWayGameLimit);
                      # none in the playoffs or play-in
PICK_YEARS = 7        # teams can trade picks this many drafts out; after each draft a new year opens (tradablePickYears)

# Jersey numbers (0-99 and 00). Everyone keeps his number, even as a free agent. When he joins a
# team (signing or trade) he takes his preferred number if nobody there has it, otherwise his current
# number, otherwise a free number drawn by number_weight(): low numbers most of the time, high ones rare,
# with the numbers players actually like getting a boost (single digits, doubles like 55 or 88, round
# numbers like 20 or 35). The falloff is exp(-(n/SPREAD)^POWER), so plain numbers past the 30s drop off
# fast (a 47 or 63 is rare). Doubles fall off slower (DOUBLE_SPREAD) so 77, 88, 99 still show up.
NUMBER_SPREAD = 26.0
NUMBER_POWER = 2.0
DOUBLE_SPREAD = 24.0
NUMBER_BOOST = dict(
    one_to_five=1.5,      # 1-5
    zero=1.4,             # 0
    six_to_nine=1.1,      # 6-9
    double=2.5,           # 11, 22, 33 ... 99 (and 00)
    round=1.4,            # ends in 0 or 5: 10, 15, 20 ... 95
    classic=1.3,          # numbers made famous: 23, 24, 30, 32, 34
)
CLASSIC_NUMBERS = {"23", "24", "30", "32", "34"}


def number_weight(num):
    """How likely a player is to pick this number when he has to choose one."""
    b = NUMBER_BOOST
    n = 40 if num == "00" else int(num)
    double = num == "00" or (n >= 11 and n % 11 == 0)
    w = math.exp(-n / DOUBLE_SPREAD) if double else math.exp(-(n / NUMBER_SPREAD) ** NUMBER_POWER)
    if double:
        w *= b["double"]
    elif 1 <= n <= 5:
        w *= b["one_to_five"]
    elif n == 0:
        w *= b["zero"]
    elif 6 <= n <= 9:
        w *= b["six_to_nine"]
    if n >= 10 and n % 5 == 0 and num != "00":
        w *= b["round"]
    if num in CLASSIC_NUMBERS:
        w *= b["classic"]
    return w

SCOUT = {"range_min": 4, "range_max": 12,     # leagues tab scoutRangeMin / scoutRangeMax: how wide a range can be
         "load": 5,                           # scoutLoad: players each scout (and you) can follow at full speed
         "per_minute": 0.0015,                # scoutPerMinute: knowledge per minute a watched guy plays (1 = known)
         "staff_base": 60,                    # scoutStaffBase: a scouting department this good scouts at 1x speed
         "start_draft": 8,                    # scoutStartDraft: prospects near your projected pick on your list at the start
         "start_share": 0.15,
         "report_tags": 4,                    # scoutReportTags: strengths / concerns his report lists once he's well scouted
         "grades_at": 0.5,
         "upside_cuts": [5.5, 4, 2.5, 1.2],
         "per_week": 0.05}                    # scoutPerWeek: knowledge a week for a watched recruit (no games to watch)   # scoutUpsideCuts: points still to come for Elite / Above average / Average / Below average                    # scoutGradesAt: how scouted he has to be for the scout's take                 # scoutStartShare: share of last season's minutes your scouts already saw

# The numbers above are the NBA defaults. The sheet's leagues and leagueMoney tabs override them
# (league_rules.py): roster limits, the calendar, playoffs, the cap and every contract table.
import league_rules
league_rules.apply(sys.modules[__name__])

# every game file registers itself here, so a new season's calendar (league_rules.apply_season) reaches all
# of them (each file has its own copy of names like SEASON_END)
RULE_MODULES = [sys.modules[__name__]]


def cut_day(d):
    """Roster cut day, any season (the day before opening night)."""
    return (d.month, d.day) == (ROSTER_DEADLINE.month, ROSTER_DEADLINE.day)
WEEKEND_BG = hex_color("F5F5F7")
OTHER_MONTH = hex_color("B8B8BC")
HOLD_COLOR = hex_color("8A7A3A")
RIGHTS_COLOR = hex_color("6B4FA0")   # draft rights (unsigned and stashed picks)
FA_BG = hex_color("FFF6D6")          # calendar: free agency rush (July 1-15)
OFFER_YELLOW = hex_color("F5C518")       # top bar: Trades button when teams have offers waiting
OFFER_YELLOW_HOVER = hex_color("E0B30F")
FA_TAG = hex_color("C99A06")
FA_RUSH_DAYS = 15
R_DAYS_AFTER_FINALS = 3     # retirement announcements, a few days after the Finals
R_PRESEASON = (10, 1)       # unsigned free agents decide again at training camp
GRID = hex_color("E2E2E5")
HOVER_BG = hex_color("EEF2FA")


def sheet_date(text):
    """A date from the sheet: 2026-10-20, 10/20/2026 or Oct 20 2026 (Sheets reformats dates on export)."""
    text = (text or "").strip()
    for f in ("%Y-%m-%d", "%m/%d/%Y", "%b %d %Y", "%B %d %Y"):
        try:
            return datetime.datetime.strptime(text, f).date()
        except ValueError:
            pass
    raise ValueError(f"not a date: {text!r}")


def last_name(name):
    parts = [w for w in name.split() if w.rstrip(".") not in ("Jr", "Sr", "II", "III", "IV")]
    return parts[-1] if parts else name


def wrap(s, size, width, bold=False):
    """Split text into lines that fit a width."""
    lines, cur = [], ""
    for word in str(s).split():
        test = f"{cur} {word}".strip()
        if font(size, bold).size(test)[0] <= width or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def clip(s, size, width, bold=False):
    """Cut text to fit a width (with ...)."""
    s = str(s)
    if font(size, bold).size(s)[0] <= width:
        return s
    while s and font(size, bold).size(s + "...")[0] > width:
        s = s[:-1]
    return s + "..."


# export everything, including _csv (a star import skips underscore names otherwise)
__all__ = [k for k in dict(globals()) if not k.startswith("__")]
