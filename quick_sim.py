"""Quick box score sim: a full box score in about a millisecond, for leagues the user isn't in.

The full engine (game_sim.Game) plays every possession. Here each team has a profile, measured by playing its
current roster through the full engine a few games (Profile): every player's rates per second on the floor for
every box score number and every development rep, how many minutes he gets, and what the team scores and allows.
A quick game then:
  1. hands out minutes: each available player's usual minutes, scaled so the team plays 48 x 5 (injured or resting
     players' minutes go to the others, nobody past 44),
  2. sets each team's level for the night: its profile, how much the other team usually allows (its defense), home
     court, and a night-to-night swing (QUICK["night_sd"]),
  3. draws every player's line from his rates for his minutes: shot attempts and makes (threes, twos, free throws
     at his own percentages), rebounds, assists, steals, blocks, turnovers, fouls, defense numbers, reps,
  4. clutch: close games have a crunch time; the closers get clutch numbers at their clutch rates,
  5. injuries: the full engine's risk per second on the floor (game_sim.INJURY), for each player's minutes.
Ties get an overtime: the side that wins it gets a few more points.

The result looks like a full engine result where the rest of the game reads it (home/away sides with id, score, box,
hurt, roster), so standings, stats, awards and development work the same either way. No play-by-play.

QUICK below is tuned against the full engine (see quick_check in gm_gleague): same scoring, spread of scores and
margins, home court, and player lines."""

import math
import random

import game_sim as sim

QUICK = dict(
    profile_games=20,        # full engine games played to measure a team's profile
    night_sd=0.015,          # a team's night-to-night swing (shooting, pace): sd as a share of its scoring
    make_scale=0.985,        # all makes: tunes the quick sim's scoring to the full engine's
    make_shrink=0.6,         # makes: how much of pure coin-flip luck shows (see _makes)
    pace_sd=0.035,           # the game's pace (both teams): sd as a share of their shots
    home=0.012,              # home court: the home team's scoring up this much, the visitors' down as much
    max_min=44.0,            # nobody plays more than this
    room_at=36.0,            # missing players' minutes go to whoever's furthest under this (the bench first)
    default_min=6.0,         # minutes a player the profile hasn't seen gets (a new signing): he sorts it out later
    fga_sd=0.4,              # a team's shot total: sd as a share of what a coin-flip count would swing
    clutch_close=5,          # a final margin this close always had a crunch time...
    clutch_fade=4.0,         # ...wider ones sometimes did (exp(-(margin - close) / fade))
    clutch_players=7,        # who's on the floor in crunch time: the top of the rotation
    def_weight=1.0,          # how much of a team's points allowed (measured in only a few games) counts as its defense
    tired=1.3,               # injury risk: an average night's tiredness (the engine's tired factor)
)
GAME_SEC = 48 * 60
# per-second rates for a player the profile never saw play (a deep bench guy, a new signing): a quiet bench line
UNSEEN = dict(fga=0.30 / 60, fta=0.08 / 60, orb=0.04 / 60, drb=0.12 / 60, ast=0.06 / 60, stl=0.02 / 60, blk=0.015 / 60,
              tov=0.04 / 60, pf=0.06 / 60, dfga=0.15 / 60, rfga=0.05 / 60, afga=0.10 / 60, astd=0.08 / 60, pbm=0.005 / 60)
COUNT = ["orb", "drb", "ast", "stl", "blk", "tov", "pf", "dfga", "rfga", "afga", "astd", "pbm"]


class Profile:
    """A team's rates, measured from full engine games: per player per second, and the team's scoring."""

    def __init__(self, tid, key):
        self.tid, self.key = tid, key
        self.sec, self.games, self.tot, self.reps, self.cgames = {}, {}, {}, {}, {}
        self.pf = self.pa = 0
        self.n = 0

    def add(self, side, other):
        self.n += 1
        self.pf += side.score
        self.pa += other.score
        for pid, b in side.box.items():
            if b.sec <= 0:
                continue
            self.sec[pid] = self.sec.get(pid, 0.0) + b.sec
            self.games[pid] = self.games.get(pid, 0) + 1
            t = self.tot.setdefault(pid, {})
            for f in sim.Line.FIELDS:
                t[f] = t.get(f, 0) + getattr(b, f)
            r = self.reps.setdefault(pid, {})
            for k, v in b.reps.items():
                r[k] = r.get(k, 0) + v
            if b.cgame:
                self.cgames[pid] = self.cgames.get(pid, 0) + 1

    def swap(self, old, new):
        """A roster move: the new player takes over the departed one's line in the profile (his minutes and rates),
        so a club doesn't need a whole new profile every time a player comes or goes."""
        for d in (self.sec, self.games, self.tot, self.reps, self.cgames):
            if old in d:
                d[new] = d.pop(old)

    def team_rate(self, f):
        """The team's total of `f` a game (everyone together)."""
        if "_team" not in self.__dict__:
            self._team = {}
        if f not in self._team:
            self._team[f] = sum(t.get(f, 0) for t in self.tot.values()) / max(1, self.n)
        return self._team[f]

    def minutes(self, pid):
        """His usual minutes a game (by the profile's games, so a guy who sat some nights averages less)."""
        if pid not in self.sec:
            return None
        return self.sec[pid] / 60 / max(1, self.n)

    def rate(self, pid, f):
        s = self.sec.get(pid)
        return self.tot[pid].get(f, 0) / s if s else UNSEEN.get(f, 0.0)

    def pct(self, pid, made, att, default):
        t = self.tot.get(pid, {})
        # a few attempts don't say much: lean toward the default until there are some
        return (t.get(made, 0) + 4 * default) / (t.get(att, 0) + 4)


def _poisson(rng, lam):
    if lam <= 0:
        return 0
    if lam > 30:
        return max(0, int(round(rng.gauss(lam, math.sqrt(lam)))))
    L, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= L:
            return k
        k += 1


def _binom(rng, n, p):
    p = min(0.99, max(0.0, p))
    if n > 40:
        return max(0, min(n, int(round(rng.gauss(n * p, math.sqrt(n * p * (1 - p)))))))
    return sum(rng.random() < p for _ in range(n))


def _makes(rng, n, p):
    """Makes on n shots: a coin flip per shot, pulled a bit toward the expected number (in a real game a missed shot
    often comes back as an offensive rebound and another try, so a team's night swings less than pure luck)."""
    k = _binom(rng, n, p)
    e = n * min(0.99, max(0.0, p))
    return max(0, min(n, int(round(e + (k - e) * QUICK["make_shrink"]))))


class QSide:
    def __init__(self, tid, roster, coach=None):
        self.id = tid
        self.coach = coach or sim.Coach({"teamID": tid})
        self.starters = []
        self.name = sim.TEAM_NAMES.get(tid, f"Team {tid}")
        self.roster = roster
        self.box = {p.id: sim.Line() for p in roster}
        self.hurt = {}
        self.score = 0
        self.fbp = 0
        self.out, self.rested, self.inactive = [], [], []


class QResult:
    quick = True

    def __init__(self, home, away):
        self.home, self.away = home, away
        self.log = []
        self.quarter = 4
        self.periods = 4


def minutes_for(profile, players, total=240.0):
    """{player id: seconds}: usual minutes, and when someone's missing (hurt, resting) his minutes go mostly to the
    guys with room to play more (the bench), like a coach would hand them out. Nobody past QUICK max_min."""
    want = {}
    for p in players:
        m = profile.minutes(p.id)
        want[p.id] = m if m is not None else QUICK["default_min"]
    for _ in range(8):
        need = total - sum(want.values())
        if abs(need) < 0.01:
            break
        if need > 0:        # a guy the profile never saw play gets a smaller share (he's at the end of the bench)
            room = {pid: max(0.0, QUICK["room_at"] - m) * (1.0 if profile.minutes(pid) else 0.25)
                    for pid, m in want.items()}
        else:
            room = {pid: m for pid, m in want.items()}
        rs = sum(room.values()) or 1.0
        for pid in want:
            want[pid] = min(QUICK["max_min"], max(0.0, want[pid] + need * room[pid] / rs))
    return {pid: m * 60 for pid, m in want.items()}


def side_line(rng, prof, p, sec, level, opp_level, fga=None, expect=None):
    """One player's box score for `sec` seconds: his rates, his team's level tonight (volume) and the other
    team's defense (makes)."""
    b = sim.Line()
    b.sec = sec
    pid = p.id
    t = prof.tot.get(pid, {})
    vol = level
    fga = fga if fga is not None else _poisson(rng, prof.rate(pid, "fga") * sec * vol)
    three_share = t.get("tpa", 0) / t["fga"] if t.get("fga") else 0.30
    tpa = _binom(rng, fga, three_share)
    tp = _makes(rng, tpa, prof.pct(pid, "tp", "tpa", 0.34) * opp_level)
    two_pct = (t.get("fg", 0) - t.get("tp", 0) + 4 * 0.52) / (t.get("fga", 0) - t.get("tpa", 0) + 4)
    two_m = _makes(rng, fga - tpa, two_pct * opp_level)
    fta = _poisson(rng, expect["fta"] if expect else prof.rate(pid, "fta") * sec * vol)
    ft = _makes(rng, fta, prof.pct(pid, "ft", "fta", 0.76))
    b.fga, b.tpa, b.tp, b.fg, b.fta, b.ft = fga, tpa, tp, tp + two_m, fta, ft
    b.pts = 2 * b.fg + b.tp + b.ft
    for f in COUNT:
        setattr(b, f, _poisson(rng, expect[f] if expect else prof.rate(pid, f) * sec * (vol if f in ("ast", "astd") else 1.0)))
    b.dfg = _binom(rng, b.dfga, prof.pct(pid, "dfg", "dfga", 0.46))
    b.rfg = _binom(rng, b.rfga, prof.pct(pid, "rfg", "rfga", 0.62))
    b.afg = _binom(rng, b.afga, prof.pct(pid, "afg", "afga", 0.38))
    b.astd = min(b.astd, b.fg)
    b.pbm = min(b.pbm, b.fg - b.tp)
    for k, v in prof.reps.get(pid, {}).items():
        n = _poisson(rng, v / prof.sec[pid] * sec)
        if n:
            b.reps[k] = n
    return b


def play(league, home_id, away_id, profiles, rng=None, rest=(), lg_pts=None):
    """A quick game. profiles: {team id: Profile}. lg_pts: the league's average points a game (for defense)."""
    rng = rng or random.Random()
    import league_rules
    fmt = league_rules.game_format(sim.team_league(home_id))      # college: 40 minutes, so 200 to hand out
    game_sec = fmt["minutes"] * 60.0
    sides = []
    for tid in (home_id, away_id):
        avail = [p for p in league.team(tid) if not p.injured and p.id not in rest]
        if len(avail) < sim.ROSTER["min_dressed"]:       # not enough healthy: the least hurt play (like the engine)
            hurt = sorted((p for p in league.team(tid) if p.injured), key=lambda p: getattr(p, "injury", ""))
            avail += hurt[:sim.ROSTER["min_dressed"] - len(avail)]
        sides.append(QSide(tid, avail, league.coaches.get(tid)))
    home, away = sides
    ph, pa = profiles[home_id], profiles[away_id]
    lg = lg_pts or ((ph.pf + pa.pf) / max(1, ph.n + pa.n))

    def allows(prof):          # how much this team gives up, against the league (1 = average)
        raw = (prof.pa / max(1, prof.n)) / lg if prof.n else 1.0
        return max(0.85, min(1.15, 1 + QUICK["def_weight"] * (raw - 1)))

    level = {}
    pace = rng.gauss(1.0, QUICK["pace_sd"])
    for side, prof, other, sign in ((home, ph, pa, 1), (away, pa, ph, -1)):
        night = rng.gauss(1.0, QUICK["night_sd"]) * pace
        level[side.id] = (night * (1 + sign * QUICK["home"]), math.sqrt(allows(other)))
    for side, prof in ((home, ph), (away, pa)):
        secs = minutes_for(prof, side.roster, total=5 * fmt["minutes"])
        vol, opp_def = level[side.id]
        vol *= math.sqrt(allows(pa if side is home else ph))
        order = sorted(side.roster, key=lambda p: -secs.get(p.id, 0))
        # the team's shots tonight: about what its players usually take in these minutes (possessions don't swing
        # much), shared out by who usually shoots
        # team totals stay what the team usually does (possessions, rebounds, assists don't vanish when a star
        # sits: somebody else takes those shots), shared out by who's playing and how much they usually do
        expect = {p.id: {} for p in order}
        for f in ["fga", "fta"] + COUNT:
            w = {p.id: prof.rate(p.id, f) * secs.get(p.id, 0.0) for p in order}
            ws = sum(w.values())
            team = prof.team_rate(f) * (vol if f in ("fga", "fta", "ast", "astd") else 1.0)
            for pid in w:
                expect[pid][f] = team * w[pid] / ws if ws else 0.0
        exp = {pid: e["fga"] for pid, e in expect.items()}
        total = sum(exp.values())
        team_fga = max(0, int(round(rng.gauss(total, math.sqrt(total) * QUICK["fga_sd"]))))
        shots = dict.fromkeys(exp, 0)
        ids, wts = list(exp), [max(1e-9, v) for v in exp.values()]
        for pid in rng.choices(ids, weights=wts, k=team_fga) if ids else []:
            shots[pid] += 1
        for i, p in enumerate(order):
            sec = secs.get(p.id, 0.0)
            if sec <= 0:
                continue
            b = side_line(rng, prof, p, sec, vol, opp_def, fga=shots.get(p.id), expect=expect.get(p.id))
            b.gs = 1 if i < 5 else 0
            side.box[p.id] = b
        side.score = sum(b.pts for b in side.box.values())
    while home.score == away.score:          # overtime: somebody wins it
        p_home = 0.5 + 0.02 * (ph.pf - ph.pa - pa.pf + pa.pa) / max(1, ph.n)
        win = home if rng.random() < max(0.2, min(0.8, p_home)) else away
        top = max(win.roster, key=lambda p: win.box[p.id].pts)
        b = win.box[top.id]
        b.fga += 1
        b.fg += 1
        b.pts += 2
        win.score += 2
    margin = home.score - away.score
    for side, other in ((home, away), (away, home)):
        m = side.score - other.score
        poss = sum(b.fga + 0.44 * b.fta + b.tov - b.orb for b in side.box.values())
        for b in side.box.values():
            share = b.sec / game_sec
            b.pm = int(round(m * share + rng.gauss(0, 2.0) * share))
            b.dposs = int(round(poss * share))
            b.dpts = int(round(other.score * share))
    # crunch time
    close = abs(margin) <= QUICK["clutch_close"] or rng.random() < math.exp(-(abs(margin) - QUICK["clutch_close"]) / QUICK["clutch_fade"])
    if close:
        for side, prof in ((home, ph), (away, pa)):
            won = int(side.score > (away.score if side is home else home.score))
            closers = sorted(side.roster, key=lambda p: -side.box[p.id].sec)[:QUICK["clutch_players"]]
            for p in closers:
                b = side.box[p.id]
                if b.sec <= 0:
                    continue
                b.cgame, b.cwin = 1, won
                cg = max(1, prof.cgames.get(p.id, 0))
                t = prof.tot.get(p.id, {})
                for f in ("cfga", "cfta", "cast", "ctov", "cstl", "cblk", "creb", "ctpa"):
                    setattr(b, f, _poisson(rng, t.get(f, 0) / cg))
                b.ctpa = min(b.ctpa, b.cfga)
                b.ctp = _binom(rng, b.ctpa, prof.pct(p.id, "ctp", "ctpa", 0.34))
                b.cfg = b.ctp + _binom(rng, b.cfga - b.ctpa, prof.pct(p.id, "cfg", "cfga", 0.48))
                b.cft = _binom(rng, b.cfta, prof.pct(p.id, "cft", "cfta", 0.78))
                b.cpts = 2 * b.cfg + b.ctp + b.cft
    # injuries: the engine's risk per second on the floor
    I = sim.INJURY
    for side in (home, away):
        med = league.medical_mults(side.id) if hasattr(league, "medical_mults") else (1.0, 1.0, 1.0)
        for p in side.roster:
            sec = side.box[p.id].sec
            if sec <= 0:
                continue
            risk = I["rate"] * sec * math.exp((75 - p.s("injuryResistance")) / I["resist_scale"]) * QUICK["tired"]
            risk *= 1 + I["worn"] * (100 - getattr(p, "condition", 100.0)) / 100
            risk *= getattr(p, "reinjury", 1.0) * sim.SEASON_LOAD
            risk *= med[0]                   # the medical staff (game_sim.MEDICAL)
            if rng.random() < risk:
                tier = sim.pick(rng, sim.INJURY_DAYS, [w for w, _, _ in sim.INJURY_DAYS])
                days = rng.uniform(tier[1], tier[2]) * math.exp((75 - p.s("injuryResistance")) / I["severity_scale"]) * med[1]
                side.hurt[p.id] = max(1, round(days))
    for side in (home, away):        # the box score's starters
        side.starters = [p for p in side.roster if side.box[p.id].gs]
    res = QResult(home, away)
    res.periods = fmt["periods"]
    return res


def build_profiles(league, teams, games=None, rng=None, have=None, keys=None):
    """Profiles for `teams` (any not already in `have` with the same roster key): their rosters played through the
    full engine against each other, everyone healthy (a profile is the team at full strength; a quick game hands an
    injured player's minutes to the others)."""
    rng = rng or random.Random()
    games = games or QUICK["profile_games"]
    have = dict(have or {})
    need = [t for t in teams if not (t in have and keys and have[t].key == keys.get(t))]
    if not need:
        return have
    hurt = [p for t in teams for p in league.team(t) if p.injured]
    for p in hurt:
        p.injured = False
    try:
        new = {t: Profile(t, (keys or {}).get(t)) for t in need}
        pool = list(teams)
        for t in need:
            while new[t].n < games:
                opp = rng.choice([o for o in pool if o != t])
                home, away = (t, opp) if new[t].n % 2 == 0 else (opp, t)
                res = sim.Game(league, home, away, seed=rng.random()).play()
                for side, other in ((res.home, res.away), (res.away, res.home)):
                    if side.id in new and new[side.id].n < games:
                        new[side.id].add(side, other)
        have.update(new)
    finally:
        for p in hurt:
            p.injured = True
    return have
