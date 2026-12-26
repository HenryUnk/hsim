"""
Potential report: projects every player's career forward with the development model and reports how
good he's on track to become. Potential is hidden in the game; this is for you to look at.

How it works:
  1. Simulate a stretch of games (every team plays every other team a few times) to see each player's
     role: minutes and reps (threes, post touches, plays run, passes...) per game.
  2. Run that through a year of development: the regular season on those game reps, then the summer
     on his offseason focus.
  3. Repeat for each year (roles get re-simulated every year, so a young guy who gets better also gets
     more minutes), and keep each player's best overall: that's his projected peak.
No injuries in the projection, and his hidden genetic limits are rolled for this run, so it's a
typical career, not a promise. Usage: python potential.py [years] [out.csv]
"""

import csv
import datetime
import sys

import game_sim as sim
from development import Development

HERE = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
SEASON_DAYS = 260          # opening night to the end of the playoffs, roughly
ROUNDS = 3                 # times each team plays each other team per projected year (to read roles)


def age_on(p, day):
    try:
        b = datetime.date(int(p.info["birthYear"]), int(p.info["birthMonth"] or 1), int(p.info["birthDay"] or 1))
    except (KeyError, ValueError):
        return None
    return (day - b).days / 365.25


def read_roles(league, teams, rounds, seed):
    """Minutes and reps per game for everyone who plays."""
    gp, mins, reps = {}, {}, {}
    n = 0
    for r in range(rounds):
        for a in teams:
            for b in teams:
                if a >= b:
                    continue
                n += 1
                g = sim.Game(league, a, b, seed=seed * 100000 + n) if r % 2 else sim.Game(league, b, a, seed=seed * 100000 + n)
                res = g.play()
                for side in (res.home, res.away):
                    for pid, line in side.box.items():
                        if line.sec <= 0:
                            continue
                        gp[pid] = gp.get(pid, 0) + 1
                        mins[pid] = mins.get(pid, 0) + line.sec / 60
                        t = reps.setdefault(pid, {})
                        for k, v in line.reps.items():
                            t[k] = t.get(k, 0) + v
                        t["fta"] = t.get("fta", 0) + line.fta
    games = rounds * (len(teams) - 1)       # games each team played
    mpg = {pid: m / games for pid, m in mins.items()}
    per = {pid: {k: v / gp[pid] for k, v in t.items()} for pid, t in reps.items()}
    return mpg, per


def main(years=8, out=None, seed=7):
    data = HERE + "/data/"
    league = sim.League(data + "players.csv", data + "statImpact.csv", sim.staff_file(data))
    teams = sorted({p.team for p in league.players if p.team})
    players = [p for p in league.players if p.team in teams]
    for p in league.players:
        p.unsigned = p.team not in teams
        p.mentor_boost = 1.0
        p.injured = False      # no injuries in the projection (guys hurt today are assumed back)
    start = datetime.date(2026, 10, 20)
    hist = {p.id: [(age_on(p, start), p.overall)] for p in players}
    dev = Development(league.players, seed=seed)
    day = start
    for year in range(years):
        mpg, reps = read_roles(league, teams, ROUNDS, seed + year)
        for d in range(365):
            day += datetime.timedelta(days=1)
            off = d >= SEASON_DAYS
            dev.day(league.players, lambda p: age_on(p, day), lambda p: mpg.get(p.id, 0.0), None, None,
                    lambda p: reps.get(p.id), lambda p, off=off: off)
        league.refresh()
        for p in players:
            hist[p.id].append((age_on(p, day), p.overall))
        print(f"year {year + 1} done", file=sys.stderr)
    rows = []
    for p in players:
        h = hist[p.id]
        best = max(o for _, o in h)
        peak_i = next(i for i in range(len(h)) if h[i][1] >= best - 0.3)    # when he gets there (within 0.3 of his best)
        rows.append(dict(player=p.name, team=sim.TEAM_NAMES.get(p.team, p.team), age=round(h[0][0], 1),
                         overall=round(h[0][1], 1), potential=round(h[peak_i][1], 1),
                         peak_age=round(h[peak_i][0]), in_5_years=round(h[min(5, len(h) - 1)][1], 1),
                         work_ethic=round(sum(p.s(k) * w for k, w in dict(dedication=0.5, focus=0.25, passion=0.25).items()), 1)))
    rows.sort(key=lambda r: -r["potential"])
    if out:
        with open(out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    return rows, hist


if __name__ == "__main__":
    yrs = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    rows, _ = main(yrs, sys.argv[2] if len(sys.argv) > 2 else None)
    for r in rows[:40]:
        print(f"{r['player']:26} {r['team']:14} age {r['age']:4.1f}  now {r['overall']:5.1f}  potential {r['potential']:5.1f} (at {r['peak_age']})")
