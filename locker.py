"""Locker room: vets and friends.

Vets only shape personality. Each young player (the youngest 25% of active players in his league) learns from every
vet on his team who has more years in that league and can teach. He leans most on the ones he latches onto: years in
the league, plus a bit for guys he clicks with (VIBE). Several kids can share vets. Experience is who they latch
onto, leadership is whether (and how well) he can teach. What he picks up depends on both:
  - the vet's teaching = his leadership (can't teach at all under LOCKER["lead_floor"]) x his years in the league
  - the kid's learning = his focus and passion
  - he can only be pulled up toward what the vet has: a vet with 90 discipline pulls a 70 kid toward 90, a vet with
    60 hustle teaches no hustle
Stats that move: TAUGHT below. Per stat per year, each vet pulls latch weight x rate x teaching x learning x
(vet - kid); his up-to-3 vets add up with the strongest full, the next half, the next a quarter; at most per_year_cap.

Relationships (players tab "relationships" column, like "551:2; 238:6" = player 551 is type 2, 238 is type 6; enter
it on one side, the game mirrors it). Types are on the relationshipTypes tab: name, onCourt (chemistry points when
both are on the floor; enemies negative), mentor (yes: the one with more years in the league is the other's vet
whenever they're teammates, even past the youngest 25%; an enemy is never a vet), color. A lineup's chemistry = the
sum of its pairs' onCourt, capped at +/- court_cap; each point is court_make on make % for his team's shots and
against the other team's (both ends), and court_tov fewer turnovers.

Friend groups: friends, good friends and family on a team, linked up (friends of friends)."""
import csv
import math
import os

TAUGHT = ("focus", "leadership", "teamWork", "hustle", "aggressiveness", "playDiscipline", "dedication")
SHORT = {"focus": "FOC", "leadership": "LDR", "teamWork": "TEAM", "hustle": "HUS", "aggressiveness": "AGG",
         "playDiscipline": "DISC", "dedication": "DED"}

LOCKER = dict(
    young_share=0.25,     # the youngest 25% of active players in a league are the kids
    lead_floor=65.0,      # leadership under this teaches nothing...
    lead_full=85.0,       # ...85 teaches at full strength...
    lead_max=1.5,         # ...and the very best leaders up to 1.5x
    exp_min=0.4,          # years in the league: a 1-year guy teaches at 0.4x...
    exp_full=8,           # ...growing to full at 8 years
    learn_low=55.0,       # kid's focus + passion average: 55 learns nothing...
    learn_full=80.0,      # ...80 learns at full speed...
    learn_max=1.5,        # ...up to 1.5x
    rate=0.10,            # points a year for each point the vet is above him (a 20-point gap: 2 a year)
    per_year_cap=3.0,     # at most 3 points a year in any one stat
    max_vets=3,           # a kid leans on up to 3 vets...
    extra_vet=0.5,        # ...each one after the first counts half as much as the one before (more vets help, less each)
    vibe_years=4.0,       # who a kid latches onto: years in the league, plus up to 4 "years" for a vet he vibes with
    vibe_span=20.0,
    court_cap=6.0,        # lineup chemistry is capped at +/- 6 points
    court_make=0.002,     # each point: +0.2% on his team's makes and -0.2% on the other team's
    court_tov=0.02,       # each point: 2% fewer turnovers       # (similar passion, aggressiveness, confidence, hustle: 20+ apart on average = no vibe)
)
VIBE = ("passion", "aggressiveness", "confidence", "hustle")


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def teaching(p, years):
    """How well he teaches: leadership, then years in the league."""
    L = LOCKER
    lead = (p.s("leadership") - L["lead_floor"]) / (L["lead_full"] - L["lead_floor"])
    if lead <= 0:
        return 0.0
    exp = L["exp_min"] + (1 - L["exp_min"]) * _clamp((years - 1) / max(1, L["exp_full"] - 1), 0.0, 1.0)
    return min(L["lead_max"], lead) * exp


def learning(p):
    """How much he soaks up: focus and passion."""
    L = LOCKER
    avg = (p.s("focus") + p.s("passion")) / 2
    return _clamp((avg - L["learn_low"]) / (L["learn_full"] - L["learn_low"]), 0.0, L["learn_max"])


def young_cutoff(ages):
    """Age at or under which a player is one of the league's kids (youngest young_share)."""
    ages = sorted(a for a in ages if a is not None)
    if not ages:
        return None
    return ages[max(0, min(len(ages) - 1, math.ceil(len(ages) * LOCKER["young_share"]) - 1))]


def vibe(a, b):
    """0-1: how much two guys' personalities click (passion, aggressiveness, confidence, hustle)."""
    gap = sum(abs(a.s(k) - b.s(k)) for k in VIBE) / len(VIBE)
    return _clamp(1 - gap / LOCKER["vibe_span"], 0.0, 1.0)


_TYPES = None


def types():
    """{typeID: dict(name, onCourt, mentor, color)} from the relationshipTypes tab."""
    global _TYPES
    if _TYPES is None:
        _TYPES = {}
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "relationshipTypes.csv")
        if os.path.exists(path):
            for row in csv.DictReader(open(path, newline="", encoding="utf-8")):
                try:
                    tid = int(float(row.get("typeID") or ""))
                except ValueError:
                    continue
                try:
                    court = float(row.get("onCourt") or 0)
                except ValueError:
                    court = 0.0
                _TYPES[tid] = dict(name=(row.get("name") or "").strip(), onCourt=court,
                                   mentor=(row.get("mentor") or "").strip().lower() in ("yes", "y", "true", "1"),
                                   color=(row.get("color") or "").strip().lstrip("#") or "6C6D6F")
    return _TYPES


def relations(players):
    """{pid: {other pid: typeID}} from the players' relationships column, both ways."""
    out = {}
    known = types()
    for p in players:
        for part in (p.info.get("relationships") or "").replace(",", ";").split(";"):
            if ":" not in part:
                continue
            a, b = part.split(":", 1)
            try:
                other, t = int(float(a)), int(float(b))
            except ValueError:
                continue
            if t in known and other != p.id:
                out.setdefault(p.id, {})[other] = t
                out.setdefault(other, {})[p.id] = t
    return out


def league_relations(league):
    """Sheet relationships plus friendships grown in the save (league.grown), kept on the league."""
    got = league.__dict__.get("_rel")
    key = (len(league.players), league.__dict__.get("grown_ver", 0))
    if got is None or got[0] != key:
        rel = relations(league.players)
        for pair, t in (league.__dict__.get("grown") or {}).items():
            a, b = (int(x) for x in pair.split("-"))
            have = rel.get(a, {}).get(b)
            if have is None or (have == 1 and t == 2):        # grown never overrides family, mentor or enemy
                rel.setdefault(a, {})[b] = t
                rel.setdefault(b, {})[a] = t
        got = league._rel = (key, rel)
    return got[1]


def sheet_link(league, a, b):
    """The sheet's type for a pair (None if it's only from the save)."""
    got = league.__dict__.get("_sheet_rel")
    if got is None or got[0] != len(league.players):
        got = league._sheet_rel = (len(league.players), relations(league.players))
    return got[1].get(a, {}).get(b)


# ----- friendships that grow in the save -----
# Every pair of teammates builds a bond (0-100), weekly. Time together is the main thing; it builds faster when
# they're young (the older of the two 23 or under: 2x, down to 0.5x at 30). How close they can ever get comes from how
# well they click (vibe): most teammates never get past teammates.
# What's built young (older one 24 or under) barely fades once they split up; what's built later fades over a few
# years apart. 40 = friends, 70 = good friends. Enemies only come from the sheet.
BONDS = dict(
    rate=0.07,           # bond points a day together at 1x (young guys who click: friends in under a season)
    click_low=0.68,      # how close they can ever get comes from vibe: 0.68 or less = never more than teammates...
    click_high=0.98,     # ...0.98 = as close as it gets (about 1 in 5 pairs can become friends, 1 in 25 good friends)
    young_age=23,        # 2x while the older of the two is this or younger...
    old_age=30,          # ...down to 0.5x by 30
    young_cut=24,        # points built while the older one is 24 or under stick
    young_fade=2.0,      # points a year those lose apart
    adult_fade=12.0,     # points a year the rest lose apart
    friend=40.0,
    good=70.0,
)


def bond_youth(older_age):
    B = BONDS
    if older_age <= B["young_age"]:
        return 2.0
    if older_age >= B["old_age"]:
        return 0.5
    return 2.0 - 1.5 * (older_age - B["young_age"]) / (B["old_age"] - B["young_age"])


def bond_ceiling(a, b):
    """How close two guys can ever get, from how well they click (vibe): most teammates stay just teammates."""
    lo, hi = BONDS["click_low"], BONDS["click_high"]
    return 100.0 * _clamp((vibe(a, b) - lo) / (hi - lo), 0.0, 1.0)


def bond_value(entry, today_ord):
    """A bond's strength today: [young points, later points, last day together]."""
    young, adult, last = entry
    years = max(0, today_ord - last) / 365
    return max(0.0, young - BONDS["young_fade"] * years) + max(0.0, adult - BONDS["adult_fade"] * years)


def bond_add(entry, points, older_age, today_ord, ceiling=100.0):
    """Catch up on fading since they were last together, then add this week's points (up to how close they can get)."""
    if entry is None:
        entry = [0.0, 0.0, today_ord]
    young, adult, last = entry
    years = max(0, today_ord - last) / 365
    young = max(0.0, young - BONDS["young_fade"] * years)
    adult = max(0.0, adult - BONDS["adult_fade"] * years)
    points = max(0.0, min(points, ceiling - young - adult))
    if older_age <= BONDS["young_cut"]:
        young += points
    else:
        adult += points
    return [young, adult, today_ord]


def bond_type(value):
    if value >= BONDS["good"]:
        return 2
    if value >= BONDS["friend"]:
        return 1
    return None


def chemistry(lineup, rel):
    """A lineup's on-court chemistry: its pairs' onCourt points, capped."""
    if not rel:
        return 0.0
    known = types()
    total = 0.0
    ids = [p.id for p in lineup]
    for i, a in enumerate(ids):
        mine = rel.get(a)
        if not mine:
            continue
        for b in ids[i + 1:]:
            t = mine.get(b)
            if t is not None:
                total += known[t]["onCourt"]
    cap = LOCKER["court_cap"]
    return max(-cap, min(cap, total))


def pick_vets(kid, roster, years_of, kids, rel=None):
    """Every vet he learns from, [(vet, weight)], most important first. Any teammate who isn't a kid, has more years in
    the league and can teach (leadership) counts; the weight is who he latches onto most: years in the league plus up
    to vibe_years for guys he clicks with, as a share of the top one. A mentor (relationships) always counts fully;
    an enemy never counts."""
    mine = (rel or {}).get(kid.id, {})
    known = types()
    out = []
    for q in roster:
        if q is kid or q.id in kids:
            continue
        t = mine.get(q.id)
        if t is not None and known[t]["onCourt"] < 0:
            continue
        y = years_of(q)
        if y <= years_of(kid) or teaching(q, y) <= 0:
            continue
        mentor = t is not None and known[t]["mentor"]
        latch = y + LOCKER["vibe_years"] * vibe(kid, q)
        out.append((mentor, latch, q.s("leadership"), q))
    if not out:
        return []
    top = max(latch for _, latch, _, _ in out)
    out.sort(key=lambda m: (m[0], m[1], m[2]), reverse=True)
    return [(q, 1.0 if mentor else latch / top) for mentor, latch, _, q in out][:LOCKER["max_vets"]]


def lessons(kid, vets, years_of, days=1):
    """{stat: points he picks up over these days} from all his vets [(vet, weight)]. Each vet pulls him toward his own
    level (only stats he's higher in); the strongest pull counts fully, the next half, the next a quarter;
    capped at per_year_cap a stat and never past the best of them."""
    l = learning(kid)
    if l <= 0 or not vets:
        return {}
    out = {}
    for stat in TAUGHT:
        mine = kid.s(stat)
        pulls, best = [], mine
        for v, w in vets:
            gap = v.s(stat) - mine
            if gap > 0:
                pulls.append(w * LOCKER["rate"] * teaching(v, years_of(v)) * l * gap)
                best = max(best, v.s(stat))
        per_year = sum(x * LOCKER["extra_vet"] ** i for i, x in enumerate(sorted(pulls, reverse=True)))
        if per_year > 0:
            out[stat] = min(best - mine, min(LOCKER["per_year_cap"], per_year) * days / 365)
    return out


def friend_groups(roster, pairs):
    """Friends of friends: [[players]] with two or more in each, biggest first."""
    parent = {p.id: p.id for p in roster}

    def root(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b in pairs:
        parent[root(a.id)] = root(b.id)
    groups = {}
    for p in roster:
        groups.setdefault(root(p.id), []).append(p)
    return sorted((g for g in groups.values() if len(g) > 1), key=lambda g: -len(g))
