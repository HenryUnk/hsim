"""
Contracts, read from the sheet's contract columns (contractType, optionType, optionYears,
year1..year6, guaranteed). year1 is always THIS season, year2 the next one, and so on: every July 1 (new
league year) everyone's salaries slide over one column and the season that just ended drops off (see
ContractsMixin.shift_contract_years). Six columns cover any deal: the longest is 5 years, and an extension adds
at most 5 onto the season he's in. optionYears = how many of the last salary years are options (player or team).
guaranteed = total money guaranteed from year1 on (Basketball Reference's "Guaranteed" column). It
covers the salaries in order, so a $30M guarantee on 9 + 9.45 + 9.9 + 10.35 covers the first three
years and $1.65M of the fourth. 0 = nothing guaranteed (free to cut). Blank = fully guaranteed.

League money lines are the NBA's official 2026-27 numbers (pr.nba.com/2026-27-salary-cap).
"""

FIRST_SEASON = 2026          # the season year1 is right now (moves up every July 1; the gameState tab's startDate sets it)
START_SEASON = 2026          # the season the save started in (fixed)
SCALE_SEASON = 2026          # the season the rookie scale table (draft.py) is written for
YEARS = 6                    # salary columns per player (year1 = this season ... year6)
SHOW_YEARS = 6               # seasons shown on the contracts page

LEAGUE_MONEY = {             # 2026-27
    "cap": 164_961_000,
    "tax": 200_428_000,
    "apron1": 209_015_000,
    "apron2": 221_686_000,
    "minimum_payroll": 148_465_000,
}

# Money lines by season. 2026-27 is official. 2027-28 is the league's latest projection (Sept 2026:
# cap $176M, tax $213M); the aprons go up by the same % as the tax, the way the CBA does it.
# After that it's a guess: +7% a year.
MONEY_BY_SEASON = {
    2026: dict(LEAGUE_MONEY),
    2027: {"cap": 176_000_000, "tax": 213_000_000,
           "apron1": round(209_015_000 * 213 / 200.428), "apron2": round(221_686_000 * 213 / 200.428),
           "minimum_payroll": round(176_000_000 * 0.9)},
}
YEARLY_GROWTH = 0.07

# Seasons before the save (official numbers), for deals signed back then: a rookie-scale deal from the 2023 draft
# was set off the 2023-24 cap (qualifying offers read draft slots off those salaries).
PAST_MONEY = {
    2022: {"cap": 123_655_000, "tax": 150_267_000, "apron1": 156_983_000, "apron2": 156_983_000, "minimum_payroll": 111_290_000},
    2023: {"cap": 136_021_000, "tax": 165_294_000, "apron1": 172_346_000, "apron2": 182_794_000, "minimum_payroll": 122_419_000},
    2024: {"cap": 140_588_000, "tax": 170_814_000, "apron1": 178_132_000, "apron2": 188_931_000, "minimum_payroll": 126_529_000},
    2025: {"cap": 154_647_000, "tax": 187_895_000, "apron1": 195_945_000, "apron2": 207_824_000, "minimum_payroll": 139_182_000},
}


def money_for(season):
    if season in MONEY_BY_SEASON:
        return MONEY_BY_SEASON[season]
    last = max(MONEY_BY_SEASON)
    if season < last:
        if season < min(MONEY_BY_SEASON) and season in PAST_MONEY:
            return PAST_MONEY[season]
        return MONEY_BY_SEASON[min(MONEY_BY_SEASON)]
    g = (1 + YEARLY_GROWTH) ** (season - last)
    return {k: round(v * g) for k, v in MONEY_BY_SEASON[last].items()}


def set_season(season):
    """New league year: the cap, tax and aprons move to that season's numbers."""
    LEAGUE_MONEY.update(money_for(season))


TYPE_NAMES = {"rookieScale": "Rookie scale", "veteran": "Veteran", "minimum": "Minimum",
              "twoWay": "Two-way", "exhibit10": "Exhibit 10", "exhibit9": "Exhibit 9",
              "freeAgent": "Free agent", "qualifyingOffer": "Qualifying offer", "gLeague": "G League", "tenDay": "10-day", "": "-"}

# Training camp deals (one year, minimum, non-guaranteed). Both count as standard contracts.
#   exhibit10: can be turned into a two-way before the season. If he's waived and goes to the team's
#              G League affiliate (60 days), he gets a bonus, and that bonus counts against the cap.
#   exhibit9:  only protects him if he gets hurt in camp. Otherwise a plain non-guaranteed minimum.
# Whoever is still on one after cut day is on a regular non-guaranteed minimum deal.
CAMP_TYPES = ("exhibit10", "exhibit9")
EXHIBIT10_MAX = 6              # per team
EXHIBIT10_BONUS = 91_000       # 2026-27 max bonus (moves with the cap, see negotiation.set_season)


def season_label(start_year):
    return f"{start_year}-{(start_year + 1) % 100:02d}"


def season_of(date):
    """The season a date belongs to: from July on it's the new season."""
    return date.year if date.month >= 7 else date.year - 1


class Contract:
    def __init__(self, info):
        self.type = (info.get("contractType") or "").strip()
        self.option = (info.get("optionType") or "").strip() or "none"
        try:
            self.option_years = int(float(info.get("optionYears") or 0))
        except ValueError:
            self.option_years = 0
        # blank years count as 0 (a deal signed in a later season starts after some blanks); trailing blanks dropped
        self.salaries = []
        for i in range(1, YEARS + 1):
            v = (info.get(f"year{i}") or "").replace(",", "").replace("$", "").strip()
            self.salaries.append(int(float(v)) if v else 0)
        while self.salaries and not self.salaries[-1]:
            self.salaries.pop()
        g = (info.get("guaranteed") or "").replace(",", "").replace("$", "").strip()
        self.guaranteed = int(float(g)) if g else sum(self.salaries)

    @property
    def two_way(self):
        return self.type == "twoWay"

    @property
    def exhibit10(self):
        return self.type == "exhibit10"

    @property
    def camp(self):
        return self.type in CAMP_TYPES

    @property
    def years(self):
        return len(self.salaries)

    def salary(self, i):
        """Salary in year i (0 = this season), or 0."""
        return self.salaries[i] if 0 <= i < len(self.salaries) else 0

    def option_in(self, i):
        """'player' / 'team' if year i is an option year, else None."""
        if self.option == "none" or not self.option_years:
            return None
        return self.option if i >= len(self.salaries) - self.option_years and i < len(self.salaries) else None

    def guaranteed_in(self, i):
        """How much of year i's salary is guaranteed (guarantee fills the years in order from year1)."""
        left = self.guaranteed
        for y, sal in enumerate(self.salaries):
            part = min(sal, max(0, left))
            if y == i:
                return part
            left -= sal
        return 0

    def total(self):
        return sum(self.salaries)

    def last_season(self):
        return FIRST_SEASON + len(self.salaries) - 1 if self.salaries else None


import datetime

# Option deadlines. Rookie scale team options (3rd and 4th year) are due Oct 31 the season before.
# Everything else (player and team options on regular deals) is due June 29, right before free agency.
ROOKIE_OPTION_DAY = (10, 31)
OPTION_DAY = (6, 29)


def next_option(c):
    """Index of the next option year still to be decided, or None."""
    if c.option == "none" or not c.option_years or not c.salaries:
        return None
    return len(c.salaries) - c.option_years


def option_deadline(c):
    """Last day to decide the next option year (or None)."""
    i = next_option(c)
    if i is None:
        return None
    season = FIRST_SEASON + i
    if c.type == "rookieScale":
        return datetime.date(season - 1, *ROOKIE_OPTION_DAY)
    return datetime.date(season, *OPTION_DAY)


def contract(p):
    if not hasattr(p, "_contract"):
        p._contract = Contract(p.info)
    return p._contract


OTHER_CLUBS = set()      # clubs in leagues other than the NBA (G League...): their players aren't NBA free agents


def is_free_agent(p, team_ids):
    if p.info.get("retired") or p.info.get("rightsTeam"):     # a team holds his draft rights: not on the market
        return False
    if p.team in OTHER_CLUBS:          # signed with a club in another league
        return False
    return p.team not in team_ids or contract(p).type == "freeAgent"


GLEAGUE_CLUBS = set()    # G League clubs: their players can be signed by any NBA team (a call-up), like real life


def gleague_signable(p):
    """On a G League deal: any NBA team can sign him (not a free agent, but not off the market either)."""
    return p.team in GLEAGUE_CLUBS and contract(p).type == "gLeague" and not p.info.get("retired")


def can_sign(p, team_ids):
    """NBA teams can sign him: a free agent or a G League player."""
    return is_free_agent(p, team_ids) or gleague_signable(p)


# Luxury tax (2023 CBA, non-repeater): per $5M bracket over the tax line, $1.50 / 1.75 / 2.50 / 3.25 per $1, then
# +$0.50 for every bracket after that. The bracket size grows with the tax line.
TAX_RATES = (1.50, 1.75, 2.50, 3.25)
TAX_STEP = 0.50
TAX_BRACKET = 5_000_000 / 200_428_000      # a bracket, as a share of the tax line


def tax_bill(payroll, money=None):
    """The luxury tax a payroll owes (0 under the tax line)."""
    M = money or LEAGUE_MONEY
    over, bracket = payroll - M["tax"], TAX_BRACKET * M["tax"]
    bill, i = 0.0, 0
    while over > 0:
        rate = TAX_RATES[i] if i < len(TAX_RATES) else TAX_RATES[-1] + TAX_STEP * (i - len(TAX_RATES) + 1)
        bill += min(over, bracket) * rate
        over -= bracket
        i += 1
    return bill


def real_cost(payroll, money=None):
    """What a payroll actually costs the owner: salaries plus the tax bill."""
    return payroll + tax_bill(payroll, money)


def money(v, short=False):
    if short:
        return f"${v / 1e6:.1f}M"
    return f"${v:,.0f}"
