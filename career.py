"""
Career stats: one text cell per player on the players tab (careerStats), one entry per season, ";" between seasons:

  2014-15 CLE gp69 mp36.1 p25.3 r6.0 a7.4 s1.6 b0.7 to3.9 fg48.8 3p35.4 ft71.0; 2015-16 CLE gp76 ...

season, team, then labeled per-game numbers (any can be left out): gp games, mp minutes, p points, r rebounds,
a assists, s steals, b blocks, to turnovers, fg / 3p / ft percentages, and (seasons simmed in the game) fgm fga,
tpm tpa (threes), ftm fta made and attempted, or / dr offensive and defensive rebounds, pf fouls. A player traded mid-season gets one entry
per league, his teams in it together ("DAL-BOS"); a player called up and down has one for the NBA and one for the
G League ("lg2" marks a league other than the top one). Seasons simmed in the game are added in the same format.
Two hidden extras (both optional): "#23" the jersey number he wore that season with that team, and
"awMVP,ALLNBA1,ALLSTAR" his awards that season (awards tab ids), for seasons before the save:
  2015-16 CLE #23 awFMVP,CHAMP,ALLNBA1,ALLSTAR gp76 mp35.6 ...
"""

KEYS = ["gp", "gs", "mp", "p", "r", "a", "s", "b", "to", "fg", "3p", "ft",
        "fgm", "fga", "tpm", "tpa", "ftm", "fta", "or", "dr", "pf"]      # per game: makes, attempts, boards, fouls
COUNTS = {"gp", "gs"}       # whole numbers (games), not per game
NEW_KEYS = {"gs", "fgm", "fga", "tpm", "tpa", "ftm", "fta", "or", "dr", "pf"}     # not on the sheet's old seasons
_ORDER = sorted(KEYS + ["lg"], key=len, reverse=True)   # lg: league id (left out = the top league)      # match "3p" and "gp" before "p"


def parse(text):
    """'2014-15 CLE gp69 mp36.1 ...; ...' -> [{season, team, gp, mp, ...}]"""
    out = []
    for part in (text or "").split(";"):
        bits = part.split()
        if len(bits) < 2:
            continue
        row = dict(season=bits[0], team=bits[1])
        for b in bits[2:]:
            if b.startswith("#"):
                row["num"] = b[1:]
                continue
            if b.startswith("aw") and not b[2:3].isdigit():
                row["aw"] = [x for x in b[2:].split(",") if x]
                continue
            key = next((k for k in _ORDER if b.startswith(k)), None)
            if key:
                try:
                    row[key] = float(b[len(key):])
                except ValueError:
                    pass
        out.append(row)
    return out


def fmt(rows):
    """The other way: [{...}] -> the text format (for saving)."""
    out = []
    for r in rows:
        stats = " ".join(f"{k}{r[k]:.0f}" if k in COUNTS else f"{k}{r[k]:.1f}" for k in KEYS if r.get(k) is not None)
        if r.get("aw"):
            stats = "aw" + ",".join(r["aw"]) + " " + stats
        if r.get("num"):
            stats = f"#{r['num']} " + stats
        if r.get("lg"):
            stats = f"lg{int(r['lg'])} " + stats
        out.append(f"{r['season']} {r['team']} {stats}".strip())
    return "; ".join(out)


def season_label(year):
    return f"{year}-{str(year + 1)[2:]}"


def from_totals(season, team, t):
    """A season row from game totals (gp, sec, pts, fg, fga, ...)."""
    gp = t["gp"]
    if not gp:
        return None
    pct = lambda m, a: round(100 * m / a, 1) if a else None
    per = lambda k: round(t[k] / gp, 1)
    out = dict(season=season, team=team, gp=gp, gs=t.get("gs"), mp=round(t["sec"] / 60 / gp, 1), p=per("pts"),
               r=round((t["orb"] + t["drb"]) / gp, 1), a=per("ast"), s=per("stl"), b=per("blk"), to=per("tov"),
               fg=pct(t["fg"], t["fga"]), **{"3p": pct(t["tp"], t["tpa"]), "ft": pct(t["ft"], t["fta"])},
               fgm=per("fg"), fga=per("fga"), tpm=per("tp"), tpa=per("tpa"), ftm=per("ft"), fta=per("fta"),
               dr=per("drb"), pf=per("pf") if "pf" in t else None)
    out["or"] = per("orb")
    return out


def ts_pct(r):
    """True shooting %: points per shot, free throws counted (needs his attempts; the sheet's old seasons don't have them)."""
    if r.get("fga") is None or r.get("fta") is None or r.get("p") is None:
        return None
    shots = 2 * (r["fga"] + 0.44 * r["fta"])
    return round(100 * r["p"] / shots, 1) if shots else None


def efg_pct(r):
    """Effective FG %: a three counts 1.5 makes."""
    if r.get("fgm") is None or r.get("tpm") is None or not r.get("fga"):
        return None
    return round(100 * (r["fgm"] + 0.5 * r["tpm"]) / r["fga"], 1)


def career_line(rows):
    """Career averages (weighted by games; shooting percentages too, the closest we can get without makes)."""
    games = sum(r.get("gp", 0) for r in rows)
    if not games:
        return None
    out = dict(season="Career", team="", gp=games)
    for k in KEYS[1:]:
        have = [r for r in rows if r.get(k) is not None and r.get("gp")]
        if k in NEW_KEYS and len(have) < len([r for r in rows if r.get("gp")]):
            out[k] = None      # makes / attempts only exist for simmed seasons: a career number from part of it lies
            continue
        if k == "gs":               # games started add up
            out[k] = sum(r[k] for r in have)
            continue
        g = sum(r["gp"] for r in have)
        out[k] = round(sum(r[k] * r["gp"] for r in have) / g, 1) if g else None
    return out
