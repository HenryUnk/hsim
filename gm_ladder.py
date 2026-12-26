"""Award race: where everyone stands for each award on the awards tab, updated every week of the regular season
(like the NBA's weekly ladders), on the Standings screen's "Award race" tab.

Same lines and score formulas the real vote uses (gm_awards / awards.py), with two differences:
  - No voter noise: the ladder is the true order, so the vote can still surprise a little.
  - Games rules (gp>=65) are checked on pace: his games so far scaled to a full season. Anyone who can't reach
    the minimum even playing every game left is out of the race.
All-Stars show each conference's top 12 until they're named. Coach awards show the team's record against what it
was expected to win on opening night.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *
import awards as AW
import career as CA

LADDER_DAYS = 7          # how often the ladder updates
LADDER_SHOW = 5          # how many make each ladder (All-Stars: 12 per conference)


class LadderMixin:
    def ladder_games(self, league):
        """(season, the league's regular season games) for the race: the NBA's schedule, or another league's season
        (its Tip-Off Tournament and regular season)."""
        top = sim.top_league()
        if league == top:
            season = self.schedule_season(self.schedule) if self.schedule else None
            return season, [g for g in self.schedule if not g.get("playoff")]
        st = (self.__dict__.get("other") or {}).get(league)
        if not st:
            return None, []
        return st["season"], [g for g in st["games"] if g.get("comp") in ("reg", "opener")]

    def ladder(self, league=None):
        """{award id: [row, ...]} as of the last weekly update (rebuilt when it's a week old or a new season)."""
        lid = league or sim.top_league()
        all_lads = self.__dict__.setdefault("_ladders", {})
        lad = all_lads.get(lid)
        season, games = self.ladder_games(lid)
        if not any(g.get("result") for g in games):
            return None
        fresh = lad and lad["season"] == season and (self.today - lad["day"]).days < LADDER_DAYS
        regular_over = all(g.get("result") for g in games)
        if lad and lad["season"] == season and (fresh or regular_over and lad.get("final")):
            return lad
        all_lads[lid] = lad = self.build_ladder(season, regular_over, lid)
        return lad

    def build_ladder(self, season, final=False, league=None):
        top_lid = sim.top_league()
        lid = league or top_lid
        lines = self.award_lines(lid)
        games = {}
        left = {}
        for g in self.ladder_games(lid)[1]:
            for t in (g["home"], g["away"]):
                if g.get("result"):
                    games[t] = games.get(t, 0) + 1
                else:
                    left[t] = left.get(t, 0) + 1
        paced = {}
        for pid, ln in lines.items():
            t = ln["team"]
            team_gp = max(1, games.get(t, ln["gp"]))
            full = games.get(t, 0) + left.get(t, 0) or GAMES_PER_TEAM      # this league's season length
            proj = dict(ln)
            # on pace for a full season, but never more than he can still reach (out of the race if that's short)
            proj["gp"] = min(ln["gp"] * full / team_gp, ln["gp"] + left.get(t, 0))
            proj["cgp"] = ln["cgp"] * full / team_gp           # clutch games, on pace too
            paced[pid] = proj
        out = {}
        awards = [a for a in self.award_list(lid) if a.get("when", "").lower() != "allstargame" and a.get("subject") != "result"]
        player_awards = [a for a in awards if a.get("subject") not in ("coach", "gm")]
        dated_done = set()
        for a in player_awards:          # All-Stars already named: show who made it
            if lid == top_lid and a.get("when") and self.allstar() and a["id"] == (self.allstar_awards()[0] or {}).get("id"):
                dated_done.add(a["id"])
        quiet = [dict(a, noise=0.0, winners=12 if a.get("by_conf") else max(a["winners"], LADDER_SHOW))
                 for a in player_awards if a["id"] not in dated_done]
        res = AW.vote(quiet, paced, random.Random(0))       # all together, so All-NBA 2nd excludes the 1st
        for a in quiet:
            out[a["id"]] = [dict(pid=pid, score=sc, line=lines[pid]) for pid, sc in res[a["id"]]]
        for a in player_awards:          # All-Stars already named: the ones who made it
            if a["id"] in dated_done:
                named = [pid for pids in self.allstar()["rosters"].values() for pid in pids if pid in lines]
                rows = [dict(pid=pid, score=AW.score(lines[pid], a), line=lines[pid]) for pid in named]
                out[a["id"]] = sorted(rows, key=lambda r: -r["score"])
        for a in [a for a in awards if a.get("subject") in ("coach", "gm")]:
            cl = self.coach_lines(lid)
            paced_cl = {}
            for tid, ln in cl.items():      # on pace for a full season (the vote itself is at the end)
                k = (ln["gp"] + left.get(tid, 0)) / max(1, ln["gp"])
                paced_cl[tid] = dict(ln, wins=ln["wins"] * k, losses=ln["losses"] * k,
                                     expected=ln["expected"] * (k if lid != top_lid else 1))
            res = AW.vote([dict(a, noise=0.0, winners=LADDER_SHOW)], paced_cl, random.Random(0))[a["id"]]
            out[a["id"]] = [dict(tid=tid, score=s, line=cl[tid]) for tid, s in res]
        return dict(season=season, day=self.today, awards=out, final=final, named=dated_done, league=lid,
                    full={t: games.get(t, 0) + left.get(t, 0) for t in set(games) | set(left)})

    # ----- the tab -----
    def ladder_stats(self, aid, ln, coach=False, full=GAMES_PER_TEAM, top=True):
        """The few numbers that matter for this award, as text."""
        if coach:
            pace = ln["wins"] * full / max(1, ln["gp"])
            if aid == "EOY":
                return f"{ln['wins']}-{ln['losses']}   ·   on pace for {pace:.0f} wins   ·   last season {ln['prev_wins']:.0f}"
            return f"{ln['wins']}-{ln['losses']}   ·   on pace for {pace:.0f} wins" + \
                (f"   ·   expected {ln['expected']:.0f}" if top else "")
        basic = f"{ln['pts']:.1f} pts  {ln['reb']:.1f} reb  {ln['ast']:.1f} ast"
        if aid == "TMOY":
            return f"teamWork {ln['rteam']:+.1f} sd  ·  leadership {ln['rlead']:+.1f} sd"
        if aid.endswith("LEAD"):
            return basic + f"   ·   {ln['blk']:.1f} blk  {ln['stl']:.1f} stl   ·   {ln['gp']:.0f} gp"
        if "SPORT" in aid:
            return f"teamWork {ln['rteam']:+.1f} sd  ·  playDiscipline {ln['rdisc']:+.1f} sd  ·  {ln['pf']:.1f} fouls"
        if "DPOY" in aid or "ALLDEF" in aid:
            return f"{ln['blk']:.1f} blk  {ln['stl']:.1f} stl  {ln['stops']:+.1f} stops  {ln['rimstops']:+.1f} rim   ·   team D {ln['tdef']:+.1f}"
        if aid.endswith("SMOY"):
            return f"{basic}   ·   {ln['mpg']:.1f} min   ·   bench {ln['bench']:.0%}"
        if aid.endswith("MIP"):
            return f"{basic}   ·   best before: {ln['prev_pts']:.1f} pts  {ln['prev_reb']:.1f} reb  {ln['prev_ast']:.1f} ast"
        if aid.endswith("CPOY"):
            return (f"{ln['cpts']} clutch pts  {ln['cast']} ast   ·   TS {ln['cts']:.3f}   ·   "
                    f"{ln['cwins']}-{ln['closses']} in {ln['cgp']} clutch games")
        if "ROY" in aid or "ROOK" in aid:
            return f"{basic}   ·   {ln['mpg']:.1f} min   ·   {ln['gp']} games"
        return f"{basic}   ·   TS {ln['ts']:.3f}   ·   team {ln['win']:.3f}   ·   {ln['gp']} games"

    def draw_ladder_tab(self, s, mouse, card, league=None):
        pygame.draw.rect(s, CARD, card, border_radius=12)
        lid = league or sim.top_league()
        text(s, "Award race", card.x + 28, card.y + 18, 28, TEXT, bold=True)
        lad = self.ladder(lid)
        if not lad:
            text(s, "The race starts once the season's under way.", card.x + 28, card.y + 84, 18, SOFT)
            return
        when = "final regular season standings" if lad.get("final") else \
            f"updated {lad['day'].strftime('%b')} {lad['day'].day} (every week)"
        text(s, f"{CA.season_label(lad['season'])}   ·   {when}", card.right - 28, card.y + 26, 18, SOFT, align="right")
        awards = [a for a in self.award_list(lid) if a["id"] in lad["awards"]]
        if not awards:
            return
        pick = getattr(self, "ladder_award", None)
        if pick not in lad["awards"]:
            pick = self.ladder_award = awards[0]["id"]
        # the awards down the left
        y = card.y + 76
        for a in awards:
            on = a["id"] == pick
            self.button(s, mouse, (card.x + 20, y, 250, 34), a["name"], lambda k=a["id"]: setattr(self, "ladder_award", k),
                        BUTTON if on else HEADER_BG, BUTTON_HOVER if on else LINE, WHITE if on else TEXT, 14, 6)
            y += 38
        a = next(x for x in awards if x["id"] == pick)
        rows = lad["awards"][pick]
        x0 = card.x + 300
        width = card.right - 28 - x0
        text(s, a["name"] + ("   (named)" if a["id"] in lad.get("named", ()) else ""), x0, card.y + 76, 22, TEXT, bold=True)
        coach = a.get("subject") in ("coach", "gm")
        if a.get("by_conf"):
            confs = sorted({r["line"].get("conf") for r in rows}, key=lambda c: (c is None, c))
            col_w = width // max(1, len(confs))
            for ci, cf in enumerate(confs):
                cx = x0 + ci * col_w
                name = self.conf_name(cf) if cf is not None else "League"
                text(s, name.upper(), cx, card.y + 116, 14, SOFT, bold=True)
                yy = card.y + 142
                for i, r in enumerate([r for r in rows if r["line"].get("conf") == cf][:12]):
                    self.ladder_row(s, mouse, cx, yy, col_w - 16, i + 1, r, a, compact=True)
                    yy += 40
            return
        yy = card.y + 116
        top = rows[0]["score"] if rows else 0
        winners = a["winners"]
        for i, r in enumerate(rows):
            if i == winners and winners > 1:     # the line for a team (All-NBA 5)
                pygame.draw.line(s, SOFT, (x0, yy - 4), (x0 + width, yy - 4), 2)
            self.ladder_row(s, mouse, x0, yy, width, i + 1, r, a, gap=top - r["score"], coach=coach, lad=lad)
            yy += 56
        if not rows:
            text(s, "Nobody qualifies yet.", x0, yy, 18, SOFT)

    def ladder_row(self, s, mouse, x, y, w, n, r, a, gap=None, coach=False, compact=False, lad=None):
        h = 36 if compact else 52
        if coach:
            tid = r["tid"]
            if a.get("subject") == "gm":          # Executive of the Year: the team's GM (you on yours)
                c = None if tid == self.team else self.league.gm(tid)
                name = "You" if tid == self.team else (c.name if c else "?")
            else:
                c = self.league.coaches.get(tid)
                name = c.name if c else "?"
            team, mine = tid, tid == self.team
            p = None
        else:
            p = self.player_by_id(r["pid"])
            team = r["line"]["team"]
            name, mine = p.name, team == self.team
        if mine:
            light = tuple(min(255, c + (255 - c) * 88 // 100) for c in team_color(team))
            pygame.draw.rect(s, light, (x - 6, y, w + 6, h), border_radius=6)
        text(s, str(n), x, y, 16 if compact else 20, SOFT, bold=True, h=h)
        pygame.draw.rect(s, team_color(team), (x + 30, y + h // 4, 6, h // 2))
        label = f"{name}  ({abbr(team)})"
        nw = text(s, label, x + 44, y + (0 if compact else 2), 16 if compact else 19, TEXT, bold=True, h=h if compact else 26)
        if p is not None:
            self.buttons.append((pygame.Rect(x + 44, y, nw, h), lambda pl=p: self.open_player(pl)))
        if compact:
            text(s, f"{r['line']['pts']:.1f} / {r['line']['reb']:.1f} / {r['line']['ast']:.1f}", x + w, y, 14, SOFT,
                 align="right", h=h)
            return
        lid = (lad or {}).get("league") or sim.top_league()
        full = ((lad or {}).get("full") or {}).get(team, GAMES_PER_TEAM) if coach else GAMES_PER_TEAM
        text(s, self.ladder_stats(a["id"], r["line"], coach, full, lid == sim.top_league()), x + 44, y + 26, 14, SOFT, h=24)
        if gap is not None:
            right = "leader" if n == 1 else f"-{gap:.1f}"
            text(s, f"{r['score']:.1f}", x + w - 80, y, 18, TEXT, bold=True, align="right", h=h)
            text(s, right, x + w, y, 14, SOFT, align="right", h=h)
