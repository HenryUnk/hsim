"""Contracts: releases, free agency at season's end, retirements, Bird rights and cap holds, options, roster cuts and two-ways, payroll, and the contracts screen.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too


class ContractsMixin:
    def release(self, p):
        """Waive him: he becomes a free agent, and the guaranteed part of his contract stays on the books."""
        self._lps = (None, None)   # rosters changed: positional strength needs a redo
        tid, c = p.team, C.contract(p)
        if p.__dict__.get("assigned"):
            self.set_assigned(p, None)
        camp_cut = False
        if not c.two_way:
            owed = {i: c.guaranteed_in(i) for i in range(self.season_index(), c.years) if c.guaranteed_in(i)}
            if c.exhibit10 and self.big_rosters():
                # cut from camp: we assume he joins the G League affiliate and earns his bonus
                i = self.season_index()
                owed[i] = owed.get(i, 0) + C.EXHIBIT10_BONUS
                camp_cut = True
            if owed:         # whatever's guaranteed stays on the books as dead money
                self.waived.setdefault(tid, []).append((p.name, owed))
        p.team = 0
        p.info["faSince"] = self.today.isoformat()
        p.info["contractType"] = "freeAgent"
        for k in ("optionType", "optionYears") + tuple(f"year{i}" for i in range(1, C.YEARS + 1)):
            p.info[k] = ""
        if hasattr(p, "_contract"):
            del p._contract
        if tid == self.team and self.plan:
            self.plan["starters"] = [i for i in self.plan["starters"] if i != p.id]
            self.plan["bench"] = [i for i in self.plan["bench"] if i != p.id]
        self.confirm_release = None
        if camp_cut:                   # an Exhibit 10 cut from camp: he joins the affiliate
            self.camp_cut_to_affiliate(p, tid)

    def shift_contract_years(self):
        """New league year (July 1, after expiring deals are handled): year1 is always this season, so everyone's
        salaries slide over one column and the season that just ended drops off. The guarantee covers years in
        order, so last season's salary comes off it. Dead money slides the same way."""
        def num(v):
            v = (v or "").replace(",", "").replace("$", "").strip()
            return int(float(v)) if v else 0
        for p in self.league.players:
            info = p.info
            cols = [info.get(f"year{i}", "") or "" for i in range(1, C.YEARS + 1)]
            if not any(c.strip() for c in cols):
                continue
            gone = num(cols[0])
            info.update({f"year{i}": v for i, v in enumerate(cols[1:] + [""], 1)})
            if (info.get("guaranteed") or "").strip():
                info["guaranteed"] = str(max(0, num(info["guaranteed"]) - gone))
            left = sum(1 for c in cols[1:] if c.strip())
            if not left:
                info["optionType"] = info["optionYears"] = ""
            elif (info.get("optionYears") or "").strip():
                info["optionYears"] = str(min(left, num(info["optionYears"])))
            p.__dict__.pop("_contract", None)
        for tid, lst in self.waived.items():
            self.waived[tid] = [(name, {i - 1: v for i, v in owed.items() if i >= 1}) for name, owed in lst]
            self.waived[tid] = [(name, owed) for name, owed in self.waived[tid] if owed]
        C.FIRST_SEASON += 1

    def to_free_agency(self, p):
        """His deal is over: he leaves his team as a free agent (no dead money, nothing owed)."""
        self._lps = (None, None)   # rosters changed: positional strength needs a redo
        tid = p.team
        p.team = 0
        p.info["faSince"] = self.today.isoformat()
        p.info["contractType"] = "freeAgent"
        for k in ("optionType", "optionYears", "guaranteed", "signedDate", "twoWayThrough", "extensionDate",
                  "extensionType") + tuple(f"year{i}" for i in range(1, C.YEARS + 1)):
            p.info[k] = ""
        if hasattr(p, "_contract"):
            del p._contract
        if tid == self.team and self.plan:
            self.plan["starters"] = [i for i in self.plan["starters"] if i != p.id]
            self.plan["bench"] = [i for i in self.plan["bench"] if i != p.id]

    def retire(self, p):
        """Done playing. He leaves the active player list (so daily loops don't keep stepping over him)
        and is kept as a slim record in self.retired: bio, last team, his last season's stats and his career.
        His ratings are dropped, nothing uses them anymore."""
        last_team = p.team if p.team in self.teams else self.bird_team(p) or None
        if p.team in self.teams:
            self.to_free_agency(p)
        line = None
        for tid in self.teams:      # his stat line from the season that just ended (if he played)
            t = self.season_totals(tid)[0].get(p.id)
            if t and t["gp"]:
                line = dict(season=C.season_label(C.season_of(self.today - datetime.timedelta(days=1))),
                            team=abbr(tid), **t)
                break
        info = p.info
        now = [dict(r, num=str(p.number)) if p.number else r for r in self.season_rows(self.schedule).get(p.id, [])]
        career = self.career_of(p) + now
        self.retired.append(dict(
            id=p.id, name=p.name, retired=self.today.isoformat(), age=self.age(p),
            born="-".join(info.get(k, "") for k in ("birthYear", "birthMonth", "birthDay")),
            nationality=info.get("nationality", ""), height=info.get("height", ""),
            experience=self.experience(p), last_team=last_team, last_overall=round(p.overall),
            seasons=[line] if line else [],
            # his whole career (the sheet's seasons, the simmed ones, and this one if it isn't archived yet)
            career=career))
        self.jersey_check(p, career)             # his teams roll for retiring his number (gm_jerseys)
        c = self.player_to_staff(p)              # a coach's brain: maybe he goes into coaching (gm_staffmarket)
        if c is not None:
            from gm_staff import ROLE_NAMES
            self.transactions.append((self.today, f"{p.name} is going into coaching: he joins the staff pool "
                                                  f"(best fit: {ROLE_NAMES.get(c.role, c.role)})"))
        self.league.players.remove(p)
        self.out.pop(p.id, None)
        self.talks.pop(p.id, None)
        self.cooldown.pop(p.id, None)
        self.offer_sheets().pop(p.id, None)
        self._lps = (None, None)
        if self.plan:
            self.plan["starters"] = [i for i in self.plan["starters"] if i != p.id]
            self.plan["bench"] = [i for i in self.plan["bench"] if i != p.id]
            self.plan.get("injured_slots", {}).pop(p.id, None)

    def two_way_through(self, p):
        """Last season of his two-way deal (deals from the sheet run through this season)."""
        try:
            return int(p.info.get("twoWayThrough") or C.FIRST_SEASON)
        except ValueError:
            return C.FIRST_SEASON

    def big_rosters(self):
        """Offseason and preseason (July 1 to cut day): up to OFFSEASON_MAX players. After cut day: 15 + 3."""
        s = C.season_of(self.today)
        return self.today <= datetime.date(s, ROSTER_DEADLINE.month, ROSTER_DEADLINE.day)

    def average_salary(self):
        """League average salary this season (standard contracts), for Early Bird and cap holds."""
        if getattr(self, "_avg", (None,))[0] != self.today:
            i = self.season_index()
            sal = [C.contract(p).salary(i) for p in self.league.players
                   if p.team in self.teams and not C.contract(p).two_way and C.contract(p).salary(i)]
            self._avg = (self.today, sum(sal) / max(1, len(sal)))
        return self._avg[1]

    def last_salary(self, p):
        try:
            return int(float(p.info.get("lastSalary") or 0))
        except ValueError:
            return 0

    def bird_team(self, p):
        try:
            return int(p.info.get("birdTeam") or 0) if C.is_free_agent(p, self.teams) else 0
        except ValueError:
            return 0

    def bird(self, p, tid):
        """(kind, most he can be paid in year one) if team tid holds his Bird rights, else None."""
        if self.bird_team(p) != tid:
            return None
        kind = p.info.get("birdType") or "non"
        return kind, N.bird_limit(kind, self.last_salary(p), self.experience(p), self.average_salary())

    def hold_of(self, p):
        kind = p.info.get("birdType") or "non"
        hold = N.cap_hold(kind, self.last_salary(p), self.experience(p), self.average_salary())
        if self.rfa_team(p) and p.info.get("qoType") != "twoWay":     # restricted: the higher of his QO and his hold
            hold = max(hold, self.qualifying_offer(p))
        return hold

    def holds_list(self, tid):
        """Free agents whose Bird rights team tid holds. Indexed once, rebuilt after any roster move,
        new day or Bird rights change (bird_changed)."""
        key = (sim.Player.roster_version, len(self.league.players), self.today, self.__dict__.get("_bird_ver", 0))
        if self.__dict__.get("_holds_key") != key:
            idx = {}
            for p in self.league.players:
                t = self.bird_team(p)
                if t:
                    idx.setdefault(t, []).append(p)
            self._holds, self._holds_key = idx, key
        return list(self._holds.get(tid, ()))

    def bird_changed(self):
        self._bird_ver = self.__dict__.get("_bird_ver", 0) + 1

    def cap_holds(self, tid, but=None):
        """Cap holds on team tid's books (leave out `but`: his own hold doesn't block signing him)."""
        return sum(self.hold_of(p) for p in self.holds_list(tid) if p is not but)

    def renounce(self, p):
        """Give up his Bird rights: his cap hold comes off the books."""
        for k in ("birdTeam", "birdType", "lastSalary"):
            p.info[k] = ""
        self.clear_rfa(p)            # renouncing a restricted free agent pulls his qualifying offer too
        self.bird_changed()
        self.confirm_renounce = None

    def bird_type(self, p):
        """Bird rights by seasons with the team. No signed date = on the team at the start of the save,
        counted as full Bird (the sheet doesn't have how long he's been there)."""
        signed = (p.info.get("signedDate") or "").strip()
        if not signed:
            return "full"
        try:
            seasons = C.season_of(self.today - datetime.timedelta(days=1)) - C.season_of(datetime.date.fromisoformat(signed)) + 1
        except ValueError:
            return "full"
        return "full" if seasons >= 3 else "early" if seasons == 2 else "non"

    def expire_contracts(self):
        """New league year (July 1): anyone with no salary left becomes a free agent. Two-way deals
        run through their last season (deals from the sheet are treated as one-year). His old team
        keeps his Bird rights (not for two-way guys)."""
        season = C.season_of(self.today)
        gone, retired = [], []
        for p in self.league.players:
            if p.team not in self.teams:
                continue
            c = C.contract(p)
            if c.two_way:
                expired = season > self.two_way_through(p)
            else:
                expired = c.salary(season - C.FIRST_SEASON) == 0
            if expired:
                gone.append(p)
        for p in [p for p in gone if p.info.get("retiring")]:   # announced it after the Finals
            gone.remove(p)
            self.retire(p)
            retired.append(p)
        for p in [p for p in self.league.players if p.info.get("retiring") and p.team not in self.teams]:
            self.retire(p)          # announced it on a G League (or other league) deal: done too
            retired.append(p)
        for p in gone:
            c, tid = C.contract(p), p.team
            bird = None if c.two_way else (self.bird_type(p), c.salary(season - 1 - C.FIRST_SEASON))
            self.to_free_agency(p)
            if bird:
                p.info.update(birdTeam=str(tid), birdType=bird[0], lastSalary=str(bird[1]))
                self.bird_changed()
        self.retired_today = retired
        return gone

    # ----- contract options -----
    # Players opt out when they'd make more on the open market. Guys under 31 who are real players
    # will opt out for up to 10% less a year, because a new deal gets them more years of security.
    OPT_OUT_SECURITY = 0.10

    # Teams pick up a team option when he's worth the money to them. Rookie scale options get a lot
    # more slack (cheap young guys with upside: real teams pick up most of them).
    PICK_UP = dict(rookieScale=0.55, other=0.85)

    def option_open(self, p):
        """Can this option be decided right now? Only in the league year its deadline falls in."""
        dl = C.option_deadline(C.contract(p))
        return dl is not None and self.today <= dl and C.season_of(dl) == C.season_of(self.today)

    def exercise_option(self, p):
        """Option picked up (or opted into): that year becomes a normal guaranteed year."""
        c = C.contract(p)
        i = C.next_option(c)
        p.info["optionYears"] = str(c.option_years - 1)
        if c.option_years - 1 == 0:
            p.info["optionType"] = "none"
        p.info["guaranteed"] = str(max(c.guaranteed, sum(c.salaries[:i + 1])))
        del p._contract

    def decline_option(self, p):
        """Option declined (or opted out of): the deal ends after the year before it, he's a free agent July 1."""
        c = C.contract(p)
        i = C.next_option(c)
        for k in range(i, C.YEARS):
            p.info[f"year{k + 1}"] = ""
        p.info["optionType"], p.info["optionYears"] = "none", "0"
        p.info["guaranteed"] = str(min(c.guaranteed, sum(c.salaries[:i])))
        del p._contract
        self.confirm_decline = None

    def player_opts_out(self, p):
        c = C.contract(p)
        salary = c.salary(C.next_option(c))
        value = self.player_value(p, 0)          # what the whole league would pay him, not just his team
        market = N.market_salary(value, self.experience(p) + 1)
        if (self.exact_age(p) or 30) < 31 and value >= N.TALKS["legit"]:
            return market > salary * (1 - self.OPT_OUT_SECURITY)
        return market > salary

    def team_picks_up(self, p):
        c = C.contract(p)
        salary = c.salary(C.next_option(c))
        worth = N.market_salary(self.player_value(p), self.experience(p) + 1)
        return worth >= salary * self.PICK_UP["rookieScale" if c.type == "rookieScale" else "other"]

    def option_day(self):
        """End of a deadline day: every option due today gets decided. Players decide player options,
        teams decide team options. Yours you decide on the Contracts screen; if you didn't, your GM does."""
        counts = {"opted in": 0, "opted out": 0, "picked up": 0, "declined": 0}
        mine = []
        for p in self.league.players:
            if p.team not in self.teams or C.option_deadline(C.contract(p)) != self.today:
                continue
            c = C.contract(p)
            if c.option == "player":
                keep = not self.player_opts_out(p)
                word = "opted in" if keep else "opted out"
            else:
                keep = self.team_picks_up(p)
                word = "picked up" if keep else "declined"
            (self.exercise_option if keep else self.decline_option)(p)
            counts[word] += 1
            if p.team == self.team:
                mine.append(f"{p.name} {word}" + (" by your GM" if c.option == "team" else ""))
        if any(counts.values()):
            msg = "Option deadline: " + ", ".join(f"{n} {w}" for w, n in counts.items() if n)
            if mine:
                msg += ". Yours: " + ", ".join(mine)
            self.notice = (msg, self.today + datetime.timedelta(days=1))

    def my_options_due(self, within=14):
        """Your team options still to decide with a deadline in the next `within` days."""
        out = []
        for p in self.league.team(self.team):
            c = C.contract(p)
            if c.option == "team" and self.option_open(p) and (C.option_deadline(c) - self.today).days <= within:
                out.append(p)
        return out

    def trim_roster(self, tid):
        """Cut down to 15 standard + 3 two-way, lowest keep score first. Returns who got cut.
        Exhibit 10 guys who'd be cut compete with the two-ways for the two-way spots: the best ones
        get converted instead of cut (and the two-ways they beat out get waived)."""
        cut = []
        team = self.league.team(tid)
        standard = sorted((p for p in team if not C.contract(p).two_way), key=self.keep_score)
        going = standard[:max(0, len(standard) - STANDARD_MAX)]
        pool = [p for p in team if C.contract(p).two_way]
        pool += [p for p in going if C.contract(p).exhibit10 and self.two_way_ok(p)]
        pool.sort(key=lambda p: self.keep_score(p, True), reverse=True)
        stay = pool[:TWO_WAY_MAX]
        for p in stay:
            if not C.contract(p).two_way:
                self.make_two_way(p)
        for p in going + pool[TWO_WAY_MAX:]:
            if p not in stay and p not in cut:
                self.release(p)
                cut.append(p)
        return cut

    def cut_day_today(self):
        return cut_day(self.today)

    def two_way_ok(self, p):
        return self.experience(p) <= N.TWO_WAY_MAX_EXP

    def can_convert(self, p):
        """Exhibit 10 to two-way: before the season, young enough, and a two-way spot open."""
        return (C.contract(p).exhibit10 and self.big_rosters() and self.two_way_ok(p)
                and self.roster_counts(p.team)[1] < TWO_WAY_MAX)

    def make_two_way(self, p):
        """Exhibit 10 turned into a two-way for this season. No bonus, no cap hit."""
        p.info.update(contractType="twoWay", optionType="", optionYears="", guaranteed="",
                      twoWayThrough=str(C.season_of(self.today)))
        for i in range(1, C.YEARS + 1):
            p.info[f"year{i}"] = ""
        if hasattr(p, "_contract"):
            del p._contract
        self._lps = (None, None)
        if p.team == self.team:
            self.notice = (f"{p.name} is now on a two-way deal", self.today)

    # ----- two-way game limit -----
    def two_way_games(self, p):
        """Regular-season games he's been active for on his two-way deal this season."""
        tw = self.__dict__.get("tw_games")
        if not tw or tw.get("season") != C.season_of(self.today):
            return 0
        return tw["n"].get(str(p.id), 0)

    def count_two_way_game(self, p):
        season = C.season_of(self.today)
        tw = self.__dict__.get("tw_games")
        if not tw or tw.get("season") != season:
            tw = self.tw_games = dict(season=season, n={})
        tw["n"][str(p.id)] = tw["n"].get(str(p.id), 0) + 1
        return tw["n"][str(p.id)]

    def can_make_standard(self, p):
        """Two-way to a standard deal: a standard roster spot open."""
        return C.contract(p).two_way and p.team in self.teams and self.roster_counts(p.team)[0] < STANDARD_MAX

    def make_standard(self, p):
        """Two-way converted to a standard deal: a one-year minimum (he can play every game, playoffs too)."""
        tid = p.team
        self.sign(p, dict(kind="minimum", salary=N.minimum_for(self.experience(p)), years=1, option="none"), tid=tid)
        p.info["twoWayThrough"] = ""
        self.transactions.append((self.today, f"{abbr(tid)} converted {p.name} to a standard contract", "signing"))
        if tid == self.team:
            self.notice = (f"{p.name} is now on a standard contract", self.today)

    def two_way_limit_reached(self, p, tid):
        """He just hit the limit. AI teams convert him if he's in their top 10 and there's a spot; your team
        gets a notice (Contracts: Standard to convert him)."""
        if tid == self.team:
            aff = self.affiliate(tid)
            if aff and self.gleague_on(aff):      # out of NBA games: back to the affiliate
                self.send_down(p, quiet=True)
            self.notice = (f"{p.name} has used all {TWO_WAY_GAMES} two-way games and went down to the G League: convert "
                           f"him to a standard deal (Contracts) to keep playing him", self.today + datetime.timedelta(days=1))
            return
        top = sorted(self.league.team(tid), key=lambda q: -q.overall)[:10]
        if p in top and self.can_make_standard(p):
            self.make_standard(p)

    def end_of_camp(self):
        """Cut day is over: anyone still on a camp deal is on a regular non-guaranteed minimum."""
        for p in self.league.players:
            if p.team in self.teams and C.contract(p).camp:
                p.info["contractType"] = "minimum"
                del p._contract

    def fill_minimum(self, tid):
        """Under 14 standard after cut day: sign the best free agents who'd take a 1-year minimum
        (like 2K does). Returns who signed."""
        import free_agency as FA
        signed = []
        while self.roster_counts(tid)[0] < STANDARD_MIN:
            pool = [p for p in self.league.players if C.can_sign(p, self.teams) and not p.injured
                    and not p.info.get("retired") and self.rfa_team(p) in (0, tid) and p.id not in self.offer_sheets()
                    and FA.floor_for(self, p, tid, FA.market_for(self, p)[1]) <= N.minimum_for(self.experience(p))]
            if not pool:
                break
            p = max(pool, key=lambda q: self.player_value(q, tid))
            self.sign(p, dict(kind="minimum", salary=N.minimum_for(self.experience(p)), years=1, option="none"), tid=tid)
            self.transactions.append((self.today, f"{p.name} to {abbr(tid)} (minimum, roster fill)"))
            signed.append(p)
        return signed

    def over_limit(self, tid):
        std, two = self.roster_counts(tid)
        return std > STANDARD_MAX or two > TWO_WAY_MAX

    # ----- contracts -----
    def open_contracts(self):
        self.screen = "contracts"
        if self.contracts_team is None:
            self.contracts_team = self.team

    def season_index(self):
        """Which salary year (0 = year1 on the sheet) is the current season."""
        return C.season_of(self.today) - C.FIRST_SEASON

    def draw_contracts(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        tid = self.contracts_team
        if tid is None or sim.team_league(tid) not in dict(self.standings_league_options()):
            tid = self.contracts_team = self.team if self.team is not None else self.teams[0]
        TOP = sim.top_league()
        lg = sim.team_league(tid) or TOP
        teams = self.teams if lg == TOP else sorted(self.clubs.get(lg, []), key=lambda t: sim.TEAM_NAMES.get(t, ""))

        def pick_league(k):
            ts = self.teams if k == TOP else sorted(self.clubs.get(k, []), key=lambda t: sim.TEAM_NAMES.get(t, ""))
            mine = self.team if self.team in ts else (self.affiliate(self.team) if k != TOP and self.team in self.teams
                                                       else self.affiliate_of(self.team) if k == TOP else None)
            self.contracts_team = mine if mine in ts else ts[0]
        text(s, "League:", 32, 84, 16, SOFT, bold=True, h=44)
        text(s, "Team:", 332, 84, 16, SOFT, bold=True, h=44)
        self.team_dropdown(s, mouse, (390, 84, 260, 44), tid, teams, lambda tt: setattr(self, "contracts_team", tt), "contracts")
        self.choice_dropdown(s, mouse, (110, 84, 200, 44), lg, self.standings_league_options(), pick_league, "contracts_league")
        if lg != TOP:
            if DR.outside_kind(lg) == "college":
                return self.draw_college_contracts(s, mouse, tid)
            return self.draw_club_contracts(s, mouse, tid)
        color = team_color(tid)

        card = pygame.Rect(32, 144, W - 64, H - 144 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, color, (card.x + 24, card.y + 22, 8, 32))
        text(s, f"{sim.TEAM_NAMES[tid]} payroll", card.x + 44, card.y + 18, 28, TEXT, bold=True)

        first = self.season_index()
        players = [p for p in self.league.team(tid) if not C.is_free_agent(p, self.teams)]
        players.sort(key=lambda p: (C.contract(p).two_way, -C.contract(p).salary(first), p.name))
        waived = self.waived.get(tid, [])
        payroll = sum(C.contract(p).salary(first) for p in players) + sum(o.get(first, 0) for _, o in waived)
        std, two = self.roster_counts(tid)
        count_color = LOSS if std > STANDARD_MAX or two > TWO_WAY_MAX else SOFT
        text(s, f"{std}/{STANDARD_MAX} standard   ·   {two}/{TWO_WAY_MAX} two-way", card.x + 44 + font(28, True).size(f"{sim.TEAM_NAMES[tid]} payroll")[0] + 24,
             card.y + 27, 16, count_color, bold=True)

        # where the payroll sits against the cap lines
        M = C.LEAGUE_MONEY
        lines = [("Cap", M["cap"]), ("Tax", M["tax"]), ("1st apron", M["apron1"]), ("2nd apron", M["apron2"])]
        over = [name for name, v in lines if payroll > v]
        if not over:
            where = f"{C.money(M['cap'] - payroll, True)} under the cap"
        else:
            top = next(v for name, v in lines if name == over[-1])
            where = f"{C.money(payroll - top, True)} over the {over[-1].lower() if over[-1] != 'Cap' else 'cap'}"
        hold_total = self.cap_holds(tid)
        if hold_total:
            space = M["cap"] - payroll - hold_total
            where += f"   ·   holds {C.money(hold_total, True)} ({C.money(space, True)} space)" if space > 0 else f"   ·   holds {C.money(hold_total, True)}"
        text(s, f"{C.season_label(C.season_of(self.today))}:  {C.money(payroll, True)}   ·   {where}",
             card.right - 24, card.y + 26, 18, SOFT, align="right")

        # bar: payroll against cap / tax / aprons
        bar = pygame.Rect(card.x + 24, card.y + 66, card.width - 48, 14)
        low = 100_000_000                     # bar starts at $100M so the lines have room
        top = max(M["apron2"] * 1.1, payroll * 1.03)
        frac = lambda v: max(0.0, min(1.0, (v - low) / (top - low)))
        pygame.draw.rect(s, HEADER_BG, bar, border_radius=7)
        fill_w = int(bar.width * frac(payroll))
        bar_color = WIN if payroll <= M["cap"] else (color if payroll <= M["tax"] else LOSS)
        pygame.draw.rect(s, bar_color, (bar.x, bar.y, fill_w, bar.height), border_radius=7)
        for i, (name, v) in enumerate(lines):
            lx = bar.x + int(bar.width * frac(v))
            ly = bar.bottom + 6 + (i % 2) * 16      # every other label a row lower so close lines don't collide
            pygame.draw.line(s, TEXT, (lx, bar.y - 4), (lx, ly), 2 if i % 2 == 0 else 1)
            text(s, f"{name} {C.money(v, True)}", lx + 4, ly, 12, SOFT, bold=True)

        # table
        seasons = [C.FIRST_SEASON + first + i for i in range(C.SHOW_YEARS)]
        cols = [("AGE", 60), ("TYPE", 130)] + [(C.season_label(y), 150) for y in seasons] + [("TOTAL", 160)]
        name_w = card.width - 48 - sum(w for _, w in cols)
        y = card.y + 124
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 32))
        text(s, "PLAYER", card.x + 24, y, 14, TEXT, bold=True, h=32)
        cx = card.x + 24 + name_w
        for label, cw in cols:
            cx += cw
            text(s, label, cx - 8, y, 14, TEXT, bold=True, align="right", h=32)
        y += 32
        # rows shrink to fit the whole roster
        holds = self.holds_list(tid)
        row_h = max(18, min(26, (card.bottom - 76 - y) // max(1, len(players) + len(waived) + len(holds))))
        fs = 16 if row_h >= 24 else 14
        PLAYER_OPT, TEAM_OPT = hex_color("2E8B2E"), hex_color("1F5FD6")
        totals = [sum(C.contract(p).salary(first + i) for p in players) + sum(o.get(first + i, 0) for _, o in waived)
                  for i in range(C.SHOW_YEARS)]
        mine = tid == self.team
        for p in players:
            c = C.contract(p)
            if y + row_h > card.bottom - 70:
                break
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            name_rect = pygame.Rect(card.x + 16, y, name_w, row_h)
            if name_rect.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, name_rect, border_radius=4)
            nw = text(s, p.name, card.x + 24, y, fs, TEXT, bold=True, h=row_h)
            if p.info.get("retiring"):
                text(s, "retiring", card.x + 24 + nw + 10, y, fs - 3, LOSS, bold=True, h=row_h)
            self.buttons.append((name_rect, lambda pl=p: self.open_player(pl)))
            if mine:   # release button (click twice to confirm)
                sure = self.confirm_release == p.id
                rb = pygame.Rect(card.x + 24 + name_w - 96, y + 2, 84, row_h - 4)
                hover = rb.collidepoint(mouse)
                row_hover = card.x <= mouse[0] <= card.right and y <= mouse[1] < y + row_h
                if sure or row_hover:   # only shows on the row you're pointing at
                    pygame.draw.rect(s, LOSS if sure else (HEADER_BG if hover else CARD), rb, border_radius=5)
                    text(s, "Confirm" if sure else "Release", rb.centerx, rb.y, fs - 3, WHITE if sure else LOSS,
                         bold=True, align="center", h=rb.height)
                self.buttons.insert(0, (rb, (lambda pl=p: self.release(pl)) if sure
                                        else (lambda pl=p: setattr(self, "confirm_release", pl.id))))
                if self.can_convert(p) and row_hover:   # Exhibit 10: make him a two-way
                    tb = pygame.Rect(rb.x - 96, rb.y, 88, rb.height)
                    pygame.draw.rect(s, HEADER_BG if tb.collidepoint(mouse) else CARD, tb, border_radius=5)
                    text(s, "Two-way", tb.centerx, tb.y, fs - 3, hex_color("1F5FD6"), bold=True, align="center", h=tb.height)
                    self.buttons.insert(0, (tb, lambda pl=p: self.make_two_way(pl)))
                if self.can_make_standard(p) and row_hover and not self.big_rosters():   # two-way: make him standard
                    tb = pygame.Rect(rb.x - 104, rb.y, 96, rb.height)
                    pygame.draw.rect(s, HEADER_BG if tb.collidepoint(mouse) else CARD, tb, border_radius=5)
                    text(s, "Standard", tb.centerx, tb.y, fs - 3, hex_color("1F5FD6"), bold=True, align="center", h=tb.height)
                    self.buttons.insert(0, (tb, lambda pl=p: self.make_standard(pl)))
                if row_hover and not c.two_way:      # G League: send him down / bring him back
                    how, _ = self.can_assign(p)
                    down = p.__dict__.get("assigned")
                    if down or how:
                        tb = pygame.Rect(rb.x - 104, rb.y, 96, rb.height)
                        pygame.draw.rect(s, HEADER_BG if tb.collidepoint(mouse) else CARD, tb, border_radius=5)
                        label = "Recall" if down else "Rehab" if how == "rehab" else "Assign"
                        text(s, label, tb.centerx, tb.y, fs - 3, hex_color("1F5FD6"), bold=True, align="center", h=tb.height)
                        self.buttons.insert(0, (tb, (lambda pl=p: self.recall(pl)) if down
                                                else (lambda pl=p, r=how == "rehab": self.assign(pl, rehab=r))))
            if p.__dict__.get("assigned") and not c.two_way:    # where he is
                text(s, f"at {abbr(p.assigned)}", card.x + 24 + nw + 10, y, fs - 3, hex_color("1F5FD6"), bold=True, h=row_h)
            cx = card.x + 24 + name_w + 60
            text(s, self.age(p) if self.age(p) is not None else "-", cx - 8, y, fs, TEXT, align="right", h=row_h)
            cx += 130
            text(s, C.TYPE_NAMES.get(c.type, c.type), cx - 8, y, fs - 1, SOFT, align="right", h=row_h)
            left = 0
            row_hover = card.x <= mouse[0] <= card.right and y <= mouse[1] < y + row_h
            decide = mine and c.option == "team" and self.option_open(p)
            for i in range(C.SHOW_YEARS):
                cx += 150
                v = c.salary(first + i)
                if v:
                    opt = c.option_in(first + i)
                    if decide and first + i == C.next_option(c) and (row_hover or self.confirm_decline == p.id):
                        # pick up / decline this team option (decline asks for a second click)
                        sure = self.confirm_decline == p.id
                        up = pygame.Rect(cx - 146, y + 2, 68, row_h - 4)
                        no = pygame.Rect(cx - 74, y + 2, 68, row_h - 4)
                        pygame.draw.rect(s, HEADER_BG if up.collidepoint(mouse) else CARD, up, border_radius=5)
                        text(s, "Pick up", up.centerx, up.y, fs - 3, TEAM_OPT, bold=True, align="center", h=up.height)
                        pygame.draw.rect(s, LOSS if sure else (HEADER_BG if no.collidepoint(mouse) else CARD), no, border_radius=5)
                        text(s, "Confirm" if sure else "Decline", no.centerx, no.y, fs - 3, WHITE if sure else LOSS,
                             bold=True, align="center", h=no.height)
                        self.buttons.insert(0, (up, lambda pl=p: self.exercise_option(pl)))
                        self.buttons.insert(0, (no, (lambda pl=p: self.decline_option(pl)) if sure
                                                else (lambda pl=p: setattr(self, "confirm_decline", pl.id))))
                    else:
                        text(s, C.money(v), cx - 8, y, fs, PLAYER_OPT if opt == "player" else TEAM_OPT if opt == "team" else TEXT,
                             bold=bool(opt), align="right", h=row_h)
                    left += v
                elif i == 1 and mine and self.qo_open(p):
                    # restricted free agent to be: tender his qualifying offer or not (due June 29)
                    choice = p.info.get("qoChoice")
                    if row_hover:
                        tb = pygame.Rect(cx - 146, y + 2, 68, row_h - 4)
                        nb = pygame.Rect(cx - 74, y + 2, 68, row_h - 4)
                        pygame.draw.rect(s, TEAM_OPT if choice == "tender" else (HEADER_BG if tb.collidepoint(mouse) else CARD), tb, border_radius=5)
                        text(s, "Tender", tb.centerx, tb.y, fs - 3, WHITE if choice == "tender" else TEAM_OPT, bold=True, align="center", h=tb.height)
                        pygame.draw.rect(s, LOSS if choice == "decline" else (HEADER_BG if nb.collidepoint(mouse) else CARD), nb, border_radius=5)
                        text(s, "No QO", nb.centerx, nb.y, fs - 3, WHITE if choice == "decline" else LOSS, bold=True, align="center", h=nb.height)
                        self.buttons.insert(0, (tb, lambda pl=p: self.set_qo_choice(pl, "tender")))
                        self.buttons.insert(0, (nb, lambda pl=p: self.set_qo_choice(pl, "decline")))
                    else:
                        qo = self.qo_amount(p)
                        label = {"tender": f"QO {C.money(qo, True)}", "decline": "No QO"}.get(choice, f"QO? {C.money(qo, True)}")
                        text(s, label, cx - 8, y, fs - 1, LOSS if choice == "decline" else TEAM_OPT, bold=True, align="right", h=row_h)
                elif c.two_way and C.season_of(self.today) + i <= self.two_way_through(p):
                    text(s, "Two-way", cx - 8, y, fs - 1, SOFT, align="right", h=row_h)
            cx += 160
            if left:
                text(s, C.money(left), cx - 8, y, fs, TEXT, bold=True, align="right", h=row_h)
            y += row_h
        for name, owed in waived:
            if y + row_h > card.bottom - 70:
                break
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            text(s, name, card.x + 24, y, fs, OTHER_MONTH, bold=True, h=row_h)
            cx = card.x + 24 + name_w + 60 + 130
            text(s, "Waived", cx - 8, y, fs - 1, OTHER_MONTH, align="right", h=row_h)
            for i in range(C.SHOW_YEARS):
                cx += 150
                if owed.get(first + i):
                    text(s, C.money(owed[first + i]), cx - 8, y, fs, OTHER_MONTH, align="right", h=row_h)
            cx += 160
            text(s, C.money(sum(owed.values())), cx - 8, y, fs, OTHER_MONTH, bold=True, align="right", h=row_h)
            y += row_h
        for p in holds:   # unsigned free agents the team still holds Bird rights on
            if y + row_h > card.bottom - 70:
                break
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            text(s, p.name, card.x + 24, y, fs, HOLD_COLOR, bold=True, h=row_h)
            if mine:   # renounce (click twice): gives up his Bird rights, the hold comes off
                sure = self.confirm_renounce == p.id
                rb = pygame.Rect(card.x + 24 + name_w - 106, y + 2, 94, row_h - 4)
                row_hover = card.x <= mouse[0] <= card.right and y <= mouse[1] < y + row_h
                if sure or row_hover:
                    pygame.draw.rect(s, LOSS if sure else (HEADER_BG if rb.collidepoint(mouse) else CARD), rb, border_radius=5)
                    text(s, "Confirm" if sure else "Renounce", rb.centerx, rb.y, fs - 3, WHITE if sure else LOSS,
                         bold=True, align="center", h=rb.height)
                self.buttons.insert(0, (rb, (lambda pl=p: self.renounce(pl)) if sure
                                        else (lambda pl=p: setattr(self, "confirm_renounce", pl.id))))
            cx = card.x + 24 + name_w + 60 + 130
            text(s, "Cap hold", cx - 8, y, fs - 1, HOLD_COLOR, align="right", h=row_h)
            text(s, C.money(self.hold_of(p)), cx + 150 - 8, y, fs, HOLD_COLOR, align="right", h=row_h)
            y += row_h
        for p in self.rights_of(tid):   # draft rights: picks not signed yet, players stashed overseas
            if y + row_h > card.bottom - 70:
                break
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            text(s, p.name, card.x + 24, y, fs, RIGHTS_COLOR, bold=True, h=row_h)
            if mine:
                rb = pygame.Rect(card.x + 24 + name_w - 106, y + 2, 94, row_h - 4)
                if card.x <= mouse[0] <= card.right and y <= mouse[1] < y + row_h:
                    pygame.draw.rect(s, HEADER_BG if rb.collidepoint(mouse) else CARD, rb, border_radius=5)
                    text(s, "Decide", rb.centerx, rb.y, fs - 3, RIGHTS_COLOR, bold=True, align="center", h=rb.height)
                self.buttons.insert(0, (rb, lambda pl=p: self.open_rights(pl)))
            cx = card.x + 24 + name_w + 60 + 130
            text(s, "Stashed" if self.stashed(p) else "Draft rights", cx - 8, y, fs - 1, RIGHTS_COLOR, align="right", h=row_h)
            y += row_h
        # totals
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 30))
        text(s, "Team total", card.x + 24, y, 15, TEXT, bold=True, h=30)
        cx = card.x + 24 + name_w + 60 + 130
        for v in totals:
            cx += 150
            if v:
                text(s, C.money(v), cx - 8, y, 15, TEXT, bold=True, align="right", h=30)
        cx += 160
        text(s, C.money(sum(totals)), cx - 8, y, 15, TEXT, bold=True, align="right", h=30)
        # key
        ky = card.bottom - 30
        kx = card.x + 24
        kx += text(s, "Player option", kx, ky, 14, PLAYER_OPT, bold=True) + 24
        kx += text(s, "Team option", kx, ky, 14, TEAM_OPT, bold=True) + 24
        kx += text(s, "Two-way players don't count against the cap", kx, ky, 14, SOFT) + 24
        if waived:
            kx += text(s, "Waived: money still owed, counts against the cap", kx, ky, 14, OTHER_MONTH) + 24
        if holds:
            kx += text(s, "Cap hold: eats cap space until he signs or is renounced", kx, ky, 14, HOLD_COLOR) + 24
        if self.rights_of(tid):
            kx += text(s, "Draft rights: no cap hit until he signs", kx, ky, 14, RIGHTS_COLOR) + 24
        if mine and any(C.contract(p).option == "team" and self.option_open(p) for p in players):
            kx += text(s, "Point at a blue salary to decide a team option", kx, ky, 14, SOFT) + 24
        if mine and any(self.qo_open(p) for p in players):
            text(s, "QO: tender a qualifying offer to make him a restricted free agent (due June 29)", kx, ky, 14, SOFT)

    def team_payroll(self, tid):
        cache = self.__dict__.get("_payroll_cache")     # only on during AI trade talks (see ai_trades.day)
        if cache is not None:
            key = (tid, sim.Player.roster_version, len(self.league.players))
            if key not in cache:
                cache[key] = self._team_payroll(tid)
            return cache[key]
        return self._team_payroll(tid)

    def _team_payroll(self, tid):
        first = self.season_index()
        players = [p for p in self.league.team(tid) if not C.is_free_agent(p, self.teams)]
        return sum(C.contract(p).salary(first) for p in players) + sum(o.get(first, 0) for _, o in self.waived.get(tid, []))
