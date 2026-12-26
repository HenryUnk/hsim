"""Jersey retirements. When a player retires, every team he played for scores his time there:
    jerseySeason (leagues tab) per season with the team, plus each award he won there (awards tab, jersey column),
    plus his honors from before the save (players tab, honors column).
The score is a chance on an S-curve (leagues tab: jerseyMid is a coin flip, jerseySpread how fast it climbs, under
jerseyFloor never), and the team rolls once. If it hits, it announces it, the number is off limits from then on, and
the ceremony comes later: next season for a lock, 1-2 seasons for a strong case, 2-6 for a borderline one.
The number is the one he wore most seasons there (each season's number is kept on his career rows as "num").

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *
import math
import awards as AW
import contracts as C
import league_rules as LR

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too

# old franchise names in careerStats / honors -> today's abbreviation
JERSEY_ALIASES = {"NOH": "NOP", "NOK": "NOP", "NJN": "BKN", "SEA": "OKC", "VAN": "MEM", "CHH": "CHA", "WSB": "WAS"}
JERSEY = dict(lock=0.9, strong=0.7, strong_wait=(1, 2), long_wait=(2, 6), day=(1, 15))   # ceremony: Jan 15


def parse_honors(text):
    """Players tab honors: "CLE #23 S11 MVP2 FMVP1 CHAMP1 ALLNBA10 ALLSTAR10; MIA #6 S4 ..." ->
    {abbr: (number or None, {awardID: count})}. S = seasons there before the save. ALLNBA counts as All-NBA (the
    ALLNBA1 row's points)."""
    out = {}
    for part in (text or "").split(";"):
        toks = part.split()
        if not toks:
            continue
        team = JERSEY_ALIASES.get(toks[0].upper(), toks[0].upper())
        num, got = None, {}
        for t in toks[1:]:
            if t.startswith("#"):
                num = t[1:]
                continue
            i = len(t.rstrip("0123456789"))
            key, n = t[:i].upper(), t[i:]
            key = "ALLNBA1" if key == "ALLNBA" else key
            got[key] = got.get(key, 0) + (int(n) if n else 1)
        out[team] = (num, got)
    return out


class JerseysMixin:
    def jersey_rules(self, lid):
        """(per season, mid, spread, floor) for a league from the leagues tab, None if it doesn't retire numbers."""
        row = LR.load()[0].get(lid, {})
        try:
            mid = float(row.get("jerseyMid") or "")
        except ValueError:
            return None
        num = lambda k, d: float(row.get(k) or d)
        return num("jerseySeason", 0.5), mid, num("jerseySpread", 2.0), num("jerseyFloor", 0.0)

    def jersey_points(self):
        """awardID -> (league, jersey points) from the awards tab."""
        cache = self.__dict__.get("_jersey_pts")
        if cache is None:
            cache = {}
            for lid in {sim.team_league(t) for t in sim.TEAMS} - {None}:
                for a in AW.load(league_id=lid):
                    cache[a["id"]] = (lid, a.get("jersey", 0.0))
            self._jersey_pts = cache
        return cache

    def jersey_chance(self, score, lid):
        r = self.jersey_rules(lid)
        if r is None or score < r[3]:
            return 0.0
        return 1 / (1 + math.exp(-(score - r[1]) / max(0.1, r[2])))

    def jersey_cases(self, p, career):
        """{team id: (score, number)} for every team he played for (this save's seasons and the sheet's)."""
        by_abbr = {abbr(t): t for t in sim.TEAMS}
        lg_of = lambda r: r.get("lg") or sim.top_league()
        seasons, sheet, nums, season_team, score = {}, {}, {}, {}, {}
        for r in career:
            try:
                before = int(str(r.get("season"))[:4]) < C.START_SEASON     # a sheet season (before the save)
            except ValueError:
                before = True
            teams = [JERSEY_ALIASES.get(x, x) for x in (r.get("team") or "").split("-") if x]
            tids = [by_abbr[x] for x in teams if x in by_abbr]
            for t in tids:
                seasons[t] = seasons.get(t, 0) + 1
                if before:
                    sheet[t] = sheet.get(t, 0) + 1
                if r.get("num"):
                    nums.setdefault(t, {})
                    nums[t][r["num"]] = nums[t].get(r["num"], 0) + 1
            if tids:
                season_team[(r.get("season"), lg_of(r))] = tids[-1]
                for aid in r.get("aw", []):          # awards from before the save, on the sheet's careerStats
                    v = self.jersey_points().get(aid, (None, 0.0))[1]
                    if v:
                        score[tids[-1]] = score.get(tids[-1], 0.0) + v
        pts = self.jersey_points()
        for season, aid, _ in getattr(p, "awards", []):
            lid, v = pts.get(aid, (None, 0.0))
            t = season_team.get((season, lid))
            if t is not None and v:
                score[t] = score.get(t, 0.0) + v
        past = {}
        for ab, (num, got) in parse_honors(p.info.get("honors")).items():
            t = by_abbr.get(ab)
            if t is None:
                continue
            past[t] = num
            if "S" in got:              # his seasons there before the save (honors S13), instead of the sheet's rows
                seasons[t] = seasons.get(t, 0) - sheet.get(t, 0) + got.pop("S")
            seasons.setdefault(t, 0)
            score[t] = score.get(t, 0.0) + sum(pts.get(k, (None, 0.0))[1] * n for k, n in got.items())
        out = {}
        for t, n in seasons.items():
            r = self.jersey_rules(sim.team_league(t))
            if r is None:
                continue
            s = score.get(t, 0.0) + r[0] * n
            worn = nums.get(t)
            num = (max(worn.items(), key=lambda kv: kv[1])[0] if worn else past.get(t)
                   or (p.number if p.team == t else None) or p.number or p.info.get("preferredNumber"))
            if num:
                out[t] = (s, str(num))
        return out

    def jersey_check(self, p, career):
        """He just retired: each of his teams rolls for retiring his number."""
        rng = random.Random(f"jersey-{p.id}-{self.today}")
        season = C.season_of(self.today)
        for t, (score, num) in self.jersey_cases(p, career).items():
            chance = self.jersey_chance(score, sim.team_league(t))
            if chance <= 0 or rng.random() >= chance or num in self.jersey_numbers(t):
                continue
            wait = 1 if chance >= JERSEY["lock"] else rng.randint(*JERSEY["strong_wait"]) if chance >= JERSEY["strong"] \
                else rng.randint(*JERSEY["long_wait"])
            m, d = JERSEY["day"]
            when = datetime.date(season + wait, m, d)
            self.__dict__.setdefault("jerseys", {}).setdefault(t, []).append(
                dict(num=num, name=p.name, pid=p.id, date=when.isoformat(), done=False))
            self.transactions.append((self.today, f"The {self.jersey_team(t)} will retire {p.name}'s #{num} "
                                                  f"({when.strftime('%b')} {when.day}, {when.year})", "jersey"))

    def jersey_team(self, tid):
        """"Cavaliers", "Bruins": the teams tab's teamName (the city alone can't tell the Lakers from the Clippers)."""
        return (sim.TEAMS.get(tid, {}).get("teamName") or "").strip() or self.team_name(tid)

    def jersey_numbers(self, tid):
        """Numbers this save has retired (or announced) for a team."""
        return {j["num"] for j in self.__dict__.get("jerseys", {}).get(tid, [])}

    def jersey_day(self):
        """Ceremony day: the number goes up in the rafters."""
        today = self.today.isoformat()
        for t, js in self.__dict__.get("jerseys", {}).items():
            for j in js:
                if not j["done"] and j["date"] <= today:
                    j["done"] = True
                    self.transactions.append((self.today, f"The {self.jersey_team(t)} retire {j['name']}'s "
                                                          f"#{j['num']}: it goes up in the rafters tonight", "jersey"))
