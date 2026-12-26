"""
Awards from the awards tab (data/awards.csv), one row per award:

  leagueID    which league hands it out
  awardID     short id (MVP, ALLNBA1, ROY)
  awardName   what it's called
  winners     how many players win it (1 for MVP, 5 for an All-NBA team)
  rules       who's eligible, ";" between rules: gp>=65  mpg>=20  rookie   (any stat below works with >= <= > <)
  score       how voters rank the eligible players, a formula of the stats below, e.g.
              pts + 0.9*reb + 1.4*ast + 45*win      (min(), max() and exp() can be used too)
  excludes    award ids whose winners can't win this one (All-NBA 2nd team excludes ALLNBA1)
  voterNoise  how unpredictable the vote is (0.04 = scores wobble about 4%)
  perConference  yes = `winners` from each conference (All-Stars: 12 East, 12 West)
  voteDate    when it's voted: blank = the day after the regular season; a date ("Feb 1") = that day of the season
              (on the stats so far); allStarGame = from the All-Star Game's box score (its MVP), see gm_allstar.py
  subject     player (blank) or coach: a coach award is voted on team lines (wins, losses, expected = opening
              night's expected wins, win) and goes to the team's head coach (Coach of the Year). result = not voted:
              a team result (CHAMP won the title, FINALIST made the finals, FINALFOUR made the Final Four) or a
              series MVP the game names itself (FMVP); the row is only there for its fame
  fame        fame a winner gains (gm_awards.add_fame: times his market and how much room he has to grow; team
              results also times his role on the team)

Stats (regular season, per game): pts reb ast stl blk tov mpg gp, minutes (season total), gs games
started, gpshare share of his team's games he played (0-1), bench share of his games off the bench (0-1, Sixth Man: bench>0.5), yrs seasons he'd played before
this one (a second-year player has 1), prev_pts prev_reb prev_ast prev_stl prev_blk prev_tov prev_mpg prev_fg
prev_gp his best season before this one (20+ games, by pts/reb/ast/stl/blk/tov/fg; all 0 if he doesn't have one;
Most Improved uses prev_gp>=20), ts fg tp ft (shooting, 0-1), win (his team's
win %, 0-1).
Clutch (season totals in the last 5 minutes of the 4th or OT, score within 5): cpts cast ctov creb cstl cblk,
cgp clutch games he played in, cwins closses his team's record in them, ctsa shooting possessions (FGA + 0.44 FTA),
cts true shooting in the clutch (0-1).
Defense: dfga shots he defended a game (primary defender), dfg their FG% (0-1), stops misses he forced above
league average a game (volume and quality together), rimfga / rimfg / rimstops the same at the rim, ond how many
points per 100 possessions better than league the defense is with him on the floor, tdef how many points per 100
his team's defense is better than league (negative = worse).
Sportsmanship: pf personal fouls a game, rteam / rdisc his teamWork / playDiscipline in league standard
deviations (0 = average). (The engine has no technical fouls yet.)
Ratings (overall and the rest) aren't available otherwise: awards go on what players did, not on ratings.
Team record can be added on (+ 45*win) or multiplied in ((stats) * (0.3 + win): the better the team, the more
his numbers count).
"""

import ast
import csv
import math
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
PREV = ["gp", "mpg", "pts", "reb", "ast", "stl", "blk", "tov", "fg"]
STATS = {"pts", "reb", "ast", "stl", "blk", "tov", "mpg", "gp", "minutes", "gs", "gpshare", "bench", "yrs",
         *("prev_" + k for k in PREV), "ts", "fg", "tp", "ft", "win",
         "dfga", "dfg", "stops", "rimfga", "rimfg", "rimstops", "ond", "tdef",
         "wins", "expected", "losses",
         "cpts", "cast", "ctov", "creb", "cstl", "cblk", "cgp", "cwins", "closses", "ctsa", "cts",
         "quick", "rdef", "rclutch",         # coach awards (subject coach): his team's season
         "pf", "rteam", "rdisc",             # fouls a game; teamWork and playDiscipline (Sportsmanship)
         "rlead", "prev_wins"}               # leadership (Teammate of the Year); last season's wins (Executive)
_OK = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.USub, ast.UAdd,
       ast.Constant, ast.Name, ast.Load, ast.Call)
FUNCS = {"min": min, "max": max, "exp": math.exp}     # min(1, minutes/1600) caps a part of the score


def load(folder=None, league_id=None):
    path = os.path.join(folder or os.path.join(HERE, "data"), "awards.csv")
    if not os.path.exists(path):
        return []
    if league_id is None:               # the top league's awards
        import league_rules
        league_id = league_rules.top_league()
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if not (r.get("awardID") or "").strip():
                continue
            if str(r.get("leagueID") or "").strip() not in ("", str(league_id)):
                continue
            out.append(dict(id=r["awardID"].strip(), name=(r.get("awardName") or r["awardID"]).strip(),
                            winners=int(float(r.get("winners") or 1)), rules=rules(r.get("rules")),
                            score=formula(r.get("score") or "pts"),
                            excludes=[x.strip() for x in (r.get("excludes") or "").split(";") if x.strip()],
                            noise=float(r.get("voterNoise") or 0),
                            by_conf=(r.get("perConference") or "").strip().lower() in ("yes", "y", "true", "1"),
                            when=(r.get("voteDate") or "").strip(),
                            subject=(r.get("subject") or "player").strip().lower() or "player",
                            fame=_num(r.get("fame")), jersey=_num(r.get("jersey"))))
    return out


def _num(v):
    try:
        return float(str(v or "").strip() or 0)
    except ValueError:
        return 0.0


def formula(text):
    """A score formula -> compiled code (only stats, numbers and + - * / ** allowed)."""
    tree = ast.parse(text.strip(), mode="eval")
    calls = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    for node in ast.walk(tree):
        if not isinstance(node, _OK):
            raise ValueError(f"awards: can't use {type(node).__name__} in a score: {text}")
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id in FUNCS and not node.keywords):
            raise ValueError(f"awards: only min() and max() can be used in a score: {text}")
        if isinstance(node, ast.Name) and id(node) in calls:
            continue
        if isinstance(node, ast.Name) and node.id not in STATS:
            raise ValueError(f"awards: unknown stat '{node.id}' in: {text}")
    return compile(tree, "<award score>", "eval")


def rules(text):
    """'gp>=65; rookie' -> [("gp", ">=", 65.0), ("rookie",)]"""
    out = []
    for part in (text or "").split(";"):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\w+)\s*(>=|<=|>|<|=)\s*([\d.]+)", part)
        if m:
            out.append((m.group(1), m.group(2), float(m.group(3))))
        else:
            out.append((part,))
    return out


def eligible(line, award_rules):
    for r in award_rules:
        if len(r) == 1:
            if r[0] == "rookie" and not line.get("rookie"):
                return False
            continue
        v = line.get(r[0], 0)
        op, x = r[1], r[2]
        if not (v >= x if op == ">=" else v <= x if op == "<=" else v > x if op == ">" else v < x if op == "<" else v == x):
            return False
    return True


def score(line, award):
    return eval(award["score"], {"__builtins__": {}, **FUNCS}, {k: line.get(k, 0.0) for k in STATS})


def vote(awards, lines, rng):
    """lines: player id -> stat line (see STATS, plus rookie). Returns {award id: [(player id, score), ...]} in
    the order the awards are listed (so an award can exclude the ones above it)."""
    results = {}
    for a in awards:
        taken = {pid for aid in a["excludes"] for pid, _ in results.get(aid, [])}
        pool = []
        for pid, line in lines.items():
            if pid in taken or not eligible(line, a["rules"]):
                continue
            s = score(line, a)
            pool.append((s * (1 + rng.gauss(0, a["noise"])), pid, s))
        pool.sort(reverse=True)
        if a.get("by_conf"):           # `winners` from each conference (lines carry "conf")
            got, count = [], {}
            for _, pid, s in pool:
                c = lines[pid].get("conf")
                if count.get(c, 0) < a["winners"]:
                    count[c] = count.get(c, 0) + 1
                    got.append((pid, s))
            results[a["id"]] = got
        else:
            results[a["id"]] = [(pid, s) for _, pid, s in pool[:a["winners"]]]
    return results
