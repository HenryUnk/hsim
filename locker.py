"""Locker room: vets and friends.

Vets only shape personality. Each young player (the youngest 25% of active players in his league) latches onto one
vet on his team: the teammate with the most years in that league (leadership breaks ties). Several kids can share a
vet. Experience is who they latch onto (plus a bit of who they click with: VIBE), leadership is whether he can teach. What he picks up depends on both of them:
  - the vet's teaching = his leadership (can't teach at all under LOCKER["lead_floor"]) x his years in the league
  - the kid's learning = his focus and passion
  - he can only be pulled up toward what the vet has: a vet with 90 discipline pulls a 70 kid toward 90, a vet with
    60 hustle teaches no hustle
Stats that move: TAUGHT below. Per stat per year: rate x teaching x learning x (vet - kid), at most per_year_cap.

Friends: teammates within friend_age years of each other whose mentals (FRIEND_STATS) are close (average gap at most
friend_gap). Friends of friends make a friend group. Friends are just for show for now."""
import math

TAUGHT = ("focus", "leadership", "teamWork", "hustle", "aggressiveness", "playDiscipline", "dedication")
FRIEND_STATS = TAUGHT + ("passion", "basketballIQ", "confidence")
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
    friend_age=2.0,       # friends: within 2 years of age...
    friend_gap=4.0,       # ...and mentals within 4 points on average
    vibe_years=4.0,       # who a kid latches onto: years in the league, plus up to 4 "years" for a vet he vibes with
    vibe_span=20.0,       # (similar passion, aggressiveness, confidence, hustle: 20+ apart on average = no vibe)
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


def pick_vet(kid, roster, years_of, kids):
    """The vet he latches onto: years in the league plus how well they click (vibe), leadership breaking ties.
    He has to have been around longer than the kid and be able to teach."""
    best = None
    for q in roster:
        if q is kid or q.id in kids:
            continue
        y = years_of(q)
        if y <= years_of(kid) or teaching(q, y) <= 0:
            continue
        key = (y + LOCKER["vibe_years"] * vibe(kid, q), q.s("leadership"))
        if best is None or key > best[0]:
            best = (key, q)
    return best[1] if best else None


def lessons(kid, vet, vet_years, days=1):
    """{stat: points he picks up from his vet over these days}."""
    t, l = teaching(vet, vet_years), learning(kid)
    if t <= 0 or l <= 0:
        return {}
    out = {}
    for stat in TAUGHT:
        gap = vet.s(stat) - kid.s(stat)
        if gap <= 0:
            continue
        per_year = min(LOCKER["per_year_cap"], LOCKER["rate"] * t * l * gap)
        out[stat] = min(gap, per_year * days / 365)
    return out


def friends(roster, age_of):
    """Pairs of friends on a roster: [(a, b)], close in age and in mentals."""
    out = []
    ps = [p for p in roster if age_of(p) is not None]
    for i, a in enumerate(ps):
        for b in ps[i + 1:]:
            if abs(age_of(a) - age_of(b)) > LOCKER["friend_age"]:
                continue
            gap = sum(abs(a.s(k) - b.s(k)) for k in FRIEND_STATS) / len(FRIEND_STATS)
            if gap <= LOCKER["friend_gap"]:
                out.append((a, b))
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
