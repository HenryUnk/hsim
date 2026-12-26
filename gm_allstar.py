"""The All-Star Game: the All-Stars are an award, the game is a competition.

Sheet:
  awards tab
    ALLSTAR   All-Star: `winners` from each conference (perConference yes), voted on voteDate (Feb 1) on the stats so
              far. Must have played enough of his team's games (gpshare). Goes on each player's Career view.
    ASGMVP    All-Star Game MVP: voteDate allStarGame, voted on the game's box score (win>=1: from the winning side).
  competitions tab, the league's row with kind "allstar" (the top league's leagueID). No row = no game (the All-Stars are still named).
    start           game day ("Feb 21": the Sunday of the break; later seasons keep the weekday)
    firstYear, everyYears   which seasons have one (the calendar year the game is played in)
    importance      how hard they play (0 = nothing on the line: no defense to speak of)
    quarterMinutes  12
    hosts           "2027 Phoenix; 2028 ..." (just for the news)

Format: East vs West, each conference's All-Stars. A selected player who's hurt on game day sits; the next
best in his conference by the same vote replaces him (and is an All-Star too, like the NBA's injury picks).
The game counts for nothing: no stats, no injuries, no wear. Its box score opens from the calendar.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

import csv as _csv_mod

from game_common import *


def LR_top():
    """The top league's id (leagues tab, leagueType "top")."""
    import league_rules
    return league_rules.top_league()
import awards as AW
import career as CA
import league_rules as LR

ASG = dict(on=False, start=(2, 21), first_year=2027, every_years=1, importance=0, quarter=12.0, hosts={},
           name="All-Star Game")
STAR_IDS = {}          # conference -> team id for its All-Star side (registered below like the Olympic countries)
STAR_BASE = 950


def _load():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "competitions.csv")
    rows = list(_csv_mod.DictReader(open(path, newline="", encoding="utf-8"))) if os.path.exists(path) else []
    r = next((r for r in rows if (r.get("kind") or "").strip() == "allstar" and str(r.get("leagueID") or "").strip() == str(LR_top())), None)
    if r is None:
        return
    ASG["on"] = True
    ASG["name"] = (r.get("competitionName") or "All-Star Game").strip()
    md = LR._md(r.get("start"))
    if md:
        ASG["start"] = md
    for key, col in (("first_year", "firstYear"), ("every_years", "everyYears"), ("importance", "importance")):
        try:
            if (r.get(col) or "").strip():
                ASG[key] = int(float(r[col]))
        except ValueError:
            pass
    try:
        ASG["quarter"] = float(r.get("quarterMinutes") or 12)
    except ValueError:
        pass
    for part in (r.get("hosts") or "").split(";"):
        bits = part.strip().split(" ", 1)
        if len(bits) == 2 and bits[0].isdigit():
            ASG["hosts"][int(bits[0])] = bits[1].strip()


_load()


def register_sides():
    """A team id per conference for the All-Star sides (names and colors for the box score)."""
    for i, (cid, c) in enumerate(sorted(sim.CONFERENCES.items())):
        tid = STAR_BASE + i
        STAR_IDS[cid] = tid
        name = (c.get("name") or f"Conf {cid}").strip()
        sim.TEAM_NAMES[tid] = f"{name} All-Stars"
        sim.TEAMS[tid] = dict(abbreviation=name[:4].upper(), teamName="",
                              primaryColor="#1D428A" if i % 2 == 0 else "#C8102E", secondaryColor="#FFFFFF")


class _StarView:
    """The league as the game engine sees it for the All-Star Game: the two All-Star rosters, no coaches."""

    def __init__(self, league, rosters):
        self._league, self._rosters, self.coaches = league, rosters, {}

    def team(self, tid):
        return list(self._rosters.get(tid, ()))

    def __getattr__(self, name):
        return getattr(self._league, name)


class AllStarMixin:
    # ----- when -----
    def allstar_awards(self):
        sel = next((a for a in self.award_list() if a["id"] == "ALLSTAR" or (a.get("when") and a.get("by_conf"))), None)
        mvp = next((a for a in self.award_list() if a.get("when", "").lower() == "allstargame"), None)
        return sel, mvp

    def allstar_vote_day(self, season):
        sel, _ = self.allstar_awards()
        md = LR._md(sel["when"]) if sel else None
        return LR.same_weekday(md, season) if md else None

    def allstar_game_day(self, season):
        if not ASG["on"]:
            return None
        day = LR.same_weekday(ASG["start"], season)
        if day.year < ASG["first_year"] or (day.year - ASG["first_year"]) % max(1, ASG["every_years"]):
            return None
        return day

    def allstar(self):
        """This season's All-Stars (and game), or None."""
        a = self.__dict__.get("_allstar")
        return a if a and a["season"] == C.season_of(self.today) else None

    def allstar_view(self):
        a = self.allstar()
        if not a:
            return self.league
        rosters = {tid: [self.player_by_id(pid) for pid in pids] for tid, pids in a["playing"].items()}
        return _StarView(self.league, rosters)

    # ----- the day -----
    def allstar_day(self):
        """End of the day: name the All-Stars on vote day."""
        if self.team is None and self.__dict__.get("national") is None:
            return
        season = C.season_of(self.today)
        if self.today == self.allstar_vote_day(season) and not self.allstar():
            self.name_allstars(season)

    def name_allstars(self, season):
        sel, _ = self.allstar_awards()
        if not sel:
            return
        if not STAR_IDS:
            register_sides()
        lines = self.award_lines()
        rng = random.Random(hash((self.today.toordinal(), 57)))
        ranked = AW.vote([dict(sel, winners=999)], lines, rng)[sel["id"]]     # everyone eligible, best first
        picked = AW.vote([sel], lines, random.Random(hash((self.today.toordinal(), 57))))[sel["id"]]
        label = CA.season_label(season)
        rosters, order = {}, {}
        for pid, _ in picked:
            tid = STAR_IDS.get(lines[pid]["conf"])
            if tid is not None:
                rosters.setdefault(tid, []).append(pid)
        for pid, _ in ranked:          # the order replacements come from
            tid = STAR_IDS.get(lines[pid]["conf"])
            if tid is not None:
                order.setdefault(tid, []).append(pid)
        self._allstar = dict(season=season, rosters=rosters, order=order, playing={}, replaced=[], game=None)
        for pids in rosters.values():
            for pid in pids:
                self.give_award(pid, label, sel)
        for tid, pids in sorted(rosters.items()):
            who = ", ".join(f"{self.player_by_id(pid).name} ({abbr(lines[pid]['team'])})" for pid in pids)
            self.transactions.append((self.today, f"{label} All-Stars, {sim.TEAM_NAMES[tid].replace(' All-Stars', '')}: {who}",
                                      "award"))
        mine = [self.player_by_id(pid).name for pids in rosters.values() for pid in pids
                if self.player_by_id(pid).team == self.team]
        day = self.allstar_game_day(season)
        when = f" The game is {day.strftime('%b')} {day.day}." if day else ""
        self.notice = ((f"All-Stars named: yours: {', '.join(mine)}." if mine else "The All-Stars are named (News).") + when,
                       self.today)
        if day:
            host = ASG["hosts"].get(day.year)
            east, west = sorted(rosters)[:2] if len(rosters) >= 2 else (None, None)
            if east is not None:
                self._allstar["game"] = dict(date=day, home=east, away=west, score=None, result=None, allstar=True,
                                             site=host or "")

    def give_award(self, pid, season_label, award):
        p = self.player_by_id(pid)
        p.__dict__.setdefault("awards", []).append((season_label, award["id"], award["name"]))
        self.add_fame(p, award["id"], sim.top_league(), p.team)
        hist = self.__dict__.setdefault("awards_history", {}).setdefault(season_label, {})
        hist.setdefault(award["id"], []).append((pid, p.name, 0.0))

    def allstar_games_on(self, day):
        a = self.allstar()
        g = a and a.get("game")
        return [g] if g and g["date"] == day else []

    # ----- the game -----
    def play_allstar(self, g):
        """Play the All-Star Game: hurt All-Stars sit and get replaced, then a game that counts for nothing."""
        a = self.allstar()
        sel, mvp_award = self.allstar_awards()
        label = CA.season_label(a["season"])
        named = {pid for pids in a["rosters"].values() for pid in pids}
        for tid, pids in a["rosters"].items():
            playing = [pid for pid in pids if not self.player_by_id(pid).injured]
            for hurt in [pid for pid in pids if pid not in playing]:
                sub = next((pid for pid in a["order"].get(tid, []) if pid not in named and pid not in playing
                            and not self.player_by_id(pid).injured), None)
                if sub is None:
                    continue
                playing.append(sub)
                named.add(sub)
                a["replaced"].append((hurt, sub))
                if sel:
                    self.give_award(sub, label, sel)
                self.transactions.append((self.today, f"{self.player_by_id(sub).name} replaces the injured "
                                          f"{self.player_by_id(hurt).name} in the All-Star Game", "award"))
            a["playing"][tid] = playing
        view = self.allstar_view()
        q = 60.0 * ASG["quarter"]
        res = sim.Game(view, g["home"], g["away"], importance={g["home"]: ASG["importance"], g["away"]: ASG["importance"]},
                       edge=0.0, fmt=dict(periods=4, minutes=4 * q / 60.0, foul_out=6)).play()
        res.home.hurt, res.away.hurt = {}, {}       # nobody gets hurt in an All-Star Game
        g["result"], g["score"] = res, (res.home.score, res.away.score)
        win, lose = (res.home, res.away) if res.home.score > res.away.score else (res.away, res.home)
        where = f" in {g['site']}" if g.get("site") else ""
        text_ = f"{label} {ASG['name']}{where}: {sim.TEAM_NAMES[win.id]} {win.score}, {sim.TEAM_NAMES[lose.id]} {lose.score}"
        if mvp_award:
            lines = {}
            for side in (res.home, res.away):
                for pid, b in side.box.items():
                    if b.sec <= 0:
                        continue
                    tsa = b.fga + 0.44 * b.fta
                    lines[pid] = dict(gp=1, mpg=b.sec / 60, minutes=b.sec / 60, pts=b.pts, reb=b.orb + b.drb, ast=b.ast,
                                      stl=b.stl, blk=b.blk, tov=b.tov, ts=b.pts / (2 * tsa) if tsa else 0.0,
                                      fg=b.fg / b.fga if b.fga else 0.0, tp=b.tp / b.tpa if b.tpa else 0.0,
                                      win=1.0 if side is win else 0.0)
            best = AW.vote([mvp_award], lines, random.Random(hash((self.today.toordinal(), 59))))[mvp_award["id"]]
            if best:
                pid = best[0][0]
                self.give_award(pid, label, mvp_award)
                b = win.box.get(pid) or lose.box.get(pid)
                text_ += f". MVP: {self.player_by_id(pid).name} ({b.pts} pts, {b.orb + b.drb} reb, {b.ast} ast)"
        self.transactions.append((self.today, text_, "award"))
        self.notice = (text_, self.today)

    def allstar_events(self, day):
        season = C.season_of(day)
        out = []
        if day == self.allstar_vote_day(season):
            out.append(("All-Stars named", hex_color("B8860B")))
        if day == self.allstar_game_day(season):
            out.append((ASG["name"], hex_color("B8860B")))
        return out


if sim.CONFERENCES:          # the conferences tab is loaded with the league: name the All-Star sides now
    register_sides()
