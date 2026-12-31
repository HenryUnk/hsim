"""Locker room: friend groups, older guys rubbing off on younger ones, relationships.

Friend groups: guys with similar passion who are close in age hang together. Teammates join up while the group's
average passion gap stays at most group_gap and its average age gap at most group_age (average linkage, so it
doesn't chain into one blob); real friends and family (sheet or grown in the save) always start out together. A group
is as big as it needs to be. Inside a group there's peer pressure: everyone's habits (TAUGHT) drift a little toward
the group's average, good or bad (peer_rate).

Mentors: teams assign them. A mentor is a teammate at least older_by years older; he rubs off on his guy's habits at
full strength, good or bad: each stat drifts toward the mentor's level at rate x his voice (leadership) x how
impressionable the kid is (1x at 22 or younger, down to impress_min by 30) x the gap, at most per_year_cap a year.
You pick yours on the player page; other teams pick the best fit for their guys 24 and under (mentor_fit: leadership,
passion close to the kid's, same country or position a plus). A mentor on the sheet counts unless the team picks
someone else. Several kids can share a mentor.

Relationships (players tab "relationships" column, like "551:2; 238:6" = player 551 is type 2, 238 is type 6; enter
it on one side, the game mirrors it). Types are on the relationshipTypes tab: name, onCourt (chemistry points when
both are on the floor; enemies negative), mentor (yes: the one with more years in the league is the other's vet
whenever they're teammates, even past the youngest 25%; an enemy is never a vet), color. A lineup's chemistry = the
sum of its pairs' onCourt, capped at +/- court_cap; each point is court_make on make % for his team's shots and
against the other team's (both ends), and court_tov fewer turnovers."""
import csv
import math
import os

MENTALS = ("passion", "focus", "dedication", "playDiscipline", "teamWork", "leadership", "hustle", "aggressiveness",
           "confidence", "basketballIQ")
TAUGHT = ("focus", "leadership", "teamWork", "hustle", "aggressiveness", "playDiscipline", "dedication")
SHORT = {"focus": "FOC", "leadership": "LDR", "teamWork": "TEAM", "hustle": "HUS", "aggressiveness": "AGG",
         "playDiscipline": "DISC", "dedication": "DED", "passion": "PAS", "confidence": "CON", "basketballIQ": "IQ"}

LOCKER = dict(
    group_gap=5.0,        # friend groups: average passion gap of at most 5 points...
    group_age=4.0,        # ...and average age gap of at most 4 years
    peer_rate=0.03,       # peer pressure: points a year for each point he's away from his group's average
    grind=80.0,           # group label: habits (dedication, discipline, focus, hustle) averaging 80+ = Grinders...
    coast=73.0,           # ...73 or less = Coasting, in between = Steady
    older_by=4.0,         # a mentor has to be at least 4 years older
    auto_age=24.0,        # other teams give mentors to their guys this age or younger
    young_age=22.0,       # how impressionable: 1x at 22 or younger...
    old_age=30.0,         # ...down to impress_min at 30
    impress_min=0.3,
    lead_mid=75.0,        # leadership 75 rubs off at 1x; each point is about 2% more or less (0.4x to 1.5x)
    rate=0.05,            # mentor: points a year for each point he is away from his mentor (a 20-point gap: 1 a year)
    per_year_cap=2.0,     # at most 2 points a year either way in any one stat
    vibe_span=20.0,       # (bonds) similar passion, aggressiveness, confidence, hustle: 20+ apart = no vibe
    court_cap=6.0,        # lineup chemistry is capped at +/- 6 points
    court_make=0.002,     # each point: +0.2% on his team's makes and -0.2% on the other team's
    court_tov=0.02,       # each point: 2% fewer turnovers
)
VIBE = ("passion", "aggressiveness", "confidence", "hustle")


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def mental_gap(a, b):
    """What decides friend groups: how far apart their passion is."""
    return abs(a.s("passion") - b.s("passion"))


def make_groups(roster, together=(), age_of=None):
    """Friend groups: [[players]] (two or more), biggest first; anyone left over is a loner. together: pairs that
    always start in the same group (real friends, family)."""
    age_of = age_of or (lambda p: 25)
    clusters = [[p] for p in roster]
    for a, b in together:
        ca = next((c for c in clusters if a in c), None)
        cb = next((c for c in clusters if b in c), None)
        if ca is not None and cb is not None and ca is not cb:
            ca += cb
            clusters.remove(cb)
    gp, ga = {}, {}
    ages = {p.id: age_of(p) or 25 for p in roster}
    for i, a in enumerate(roster):
        for b in roster[i + 1:]:
            gp[(a.id, b.id)] = gp[(b.id, a.id)] = mental_gap(a, b)
            ga[(a.id, b.id)] = ga[(b.id, a.id)] = abs(ages[a.id] - ages[b.id])
    L = LOCKER
    while len(clusters) > 1:
        best = None
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                n = len(clusters[i]) * len(clusters[j])
                pas = sum(gp[(a.id, b.id)] for a in clusters[i] for b in clusters[j]) / n
                age = sum(ga[(a.id, b.id)] for a in clusters[i] for b in clusters[j]) / n
                if pas > L["group_gap"] or age > L["group_age"]:
                    continue
                score = pas / L["group_gap"] + age / L["group_age"]
                if best is None or score < best[0]:
                    best = (score, i, j)
        if best is None:
            break
        _, i, j = best
        clusters[i] += clusters.pop(j)
    return sorted((c for c in clusters if len(c) > 1), key=lambda c: -len(c))


def group_label(group):
    """Grinders / Steady / Coasting, from the group's average habits."""
    avg = sum(p.s(k) for p in group for k in ("dedication", "playDiscipline", "focus", "hustle")) / (4 * len(group))
    return ("Grinders" if avg >= LOCKER["grind"] else "Coasting" if avg <= LOCKER["coast"] else "Steady"), avg


def impressionable(age):
    L = LOCKER
    if age <= L["young_age"]:
        return 1.0
    if age >= L["old_age"]:
        return L["impress_min"]
    return 1.0 - (1.0 - L["impress_min"]) * (age - L["young_age"]) / (L["old_age"] - L["young_age"])


def voice(p):
    """How much a guy rubs off: his leadership (75 = 1x, 0.4x to 1.5x)."""
    return _clamp(1.0 + (p.s("leadership") - LOCKER["lead_mid"]) * 0.02, 0.4, 1.5)


def can_mentor(kid, m, age_of):
    return m is not kid and (age_of(m) or 25) - (age_of(kid) or 25) >= LOCKER["older_by"]


def mentor_fit(kid, m):
    """How good a match he'd be as this kid's mentor: leadership, passion close to the kid's, same country or an
    overlapping position a plus. Higher is better."""
    fit = m.s("leadership") - abs(m.s("passion") - kid.s("passion"))
    if (m.info.get("nationality") or "") == (kid.info.get("nationality") or "") and m.info.get("nationality"):
        fit += 5
    best = lambda q: max(getattr(q, "comfort", {}) or {"x": 0}, key=lambda k: (q.comfort or {}).get(k, 0))
    if getattr(m, "comfort", None) and getattr(kid, "comfort", None) and best(m) == best(kid):
        fit += 3                                     # same main position
    return fit


def peer_pull(p, group, age, days=1):
    """{stat: points} peer pressure: drift toward his friend group's average habits."""
    others = [q for q in group if q is not p]
    if not others:
        return {}
    out = {}
    for stat in TAUGHT:
        gap = sum(q.s(stat) for q in others) / len(others) - p.s(stat)
        pts = LOCKER["peer_rate"] * impressionable(age) * gap * days / 365
        if abs(pts) > 1e-9:
            out[stat] = pts
    return out


def rub_off(p, older, age, days=1):
    """{stat: points (+/-)} he picks up from his mentor(s) over these days."""
    if not older:
        return {}
    w = [voice(q) for q in older]
    strength = min(1.5, sum(w) / len(w))
    out = {}
    for stat in TAUGHT:
        target = sum(wi * q.s(stat) for wi, q in zip(w, older)) / sum(w)
        gap = target - p.s(stat)
        per_year = _clamp(LOCKER["rate"] * strength * impressionable(age) * gap, -LOCKER["per_year_cap"],
                          LOCKER["per_year_cap"])
        pts = per_year * days / 365
        if abs(pts) > 1e-9:
            out[stat] = pts if abs(pts) < abs(gap) else gap
    return out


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


