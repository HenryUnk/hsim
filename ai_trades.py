"""
AI-to-AI trades. Each day a few AI teams talk. A deal is built around one player who is worth more to
the other team than to his own (a contender wants a seller's vet, a rebuilder wants a contender's young
guy), then the acquiring team sends back salary to make it legal and adds picks or young players until
the other side comes out ahead. Both teams have to gain by their own values (trade_value), and the
deal has to pass the same rules your trades do (trade_check).

How many: TRADES (leagues tab), most of them in the offseason (right after the Finals and as free
agency opens), the in-season ones mostly in the last weeks before the deadline.

Your team isn't part of this (AI offers to you come later).
"""

import datetime
import math
import random
import sys

import contracts as C
import game_sim as G
import trades as T

TRADES = dict(
    offseason=45,          # trades from the end of the Finals to opening night
    in_season=30,          # trades from opening night to the deadline...
    deadline_share=0.65,   # ...this share of them in the last deadline_days
    deadline_days=21,
    per_team=4,            # most trades one team makes in a league year (July to June)
    margin=0.5,            # each side wants to come out at least this far ahead (trade value)...
    share=0.15,            # ...or this share of what it gives up, whichever is more (leagues tab tradeMargin)
    block_gap=2.0,         # on a team's trade block: base value this far above what the team sees him as (tradeBlockGap)
    tries=80,              # pairings tried for each trade the day wants
    min_overall=80,        # deals are built around real players: at least this overall (prospects a bit less)
    max_pieces=6,          # most players + picks one team sends
    max_firsts=4,          # most 1sts one team sends (star deals take several)
    max_swaps=1,           # swap rights one team gives
    rebuild_max_age=29,    # rebuilding and selling teams don't trade for anyone older than this
)

# How much each direction wants to deal (pairing weight): sellers and contenders are busiest.
ACTIVE = {"contending": 1.2, "buying": 1.4, "nodirection": 0.6, "selling": 1.6, "rebuilding": 1.2}


def expected_today(g):
    """How many AI trades we expect today (the day's share of the season's totals)."""
    D = TRADES
    day = g.today
    if g.today <= T.TRADE_DEADLINE:
        hoops = sys.modules[type(g).__module__]
        if day < hoops.OPENING_NIGHT:
            # preseason: still the offseason's tail
            return D["offseason"] * 0.5 / 143
        to_deadline = (T.TRADE_DEADLINE - day).days
        if to_deadline < D["deadline_days"]:
            return D["in_season"] * D["deadline_share"] / D["deadline_days"]
        before = max(1, (T.TRADE_DEADLINE - hoops.OPENING_NIGHT).days - D["deadline_days"])
        return D["in_season"] * (1 - D["deadline_share"]) / before
    if not g.trade_open():
        return 0.0
    # after the Finals: busiest the first three weeks (draft, free agency opening), then it slows down
    done = g.playoffs.get("finals_day") or day
    since = (day - done).days
    w = 3.0 if since < 21 else 1.5 if since < 51 else 0.5
    return D["offseason"] * w / 143       # 21 * 3 + 30 * 1.5 + 70 * 0.5 = 143


def league_year(day):
    return C.season_of(day)


def tradeable(g, p, tid):
    """Standard contract, not a free agent, not just signed, not just traded for."""
    cache = g.__dict__.get("_tradeable_cache")
    if cache is not None:
        key = (p.id, G.Player.roster_version)
        if key not in cache:
            cache[key] = _tradeable(g, p)
        return cache[key]
    return _tradeable(g, p)


def _tradeable(g, p):
    c = C.contract(p)
    if c.two_way or c.type == "tenDay" or C.is_free_agent(p, g.teams) or p.info.get("retired"):
        return False
    if g.trade_block_until(p):
        return False
    got = g.acquired.get(p.id)
    return not (got and (g.today - got).days < 45)


def untouchable(g, p, tid):
    """Players a team won't move: its best player (unless it's selling/rebuilding and he's 27+), and its
    young core (24 and under among its top 5) if it's rebuilding or on the way up."""
    cache = g.__dict__.get("_tradeable_cache")
    key = ("best", tid, G.Player.roster_version)
    team = cache.get(key) if cache is not None else None
    if team is None:
        team = sorted(g.league.team(tid), key=lambda x: -x.overall)
        if cache is not None:
            cache[key] = team
    d = g.directions.get(tid, "nodirection")
    age = g.exact_age(p) or 27
    if team and p.id == team[0].id and not (d in ("selling", "rebuilding") and age >= 27):
        return True
    if age <= 24 and p in team[:3]:          # nobody moves a young star
        return True
    if d in ("rebuilding", "buying") and age <= 24 and p in team[:5]:
        return True
    return False


class Talks:
    """One day's trade talk, with player/pick values cached (they don't change within the day)."""

    def __init__(self, g, rng):
        self.g, self.rng = g, rng
        self.cache = {}
        self.why = {}         # why deals fell through (for tuning)

    def fail(self, reason):
        self.why[reason] = self.why.get(reason, 0) + 1
        return None

    def value(self, key, tid):
        k = (key, tid)
        if k not in self.cache:
            self.cache[k] = self.g.trade_value(key, tid)
        return self.cache[k]

    def gain(self, tid, out, inc):
        return (sum(self.value(k, tid) for k in inc) - sum(self.value(k, tid) for k in out)
                + self.g.money_gain(tid, out, inc) + self.g.gm_risk_edge(tid))      # risk takers deal closer to even

    def build(self, seller, buyer, avoid=(), only=None):
        """A deal where buyer gets one of seller's players (not one in `avoid`): one on the seller's trade block (an AI
        seller), or one in `only` if given; any of yours when you're the seller and `only` isn't given (a team can
        always call about your guys). Returns (out_seller, out_buyer) or None."""
        g = self.g
        def M_of(tid):
            """What tid needs to come out ahead: the margin, or share of what it gives up."""
            return max(TRADES["margin"], TRADES["share"] * sum(self.value(k, tid) for k in out.get(tid, ())))
        # the target: a real player (he'd be in the buyer's top 7, or a young prospect for a team
        # building for later) who is worth clearly more to the buyer than to his own team
        rotation = sorted((p.overall for p in g.league.team(buyer)), reverse=True)
        bar = max(TRADES["min_overall"], rotation[min(6, len(rotation) - 1)] if rotation else 0)
        later = g.team_window(buyer) < 0
        yours = seller == g.team and only is not None     # you put him on the block: they don't need to like him
        if only is None and seller != g.team:             # more than you do, just enough to make an offer
            only = g.trade_block(seller)
        cands = []
        for p in g.league.team(seller):
            if only is not None and p.id not in only:
                continue
            if not tradeable(g, p, seller) or untouchable(g, p, seller) or ("p", p.id) in avoid:
                continue
            key = ("p", p.id)
            edge = self.value(key, buyer) - self.value(key, seller)
            prospect = later and (g.exact_age(p) or 27) <= 23 and p.overall >= TRADES["min_overall"] - 4
            if later and (g.exact_age(p) or 27) > TRADES["rebuild_max_age"] + 1:
                continue          # a team building for later isn't buying a 30-something
            if (edge > 1.0 or (yours and self.value(key, buyer) > 0)) and (p.overall > bar or prospect):
                cands.append((edge, key))
        if not cands:
            return self.fail("no target")
        cands.sort(key=lambda x: -x[0])
        target = cands[min(len(cands) - 1, int(self.rng.random() ** 2 * min(3, len(cands))))][1]
        out = {seller: {target}, buyer: set()}
        frozen = league_year(g.today) + T.FROZEN_PICK_YEARS

        def players(tid):
            return [("p", p.id) for p in g.league.team(tid)
                    if tradeable(g, p, tid) and not untouchable(g, p, tid) and ("p", p.id) not in out[tid]]

        def other(tid):
            return buyer if tid == seller else seller

        def gain(tid):
            return self.gain(tid, out[tid], out[other(tid)])

        def sal(keys):
            return g.salary_of(keys)

        def add_salary(tid, need):
            """tid sends out a salary it can spare (cheapest to it, close to what's needed)."""
            budget = gain(tid) - M_of(tid) * (0.5 if tid == seller else 1.0) + (99 if tid == seller else 0)
            pool = [k for k in players(tid) if sal({k}) > 0 and self.value(k, tid) <= budget]
            if not pool or len(out[tid]) >= TRADES["max_pieces"] or sum(k[0] == "p" for k in out[tid]) >= 3:
                return False
            pool.sort(key=lambda k: max(0.0, self.value(k, tid)) + abs(sal({k}) - need) / 5e6)
            out[tid].add(pool[0])
            return True

        def add_body(tid):
            """tid has too many players after the deal: it throws in its least-needed one."""
            pool = players(tid)
            if not pool or sum(k[0] == "p" for k in out[tid]) >= 3:
                return False
            pool.sort(key=lambda k: (self.value(k, tid), sal({k})))
            out[tid].add(pool[0])
            return True

        def sweeten():
            """The buyer adds what the seller values most over what it costs the buyer (picks to a
            rebuilder, vets to a contender), within what the buyer is willing to give."""
            short = M_of(seller) - gain(seller)
            budget = gain(buyer) - M_of(buyer)
            pool = players(buyer) + [("k", k["pickID"]) for k in g.team_picks(buyer) if ("k", k["pickID"]) not in out[buyer]]
            firsts = sum(1 for k in out[buyer] if k[0] == "k" and int(g.asset(k)["round"]) == 1)
            swaps = sum(1 for k in out[buyer] if k[0] == "w")
            if swaps < TRADES["max_swaps"]:          # the right to swap 1sts with the buyer (years it still has its own)
                used = {int(g.asset(k)["draftYear"]) for k in out[buyer] if k[0] == "k"}
                pool += [w for w in g.swap_options(buyer, seller) if int(w[1].split(":")[0]) not in used]
            def ok(k):
                if k[0] == "w":
                    return swaps < TRADES["max_swaps"] and self.value(k, seller) > 0.3 and self.value(k, buyer) <= budget
                if k[0] == "k":
                    pk = g.asset(k)
                    if int(pk["round"]) == 1 and (firsts >= TRADES["max_firsts"] or int(pk["draftYear"]) == frozen):
                        return False
                return self.value(k, seller) > 0.3 and self.value(k, buyer) <= budget
            pool = [k for k in pool if ok(k)]
            if not pool or len(out[buyer]) >= TRADES["max_pieces"]:
                return False
            pool.sort(key=lambda k: -((self.value(k, seller) - self.value(k, buyer))
                                      + 0.25 * min(self.value(k, seller), short)))
            out[buyer].add(pool[0])
            return True

        # make it legal and fair, one fix at a time
        for _ in range(10):
            probs = g.trade_check(seller, out[seller], buyer, out[buyer], detail=True)
            if probs:
                tid, msg = probs[0]
                if "roster limit" in msg or "more than" in msg:
                    fixed = add_body(tid)
                elif "take back" in msg:
                    # tid takes in too much salary: it sends more out
                    fixed = add_salary(tid, sal(out[other(tid)]) - sal(out[tid]))
                else:
                    return self.fail("rules: " + msg[:40])
                if not fixed:
                    return self.fail("can't fix: " + msg[:40])
                continue
            if gain(seller) < M_of(seller):
                if not sweeten():
                    return self.fail("seller short")
                continue
            if gain(buyer) < M_of(buyer):
                self.last = (seller, buyer, set(out[seller]), set(out[buyer]))
                return self.fail("buyer overpays")
            return out[seller], out[buyer]
        return self.fail("too many steps")


def pair(g, rng, teams, count):
    """Two teams to talk: busy directions more often, and teams heading different ways more often."""
    def weight(t):
        risk = g.gm_risk(t)           # the GM's riskTaking: busier, and more deals a year
        return ACTIVE.get(g.directions.get(t, "nodirection"), 1.0) * risk * (1.0 if count[t] < round(TRADES["per_team"] * risk) else 0.0)
    ws = [weight(t) for t in teams]
    if sum(ws) <= 0:
        return None
    a = rng.choices(teams, ws)[0]
    wa = g.team_window(a)
    ws2 = [weight(t) * (0.4 + abs(g.team_window(t) - wa)) if t != a else 0.0 for t in teams]
    if sum(ws2) <= 0:
        return None
    b = rng.choices(teams, ws2)[0]
    return a, b


def day(g):
    """End of the day: AI teams make trades. Returns the news lines."""
    if (g.team is None and g.__dict__.get("national") is None) or not g.trade_open():
        return []
    rng = random.Random(hash((g.today.toordinal(), 41)))
    lam = expected_today(g)
    want = 0
    # Poisson draw for today's number of trades
    p, x = math.exp(-lam), rng.random()
    while x > p and want < 6:
        x -= p
        want += 1
        p *= lam / want
    want += getattr(g, "trade_backlog", 0)      # yesterday's talks that didn't come together carry over
    g.trade_backlog = 0
    if not want:
        return []
    year = league_year(g.today)
    log = getattr(g, "ai_trade_count", None)
    if not log or log.get("year") != year:
        g.ai_trade_count = log = {"year": year, "teams": {t: 0 for t in g.teams}}
    count = log["teams"]
    teams = [t for t in g.teams if t != g.team]
    talks = Talks(g, rng)
    # payrolls and who can be traded don't change during talks until a deal goes through (which moves
    # players and so changes the roster version the caches are keyed on)
    g._payroll_cache, g._tradeable_cache = {}, {}
    try:
        return _talk(g, rng, want, teams, count, talks)
    finally:
        g._payroll_cache = g._tradeable_cache = None


def _talk(g, rng, want, teams, count, talks):
    news = []
    for _ in range(want):
        for _ in range(TRADES["tries"]):
            pr = pair(g, rng, teams, count)
            if not pr:
                break
            a, b = pr
            deal = talks.build(a, b) or talks.build(b, a)
            if not deal:
                continue
            seller, buyer = (a, b) if any(g.asset(k).team == a for k in deal[0] if k[0] == "p") else (b, a)
            out_s, out_b = deal
            g.execute_trade(seller, out_s, buyer, out_b)
            news.append(g.transactions[-1][1])
            count[seller] = count.get(seller, 0) + 1
            count[buyer] = count.get(buyer, 0) + 1
            talks.cache.clear()       # rosters changed
            break
    g.trade_backlog = min(3, want - len(news))
    return news
