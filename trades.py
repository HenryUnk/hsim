"""
Trades: what players and picks are worth to a team, the salary rules, and whether the other
team says yes.

Trade value is on its own scale, built from player value so that one great player is worth more
than two good ones (that's how real front offices think: stars win, depth is cheap).
  - player:   (player value - 72)^2.3 / 22, plus or minus how good his contract is
  - pick:     by round and how far out, cut down by protections, plus swap rights
Then the team's direction tilts it: rebuilding teams love picks and youth, contenders want players.
All numbers are a baseline to tune. Picks will get smarter later (standings, lottery odds).
"""

import math

import datetime

import contracts as C
import negotiation as N

TRADE = dict(
    replacement=72.0,       # player value at or below this has no trade value
    power=2.3,              # how much stars outweigh role players: an MVP is worth far more than two good starters
    scale=22.0,             # (with power 2.3 a player value 86 guy is worth the same as before: about one 1st)
    contract_per_m=0.12,    # each $1M a year he's underpaid (or overpaid), per year left: +/- this much
    accept_margin=1.0,      # the other team wants to come out at least this far ahead
    expiring=0.75,          # a player in the last year of his deal is worth 75% (he can walk this summer)
    player_option=0.85,     # one year left plus a player option: 85% (he can opt out)
    # money in a deal (Game.money_gain): this season's payroll against the team's payroll target, per $1M
    money_over=0.12,        # each $1M over its target
    money_apron2=0.08,      # each $1M over the second apron, on top (its rules hurt everyone)
)


# Trade window: open from the start of the season to the deadline (real 2026-27 date), then shut
# until the offseason.
TRADE_DEADLINE = datetime.date(2027, 2, 11)

PICK_PV = dict(top=78.0, range=19.0, decay=14.0, second_top=76.0, second_low=72.0)   # see pick_pv

PICKS = dict(
    first=16.6,             # an average unprotected 1st (pick 15, player value 85: a good starter), for rollovers and
                            # picks with no projection; a star is worth 4-6 of them, a role player or an old vet less
    second=1.0,
    yearly=0.95,            # each year further out: 5% less (it's farther from helping)
    protection=1.2,         # top-X protection takes off X/30 * this much of the value...
    rollover=0.5,           # ...but only half of that if it rolls over to next year
    to_seconds=0.85,        # ...or 85% of it if it turns into seconds
    swap_first=3.0,         # holding the right to swap 1sts
    swap_second=0.3,
    rebuild_picks=0.6,      # a full rebuilder values picks 60% more...
    contend_picks=0.3,      # ...a full contender 30% less (see pick_lean)
    # next draft's picks are valued by where they're likely to land (see Game.pick_ev): a slot's value is its
    # player value (pick_pv) turned into trade value like a player's (slot_value)
    sims=150,               # how many end-of-season finishes are simulated to get each team's pick odds
    strength_pct=0.045,     # before games are played: each point of top-8 overall above average = +.045 win %
    early_noise=0.10,       # how far a team's final record can still move (win % spread) on opening night...
    late_noise=0.012,       # ...and on the last day
    future_pull=0.6,        # later drafts: each year out, a team's projected record moves 40% back toward .500...
    future_spread=0.5,      # ...and the spread of where it could finish grows
)


def pick_lean(window):
    """How much a team values picks for its direction (-1 rebuilding .. +1 contending): a rebuilder far more."""
    return 1 - (PICKS["rebuild_picks"] if window < 0 else PICKS["contend_picks"]) * window


def pick_pv(n):
    """A pick's player value (the same scale as players): what the player picked there is usually worth.
    1st round: top + range x e^(-(n - 1) / decay): #1 about 97, #5 about 92, #15 about 85, #30 about 80.
    2nd round: second_top at #31 down to second_low at #60."""
    P = PICK_PV
    if n <= 30:
        return P["top"] + P["range"] * math.exp(-(n - 1) / P["decay"])
    k = n - 30
    return P["second_top"] - (P["second_top"] - P["second_low"]) * (k - 1) / 29


def slot_value(n):
    """Trade value of pick number n (1-30 first round, 31-60 second): its player value, turned into trade value
    the same way a player's is."""
    return max(0.0, pick_pv(n) - TRADE["replacement"]) ** TRADE["power"] / TRADE["scale"]

# Salary matching for teams over the cap (2023 CBA style, 2026-27 bands)
MATCH = dict(
    small=7_500_000,        # sending out up to this: can take back 200% + $250K
    big=29_000_000,         # between small and big: can take back outgoing + $7.5M; above big: 125% + $250K
    cushion=250_000,
    apron1_ratio=1.00,      # over the first apron after the trade: can only take back 100%
)
# Over the second apron after the trade:
#   - can't take back more salary than goes out (100%)
#   - can't combine two or more players' salaries to match
#   - can't trade its first-round pick seven drafts out (it's frozen)
FROZEN_PICK_YEARS = 7


def player_trade_value(pv, salaries_left, market, last_is_player_option=False):
    """pv = player value as this team sees him. salaries_left = what he's still owed, by year.
    Expiring deals are worth less: he can leave in free agency this summer."""
    base = max(0.0, pv - TRADE["replacement"]) ** TRADE["power"] / TRADE["scale"]
    if len(salaries_left) == 1:
        base *= TRADE["expiring"]
    elif len(salaries_left) == 2 and last_is_player_option:
        base *= TRADE["player_option"]
    if market is None:              # his contract is already in his player value (value.py: money)
        return base
    surplus = sum(market - s for s in salaries_left) / 1e6     # $M of value over (or under) his pay
    return base + surplus * TRADE["contract_per_m"]


def pick_label(pick, team_abbr):
    rnd = "1st" if int(pick["round"]) == 1 else "2nd"
    label = f"{pick['draftYear']} {team_abbr(int(pick['originalTeamID']))} {rnd}"
    top = (pick.get("protectedTop") or "").strip()
    if top and "noswap" not in (pick.get("ifProtected") or ""):
        label += f" (top-{top})" if "-" not in top else f" (prot {top})"
    if (pick.get("swapTeamID") or "").strip():
        label += f" (swap: {team_abbr(int(pick['swapTeamID']))})"
    return label


def pick_value(pick, first_draft, window=0.0):
    """Value of a pick to a team with this direction (-1 rebuilding .. +1 contending)."""
    rnd = int(pick["round"])
    years_out = max(0, int(pick["draftYear"]) - first_draft)
    v = (PICKS["first"] if rnd == 1 else PICKS["second"]) * PICKS["yearly"] ** years_out
    top = (pick.get("protectedTop") or "").strip()
    what = (pick.get("ifProtected") or "void").strip()
    if top and "noswap" not in what:
        import draft as DR
        loss = min(1.0, DR.prot_size(top, rnd) / 30 * PICKS["protection"])
        loss *= (PICKS["rollover"] if what.startswith("rollover") else
                 PICKS["to_seconds"] if what.startswith(("toSeconds", "pick:", "to:")) else 1.0)
        v *= 1 - loss
    return v * pick_lean(window)


def swap_value(pick, window=0.0):
    """Holding the right to swap into this pick."""
    v = PICKS["swap_first"] if int(pick["round"]) == 1 else PICKS["swap_second"]
    return v * pick_lean(window)


# Newly signed free agents can't be traded until Dec 15 or 3 months after signing, whichever is later.
# Players acquired in a trade can't be combined with other salary in another trade for 2 months.
SIGNED_WAIT_MONTHS = 3
SIGNED_WAIT_UNTIL = (12, 15)
AGGREGATE_WAIT_MONTHS = 2


# Extensions (2023 CBA). players tab: extensionDate + extensionType.
#   veteran:  can't be traded for 6 months (an extension with more than 4 total years, a first-year raise
#             over 20% or later raises over 5% - nearly every big one)
#   small:    a veteran extension inside those limits: no restriction
#   supermax: designated veteran extension: can't be traded for a year
#   rookie:   rookie scale extension: no restriction
# Two-way contracts: can't be traded for 30 days after signing.
# Draft picks on rookie scale contracts: can't be traded for 30 days after signing.
EXTENSION = dict(veteran_months=6, supermax_months=12, two_way_days=30, rookie_days=30)


def extension_until(ext_date, ext_type):
    """First day a player can be traded after his extension (None = no restriction)."""
    if not ext_date:
        return None
    t = (ext_type or "").replace(" ", "").lower()
    if t == "veteran":
        return add_months(ext_date, EXTENSION["veteran_months"])
    if t == "supermax":
        return add_months(ext_date, EXTENSION["supermax_months"])
    return None


def add_months(day, months):
    m = day.month - 1 + months
    y, m = day.year + m // 12, m % 12 + 1
    for d in (day.day, 30, 29, 28):
        try:
            return datetime.date(y, m, d)
        except ValueError:
            continue


def tradeable_from(signed):
    """First day a newly signed free agent can be traded (signed = date he signed, or None)."""
    if not signed:
        return None
    season_start = signed.year if signed.month >= 7 else signed.year - 1
    dec15 = datetime.date(season_start, *SIGNED_WAIT_UNTIL)
    return max(dec15, add_months(signed, SIGNED_WAIT_MONTHS))


def window_open(day):
    return day <= TRADE_DEADLINE


def max_incoming(outgoing, payroll_after, under_cap_after):
    """Most salary a team may take back for this much going out."""
    if under_cap_after:
        return float("inf")
    if payroll_after > C.LEAGUE_MONEY["apron1"]:
        return outgoing * MATCH["apron1_ratio"]
    if outgoing <= MATCH["small"]:
        return outgoing * 2 + MATCH["cushion"]
    if outgoing <= MATCH["big"]:
        return outgoing + MATCH["small"]
    return outgoing * 1.25 + MATCH["cushion"]
