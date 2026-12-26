"""Career stats: real seasons from the sheet (careerStats) plus every season simmed in the game, shown on the
player page's Career view. Regular season only for now (playoff games are still kept in past seasons).

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *
import career as CA

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too


class CareerMixin:
    def career_of(self, p):
        """His past seasons: the sheet's (careerStats) plus the ones simmed since."""
        if not hasattr(p, "career"):
            p.career = CA.parse(p.info.get("careerStats", ""))
        return p.career

    def schedule_season(self, schedule):
        """Which season a schedule is (the year it starts in)."""
        key = (id(schedule), len(schedule), schedule[0]["date"] if schedule else None)
        hit = self.__dict__.get("_sched_season")
        if hit and hit[0] == key:
            return hit[1]
        first = min((g["date"] for g in schedule), default=self.today)
        self._sched_season = (key, first.year if first.month >= 7 else first.year - 1)
        return first.year if first.month >= 7 else first.year - 1

    def season_rows(self, schedule, league=None):
        """player id -> [his season row] from a schedule's regular season games: one row per league, every team he
        played for in it together, in the order he joined them ("DAL-BOS"). league: whose games these are (default
        the top league; other leagues' rows are tagged with it), so NBA and G League games stay on separate rows."""
        label = CA.season_label(self.schedule_season(schedule))
        totals, teams = {}, {}
        for g in sorted((g for g in schedule if g.get("result") and not g.get("playoff")
                         and g.get("comp") != "playoff"), key=lambda g: g["date"]):
            res = g["result"]
            for side in (res.home, res.away):
                for pid, b in side.box.items():
                    t = totals.setdefault(pid, dict.fromkeys(
                        ["gp", "sec", "pts", "fg", "fga", "tp", "tpa", "ft", "fta", "orb", "drb", "ast", "stl", "blk", "tov", "pf", "gs"], 0))
                    if b.sec > 0:
                        t["gp"] += 1
                        tl = teams.setdefault(pid, [])
                        if side.id not in tl:
                            tl.append(side.id)
                    for k in t:
                        if k != "gp":
                            t[k] += getattr(b, k, 0) or 0
        lid = league or sim.top_league()
        out = {}
        for pid, t in totals.items():
            row = CA.from_totals(label, "-".join(abbr(x) for x in teams.get(pid, [])), t)
            if row:
                if lid != sim.top_league():
                    row["lg"] = lid
                out[pid] = [row]
        return out

    def all_season_rows(self):
        """This season so far, every league: player id -> [rows]."""
        out = {pid: list(r) for pid, r in self.season_rows(self.schedule).items()}
        for lid, st in (self.__dict__.get("other") or {}).items():
            if st and st.get("games"):
                for pid, r in self.season_rows(st["games"], lid).items():
                    out.setdefault(pid, []).extend(r)
        return out

    def archive_season(self, schedule, league=None):
        """A league's season is over: add it to everyone's career."""
        rows = self.season_rows(schedule, league)
        for p in self.league.players:
            if p.id in rows:
                for r in rows[p.id]:
                    if p.number:
                        r["num"] = str(p.number)      # hidden: the jersey he wore that season (jersey retirements)
                self.career_of(p).extend(rows[p.id])

    def draw_career(self, s, p, box):
        pygame.draw.rect(s, CARD, box, border_radius=12)
        rows = list(self.career_of(p))
        now = self.all_season_rows().get(p.id, [])             # this season so far (every league)
        # basketball-reference's per game table: shooting made / attempted / %, then the rest (old seasons from the
        # sheet only have the percentages: "-" for the rest)
        # makes, TS%, ORB / DRB and fouls are still tracked (career.py), just not shown: add a column + key back here
        cols = [("SEASON", 130), ("TEAM", 80), ("GP", 56), ("GS", 56), ("MIN", 66), ("PTS", 66), ("FGA", 66), ("FG%", 70),
                ("3PA", 66), ("3P%", 70), ("FTA", 66), ("FT%", 70), ("TRB", 66), ("AST", 66), ("STL", 66), ("BLK", 66),
                ("TOV", 66), ("AWARDS", 230)]
        keys = [None, None, "gp", "gs", "mp", "p", "fga", "fg", "tpa", "3p", "fta", "ft", "r", "a", "s", "b", "to", "aw"]
        x0, y = box.x + 24, box.y + 12
        cx = x0
        for label, w in cols:
            text(s, label, cx, y, 13, SOFT, bold=True)
            cx += w
        y += 24
        shown = rows + [dict(r, season=r["season"] + " (now)") for r in now]
        top = sim.top_league()
        by_league = {}           # career line per league (NBA and G League games don't mix)
        for r in rows + now:
            by_league.setdefault(r.get("lg") or top, []).append(r)
        totals = [(lid, CA.career_line(rs)) for lid, rs in sorted(by_league.items(), key=lambda kv: kv[0] != top)]
        totals = [(lid, t) for lid, t in totals if t]
        if not shown:
            text(s, "No games yet.", x0, y + 6, 16, SOFT)
            return
        row_h = max(16, min(24, (box.bottom - y - 30 * (1 + len(totals))) // max(1, len(shown))))
        size = 15 if row_h >= 20 else 13
        for r in shown:
            cx = x0
            for (label, w), k in zip(cols, keys):
                if k == "aw":
                    v = clip(", ".join(self.awards_in(p, r["season"].split(" ")[0])), size, box.right - 16 - cx)
                elif k is None:
                    v = r["season"] if label == "SEASON" else r["team"]
                else:
                    v = CA.ts_pct(r) if k == "ts" else r.get(k)
                    v = "-" if v is None else f"{v:.0f}" if k in CA.COUNTS else f"{v:.1f}"
                text(s, v, cx, y, size, TEXT, h=row_h)
                cx += w
            y += row_h
        for lid, total in totals:
            pygame.draw.line(s, LINE, (box.x + 16, y + 4), (box.right - 16, y + 4))
            y += 10
            cx = x0
            name = "Career" if len(totals) == 1 else f"Career ({self.league_name(lid)})"
            for (label, w), k in zip(cols, keys):
                if k == "aw":
                    break
                tv = CA.ts_pct(total) if k == "ts" else total.get(k) if k else None
                v = (name if label == "SEASON" else "") if k is None else (
                    "-" if tv is None else f"{tv:.0f}" if k in CA.COUNTS else f"{tv:.1f}")
                text(s, v, cx, y, size, TEXT, bold=True, h=row_h)
                cx += w
            y += row_h
