"""
Free agency for the AI teams.

Timeline (real NBA):
  - July 1: new league year, deals expire, free agency opens (the real one opens June 30 at 6pm,
    the night before; here it's the morning after)
  - July 1-5: moratorium. Deals get agreed but aren't official until July 6 (that's the signed date,
    which is what the trade restrictions count from)
  - after that, anyone left can sign any time, including during the season

Every day, at the end of the day (so you always get first crack):
  1. Each free agent might decide today. Better players decide fast (stars in the first couple of
     days), fringe guys hang around for weeks.
  2. Every AI team with a roster spot that wants him makes an offer: what he's worth to them
     (their player value -> market salary), limited by how they can pay (Bird rights, cap space,
     mid-level, minimum) and how far over the cap the owner will go.
  3. He takes the offer that beats what he'd want from that team by the most (contenders and teams
     that give him a real role get a discount, his old team gets a small loyalty bump).
     He's paid enough to beat the next best offer, not more. If nobody meets his price but the best
     offer is within 20%, he settles for it.
  4. Teams also fill their two-way spots with young guys nobody wants on a real deal.
  5. Nobody bites: his price comes down a little every day, all the way to the minimum (same when you text his agent).

Teams with Bird rights on their own free agents keep them (and the cap hold) only if they want him
back; the rest get renounced on July 1. Numbers are a baseline to tune.
"""

import datetime
import random

import contracts as C
import game_sim as sim
import negotiation as N

FA = dict(
    decide=[(90, 0.70), (85, 0.50), (80, 0.30), (76, 0.15), (0, 0.06)],   # chance he picks a team today, by player value
    roster=15,          # AI teams fill to 15 standard players...
    open_until=13,      # summer: teams sign anyone they want up to 13 real players (camp guys don't count)...
    rotation=10,        # ...past that, only a guy who'd crack their top 10 (the last spots wait for camp)
    tax_rotation=8,     # over the tax: a 14th or 15th man only if he'd crack the top 8
    mle_rotation=8,     # the mid-level is saved for a guy who'd crack the top 8
    cut_gap=4.0,        # full roster: waive a cheap end-of-bench guy for someone this much better (overall)
    loyalty=1.05,       # his old team's offer looks 5% better to him
    settle=0.80,        # nobody will pay his price: he takes the best offer if it's within 20% of it
    bird_stretch=30_000_000,   # owners go up to $30M past their payroll target to keep their own guys (Bird rights)...
                               # ...if they're contending; less the further they are from it (bird_stretch below)
    bargain_stretch=1.0,       # ...and past it for a bargain: (what the team thinks he's worth - his price) x this
                               # (a 91 asking $25M that the team values at $41M: $16M over budget, enough for the
                               # mid-level). Leagues tab bargainStretch
    star_option=88.0,   # player value for a player option on the last year (3+ year deals)
    two_way_chance=0.2, # chance a team with an open two-way spot fills it on a given day
    camp_chance=0.15,   # offseason: chance a team with room brings in a guy on an Exhibit 10 that day
    camp_roster=20,     # AI teams take camp guys up to this many players (the offseason limit is 21)
    cool_after=3,       # unsigned this many days with no takers: his price starts coming down...
    cool_rate=0.012,    # ...1.2% a day, until he's down to the minimum (he takes it if nobody offers better)
    think=[(90, 6), (85, 4), (80, 3), (0, 2)],   # your offer meets his price: days he takes to weigh it, by player value
                        # (a minimum guy, or anyone under TALKS legit, just signs)
    noise=0.04,         # each offer looks up to 4% better or worse to him on the day he decides (gut feel)
)

MORATORIUM = (7, 6)     # deals official July 6
RFA_REACH = 0.90        # restricted free agents: another team only makes an offer sheet if its price is at least 90%
RFA_SHEET_YEARS = 4     # of the most his own team would pay (see gm_rfa.py); offer sheets run 4 years at most


def moratorium(day):
    return day.month == 7 and day.day < MORATORIUM[1]


def official_date(day):
    return datetime.date(day.year, *MORATORIUM) if moratorium(day) else day


def think_days(value):
    return next(d for v, d in FA["think"] if value >= v)


def decide_chance(value):
    return next(c for v, c in FA["decide"] if value >= v)


def cooling(g, p):
    """How much of his price he still holds out for: the longer nobody signs him, the less he asks."""
    try:
        since = datetime.date.fromisoformat(p.info.get("faSince") or "")
    except ValueError:
        since = g.save_start
    days = (g.today - since).days - FA["cool_after"]
    return max(0.0, 1 - max(0, days) * FA["cool_rate"])     # the minimum is the real floor (market_for)


def market_for(g, p):
    """His open market price (what the league as a whole thinks he's worth, less any cooling off)."""
    value = g.player_value(p, 0)
    exp = g.experience(p)
    market = max(N.minimum_for(exp), int(N.market_salary(value, exp) * cooling(g, p)))
    cap = g.undrafted_rookie_cap(p)
    return value, (min(market, cap) if cap else market)


def floor_for(g, p, tid, market):
    """The least he'd take from this team (same discounts as when you text his agent: contender, role, market size).
    Equal offers: the bigger market beats his number by more, so he picks it."""
    window = max(0.0, g.team_window(tid))
    top8 = sorted((q.overall for q in g.league.team(tid)), reverse=True)[:8]
    role = 1.0 if len(top8) < 8 or p.overall >= top8[-1] else 0.3
    disc = N.discount(g.exact_age(p), window, role, sim.market_size(tid))
    return max(N.minimum_for(g.experience(p)), int(market * disc))


def bird_stretch(g, tid):
    """How far past its payroll target a team goes to keep its own free agents: the full stretch for a contender,
    nothing for a rebuilder (it lets its vets walk), in between for the rest."""
    return FA["bird_stretch"] * max(0.0, (g.team_window(tid) + 1) / 2)


def real_roster(g, tid):
    """His team's players on real deals (not two-ways, not camp guys), best first."""
    return sorted((q for q in g.league.team(tid) if not C.contract(q).two_way and not C.contract(q).camp),
                  key=lambda q: -q.overall)


def cracks(p, roster, top):
    """Would he be in this team's top `top` players?"""
    return len(roster) < top or p.overall > roster[top - 1].overall


def room_for(g, p, tid):
    """A full team that wants him: the cheap end-of-bench guy they'd waive to make room (a camp guy, or someone
    on about the minimum who's clearly worse), or None."""
    i = g.season_index()
    cheap = [q for q in g.league.team(tid) if not C.contract(q).two_way
             and (C.contract(q).camp or C.contract(q).salary(i) <= N.minimum_for(g.experience(q)) * 1.2)]
    cheap = [q for q in cheap if q.overall <= p.overall - FA["cut_gap"]]
    return min(cheap, key=lambda q: q.overall) if cheap else None


def team_offer(g, p, tid):
    """(most they'd pay in year one, how they'd pay him, max years) or None if they don't want him.
    Summer: the first 13 spots go to whoever they want, the last ones only to guys who'd crack the rotation
    (the rest wait for camp and cut day). A full team makes room for someone clearly better."""
    roster = real_roster(g, tid)
    summer = g.big_rosters()
    if len(roster) >= (FA["open_until"] if summer else FA["roster"] - 1) and not cracks(p, roster, FA["rotation"]):
        return None
    payroll = g.team_payroll(tid)
    if len(roster) >= FA["roster"] - 2 and payroll >= C.LEAGUE_MONEY["tax"] and not cracks(p, roster, FA["tax_rotation"]):
        return None
    full = len(roster) >= FA["roster"] or g.roster_spots(tid) <= 0
    if full and not room_for(g, p, tid):
        return None
    value = g.player_value(p, tid)
    exp = g.experience(p)
    worth = N.market_salary(value, exp)
    cap = g.undrafted_rookie_cap(p)
    if cap:
        worth = min(worth, cap)
    rooms = N.spending_room(payroll, 1, tid in g.mle_used, 0, exp, g.cap_holds(tid, but=p), g.bird(p, tid))
    if not cracks(p, roster, FA["mle_rotation"]):          # the mid-level waits for a real target
        rooms = [r for r in rooms if r[0] not in ("nontax", "taxpayer")]
    room_left = g.payroll_target(tid) - payroll         # how far the owner will go (direction + market size)
    price = floor_for(g, p, tid, market_for(g, p)[1])   # what he'd take from them
    room_left += max(0, worth - price) * FA["bargain_stretch"]   # a bargain bends the budget
    lo = N.minimum_for(exp)
    best = None
    for kind, cap, yrs in rooms:
        if kind == "twoWay":
            continue
        top = lo if kind == "minimum" else min(cap, room_left + (bird_stretch(g, tid) if kind == "bird" else 0))
        if top < lo:
            continue
        if best is None or top > best[1]:
            best = (kind, top, yrs)
    if best is None:
        return None
    kind, top, yrs = best
    return min(worth, top), kind, yrs


def contract_years(g, p, value):
    age = g.exact_age(p) or 30
    if value >= N.TALKS["legit"]:
        return N.preferred_years(age)
    return 1 if age >= 30 else 2


def ai_day(g):
    """End of the day: free agents pick AI teams. Returns short texts for the news."""
    if g.team is None and g.__dict__.get("national") is None:      # no save started yet
        return []
    news = []
    rng = random.Random(hash((g.today.toordinal(), 17)))
    ai = [t for t in g.teams if t != g.team]
    fas = [p for p in g.league.players if C.can_sign(p, g.teams)]      # G League players too (call-ups)
    if not fas:
        return []
    priced = sorted(((p, *market_for(g, p)) for p in fas), key=lambda x: -x[1])
    sheets = g.offer_sheets()
    pending = g.fa_pending()
    for pid in [pid for pid in pending if pid not in {p.id for p in fas}]:
        pending.pop(pid)                 # signed somewhere else, retired, gone
    for p, value, market in priced:
        mine = pending.get(p.id)
        due = mine is not None and g.today >= mine["due"]
        deciding = due or rng.random() <= decide_chance(value)
        if p.id in sheets or not (deciding or mine):
            continue
        rfa = g.rfa_team(p)            # restricted: his team can match any offer sheet
        ceiling = g.match_ceiling(p, rfa) if rfa else 0
        offers = []
        for tid in ai:
            o = team_offer(g, p, tid)
            if not o:
                continue
            if rfa and tid != rfa and o[0] < ceiling * RFA_REACH:
                continue                 # they'd just get matched: not worth tying up the money
            floor = floor_for(g, p, tid, market)
            pull = o[0] / floor * (FA["loyalty"] if g.bird_team(p) == tid else 1.0)
            offers.append((pull * (1 + rng.uniform(-FA["noise"], FA["noise"])), tid, floor, o))
        offers.sort(key=lambda x: -x[0])
        if mine:
            yours = g.pending_pull(p, mine) * (1 + rng.uniform(-FA["noise"], FA["noise"]))
            real = [o for o in offers if o[3][0] >= o[2] * FA["settle"]]
            if not deciding:
                g.agent_update(p, yours, real)
                continue
            if not real or yours >= real[0][0]:
                news += g.take_pending(p, mine)
                continue
            g.lost_pending(p, real[0][1])
        good = [o for o in offers if o[3][0] >= o[2]]
        if good:
            offers = good
        elif offers and offers[0][0] >= FA["settle"]:
            offers = offers[:1]          # the market's lower than he hoped: he settles for the best one
        else:
            continue
        _, tid, floor, (top, kind, yrs) = offers[0]
        second = max((o[3][0] for o in offers[1:]), default=0)
        salary = top if top < floor else max(floor, min(top, second))
        years = max(1, min(yrs, contract_years(g, p, value)))
        option = "player" if value >= FA["star_option"] and years >= 3 else "none"
        if kind == "minimum":
            salary = N.minimum_for(g.experience(p))
        if rfa and tid != rfa:           # an offer sheet: his team gets to match
            years = min(years, RFA_SHEET_YEARS)
            deal = dict(kind=kind, salary=salary, years=years, option=option)
            total = sum(N.contract_salaries(salary, years))
            text = f"{p.name} signed an offer sheet with {g.abbr(tid)} ({years} yr, {C.money(total, True)})"
            g.transactions.append((g.today, text))
            news.append(text)
            if rfa == g.team:            # yours: you decide (the calendar waits)
                sheets[p.id] = dict(tid=tid, orig=rfa, deal=deal, due=g.today + datetime.timedelta(days=2))
                continue
            sheets[p.id] = dict(tid=tid, orig=rfa, deal=deal, due=g.today)
            news.append(g.resolve_sheet(p, ceiling >= salary))
            continue
        talking = g.talks.get(p.id)
        if talking and not talking.done:
            talking.done = "gone"
            talking.gone_to = tid
            talking.thread.append(("agent", f"Heads up, he's going to {g.team_name(tid)}. Thanks for your interest."))
        if len(real_roster(g, tid)) >= FA["roster"] or g.roster_spots(tid) <= 0:
            cut = room_for(g, p, tid)            # full: waive the end-of-bench guy to make room
            g.release(cut)
            text = f"{g.abbr(tid)} waived {cut.name}"
            g.transactions.append((g.today, text))
            news.append(text)
        g.sign(p, dict(kind=kind, salary=salary, years=years, option=option), tid=tid)
        total = sum(N.contract_salaries(salary, years))
        text = f"{p.name} to {g.abbr(tid)} ({years} yr, {C.money(total, True)})"
        g.transactions.append((g.today, text))
        news.append(text)
    news += two_way_day(g, ai, rng)
    news += camp_day(g, ai, rng)
    return news


def camp_day(g, ai, rng):
    """Offseason: AI teams bring fringe guys to camp on Exhibit 10s (nobody would give them a real deal).
    Not on cut day itself: camp is over."""
    news = []
    if g.cut_day_today():
        return news
    for tid in ai:
        std, two = g.roster_counts(tid)
        if std + two >= FA["camp_roster"] or g.camp_spots(tid) <= 0 or rng.random() > FA["camp_chance"]:
            continue
        pool = [(g.player_value(p, tid), p) for p in g.league.players if C.can_sign(p, g.teams)
                and not p.info.get("retired") and g.rfa_team(p) in (0, tid) and p.id not in g.offer_sheets()
                and market_for(g, p)[1] <= N.minimum_for(g.experience(p)) * N.TWO_WAY_TAKES]
        if not pool:
            continue
        _, p = max(pool, key=lambda x: x[0])
        talking = g.talks.get(p.id)
        if talking and not talking.done:
            talking.done = "gone"
            talking.gone_to = tid
            talking.thread.append(("agent", f"He's going to camp with {g.team_name(tid)}. Thanks for your interest."))
        g.sign(p, dict(kind="exhibit10", salary=N.minimum_for(g.experience(p)), years=1, option="none"), tid=tid)
        text = f"{p.name} to {g.abbr(tid)} (Exhibit 10)"
        g.transactions.append((g.today, text))
        news.append(text)
    return news


def two_way_day(g, ai, rng):
    """AI teams fill open two-way spots with young guys who'd take one (nobody would give them a real deal)."""
    news = []
    for tid in ai:
        if g.roster_counts(tid)[1] >= 3 or rng.random() > FA["two_way_chance"]:
            continue
        pool = [p for p in g.league.players if C.can_sign(p, g.teams) and g.experience(p) <= N.TWO_WAY_MAX_EXP
                and g.rfa_team(p) in (0, tid) and p.id not in g.offer_sheets()]
        pool = [(g.player_value(p, tid), p) for p in pool
                if market_for(g, p)[1] <= N.minimum_for(g.experience(p)) * N.TWO_WAY_TAKES]
        if not pool:
            continue
        _, p = max(pool, key=lambda x: x[0])
        talking = g.talks.get(p.id)
        if talking and not talking.done:
            talking.done = "gone"
            talking.gone_to = tid
            talking.thread.append(("agent", f"He took a two-way with {g.team_name(tid)}. Thanks for your interest."))
        years = 2 if (g.exact_age(p) or 30) <= 22 else 1
        g.sign(p, dict(kind="twoWay", salary=N.TWO_WAY_SALARY, years=years, option="none"), tid=tid)
        text = f"{p.name} to {g.abbr(tid)} (two-way)"
        g.transactions.append((g.today, text))
        news.append(text)
    return news


def renounce_unwanted(g):
    """July 1: AI teams renounce the Bird rights of their free agents they don't want back
    (that frees up the cap hold)."""
    for p in g.league.players:
        tid = g.bird_team(p)
        if not tid or tid == g.team:
            continue
        _, market = market_for(g, p)
        o = team_offer(g, p, tid)
        if not o or o[0] < floor_for(g, p, tid, market) * FA["settle"]:
            g.renounce(p)
