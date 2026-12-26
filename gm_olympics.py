"""International competitions: the Olympics, the FIBA World Cup, ... (competitions tab rows with kind
"international", + nations tab).

competitions tab: when it's played (firstYear, everyYears, start), call-up day (callupDay), how many teams, groups,
how many reach the knockout round, roster size, importance, prestige, staff sizes, hosts ("2028 USA; 2032 Australia").
Any number of these events; the code calls each one an "event" (the save keeps the latest one in _olympics, with its
competition id).
nations tab: every country that can play: abbreviation, FIBA ranking, colors, and placeholderOverall: how good its
players outside this league are (EuroLeague and domestic guys) for filling out its roster.

Who plays: the host plus the best-ranked countries (FIBA ranking) up to `teams`. On July 1 each country names its
roster: its best players in the league by nationality (it's the Olympics: everyone commits, except guys who are
hurt or 36 and older, who mostly let the next generation go), then placeholders for the rest: generic players around
the country's placeholderOverall. Placeholders only exist for these games (no player page, no career).
Olympians don't play Summer League.

Format: groups play round robin, the top teams go to a knockout bracket (quarterfinals, semis, then the gold and
bronze games). Played with the real game engine at high importance, with FIBA's 10-minute quarters. Real players' injuries count (that's the
risk teams worry about). Medals go on players' Career pages, and the results and the MVP make the news.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

import csv as _csv_mod

from game_common import *

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too

OLY = dict(per_position=2, every=2, knockout_gap=4, placeholder_sd=2.0, base_id=900)

# National team staff call-ups (every Olympics, July 1, with the rosters): a head coach and assistants (competitions
# tab maxStaff, head coach included). Part-time: everyone keeps his club job. One country per coach. Job by job (head
# coaches first), countries in reputation order (nations tab), each calls up the best coach for the job who says yes:
#   job pull   = country reputation x job prestige + own (he's from there) + free (out of work) - busy (an NBA
#                head coach, not his country)
#   event pull = the players' want (below) / 100: 1 at the Olympics, less at a lesser event, least for a big country
#   interest   = job pull x event pull; he says yes if interest >= his reputation
# A coach whose own country is in the field only works for it. Every country also has its own domestic coaches (from
# its own leagues and colleges, not in this game) who always say yes, rated around the country's reputation -
# domestic_gap (head coach) or - domestic_gap_asst (assistants); a real coach only gets the job if he's better.
# Players: both sides agree. The country wants its best; he says yes if he wants it enough for how good he is:
#   want = competition prestige + need x (100 - country reputation) x (100 - prestige) / 100
#   he plays if want + slack >= his overall
# A big country has less to prove at a lesser event, so its stars rest; small countries' guys almost always go.
# The Olympics (prestige 100): everyone wants it. Competition prestige: competitions tab prestige (blank 100). It
# scales coaches' interest too.
PLAYER_CALL = dict(need=2.0, slack=15)

# FIBA ranking (Elo): every country has a ranking score, starting at top - step x (nations tab fibaRank - 1). After
# every international game:
#   expected = 1 / (1 + 10 ^ ((their score - your score) / 400))     (your chance to win going in)
#   change   = k x competition prestige / 100 x (result - expected)  (result: 1 win, 0 loss)
# the winner gains it, the loser loses the same. The FIBA rank is the order of the scores: it decides who makes each
# event's field and how its groups are seeded.
RANKING = dict(top=1000.0, step=15.0, k=40.0, scale=400.0)

CALLUP = dict(own=30, free=10, busy=20, domestic_gap=5, domestic_gap_asst=15, domestic_sd=4, staff=5, medical=2,
              prestige=dict(headCoach=1.0, leadAssistant=0.75), assistant_prestige=0.65, medical_prestige=0.6)
# Medical (competitions tab maxMedical: head trainer, physical therapist): the same call-up, medical people only,
# job prestige medical_prestige; domestic trainers around reputation - domestic_gap_asst. They set the country's
# injury odds and lengths at the event, like a club's medical staff.
_HERE = os.path.dirname(os.path.abspath(__file__))


def _rows(name):
    path = os.path.join(_HERE, "data", name)
    return list(_csv_mod.DictReader(open(path, newline="", encoding="utf-8"))) if os.path.exists(path) else []


INTL = [r for r in _rows("competitions.csv") if (r.get("kind") or "").strip() == "international"
        and (r.get("competitionID") or "").strip()]
COMP_BY_ID = {r["competitionID"].strip(): r for r in INTL}
COMPETITION = COMP_BY_ID.get("OLY") or (INTL[0] if INTL else None)      # the default event (older saves)


def comp_id(c):
    return (c.get("competitionID") or "").strip() if c else ""


def comp_name(c):
    return ((c.get("competitionName") or "").strip() or comp_id(c)) if c else "Olympics"


def comp_short(c):
    """A short name for tabs and buttons ("FIBA World Cup" -> "World Cup")."""
    n = comp_name(c)
    return n[5:] if n.startswith("FIBA ") else n


def comp_held(c, year):
    """Is this event played in `year` (firstYear, everyYears)?"""
    if not c:
        return False
    first, every = _num(c, "firstYear", 2028), max(1, _num(c, "everyYears", 4))
    return year >= first and (year - first) % every == 0


def _on(v, year, default):
    try:
        d = datetime.datetime.strptime((v or "").strip(), "%b %d")
        return datetime.date(year, d.month, d.day)
    except ValueError:
        return default


def comp_start(c, year):
    return _on(c.get("start"), year, datetime.date(year, 7, 12))


def comp_callup(c, year):
    """Call-up day (competitions tab callupDay): rosters and staffs are named. Blank: 3 weeks before it starts."""
    return _on(c.get("callupDay"), year, comp_start(c, year) - datetime.timedelta(days=21))


def ko_stages(n):
    """The knockout rounds for n teams: 16 -> Round of 16, Quarterfinals, Semifinals, Medal games."""
    names = {16: "Round of 16", 8: "Quarterfinals", 4: "Semifinals"}
    out, k = [], n
    while k > 2:
        out.append(names.get(k, f"Round of {k}"))
        k //= 2
    return out + ["Medal games"]


def comp_days(c, year):
    """{date: stage} for an event: the group stage (everyone plays every other day), then each knockout round."""
    if not comp_held(c, year):
        return {}
    every = max(1, _num(c, "gameEvery", 2))
    size = -(-_num(c, "teams", 12) // max(1, _num(c, "groups", 3)))
    rounds = size - 1 if size % 2 == 0 else size
    start = comp_start(c, year)
    days = {start + datetime.timedelta(days=i * every): "Group stage" for i in range(rounds)}
    last = start + datetime.timedelta(days=(rounds - 1) * every)
    for i, stage in enumerate(ko_stages(_num(c, "knockoutTeams", 8))):
        days[last + datetime.timedelta(days=OLY["knockout_gap"] + i * every)] = stage
    return days


def comp_host(c, year):
    for part in ((c or {}).get("hosts") or "").split(";"):
        bits = part.strip().split(" ", 1)
        if len(bits) == 2 and bits[0] == str(year):
            return bits[1].strip()
    return None
NATIONS = [r for r in _rows("nations.csv") if (r.get("nation") or "").strip()]
NATIONS.sort(key=lambda r: int(float(r.get("fibaRank") or 99)))
for i, r in enumerate(NATIONS):        # each country gets a team id for the game engine and box scores
    tid = OLY["base_id"] + i
    r["tid"] = tid
    sim.TEAM_NAMES[tid] = r["nation"]
    sim.TEAMS[tid] = dict(abbreviation=r.get("abbreviation") or r["nation"][:3].upper(), teamName="",
                          primaryColor=r.get("primaryColor") or "", secondaryColor=r.get("secondaryColor") or "")


NATION_TIDS = {r["tid"] for r in NATIONS}
NATION_BY_TID = {r["tid"]: r for r in NATIONS}


def nation_rep(r):
    """A country's reputation (nations tab), or from its FIBA rank if blank: 100 for #1, 2.5 less per spot."""
    try:
        return float(r.get("reputation") or "x")
    except ValueError:
        return max(30.0, 100 - 2.5 * (_num(r, "fibaRank", 20) - 1))


def comp_prestige(comp=None):
    """A competition's prestige (competitions tab prestige, 0-100): how much people want to go. Blank: 100."""
    try:
        return float((comp or COMPETITION or {}).get("prestige") or 100)
    except ValueError:
        return 100.0


def player_want(nation_row, comp=None):
    """How badly the country's players want this event (see PLAYER_CALL)."""
    pr = comp_prestige(comp)
    return pr + PLAYER_CALL["need"] * (100 - nation_rep(nation_row)) * (100 - pr) / 100


def player_says_yes(p, nation_row, comp=None):
    return player_want(nation_row, comp) + PLAYER_CALL["slack"] >= p.overall


def coach_nation(c):
    """Where a coach is from (his nationality, the staff tab's, or the top league's country)."""
    n = (getattr(c, "nationality", "") or "").strip()
    if not n:
        n = ((sim.staff_sheet_row(c.first, c.last) or {}).get("nationality") or "").strip()
    return n or sim.league_nation(sim.top_league()) or "USA"


def is_nation(tid):
    return tid in NATION_TIDS


class _RoleView:
    """A coach seen in his national team job (his club role stays as it is)."""

    def __init__(self, c, role):
        self._c, self.role = c, role

    def __getattr__(self, name):
        return getattr(self._c, name)


def _as_role(c, role):
    return c if c.role == role else _RoleView(c, role)


class _OlympicView:
    """The league as the game engine sees it during the Olympics: national rosters, no NBA coaches."""

    def __init__(self, league, rosters, staffs=None):
        self._league, self._rosters = league, rosters
        self._staffs = dict(staffs or {})          # {nation: [(job, coach)]}
        self.coaches = {t: next((c for r, c in st if r == "headCoach"), None) for t, st in self._staffs.items()}
        self.coaches = {t: c for t, c in self.coaches.items() if c is not None}

    def team(self, tid):
        return list(self._rosters.get(tid, ()))

    def staff_ratings(self, tid):
        """A national team's coaching ratings: its head coach blended with its assistants (like a club)."""
        st = self._staffs.get(tid, [])
        return sim.staff_areas(self.coaches.get(tid), [_as_role(c, r) for r, c in st
                                                       if r != "headCoach" and r not in sim.MEDICAL_ROLES])

    def medical_mults(self, tid):
        """A national team's medical staff (head trainer, physical therapist): like a club's."""
        med = [_as_role(c, r) for r, c in self._staffs.get(tid, []) if r in sim.MEDICAL_ROLES]
        return sim.medical_mults_of(sim.medical_scores_of(med)) if med else (1.0, 1.0, 1.0)

    def __getattr__(self, name):
        return getattr(self._league, name)


def _num(r, key, default):
    try:
        return int(float(r.get(key) or default))
    except ValueError:
        return default


class OlympicsMixin:
    # ----- FIBA ranking (see RANKING) -----
    def fiba_points(self):
        """{nation: ranking score}, started from the nations tab's fibaRank the first time it's needed."""
        pts = self.__dict__.get("fiba_pts")
        if pts is None:
            pts = self.fiba_pts = {}
        for r in NATIONS:
            pts.setdefault(r["nation"], RANKING["top"] - RANKING["step"] * (_num(r, "fibaRank", 40) - 1))
        return pts

    def ranked_nations(self):
        """Every country, best ranking score first."""
        pts = self.fiba_points()
        return sorted(NATIONS, key=lambda r: (-pts[r["nation"]], _num(r, "fibaRank", 99)))

    def fiba_rank(self, tid):
        return next(i + 1 for i, r in enumerate(self.ranked_nations()) if r["tid"] == tid)

    def rank_game(self, g, comp):
        """A played international game moves both countries' ranking scores."""
        pts = self.fiba_points()
        hs, as_ = g["score"]
        h, a = NATION_BY_TID[g["home"]]["nation"], NATION_BY_TID[g["away"]]["nation"]
        expected = 1 / (1 + 10 ** ((pts[a] - pts[h]) / RANKING["scale"]))
        change = RANKING["k"] * comp_prestige(comp) / 100 * ((1.0 if hs > as_ else 0.0) - expected)
        pts[h] += change
        pts[a] -= change

    def event_finish(self, tid, o=None):
        """How a country did at an event: its medal, the furthest round it reached, or None if it wasn't there."""
        o = o if o is not None else self.__dict__.get("_olympics")
        if not o or tid not in o["rosters"]:
            return None
        for medal in ("gold", "silver", "bronze"):
            if o["medals"].get(medal) == tid:
                return medal.capitalize()
        order = ko_stages(_num(self.event_comp(o), "knockoutTeams", 8))[:-1] + ["Gold medal game", "Bronze medal game"]
        reached = [g["stage"] for g in o["games"] if tid in (g["home"], g["away"])]
        best = max((order.index(st) for st in reached if st in order), default=None)
        if best is None:
            return "Group stage"
        st = order[best]
        return "4th" if st == "Bronze medal game" else st

    def draw_fiba_ranking(self, s, mouse, card):
        """Standings > International: the FIBA ranking (see RANKING), with the moves and results from the last event."""
        pygame.draw.rect(s, CARD, card, border_radius=12)
        text(s, "FIBA World Ranking", card.x + 28, card.y + 16, 26, TEXT, bold=True)
        o = self.__dict__.get("_olympics")
        last = f"{o['year']} {comp_name(self.event_comp(o))}" if o else None
        text(s, ("Moves and results: " + last) if last else "No international events played yet.", card.x + 330, card.y + 22,
             15, SOFT)
        ranked = self.ranked_nations()
        pts = self.fiba_points()
        before = self.__dict__.get("fiba_before") or {}
        nat = self.__dict__.get("national")
        half = (len(ranked) + 1) // 2
        col_w = (card.width - 48) // 2
        row_h = min(34, (card.height - 100) // max(1, half))
        for c in range(2):
            x = card.x + 24 + c * (col_w + 0)
            y = card.y + 62
            for lbl, dx, al in (("#", 10, "left"), ("COUNTRY", 90, "left"), ("POINTS", col_w - 210, "right"),
                                ("LAST EVENT", col_w - 190, "left")):
                text(s, lbl, x + dx, y, 12, SOFT, bold=True, align=al)
            y += 22
            for i in range(c * half, min(len(ranked), (c + 1) * half)):
                r = ranked[i]
                if r["tid"] == nat:
                    pygame.draw.rect(s, HEADER_BG, (x, y, col_w - 12, row_h), border_radius=5)
                text(s, str(i + 1), x + 10, y, 15, TEXT, bold=True, h=row_h)
                was = before.get(r["nation"])
                if was is not None and was != i + 1:
                    up = was > i + 1
                    text(s, f"{'+' if up else '-'}{abs(was - (i + 1))}", x + 46, y, 13, WIN if up else LOSS, bold=True, h=row_h)
                pygame.draw.rect(s, team_color(r["tid"]), (x + 90, y + 7, 6, row_h - 14))
                text(s, r["nation"], x + 104, y, 15, TEXT, bold=r["tid"] == nat, h=row_h)
                text(s, f"{pts[r['nation']]:.0f}", x + col_w - 210, y, 15, TEXT, align="right", h=row_h)
                fin = self.event_finish(r["tid"], o) if o else None
                medal = {"Gold": hex_color("B8860B"), "Silver": hex_color("8A8D91"), "Bronze": hex_color("A0522D")}.get(fin)
                text(s, fin or "-", x + col_w - 190, y, 14, medal or SOFT, bold=bool(medal), h=row_h)
                y += row_h

    # ----- when -----
    def events_in(self, year):
        """The international events played this year, first first."""
        return sorted((c for c in INTL if comp_held(c, year)), key=lambda c: comp_start(c, year))

    def event_comp(self, o=None):
        """An event's competitions tab row (the save's latest event by default)."""
        o = o if o is not None else (self.__dict__.get("_olympics") or {})
        return COMP_BY_ID.get(o.get("comp") or "OLY") or COMPETITION

    def event_built(self, c, year):
        o = self.__dict__.get("_olympics")
        return bool(o) and o["year"] == year and (o.get("comp") or "OLY") == comp_id(c)

    def next_event(self):
        """(competition row, year, start) of the next event that hasn't started yet (this one if it's on), or None."""
        today = self.today or datetime.date(2026, 1, 1)
        o = self.olympics()
        if o and not o.get("done"):
            c = self.event_comp(o)
            return c, o["year"], comp_start(c, o["year"])
        for year in range(today.year, today.year + 9):
            for c in self.events_in(year):
                if comp_start(c, year) >= today and not self.event_built(c, year):
                    return c, year, comp_start(c, year)
        return None

    def callup_comp(self):
        """The event whose call-up day is today (not named yet), or None."""
        y = self.today.year
        return next((c for c in self.events_in(y) if comp_callup(c, y) == self.today and not self.event_built(c, y)), None)

    def focus_comp(self):
        """The event that matters right now: the one on, today's call-up, else the next one."""
        o = self.olympics()
        if o and not o.get("done"):
            return self.event_comp(o)
        c = self.callup_comp()
        if c is not None:
            return c
        nxt = self.next_event()
        return nxt[0] if nxt else COMPETITION

    def olympic_year(self, year, comp=None):
        return comp_held(comp or COMPETITION, year)

    def olympic_start(self, year, comp=None):
        return comp_start(comp or COMPETITION, year)

    def olympic_days(self, year, comp=None):
        """{date: stage} for one event (default: every event that year)."""
        if comp is not None:
            return comp_days(comp, year)
        out = {}
        for c in self.events_in(year):
            out.update(comp_days(c, year))
        return out

    def olympics(self):
        o = self.__dict__.get("_olympics")
        return o if o and o["year"] == self.today.year else None

    def olympic_field(self, year, comp=None):
        """The countries playing: the host, then the best FIBA ranks up to the competitions tab's teams."""
        comp = comp or self.focus_comp()
        host = comp_host(comp, year)
        ranked = self.ranked_nations()
        field = [r for r in ranked if r["nation"] == host] + [r for r in ranked if r["nation"] != host]
        return field[:_num(comp, "teams", 12)]

    def host(self, year, comp=None):
        return comp_host(comp or self.event_comp(), year)

    # ----- rosters (call-up day) -----
    def build_olympics(self, comp=None):
        """Call-up day: every country in the field names its roster and staff, and the event is set up."""
        comp = comp or self.callup_comp() or self.focus_comp()
        cid, name = comp_id(comp), comp_name(comp)
        year = self.today.year
        rng = random.Random(hash((year, 89, cid)))
        size = _num(comp, "rosterSize", 12)
        field = self.olympic_field(year, comp)
        rosters, placeholders = {}, set()
        cu = self.my_callup(year, comp)
        for r in field:
            tid = r["tid"]
            if cu is not None and tid == self.national:       # you picked yours on call-up day
                team = [p for p in (self.callup_player(i) for i in cu["roster"]) if p is not None][:size]
            else:
                team = self.national_pool(tid, size, comp=comp)
            while len(team) < size:                         # the rest of the country's team: placeholders
                ph = self.placeholder(r, len(team), rng)
                placeholders.add(ph.id)
                team.append(ph)
            rosters[tid] = team
        # groups: snake by ranking (seeds spread out), then round robin inside each group
        groups = [[] for _ in range(_num(comp, "groups", 3))]
        rank = {r["tid"]: i for i, r in enumerate(self.ranked_nations())}
        for i, r in enumerate(sorted(field, key=lambda r: rank[r["tid"]])):
            k = i % len(groups) if (i // len(groups)) % 2 == 0 else len(groups) - 1 - i % len(groups)
            groups[k].append(r["tid"])
        games = []
        days = sorted(d for d, stage in comp_days(comp, year).items() if stage == "Group stage")
        for g in groups:
            teams = list(g) + ([None] if len(g) % 2 else [])     # round robin, everyone plays once a game day
            for rnd in range(len(teams) - 1):
                for i in range(len(teams) // 2):
                    a, b = teams[i], teams[-1 - i]
                    if a is not None and b is not None:
                        games.append(dict(date=days[rnd % len(days)], home=a, away=b, score=None, result=None, stage="Group stage"))
                teams = [teams[0]] + [teams[-1]] + teams[1:-1]
        self.fiba_before = {r["nation"]: i + 1 for i, r in enumerate(self.ranked_nations())}   # for the ranking's moves
        self._olympics = dict(year=year, comp=cid, rosters=rosters, groups=groups, games=games, placeholders=placeholders,
                              medals={}, done=False)
        self.call_up_staff(field, year, comp)
        nat = self.__dict__.get("national")
        if nat is not None:
            note = (f" {sim.TEAM_NAMES[nat]} (your team): " + ", ".join(p.name for p in rosters[nat] if p.id not in placeholders) + "."
                    if nat in rosters else f" {sim.TEAM_NAMES[nat]} didn't make the field.")
        else:
            names = [p.name for t in rosters.values() for p in t if p.team == self.team and p.id not in placeholders]
            note = f" Yours: {', '.join(names)}." if names else ""
        self.transactions.append((self.today, f"{year} {name}: {len(field)} countries named their rosters.{note}"))
        no = sorted(((p, r) for r in field for p in self.declines(r["tid"], comp=comp) if p.overall >= min(
            (q.overall for q in rosters[r["tid"]] if q.id not in placeholders), default=0)), key=lambda x: -x[0].overall)[:8]
        if no:
            self.transactions.append((self.today, f"{year} {name}: turned down their national team: " + "; ".join(
                f"{p.name} ({r['abbreviation']})" for p, r in no) + "."))
        self.transactions.append((self.today, f"{year} {name} head coaches: " + "; ".join(
            f"{sim.TEAM_NAMES[t]} {self.national_coach(t).name}" for t in rosters if self.national_coach(t)) + "."))
        return self._olympics

    # ----- staff call-ups (see CALLUP) -----
    def staff_jobs(self, comp=None):
        """The national staff's jobs: head coach, then the club fill order (competitions tab maxStaff, 5 = HC + 4),
        then medical (maxMedical)."""
        comp = comp or self.focus_comp() or {}
        n = int(_num(comp, "maxStaff", CALLUP["staff"]))
        m = int(_num(comp, "maxMedical", CALLUP["medical"]))
        return ["headCoach"] + list(sim.STAFF["fill_order"][:max(0, n - 1)]) + list(sim.MEDICAL["fill_order"][:max(0, m)])

    def job_prestige_nat(self, nation_row, role):
        if role in sim.MEDICAL_ROLES:
            return nation_rep(nation_row) * CALLUP["medical_prestige"]
        return nation_rep(nation_row) * CALLUP["prestige"].get(role, CALLUP["assistant_prestige"])

    def coach_interest(self, c, nation_row, role="headCoach", comp=None):
        """How much a coach wants this job (says yes if it's at least his reputation)."""
        lg = self.league
        own = coach_nation(c) == nation_row["nation"]
        free = c in self.coaching()["pool"]
        busy = (not own) and c.team in self.teams and lg.coaches.get(c.team) is c
        base = self.job_prestige_nat(nation_row, role) + CALLUP["own"] * own + CALLUP["free"] * free - CALLUP["busy"] * busy
        return base * player_want(nation_row, comp or self.focus_comp()) / 100   # less to prove at a lesser event

    def coach_candidates(self):
        """Everyone who could coach a national team: head coaches (NBA and G League), assistants, and out-of-work
        coaches (not GMs, scouts or medical people)."""
        lg = self.league
        front = {"generalManager", "directorOfScouting", "localScout", "internationalScout", "proScout", "analyst"}
        out = [c for t, c in lg.coaches.items() if t]
        out += [c for cs in lg.__dict__.get("assistants", {}).values() for c in cs]
        out += [c for c in self.coaching()["pool"] if c.role not in front and c.role not in sim.MEDICAL_ROLES]
        return [c for c in out if not getattr(c, "placeholder", False)]

    def medical_candidates(self):
        """Everyone who could do a national team's medical job: club medical staff and out-of-work medical people."""
        out = [c for cs in self.league.__dict__.get("medical", {}).values() for c in cs]
        out += [c for c in self.coaching()["pool"] if c.role in sim.MEDICAL_ROLES]
        return [c for c in out if not getattr(c, "placeholder", False)]

    def domestic_coach(self, nation_row, year, role="headCoach", slot=0):
        """One of the country's own coaches (from its domestic leagues, not in this game): always says yes. Made up
        the same way every time from (country, year, job)."""
        import gm_staffmarket as SM
        rng = random.Random(f"domestic coach|{nation_row['nation']}|{year}|{role}|{slot}")
        split = lambda k: [x.strip() for x in (nation_row.get(k) or "").split(";") if x.strip()]
        firsts, lasts = split("firstNames") or ["Alex"], split("lastNames") or ["Smith"]   # the nations tab's generic names
        mean = nation_rep(nation_row) - CALLUP["domestic_gap" if role == "headCoach" else "domestic_gap_asst"]
        row = dict(firstName=rng.choice(firsts), lastName=rng.choice(lasts), teamID="0", role=role,
                   nationality=nation_row["nation"], offensiveCoachingStyle=rng.choice(SM.STYLES_POOL_O),
                   defensiveCoachingStyle=rng.choice(SM.STYLES_POOL_D))
        c = sim.Coach(row)
        medical = role in sim.MEDICAL_ROLES
        mine = sim.STAFF_ROLES.get(role) or sim.COACH_ATTRS
        for k in sim.COACH_ATTRS + sim.MEDICAL_ATTRS:     # his job's stats around the mean, the rest lower
            m = mean if k in mine else (35 if medical or k in sim.MEDICAL_ATTRS else mean - 10)
            c.ratings[k] = float(round(max(25, min(90, rng.gauss(m, CALLUP["domestic_sd"])))))
        c.ratings["reputation"] = float(round(mean))
        c.placeholder = True
        return c

    def call_up_staff(self, field, year, comp=None):
        """{nation tid: [[job, coach or None (its domestic coach)], ...]} for this event (see CALLUP)."""
        comp = comp or self.focus_comp()
        import gm_staffmarket as SM
        taken, out = set(), {r["tid"]: [] for r in field}
        coaches, medics = self.coach_candidates(), self.medical_candidates()
        playing = {r["nation"] for r in field}
        order = sorted(field, key=lambda r: -nation_rep(r))
        cu = self.my_callup(year, comp)
        if cu is not None and self.national in out:            # you picked yours on call-up day: locked in first
            out[self.national] = [[role, c] for role, c in cu["staff"]]
            taken |= {id(c) for role, c in cu["staff"] if c is not None}
            order = [r for r in order if r["tid"] != self.national]
        for slot, role in enumerate(self.staff_jobs(comp)):
            cands = medics if role in sim.MEDICAL_ROLES else coaches
            for r in order:
                dom = self.domestic_coach(r, year, role, slot)
                willing = [c for c in cands if id(c) not in taken
                           and (coach_nation(c) == r["nation"] or coach_nation(c) not in playing)
                           and self.coach_interest(c, r, role, comp) >= c.r("reputation", 50)]
                best = max(willing, key=lambda c: SM.role_fit(c, role), default=None)
                if best is not None and SM.role_fit(best, role) > SM.role_fit(dom, role):
                    taken.add(id(best))
                    out[r["tid"]].append([role, best])
                else:
                    out[r["tid"]].append([role, None])
        self.nat_staff = dict(year=year, comp=comp_id(comp), staff=out)
        return out

    def national_staff(self, tid):
        """A country's staff from its last call-up: [(job, coach)], domestic coaches made up again. [] if none yet."""
        ns = self.__dict__.get("nat_staff")
        if not ns or tid not in ns["staff"]:
            return []
        r = NATION_BY_TID[tid]
        return [(role, c if c is not None else self.domestic_coach(r, ns["year"], role, i))
                for i, (role, c) in enumerate(ns["staff"][tid])]

    def national_coach(self, tid):
        """A country's head coach from its last call-up, or None."""
        return next((c for role, c in self.national_staff(tid) if role == "headCoach"), None)

    def placeholder(self, nation, n, rng):
        """A generic player from the country's own league, about its placeholderOverall. Only for these games."""
        target = _num(nation, "placeholderOverall", 72) + rng.gauss(0, OLY["placeholder_sd"])
        templates = [p for p in self.league.players if p.team in self.teams]
        slot = ("pointGuard", "smallForward", "center")[n % 3]
        templates = [p for p in templates if p.comfort.get(slot, 0) >= 80] or templates
        base = rng.choice(templates)
        row = dict(base.info)
        pools = DR.name_pools(self.league.players)
        firsts, lasts = pools.get(nation["nation"], pools["_all"])
        taken = self.__dict__.setdefault("_oly_names", DR.taken_names(self))
        first, last = DR.unique_name(rng, firsts, lasts, taken)
        row.update(firstName=first, lastName=last, playerID=str(-(nation["tid"] * 100 + n)), nationality=nation["nation"],
                   teamID="0", injured="", careerStats="", rightsTeam="", rightsStatus="", contractType="freeAgent",
                   birdTeam="", experience="")
        import gm_faces                         # (imported here: at the top it would be a circular import)
        row.update(gm_faces.random_look(row["playerID"]))      # his own random face (not the template's)
        p = sim.Player(row)
        skip = {"height", "wingspan", "weight", "playerID", "teamID", "birthYear", "birthMonth", "birthDay", "number",
                "preferredNumber", "experience", "overall"}
        for _ in range(2):          # nudge every rating until he's about the target
            self.league.rate_player(p)
            d = target - p.overall
            for k in list(p.stats):
                if k not in skip and k in base.info and k not in sim.SLOTS:
                    p.stats[k] = max(20.0, min(95.0, p.stats[k] + d))
        self.league.rate_player(p)
        # offense vs defense lean against the league (what the game engine's coaches use)
        pl = self.league.players
        z = lambda vals, v: (v - sum(vals) / len(vals)) / ((sum((x - sum(vals) / len(vals)) ** 2 for x in vals) / len(vals)) ** 0.5 or 1)
        p.two_way = z([q.def_comp for q in pl], p.def_comp) - z([q.off_comp for q in pl], p.off_comp)
        p.placeholder = True
        return p

    def olympians(self):
        o = self.olympics()
        return {p.id for t in o["rosters"].values() for p in t} if o else set()

    def national_pool(self, tid, size=None, healthy=True, comp=None):
        """The country's team as picked today: its best (healthy) players in the league by nationality, the best 2 at
        each position first, then the best of the rest (no placeholders). healthy=False: injured guys count too."""
        r = NATION_BY_TID.get(tid)
        if not r:
            return []
        comp = comp or self.focus_comp()
        size = size or _num(comp or {}, "rosterSize", 12)
        pool = [p for p in self.league.players if (p.info.get("nationality") or "").strip() == r["nation"]
                and not p.info.get("retired") and not (healthy and p.injured) and p.first
                and player_says_yes(p, r, comp)]             # both sides agree (see PLAYER_CALL)
        pool.sort(key=lambda p: -p.overall)
        team = []
        for pos in sim.SLOT_LABELS:
            team += [p for p in pool if p not in team and sim.position_list(p, 0)[0] == pos][:OLY["per_position"]]
        team += [p for p in pool if p not in team][:size - len(team)]
        return sorted(team[:size], key=lambda p: -p.overall)

    def declines(self, tid, n=12, comp=None):
        """The country's best healthy players who'd say no right now (best first)."""
        r = NATION_BY_TID.get(tid)
        if not r:
            return []
        comp = comp or self.focus_comp()
        out = [p for p in self.league.players if (p.info.get("nationality") or "").strip() == r["nation"]
               and not p.info.get("retired") and not p.injured and p.first and not player_says_yes(p, r, comp)]
        return sorted(out, key=lambda p: -p.overall)[:n]

    def nation_players(self, tid):
        """Everyone in the league from this country (the pool the national team picks from)."""
        r = NATION_BY_TID.get(tid)
        return [p for p in self.league.players if r and (p.info.get("nationality") or "").strip() == r["nation"]
                and not p.info.get("retired") and p.first and p.team in self.teams]

    def next_olympics(self):
        """(year, start date) of the next event, or None (see next_event for which one)."""
        nxt = self.next_event()
        return (nxt[1], nxt[2]) if nxt else None

    def in_field(self, tid, year, comp=None):
        """Would this country be in that year's event (host plus the best FIBA ranks)?"""
        return tid in {r["tid"] for r in self.olympic_field(year, comp)}

    # ----- the days -----
    def olympics_day(self):
        """End of the day: call-up day rosters, then today's games, then the next round once a round is done."""
        if not INTL or (self.team is None and self.__dict__.get("national") is None):
            return
        c = self.callup_comp()
        if c is not None:
            self.build_olympics(c)
        o = self.olympics()
        if not o:
            return
        todays = [g for g in o["games"] if g["date"] == self.today and g["score"] is None]
        if not todays:
            return
        for g in todays:
            self.play_olympic(g)
        self.next_round(o)

    def olympic_view(self):
        o = self.olympics() or self.__dict__.get("_olympics")
        return _OlympicView(self.league, o["rosters"], {t: self.national_staff(t) for t in o["rosters"]})

    def play_olympic(self, g):
        """One Olympic game on the full engine (FIBA quarters). Your national team plays your Coaching plan."""
        o = self.__dict__.get("_olympics")
        if g["score"] is not None:
            return
        comp = self.event_comp(o)
        view = self.olympic_view()
        imp = _num(comp, "importance", 95)
        host = next((r["tid"] for r in NATIONS if r["nation"] == comp_host(comp, o["year"])), None)
        if g["away"] == host:          # the host plays at home (crowd edge, no altitude); everyone else is neutral
            g["home"], g["away"] = g["away"], g["home"]
        nat = self.__dict__.get("national")
        plans, rest = None, None
        if nat in (g["home"], g["away"]) and self.__dict__.get("plan"):
            self.sync_plan()
            plans = {nat: self.plan}
            rest = set(self.plan.get("rest", []))
        # FIBA rules: 10-minute quarters (competitions tab quarterMinutes), 5-minute overtimes, out on 5 fouls (foulOut)
        q = 60.0 * _num(comp, "quarterMinutes", 10)
        res = sim.Game(view, g["home"], g["away"], plans=plans, rest=rest, importance={g["home"]: imp, g["away"]: imp},
                       edge=sim.HOME["edge"] if g["home"] == host else 0.0,
                       fmt=dict(periods=4, minutes=4 * q / 60.0, foul_out=int(_num(comp, "foulOut", 5)),
                                three_line=_num(comp, "threePointDistance", 22.15))).play()
        if res.home.score == res.away.score:      # never happens (overtime), but just in case
            res.home.score += 1
        g["score"] = (res.home.score, res.away.score)
        g["result"] = res
        self.rank_game(g, comp)
        if plans:
            self.plan["rest"] = []                 # resting is one game at a time
        for side in (res.home, res.away):
            for pid, days in side.hurt.items():
                if pid not in o["placeholders"]:
                    self.hurt(self.player_by_id(pid), days, self.today)

    def my_olympic_game(self):
        """Your national team's game today, if it plays."""
        nat = self.__dict__.get("national")
        o = self.olympics()
        if nat is None or not o:
            return None
        return next((g for g in o["games"] if g["date"] == self.today and nat in (g["home"], g["away"])), None)

    def olympic_record(self, tid):
        o = self.olympics() or self.__dict__.get("_olympics") or {}
        w = l = 0
        for g in o.get("games") or ():
            if g.get("score") and tid in (g["home"], g["away"]):
                hs, as_ = g["score"]
                mine, theirs = (hs, as_) if g["home"] == tid else (as_, hs)
                w, l = (w + 1, l) if mine > theirs else (w, l + 1)
        return w, l

    def national_roster(self):
        """Your national team as it stands: the Olympic roster once named, your call-up picks, or today's best."""
        nat = self.national
        o = self.olympics()
        if o and nat in o["rosters"]:
            return list(o["rosters"][nat])
        cu = self.__dict__.get("callup")
        if cu and cu["year"] == self.today.year and not cu.get("done"):
            team = [p for p in (self.callup_player(i) for i in cu["roster"]) if p is not None]
        else:
            team = self.national_pool(nat, healthy=False)
        return team + self.preview_fill(nat, len(team))

    def preview_fill(self, tid, have):
        """Players from the country's own league to fill out a short team before it's named (the same guys every
        time this year; the real ones are made on call-up day)."""
        size = _num(self.focus_comp() or {}, "rosterSize", 12)
        if have >= size:
            return []
        cache = self.__dict__.setdefault("_ph_preview", {})
        key = (tid, self.today.year)
        if len(cache.get(key, [])) < size:
            rng = random.Random(hash((self.today.year, 97, tid)))
            cache[key] = [self.placeholder(NATION_BY_TID[tid], n, rng) for n in range(size)]
        return cache[key][have:size]

    def group_table(self, o, group):
        rec = {t: [0, 0, 0] for t in group}
        for g in o["games"]:
            if g["stage"] != "Group stage" or not g["score"] or g["home"] not in rec:
                continue
            hs, as_ = g["score"]
            w, l = (g["home"], g["away"]) if hs > as_ else (g["away"], g["home"])
            rec[w][0] += 1
            rec[l][1] += 1
            rec[g["home"]][2] += hs - as_
            rec[g["away"]][2] += as_ - hs
        return sorted(group, key=lambda t: (-rec[t][0], -rec[t][2])), rec

    def next_round(self, o):
        """Once a round is done: the knockout bracket from the group tables, then each next round, then medals.
        Seeds: every group's winners, then runners-up, ... (best record first), then the best of the next place
        to fill knockoutTeams. 1 plays the last seed, and the bracket holds (1's side meets 8's side, ...)."""
        if any(g["score"] is None for g in o["games"]):
            return
        comp = self.event_comp(o)
        stage_day = {s_: d for d, s_ in comp_days(comp, o["year"]).items() if s_ != "Group stage"}
        ko = ko_stages(_num(comp, "knockoutTeams", 8))
        played = [g["stage"] for g in o["games"]]

        def winners(stage):
            out = []
            for g in o["games"]:
                if g["stage"] == stage:
                    hs, as_ = g["score"]
                    out.append((g["home"], g["away"]) if hs > as_ else (g["away"], g["home"]))
            return out

        def add(stage, pairs, label=None):
            for a, b in pairs:
                o["games"].append(dict(date=stage_day[stage], home=a, away=b, score=None, result=None, stage=label or stage))

        if "Gold medal game" in played:
            if not o["done"]:
                self.olympic_medals(o, winners)
            return
        last = next((st for st in reversed(ko[:-1]) if st in played), None)
        if last is None:                     # the group stage is done: seed the bracket
            n = _num(comp, "knockoutTeams", 8)
            tables = [self.group_table(o, gr) for gr in o["groups"]]
            rec = {t: r[t] for _, r in tables for t in r}
            key = lambda t: (-rec[t][0], -rec[t][2])
            per, seeds = n // len(tables), []
            for place in range(per):
                seeds += sorted((order[place] for order, _ in tables if len(order) > place), key=key)
            seeds += sorted((order[per] for order, _ in tables if len(order) > per), key=key)[:n - len(seeds)]
            seeds = seeds[:n]
            if len(seeds) == 2:
                add("Medal games", [(seeds[0], seeds[1])], "Gold medal game")
            else:
                add(ko[0], [(seeds[i], seeds[len(seeds) - 1 - i]) for i in range(len(seeds) // 2)])
            return
        w = winners(last)
        if last == "Semifinals" or len(w) == 2:          # the medal games
            add("Medal games", [(w[0][0], w[1][0])], "Gold medal game")
            add("Medal games", [(w[0][1], w[1][1])], "Bronze medal game")
            return
        nxt = ko[ko.index(last) + 1]
        win = [x[0] for x in w]
        add(nxt, [(win[i], win[len(win) - 1 - i]) for i in range(len(win) // 2)])

    def olympic_medals(self, o, winners):
        o["done"] = True
        gold, silver = winners("Gold medal game")[0]
        bronze = winners("Bronze medal game")[0][0]
        o["medals"] = dict(gold=gold, silver=silver, bronze=bronze)
        season = C.season_label(o["year"] - 1)          # shows on the season that just ended
        for tid, medal in ((gold, "Gold"), (silver, "Silver"), (bronze, "Bronze")):
            for p in o["rosters"][tid]:
                if p.id not in o["placeholders"]:
                    p.__dict__.setdefault("awards", []).append(
                        (season, f"{comp_id(self.event_comp(o))} {medal}", f"{comp_name(self.event_comp(o))} {medal.lower()} medal"))
        # MVP: the best all-around line on the medal teams (points, boards, assists, stocks)
        tot = {}
        for g in o["games"]:
            for side in (g["result"].home, g["result"].away):
                for pid, b in side.box.items():
                    t = tot.setdefault(pid, [0, 0.0, side.id])
                    t[0] += 1 if b.sec > 0 else 0
                    t[1] += b.pts + 0.9 * (b.orb + b.drb) + 1.4 * b.ast + 1.5 * (b.stl + b.blk) - b.tov
        medal_teams = {gold, silver, bronze}
        mvp = max((pid for pid, t in tot.items() if t[2] in medal_teams and t[0] and pid not in o["placeholders"]),
                  key=lambda pid: tot[pid][1] / max(1, tot[pid][0]) + (2 if tot[pid][2] == gold else 0), default=None)
        nm = lambda t: sim.TEAM_NAMES[t]
        cname, cid = comp_name(self.event_comp(o)), comp_id(self.event_comp(o))
        msg = f"{o['year']} {cname}: {nm(gold)} won gold over {nm(silver)}, {nm(bronze)} took bronze"
        if mvp is not None:
            p = self.player_by_id(mvp)
            msg += f". MVP: {p.name} ({abbr(tot[mvp][2])})"
            p.awards.append((season, f"{cid} MVP", f"{cname} MVP"))
        self.transactions.append((self.today, msg, "award"))
        top = self.ranked_nations()[:5]
        self.transactions.append((self.today, "FIBA ranking: " + ", ".join(f"{i + 1}. {r['nation']}" for i, r in enumerate(top))
                                  + "." + (f" {sim.TEAM_NAMES[self.national]}: #{self.fiba_rank(self.national)}."
                                           if self.__dict__.get("national") is not None else "")))
        if self.__dict__.get("national") is not None:      # a club save just gets it in the news
            self.notice = (msg, self.today + datetime.timedelta(days=1))

    # ----- the Olympics screen -----
    def open_olympics(self):
        self.screen = "olympics"

    # ----- call-up day (International: you're the GM) -----
    def callup_waiting(self):
        """An event's call-up day, your country's in the field, and you haven't named your team yet."""
        nat = self.__dict__.get("national")
        if nat is None:
            return False
        c = self.callup_comp()
        return c is not None and self.in_field(nat, self.today.year, c)

    def my_callup(self, year, comp=None):
        cu = self.__dict__.get("callup")
        ok = cu and cu["year"] == year and cu.get("done") and (comp is None or cu.get("comp", "OLY") == comp_id(comp))
        return cu if ok else None

    def callup_player(self, pid):
        try:
            return self.player_by_id(pid)
        except KeyError:
            return None

    def callup_state(self):
        """Your picks on call-up day, started from what the AI would do."""
        cu = self.__dict__.get("callup")
        comp = self.callup_comp() or self.focus_comp()
        if not cu or cu["year"] != self.today.year or cu.get("comp", "OLY") != comp_id(comp):
            cu = self.callup = dict(year=self.today.year, comp=comp_id(comp), done=False, job=0, scroll=0,
                                    roster=[p.id for p in self.national_pool(self.national, comp=comp)],
                                    staff=self.default_national_staff(comp))
        return cu

    def callup_row(self):
        return COMP_BY_ID.get(self.callup_state().get("comp", "OLY")) or COMPETITION

    def staff_options(self, role, staff=None, comp=None):
        """Who'd take this job with your country (best fit first), not counting anyone in your other jobs."""
        import gm_staffmarket as SM
        comp = comp or self.callup_comp() or self.focus_comp()
        r = NATION_BY_TID[self.national]
        field = self.olympic_field(self.today.year, comp)
        playing = {x["nation"] for x in field}
        mine = {id(c) for _, c in (staff or []) if c is not None}
        cands = self.medical_candidates() if role in sim.MEDICAL_ROLES else self.coach_candidates()
        ok = [c for c in cands if id(c) not in mine
              and (coach_nation(c) == r["nation"] or coach_nation(c) not in playing)
              and self.coach_interest(c, r, role, comp) >= c.r("reputation", 50)]
        return sorted(ok, key=lambda c: -SM.role_fit(c, role))

    def default_national_staff(self, comp=None):
        """The AI's picks for your country: each job's best willing coach if he beats the domestic option."""
        import gm_staffmarket as SM
        r = NATION_BY_TID[self.national]
        staff = []
        for slot, role in enumerate(self.staff_jobs(comp)):
            dom = self.domestic_coach(r, self.today.year, role, slot)
            best = next(iter(self.staff_options(role, staff, comp)), None)
            staff.append([role, best if best is not None and SM.role_fit(best, role) > SM.role_fit(dom, role) else None])
        return staff

    def open_callup(self):
        self.callup_state()
        self.screen = "callup"

    def toggle_callup(self, pid):
        cu = self.callup_state()
        size = _num(self.callup_row(), "rosterSize", 12)
        if pid in cu["roster"]:
            cu["roster"].remove(pid)
        elif len(cu["roster"]) < size:
            cu["roster"].append(pid)

    def pick_job(self, i):
        self.callup_state()["job"] = i

    def set_job(self, i, c):
        self.callup_state()["staff"][i][1] = c

    def auto_callup(self):
        self.__dict__.pop("callup", None)
        self.callup_state()

    def scroll_callup(self, rows):
        cu = self.callup_state()
        cu["scroll"] = max(0, min(cu["scroll"] + rows, max(0, getattr(self, "_callup_count", 0) - getattr(self, "_callup_rows", 1))))

    def confirm_callup(self):
        """Name your team and staff: the event is set up (the other countries pick theirs)."""
        cu = self.callup_state()
        comp = self.callup_row()
        cu["done"] = True
        self.build_olympics(comp)
        self.screen = "calendar"

    def draw_callup(self, s, mouse):
        import gm_staffmarket as SM
        from gm_staff import ROLE_NAMES
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        cu = self.callup_state()
        comp = self.callup_row()
        nat = self.national
        r = NATION_BY_TID[nat]
        size = _num(comp, "rosterSize", 12)
        # ----- players (left) -----
        left = pygame.Rect(32, 84, 860, H - 84 - 24)
        pygame.draw.rect(s, CARD, left, border_radius=12)
        text(s, f"{self.today.year} {comp_name(comp)} call-up day: {sim.TEAM_NAMES[nat]}", left.x + 24, left.y + 16, 24, TEXT, bold=True)
        text(s, f"Click players to add or drop them ({len(cu['roster'])}/{size}). Open spots get filled with players "
                f"from your country's own leagues.", left.x + 24, left.y + 50, 14, SOFT)
        cols = [("NAME", 20), ("POS", 300), ("AGE", 370), ("OVR", 430), ("CLUB", 490), ("", 600)]
        y = left.y + 82
        for lbl, dx in cols:
            text(s, lbl, left.x + dx, y, 12, SOFT, bold=True)
        y += 22
        pool = sorted(self.nation_players(nat), key=lambda p: -p.overall)
        row_h = 28
        self._callup_rows = max(1, (left.bottom - 70 - y) // row_h)
        self._callup_count = len(pool)
        first = min(cu["scroll"], max(0, len(pool) - self._callup_rows))
        for p in pool[first:first + self._callup_rows]:
            rr = pygame.Rect(left.x + 12, y, left.width - 24, row_h)
            on = p.id in cu["roster"]
            yes = player_says_yes(p, r, comp)
            if on:
                pygame.draw.rect(s, HEADER_BG, rr, border_radius=5)
            elif rr.collidepoint(mouse) and yes and not p.injured:
                pygame.draw.rect(s, LINE, rr, border_radius=5)
            col = TEXT if (yes and not p.injured) else SOFT
            text(s, ("✓ " if on else "") + p.name, left.x + 20, y, 15, col, bold=on, h=row_h)
            text(s, "/".join(sim.position_list(p, 70)[:2]) or sim.position_list(p, 0)[0], left.x + 300, y, 14, col, h=row_h)
            text(s, str(self.age(p) or "-"), left.x + 370, y, 14, col, h=row_h)
            text(s, f"{p.overall:.0f}", left.x + 430, y, 14, col, bold=True, h=row_h)
            text(s, abbr(p.team) if p.team else "FA", left.x + 490, y, 14, col, h=row_h)
            status = "Injured" if p.injured else ("" if yes else "Says no")
            text(s, status, left.x + 600, y, 13, LOSS if status else SOFT, h=row_h)
            if yes and not p.injured:
                self.buttons.append((rr, lambda i=p.id: self.toggle_callup(i)))
            y += row_h
        self.button(s, mouse, (left.x + 24, left.bottom - 52, 160, 36), "Auto-pick", self.auto_callup, HEADER_BG, LINE, TEXT, 14)
        self.button(s, mouse, (left.right - 24 - 260, left.bottom - 52, 260, 36), "Confirm team and staff",
                    self.confirm_callup, team_color(nat), team_color(nat), WHITE, 15)
        # ----- staff (right) -----
        right = pygame.Rect(left.right + 16, 84, W - 32 - left.right - 16, H - 84 - 24)
        pygame.draw.rect(s, CARD, right, border_radius=12)
        text(s, "STAFF", right.x + 24, right.y + 18, 18, TEXT, bold=True)
        text(s, "Click a job, then pick who fills it", right.x + 100, right.y + 21, 14, SOFT)
        y = right.y + 50
        for i, (role, c) in enumerate(cu["staff"]):
            rr = pygame.Rect(right.x + 12, y, right.width - 24, 30)
            if i == cu["job"]:
                pygame.draw.rect(s, HEADER_BG, rr, border_radius=5)
            elif rr.collidepoint(mouse):
                pygame.draw.rect(s, LINE, rr, border_radius=5)
            who = c if c is not None else self.domestic_coach(r, self.today.year, role, i)
            text(s, ROLE_NAMES.get(role, role), right.x + 20, y, 14, SOFT, h=30)
            text(s, who.name + ("  (domestic)" if c is None else f"  ({abbr(c.team)})" if c.team else "  (free)"),
                 right.x + 210, y, 15, TEXT, bold=True, h=30)
            text(s, f"{SM.role_fit(who, role):.0f}", right.right - 24, y, 15, TEXT, bold=True, align="right", h=30)
            self.buttons.append((rr, lambda i=i: self.pick_job(i)))
            y += 30
        # options for the job you picked
        i = cu["job"]
        role = cu["staff"][i][0]
        y += 16
        text(s, f"WHO'D TAKE {ROLE_NAMES.get(role, role).upper()}", right.x + 24, y, 12, SOFT, bold=True)
        text(s, "FIT", right.right - 24, y, 12, SOFT, bold=True, align="right")
        y += 22
        others = [x for j, x in enumerate(cu["staff"]) if j != i]
        dom = self.domestic_coach(r, self.today.year, role, i)
        opts = [None] + self.staff_options(role, others, comp)
        for c in opts[:max(1, (right.bottom - 16 - y) // 28)]:
            who = c if c is not None else dom
            rr = pygame.Rect(right.x + 12, y, right.width - 24, 28)
            on = cu["staff"][i][1] is c
            if on:
                pygame.draw.rect(s, HEADER_BG, rr, border_radius=5)
            elif rr.collidepoint(mouse):
                pygame.draw.rect(s, LINE, rr, border_radius=5)
            tag = "domestic" if c is None else (f"{abbr(c.team)} {ROLE_NAMES.get(c.role, c.role)}" if c.team else "out of work")
            text(s, who.name, right.x + 20, y, 14, TEXT, bold=on, h=28)
            text(s, f"{coach_nation(who)}  ·  {tag}", right.x + 230, y, 13, SOFT, h=28)
            text(s, f"{SM.role_fit(who, role):.0f}", right.right - 24, y, 14, TEXT, bold=True, align="right", h=28)
            self.buttons.append((rr, lambda i=i, c=c: self.set_job(i, c)))
            y += 28

    # ----- your national team's staff (Staff tab in an International save) -----
    def open_national_staff(self):
        self.screen = "natstaff"

    def draw_national_staff(self, s, mouse):
        import gm_staffmarket as SM
        from gm_staff import ROLE_NAMES, STAT_NAMES, KEY_STATS
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        nat = self.national
        r = NATION_BY_TID[nat]
        card = pygame.Rect(32, 84, W - 64, H - 84 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, team_color(nat), (card.x + 24, card.y + 22, 8, 32))
        text(s, f"{sim.TEAM_NAMES[nat]} staff", card.x + 44, card.y + 18, 26, TEXT, bold=True)
        ns = self.__dict__.get("nat_staff")
        evn = comp_name(COMP_BY_ID.get((ns or {}).get("comp") or "OLY") or COMPETITION)
        sub = (f"Called up for the {ns['year']} {evn}. Part-time: everyone keeps his club job."
               if ns and nat in ns["staff"] else "Called up on each event's call-up day, with the roster.")
        text(s, sub + f"   Country reputation {nation_rep(r):.0f}.", card.x + 44, card.y + 54, 15, SOFT)
        cols = [("NAME", 20), ("JOB", 300), ("FROM", 500), ("CLUB JOB", 640), ("REP", 900), ("FIT", 960), ("KEY STATS", 1030)]
        y = card.y + 100
        for lbl, dx in cols:
            text(s, lbl, card.x + dx, y, 12, SOFT, bold=True)
        y += 26
        row_h = 40
        staff = self.national_staff(nat)
        if not staff:
            text(s, "No staff yet.", card.x + 20, y + 10, 17, SOFT)
        for role, c in staff:
            ph = getattr(c, "placeholder", False)
            rr = pygame.Rect(card.x + 12, y, card.width - 24, row_h)
            if not ph and rr.collidepoint(mouse):
                pygame.draw.rect(s, LINE, rr, border_radius=6)
            text(s, c.name, card.x + 20, y, 16, TEXT, bold=True, h=row_h)
            text(s, ROLE_NAMES.get(role, role), card.x + 300, y, 15, TEXT, h=row_h)
            text(s, coach_nation(c), card.x + 500, y, 15, TEXT, h=row_h)
            if ph:
                job = "Domestic " + ("medical staff" if role in sim.MEDICAL_ROLES else "coach")
            elif c.team:
                job = f"{abbr(c.team)} {ROLE_NAMES.get(c.role, c.role)}"
            else:
                job = "Out of work"
            text(s, job, card.x + 640, y, 15, SOFT if ph else TEXT, h=row_h)
            text(s, f"{c.r('reputation', 0):.0f}", card.x + 900, y, 15, TEXT, h=row_h)
            text(s, f"{SM.role_fit(c, role):.0f}", card.x + 960, y, 15, TEXT, bold=True, h=row_h)
            keys = KEY_STATS.get(role) or sim.STAFF_ROLES.get(role, ()) or sim.COACH_HEAD[:3]
            text(s, "  ".join(f"{STAT_NAMES[k].split()[0]} {c.r(k, 0):.0f}" for k in keys[:3]), card.x + 1030, y, 13, SOFT, h=row_h)
            pygame.draw.line(s, LINE, (card.x + 20, y + row_h - 1), (card.right - 20, y + row_h - 1))
            if not ph:
                self.buttons.append((rr, lambda c=c: self.open_staff_profile(c)))
            y += row_h
        y += 24
        text(s, "WHO SAYS YES: interest = country reputation x job prestige (head coach 100%, lead assistant 75%, "
                "other assistants 65%, medical 60%) + 30 if he's from here + 10 if he's out of work - 20 if he's another country's NBA head coach."
                " Times the event's pull (1 at the Olympics, less at lesser events, least for big countries)."
                " He says yes if that's at least his reputation.", card.x + 20, y, 13, SOFT)

    def draw_olympics(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        o = self.olympics()
        if not o:
            self.screen = "calendar"
            return
        host = comp_host(self.event_comp(o), o["year"])
        text(s, f"{o['year']} {comp_name(self.event_comp(o))}" + (f"  ·  {host} hosts" if host else ""), 32, 80, 30, TEXT, bold=True)
        if o["medals"]:
            m = o["medals"]
            text(s, f"Gold {sim.TEAM_NAMES[m['gold']]}   ·   Silver {sim.TEAM_NAMES[m['silver']]}   ·   Bronze {sim.TEAM_NAMES[m['bronze']]}",
                 32, 120, 17, hex_color("B8860B"), bold=True)
        # groups (left): one column, or two for a big field (the World Cup's 8 groups)
        left = pygame.Rect(32, 156, 520, H - 156 - 24)
        pygame.draw.rect(s, CARD, left, border_radius=12)
        two = len(o["groups"]) > 4
        col_w = (left.width - 24) // (2 if two else 1)
        rh, gap = (24, 10) if two else (30, 14)
        per_col = (len(o["groups"]) + 1) // 2 if two else len(o["groups"])
        for i, gr in enumerate(o["groups"]):
            cx = left.x + 12 + (i // per_col) * col_w if two else left.x + 12
            if i % per_col == 0:
                y = left.y + 16
            order, rec = self.group_table(o, gr)
            text(s, f"GROUP {'ABCDEFGHIJKL'[i]}", cx + 12, y, 13, SOFT, bold=True)
            y += 22
            for t in order:
                pygame.draw.rect(s, team_color(t), (cx + 12, y + 4, 5, rh - 8))
                text(s, sim.TEAM_NAMES[t] if not two else sim.TEAMS[t]["abbreviation"] + "  " + sim.TEAM_NAMES[t][:12],
                     cx + 24, y, 14 if two else 16, TEXT, bold=True, h=rh)
                w, l, diff = rec[t]
                text(s, f"{w}-{l}  {diff:+d}", cx + col_w - 16, y, 13 if two else 15, SOFT, align="right", h=rh)
                self.buttons.append((pygame.Rect(cx, y, col_w, rh), lambda tt=t: setattr(self, "oly_team", tt)))
                y += rh
            y += gap
        # roster of the selected country, else your players
        nat = self.__dict__.get("national")
        sel = self.__dict__.get("oly_team") or (nat if nat in o["rosters"] else None) or next((t for t, r in o["rosters"].items() if any(p.team == self.team for p in r)),
                                                     o["groups"][0][0])
        mid = pygame.Rect(left.right + 20, 156, 440, H - 156 - 24)
        pygame.draw.rect(s, CARD, mid, border_radius=12)
        text(s, f"{sim.TEAM_NAMES[sel].upper()} ROSTER", mid.x + 24, mid.y + 16, 14, SOFT, bold=True)
        y = mid.y + 46
        for p in sorted(o["rosters"][sel], key=lambda p: -p.overall):
            ph = p.id in o["placeholders"]
            team = "" if ph else (abbr(p.team) if p.team in self.teams or p.team in C.OTHER_CLUBS else "FA")
            text(s, p.name, mid.x + 24, y, 15, OTHER_MONTH if ph else TEXT, bold=not ph, h=28)
            text(s, team, mid.x + 270, y, 13, SOFT, h=28)
            text(s, str(round(p.overall)) if ph else self.shown_ovr(p), mid.right - 24, y, 15, OTHER_MONTH if ph else TEXT,
                 bold=True, align="right", h=28)
            y += 28
        text(s, "Gray: players from the country's own league", mid.x + 24, mid.bottom - 30, 12, SOFT)
        # games (right): click a country to see its roster, a played game for its box score
        right = pygame.Rect(mid.right + 20, 156, W - 32 - mid.right - 20, H - 156 - 24)
        pygame.draw.rect(s, CARD, right, border_radius=12)
        y = right.y + 16
        view = self.olympic_view()
        games = sorted(o["games"], key=lambda g: (g["date"], g["stage"]))
        fits = max(1, (right.bottom - 8 - y) // 26)
        nxt = next((i for i, g in enumerate(games) if g["score"] is None), len(games))
        first = max(0, min(nxt - fits // 2, len(games) - fits))      # around today: the latest results and what's next
        for g in games[first:first + fits]:
            line = f"{g['date'].strftime('%b')} {g['date'].day}  {g['stage'] if g['stage'] != 'Group stage' else ''}"
            a, h_ = sim.TEAMS[g["away"]]["abbreviation"], sim.TEAMS[g["home"]]["abbreviation"]
            row = pygame.Rect(right.x + 12, y, right.width - 24, 26)
            if g["score"]:
                hs, as_ = g["score"]
                line += f"   {a} {as_} - {hs} {h_}"
                if row.collidepoint(mouse):
                    pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
                self.buttons.append((row, lambda gg=g: self.open_olympic_game(gg, view)))
            else:
                line += f"   {a} vs {h_}"
            text(s, line, right.x + 24, y, 14, TEXT if g["score"] else SOFT, h=26)
            y += 26

    def open_olympic_game(self, g, view=None):
        self.open = g
        self.box = BoxScore(view or self.olympic_view(), g["result"]) if g["result"] else None
        self.screen = "game"
