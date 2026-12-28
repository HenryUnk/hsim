"""Players and teams: injuries, team direction and window, player value and fit, jersey numbers, ages.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too

MONEY_PER_M = 0.05   # player value per $1M a year he's underpaid (or overpaid), per year left (value.py: money)
MONEY_CAP = 1.5      # most money can add or take off: a contract nudges a player's value, it doesn't decide it


class PeopleMixin:
    def load_injuries(self):
        """Injuries already on the sheet: out for injuredDays from the start (blank = indefinitely)."""
        self.out = {}
        for p in self.league.players:
            if p.injured:
                try:
                    days = int(float(p.info.get("injuredDays") or 0))
                except ValueError:
                    days = 0
                self.out[p.id] = self.today + datetime.timedelta(days=days) if days > 0 else None
                self.set_injury_label(p)

    def load_dead_money(self):
        """Players waived before the save (players tab: waivedBy, deadMoney): what their old team still owes
        this season stays on its books. Several seasons: "this year / next year / ..." (e.g. 15,200,000 / 16,400,000)."""
        for p in self.league.players:
            try:
                tid = int(float(p.info.get("waivedBy") or 0))
                owed = [float(x.replace(",", "").strip() or 0) for x in (p.info.get("deadMoney") or "0").split("/")]
            except ValueError:
                continue
            years = {self.season_index() + i: v for i, v in enumerate(owed) if v > 0}
            if tid in self.teams and years:
                self.waived.setdefault(tid, []).append((p.name, years))

    # ----- suspensions (players tab: suspension = why, suspensionGames = games left to serve) -----
    def suspension_left(self, p):
        try:
            return int(float(p.info.get("suspensionGames") or 0))
        except ValueError:
            return 0

    def suspended_ids(self, tid, own=False):
        """Players who sit tonight: suspended, serving it with his own team (own: a G League club's own players)."""
        return {p.id for p in self.league.team(tid) if self.suspension_left(p) > 0 and (not own or p.team == tid)
                and (own or p.team == tid)}

    def serve_suspensions(self, tid, own=False):
        """His team played: one game of his suspension served."""
        for pid in self.suspended_ids(tid, own):
            p = self.player_by_id(pid)
            left = self.suspension_left(p) - 1
            p.info["suspensionGames"] = str(left) if left > 0 else ""
            if left <= 0:
                p.info["suspension"] = ""

    def hurt(self, p, days, day):
        """Hurt in a game on `day`: he misses the next `days` days and is back on day + days."""
        back = day + datetime.timedelta(days=days)
        if not p.injured:
            p.hurt_on = day
        old = self.out.get(p.id, back)
        self.out[p.id] = None if old is None else max(old, back)
        p.injured = True
        self.set_injury_label(p)
        if self.dev:
            self.dev.last_event = None
            med = self.league.medical_mults(p.team)[2] if p.team else 1.0
            self.dev.injure(p, days, self.exact_age(p), resist_mult=med)
            self.league.rate_player(p)
            if self.dev.last_event:      # a career changer: his shot, his confidence or his body
                self.notice = (f"{p.name} ({self.abbr(p.team)}): doctors fear {self.dev.last_event[1]}", day)
        if p.team == self.team:
            self.pull_from_lineup(p)

    def pull_from_lineup(self, p):
        """Your player got hurt: take him out of the plan. A starter is replaced by the best healthy
        bench guy who can play his spot. His spot is remembered so he gets it back when he's healthy."""
        plan = self.plan
        if not plan:
            return
        slots = plan.setdefault("injured_slots", {})
        if p.id in plan["starters"]:
            i = plan["starters"].index(p.id)
            slot = sim.SLOTS[i]
            bench = [self.player_by_id(b) for b in plan["bench"] if not self.player_by_id(b).injured]
            if bench:
                fits = [b for b in bench if b.comfort.get(slot, 0) >= 70]
                sub = max(fits or bench, key=lambda b: b.overall)
                plan["bench"].remove(sub.id)
                plan["starters"][i] = sub.id
                slots[p.id] = ("starter", i, sub.id)
            else:
                plan["starters"].pop(i)
                slots[p.id] = ("starter", i, None)
        elif p.id in plan["bench"]:
            slots[p.id] = ("bench", plan["bench"].index(p.id), None)
            plan["bench"].remove(p.id)

    def return_to_lineup(self, p):
        """Healthy again: he gets his old spot back (his replacement goes back to the top of the bench)."""
        plan = self.plan
        if not plan or p.team != self.team:
            return
        kind, i, sub = plan.get("injured_slots", {}).pop(p.id, ("bench", len(plan["bench"]), None))
        if p.id in plan["starters"] or p.id in plan["bench"]:
            return
        if kind == "starter" and i < len(plan["starters"]):
            current = plan["starters"][i]
            plan["starters"][i] = p.id
            plan["bench"].insert(0, current)
        elif kind == "starter":
            plan["starters"].append(p.id)
        else:
            plan["bench"].insert(min(i, len(plan["bench"])), p.id)

    def heal(self):
        """New day: anyone whose return date has come is healthy again."""
        for pid, back in list(self.out.items()):
            p = self.player_by_id(pid)
            if back is not None and back <= self.today:
                del self.out[pid]
                since = p.__dict__.pop("hurt_on", None)
                if since:
                    self.came_back(p, (self.today - since).days)
                p.injured = False
                p.injury = "healthy"
                self.return_to_lineup(p)
            else:
                self.set_injury_label(p)

    def set_injury_label(self, p):
        back = self.out.get(p.id)
        if back is None:
            p.injury = "indefinitely"
        else:
            days = (back - self.today).days
            p.injury = (f"{days} day{'s' if days != 1 else ''}, back {back.strftime('%b')} {back.day}" if days > 0
                        else "back tomorrow")       # his date has passed: he's cleared on the next day

    # ----- roster limits -----
    def roster_counts(self, tid):
        team = [p for p in self.league.team(tid)]
        two = sum(C.contract(p).two_way for p in team)
        return len(team) - two, two

    # ----- player value -----
    def experience(self, p, league=None):
        """Years in a league (players tab experience: "years:leagueID" pairs). Default: the top league, which is what
        its contract rules use (minimum scale, rookie deals, Bird rights, assignment limit)."""
        return sim.exp_map(p.info.get("experience")).get(league or sim.top_league(), 0)

    def undrafted_rookie_cap(self, p, league=None):
        """The most an undrafted player with no years in this league can ask (leagues tab undraftedCap times the
        minimum), or None: drafted, has played there, or the league sets no cap."""
        import league_rules as LR
        import negotiation as N
        lid = league or sim.top_league()
        mult = LR.undrafted_cap(lid)
        if not mult or self.experience(p, lid) > 0:
            return None
        if (p.info.get("draftRound") or "").strip() and (p.info.get("draftPick") or "").strip():
            return None
        return int(N.minimum_for(0) * mult)

    def league_now(self, p):
        """The league he's in right now (his team's; no team: the top league)."""
        return sim.team_league(p.team) or sim.top_league()

    def experience_now(self, p):
        """Years in the league he's in right now (0 = a rookie there)."""
        return self.experience(p, self.league_now(p))

    def experience_text(self, p):
        """His experience the way his league says it: the leagues tab's experienceLabels ("FR, SO, JR, SR": year 1,
        2, ...; past the end, the last one), otherwise Rookie / N yrs."""
        if p.info.get("contractType") == "recruit":
            return "HS senior"
        lid = self.league_now(p)
        exp = self.experience(p, lid)
        import gm_gleague as GL
        labels = [x.strip() for x in (GL._league_rows()[0].get(lid, {}).get("experienceLabels") or "").split(",") if x.strip()]
        if labels:
            return labels[min(exp, len(labels) - 1)]
        return "Rookie" if not exp else f"{exp} yr" + ("s" if exp > 1 else "")

    def team_youth(self, tid):
        """Share of the roster 24 and under."""
        team = self.league.team(tid)
        return sum((self.exact_age(p) or 30) < 25 for p in team) / max(1, len(team))

    DIRECTIONS = {"contending": 1.0, "buying": 0.5, "nodirection": 0.0, "neutral": 0.0, "selling": -0.5, "rebuilding": -1.0}

    # ----- team direction -----
    def core_age(self, tid):
        """Age of the team's core: its top 8 players, the better ones counting more."""
        top = sorted(self.league.team(tid), key=lambda p: -p.overall)[:8]
        w = [max(1.0, p.overall - 60) for p in top]
        return sum((self.exact_age(p) or 27) * x for p, x in zip(top, w)) / max(1.0, sum(w))

    def decide_direction(self, tid):
        """(direction, reason) from the record so far and the core's age (see DIRECTION)."""
        D = DIRECTION
        r = next((x for x in self.standings() if x["team"] == tid), None)
        if not r or not r["gp"]:
            return self.directions.get(tid, "nodirection"), "no games yet"
        pace = r["pct"] * GAMES_PER_TEAM
        age = self.core_age(tid)
        young, old = age <= D["young_age"], age >= D["old_age"]
        core = "young" if young else ("old" if old else "average-age")
        why = f"{r['w']}-{r['l']}, {pace:.0f}-win pace, {core} core ({age:.1f})"
        if pace >= D["contend_wins"] or (old and pace >= D["buy_wins"]):
            return "contending", why          # old and good: going for it
        if old:
            return "selling", why             # old and average or worse
        if pace >= D["buy_wins"]:
            return "buying", why
        if young or pace < D["rebuild_wins"]:
            return "rebuilding", why
        return "nodirection", why

    def start_directions(self):
        """Opening direction: the teams tab's teamDirection, or (blank) a guess from roster strength and age."""
        self.directions = {}
        for t in self.teams:
            d = (sim.TEAMS.get(t, {}).get("teamDirection") or "").replace(" ", "").strip().lower()
            if d == "neutral":
                d = "nodirection"
            if d not in DIRECTION_NAMES:
                w = self.strength_window(t)
                old = self.core_age(t) >= DIRECTION["old_age"]
                d = ("contending" if w >= 0.6 else "selling" if old and w < 0.6 else "buying" if w >= 0.1
                     else "rebuilding" if w < -0.3 else "nodirection")
            self.directions[t] = d

    def set_direction(self, tid, when):
        """A checkpoint: the team looks at where it is and picks its direction."""
        new, why = self.decide_direction(tid)
        old = self.directions.get(tid)
        self.directions[tid] = new
        if new != old:
            self.direction_log.append((self.today, tid, old, new, why))
            if old:
                self.transactions.append((self.today, f"{abbr(tid)} now {DIRECTION_NAMES[new].lower()} ({why})", "direction"))
        if tid == self.team:
            self.notice = (f"{when}: your owner expects the team to be {DIRECTION_NAMES[new].lower()} ({why})", self.today)
        return old, new

    def midseason_directions(self):
        changed = []
        for t in self.teams:
            old, new = self.set_direction(t, "Midseason review")
            if old != new and t != self.team:
                changed.append(f"{abbr(t)} {DIRECTION_NAMES[new].lower()}")
        if changed:
            self.notice = ("Midseason: " + ", ".join(changed[:6]) + (f" +{len(changed) - 6} more" if len(changed) > 6 else ""),
                           self.today)

    def direction_label(self, tid):
        return DIRECTION_NAMES.get(self.directions.get(tid, "nodirection"), "No direction")

    def strength_window(self, tid):
        def strength(t):
            top = sorted((p.overall for p in self.league.team(t)), reverse=True)[:8]
            return sum(top) / max(1, len(top))
        mean = sum(strength(t) for t in self.teams) / len(self.teams)
        return max(-1.0, min(1.0, (strength(tid) - mean) / 3.0))

    # Payroll target: the most an owner wants on the books this season. Direction sets the range and market size picks
    # the spot (smallest market at the low end, biggest at the high end): a contending Knicks team goes to the 2nd
    # apron, a contending OKC stops near the 1st; a rebuilding Memphis gets under the cap for cap space.
    # Free agency, extensions and matching offer sheets spend up to it (plus a stretch for their own guys with Bird
    # rights), and trades weigh salary against it (gm_trades.money_gain).
    def payroll_target(self, tid):
        """How far the owner lets payroll go: his budget (gm_owners.owner_budget: net worth, frugalness and the
        team's direction)."""
        return self.owner_budget(tid)

    def team_window(self, tid):
        """-1 rebuilding .. +1 contending, from the team's current direction (it changes midseason and
        when its season ends), or the teams tab's teamDirection / roster strength before that's set."""
        direction = self.directions.get(tid) or (sim.TEAMS.get(tid, {}).get("teamDirection") or "").replace(" ", "").strip().lower()
        if direction in self.DIRECTIONS:
            return self.DIRECTIONS[direction]
        def strength(t):
            top = sorted((p.overall for p in self.league.team(t)), reverse=True)[:8]
            return sum(top) / max(1, len(top))
        mean = sum(strength(t) for t in self.teams) / len(self.teams)
        return max(-1.0, min(1.0, (strength(tid) - mean) / 3.0))

    def league_skills(self):
        """League average team skill levels (see value.SKILLS). Once a day; any roster move clears it,
        along with the cached team profiles."""
        lps = getattr(self, "_lps", (None, None))
        if getattr(self, "_skills_day", None) != self.today:
            self._skills_day = self.today
            self._profiles = {}
            for p in self.league.players:          # ratings change every day (development)
                p.__dict__.pop("_skill", None)
            lps = (None, None)
        if lps[0] != self.today:
            # a roster move only resets this average: team profiles check their own rosters (team_profile)
            self._lps = lps = (self.today, V.league_skills([self.team_profile(t) for t in self.teams]))
        return lps[1]

    def team_profile(self, tid, without=None):
        """Team tid's skill profile (optionally without one player). Cached for the day."""
        cache = getattr(self, "_profiles", None)
        if cache is None:
            cache = self._profiles = {}
        key = (tid, without)
        roster = self.league.team(tid)
        sig = tuple(q.id for q in roster)          # rebuilt only if his team's roster changed
        got = cache.get(key)
        if got is None or got[0] != sig:
            cache[key] = got = (sig, V.team_profile([q for q in roster if q.id != without]))
        return got[1]

    def team_needs(self, tid):
        """{skill: gap below league average}, biggest first."""
        n = V.needs(self.team_profile(tid), self.league_skills())
        return dict(sorted(((k, v) for k, v in n.items() if v > 0), key=lambda kv: -kv[1]))

    def player_value(self, p, tid=None):
        """Player value as team tid sees him (default: his own team; 0 = nobody's view, the league's): his base value
        (overall and age, value.base_value) with the team's direction, then its own take: talent shift, fit, money,
        its scouting eye (see value.py)."""
        tid = p.team if tid is None else tid
        mine = tid in self.teams
        window = self.team_window(tid) if mine else 0.0
        age = self.exact_age(p)
        value = V.player_value(p, age, window=window)
        if not self.known(p, tid if mine else -1):
            value += self.scout_mid(p, tid) - p.overall      # never played in the NBA: they only know his scouting range
        if tid and tid in sim.TEAMS:
            value += self.talent_shift(tid)
        if mine:
            value += V.fit(p, self.team_profile(tid, p.id if p.team == tid else None), self.league_skills())
            value += self.money_points(p, tid)
            value += self.gm_read(p, tid)                    # its scouting eye (talent evaluation)
        return value

    def trade_block(self, tid):
        """Player ids team tid is shopping. Yours: the ones you put there (my_block). An AI team: the players whose
        base value (overall and age, how the league sees him) is ai_trades.TRADES block_gap or more (leagues tab
        tradeBlockGap) above what it sees him as
        (a seller's vets, a contender's kids, a bad contract, a guy it doesn't need). Once a day."""
        if tid == self.team:
            mine = {p.id for p in self.league.team(tid)}
            return {i for i in self.__dict__.setdefault("my_block", set()) if i in mine}
        cache = self.__dict__.setdefault("_blocks", {})
        key = (self.today, sim.Player.roster_version)
        if cache.get("key") != key:
            cache.clear()
            cache["key"] = key
        if tid not in cache:
            gap = AT.TRADES["block_gap"]
            cache[tid] = {p.id for p in self.league.team(tid)
                          if V.player_value(p, self.exact_age(p)) - self.player_value(p, tid) >= gap}
        return cache[tid]

    def toggle_block(self, p):
        """Put one of your players on the trade block or take him off."""
        block = self.__dict__.setdefault("my_block", set())
        block.symmetric_difference_update({p.id})

    # ----- the team's own take (value.py) -----
    def team_levels(self):
        """({team: average overall of its top 8}, the top league's average team level). Once a day."""
        got = self.__dict__.get("_levels")
        if got and got[0] == (self.today, sim.Player.roster_version):
            return got[1], got[2]
        lv = {}
        for t in sim.TEAMS:
            top = sorted((q.overall for q in self.league.team(t)), reverse=True)[:8]
            if top:
                lv[t] = sum(top) / len(top)
        nba = [lv[t] for t in self.teams if t in lv]
        league = sum(nba) / len(nba) if nba else 80.0
        self._levels = ((self.today, sim.Player.roster_version), lv, league)
        return lv, league

    def talent_shift(self, tid):
        """How a team's league moves its view of everyone: + (top league level - its league's level). Only between
        leagues: a G League club sees an NBA role player like an NBA team sees a star; every NBA team gets 0."""
        lv, league = self.team_levels()
        lid = sim.team_league(tid)
        mine = [v for t, v in lv.items() if sim.team_league(t) == lid]
        return league - (sum(mine) / len(mine) if mine else league)

    def money_points(self, p, tid):
        """His contract against what he's worth, for this team: (worth - pay) x years left x money_per_m, more for a
        team over its budget (x payroll / budget). 0 for a free agent (his asking price handles that)."""
        if p.team not in self.teams:
            return 0.0
        c = C.contract(p)
        if c.two_way:
            return 0.0
        i = self.season_index()
        left = [c.salary(k) for k in range(i, c.years)]
        if not left:
            return 0.0
        worth = N.market_salary(V.player_value(p, self.exact_age(p)), self.experience(p))
        grow = 1 + C.YEARLY_GROWTH          # the market grows with the cap: next year he's worth that much more
        surplus = sum(worth * grow ** n - s for n, s in enumerate(left)) / 1e6
        tight = self.team_payroll(tid) / max(1.0, self.payroll_target(tid))
        return max(-MONEY_CAP, min(MONEY_CAP, surplus * MONEY_PER_M * tight))

    def keep_score(self, p, two_way=False):
        """How much a team wants to keep a player: his player value, plus the guaranteed money
        they'd still owe him if they cut him (cutting him doesn't save that)."""
        score = self.player_value(p)
        if not two_way:
            c = C.contract(p)
            owed = sum(c.guaranteed_in(i) for i in range(self.season_index(), c.years))
            score += min(15.0, owed / 1e6 * 0.3)      # guaranteed money they'd eat: $10M = +3, $50M+ = +15
        return score

    def team_mentoring(self, tid):
        return sum(V.mentor_strength(p, self.experience(p)) for p in self.league.team(tid))

    # ----- jersey numbers -----
    def set_number(self, p, num):
        p.number = num
        p.info["number"] = num

    def retired_numbers(self, tid):
        """Numbers nobody can pick on this team: its own retired numbers (teams tab) and the league's
        (leagues tab), both "retiredNumbers" like "6" or "00,1,2,3"."""
        if getattr(self, "_retired", None) is None:
            self._retired = {}
        if tid not in self._retired:
            split = lambda v: {x.strip() for x in (v or "").replace(";", ",").split(",") if x.strip()}
            row = sim.TEAMS.get(tid, {})
            league = int(float(row.get("leagueID") or sim.top_league()))
            lrow = league_rules.load()[0].get(league, {})
            self._retired[tid] = split(row.get("retiredNumbers")) | split(lrow.get("retiredNumbers"))
        return self._retired[tid] | self.jersey_numbers(tid)        # plus the ones retired in this save

    def numbers_taken(self, tid, but=None):
        """Worn by a teammate, or retired (team or league)."""
        return {q.number for q in self.league.team(tid) if q is not but and q.number} | self.retired_numbers(tid)

    def give_number(self, p):
        """He just joined a team (or has no number yet): his preferred number if nobody there has it
        (and it isn't retired), otherwise his current number, otherwise draw one (low numbers likely,
        high ones rare)."""
        if not p.team or p.team not in self.teams:
            return                                  # free agents keep whatever number they had
        taken = self.numbers_taken(p.team, but=p)
        pref = (p.info.get("preferredNumber") or "").strip()
        if pref and pref not in taken:
            self.set_number(p, pref)
            return
        if p.number and p.number not in taken:
            return
        rng = getattr(self, "num_rng", None)
        if rng is None:
            rng = self.num_rng = random.Random(f"numbers-{self.team}")
        free = [str(n) for n in range(100) if str(n) not in taken] + (["00"] if "00" not in taken else [])
        weights = [number_weight(n) for n in free]
        r = rng.random() * sum(weights)
        for n, w in zip(free, weights):
            r -= w
            if r <= 0:
                break
        self.set_number(p, n)

    def assign_numbers(self):
        """Start of the save: everyone on a team without a number gets one. Numbers already on the sheet
        are kept, even a retired one (grandfathered, like the guys who already wore 6 when the league
        retired it); retired numbers only stop new picks and players changing teams."""
        for p in self.league.players:
            if p.team in self.teams and not p.number:
                self.give_number(p)

    def exact_age(self, p):
        """Age in years with decimals (for development curves)."""
        key = (p.info.get("birthYear"), p.info.get("birthMonth"), p.info.get("birthDay"))
        got = p.__dict__.get("_born")
        if got is None or got[0] != key:
            try:
                born = datetime.date(int(key[0]), int(key[1]), int(key[2]))
            except (TypeError, ValueError):
                born = None
            p._born = got = (key, born)
        if got[1] is None:
            return None
        return (self.today - got[1]).days / 365.25

    def age(self, p):
        try:
            born = datetime.date(int(p.info["birthYear"]), int(p.info["birthMonth"]), int(p.info["birthDay"]))
        except (KeyError, ValueError):
            return None
        return self.today.year - born.year - ((self.today.month, self.today.day) < (born.month, born.day))
