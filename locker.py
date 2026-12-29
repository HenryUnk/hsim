"""Locker room: vets and friends.

Vets only shape personality.
  - Vets: the top 25% of active players in a league by years in that league.
  - Kids: the youngest 25% of active players in a league.
  - Passion is what connects guys: a kid links up with up to 3 vets on his team whose passion is within passion_match
    of his (closest first). A mentor on the sheet always counts; an enemy never does. Passion itself isn't taught.
  - How well a vet teaches: his leadership (lead_low teaches a little, lead_full fully, up to lead_max).
  - How much a kid picks up: his focus and passion.
  - He can only be pulled up toward what the vet has: a vet with 90 discipline pulls a 70 kid toward 90, a vet with
    60 hustle teaches no hustle.
Stats that move: TAUGHT below. Per stat per year, each vet pulls rate x teaching x learning x (vet - kid); his vets
add up with the strongest full, the next half, the next a quarter; at most per_year_cap.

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
    vet_share=0.25,       # the 25% with the most years in the league are the vets
    passion_match=10.0,   # a kid links up with vets whose passion is within 10 of his
    lead_low=50.0,        # leadership 50 or less teaches only a little (lead_min)...
    lead_min=0.2,
    lead_full=85.0,       # ...85 teaches at full strength...
    lead_max=1.5,         # ...and the very best leaders up to 1.5x
    learn_low=55.0,       # kid's focus + passion average: 55 learns nothing...
    learn_full=80.0,      # ...80 learns at full speed...
    learn_max=1.5,        # ...up to 1.5x
    rate=0.10,            # points a year for each point the vet is above him (a 20-point gap: 2 a year)
    per_year_cap=3.0,     # at most 3 points a year in any one stat
    max_vets=3,           # a kid links up with up to 3 vets...
    extra_vet=0.5,        # ...each one after the first counts half as much as the one before (more vets help, less each)
    group_age=3.0,        # friend groups: teammates within 3 years of age...
    group_passion=5.0,    # ...and within 5 passion hang together (plus real friends and family)
    group_max=5,          # groups of up to 5, where everyone gets along with everyone
    vibe_span=20.0,
    court_cap=6.0,        # lineup chemistry is capped at +/- 6 points
    court_make=0.002,     # each point: +0.2% on his team's makes and -0.2% on the other team's
    court_tov=0.02,       # each point: 2% fewer turnovers       # (similar passion, aggressiveness, confidence, hustle: 20+ apart on average = no vibe)
)
VIBE = ("passion", "aggressiveness", "confidence", "hustle")


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def teaching(p, years=None):
    """How well a vet teaches: his leadership."""
    L = LOCKER
    lead = (p.s("leadership") - L["lead_low"]) / (L["lead_full"] - L["lead_low"])
    return _clamp(lead, L["lead_min"], L["lead_max"])


def learning(p):
    """How much he soaks up: focus and passion."""
    L = LOCKER
    avg = (p.s("focus") + p.s("passion")) / 2
    return _clamp((avg - L["learn_low"]) / (L["learn_full"] - L["learn_low"]), 0.0, L["learn_max"])


def vet_cutoff(years):
    """Years in the league at or above which a player is one of that league's vets (top vet_share)."""
    ys = sorted((y for y in years if y is not None), reverse=True)
    if not ys:
        return None
    return max(1, ys[max(0, min(len(ys) - 1, math.ceil(len(ys) * LOCKER["vet_share"]) - 1))])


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


def pick_vets(kid, roster, vets, rel=None):
    """The vets he links up with, [(vet, 1.0)]: up to max_vets of his team's vets whose passion is within
    passion_match of his, closest passion first (better teachers break ties). A mentor on the sheet always counts
    (even if he isn't a league vet); an enemy never does."""
    mine = (rel or {}).get(kid.id, {})
    known = types()
    mentors, close = [], []
    for q in roster:
        if q is kid:
            continue
        t = mine.get(q.id)
        if t is not None and known[t]["onCourt"] < 0:
            continue
        if t is not None and known[t]["mentor"]:
            mentors.append(q)
            continue
        gap = abs(q.s("passion") - kid.s("passion"))
        if q.id in vets and gap <= LOCKER["passion_match"]:
            close.append((gap, -teaching(q), q))
    close.sort(key=lambda c: (c[0], c[1]))
    picked = mentors + [q for _, _, q in close]
    return [(q, 1.0) for q in picked[:max(LOCKER["max_vets"], len(mentors))]]


def lessons(kid, vets, years_of=None, days=1):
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
                pulls.append(w * LOCKER["rate"] * teaching(v) * l * gap)
                best = max(best, v.s(stat))
        per_year = sum(x * LOCKER["extra_vet"] ** i for i, x in enumerate(sorted(pulls, reverse=True)))
        if per_year > 0:
            out[stat] = min(best - mine, min(LOCKER["per_year_cap"], per_year) * days / 365)
    return out


def hang_groups(roster, pairs):
    """Friend groups that don't chain: each group is guys who all get along with each other (every pair in it is
    linked), up to group_max, built greedily from the most connected guys. [[players]], biggest first."""
    nb = {p.id: set() for p in roster}
    for a, b in pairs:
        if a.id in nb and b.id in nb:
            nb[a.id].add(b.id)
            nb[b.id].add(a.id)
    by_id = {p.id: p for p in roster}
    left = set(nb)
    groups = []
    while True:
        seeds = sorted((pid for pid in left if nb[pid] & left), key=lambda pid: -len(nb[pid] & left))
        if not seeds:
            break
        group = [seeds[0]]
        cands = nb[seeds[0]] & left
        while cands and len(group) < LOCKER["group_max"]:
            nxt = max(cands, key=lambda pid: (len(nb[pid] & cands), -pid))
            group.append(nxt)
            cands = cands & nb[nxt]
        left -= set(group)
        groups.append([by_id[pid] for pid in group])
    return sorted(groups, key=lambda g: -len(g))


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
