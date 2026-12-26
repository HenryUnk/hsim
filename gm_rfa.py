"""Restricted free agency (2023 CBA, kept simple).

Who: a first-round pick finishing his rookie deal, or anyone with 3 or fewer seasons in the league (counting the
one just played) whose deal is ending, two-way guys included. Not a player finishing a qualifying offer.

Qualifying offer (QO), decided June 29 (the option deadline). His team tenders it to keep him restricted:
  first-rounder   his 4th-year salary times 130% (1st pick) up to 150% (30th pick), by where he was drafted.
                  Starter criteria (41 starts or 2,000 minutes last season) move it:
                    a top-14 pick who missed them gets the 15th pick's QO,
                    a pick from 10 to 30 who met them gets at least the 9th pick's QO.
  anyone else     125% of his last salary, or the next season's minimum plus $200K, whichever is higher. One who met
                  the starter criteria gets at least the 21st pick's QO.
  two-way         another one-year two-way deal.
AI teams tender anyone they'd want back at about that price. Yours you decide on the Contracts screen (your GM does
it if you don't). No QO: he's an unrestricted free agent.

July 1 he's a free agent tagged RFA. His team keeps his cap hold (the higher of his QO and his usual hold) and can
re-sign him like any of its free agents. Another team can sign him to an offer sheet (up to 4 years); his team then
has 2 days to match (keep him on exactly those terms) or lose him for nothing. A matched player can't be traded for a
year. Other AI teams only bother with an offer sheet when they think their price is close to more than his team
would pay (otherwise they'd just get matched, with their cap space tied up meanwhile), so most RFAs re-sign or get
matched and only a few offer sheets go through each summer. An offer sheet on your player holds the calendar until
you decide. Still unsigned on Oct 1 (training camp): he signs his QO, plays a year and is unrestricted next summer.
Left out: poison pills and the Arenas rule (offer sheet limits for 2-year players)."""

from game_common import *

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too

RFA = dict(
    service=3,             # seasons in the league (including the one just played) to still be restricted
    qo_low=1.30,           # 1st pick's QO: 130% of his 4th-year salary...
    qo_high=1.50,          # ...30th pick's: 150%
    other=1.25,            # everyone else: 125% of his last salary...
    other_bonus=200_000,   # ...or the minimum + $200K
    starts=41,             # starter criteria: 41 starts...
    minutes=2000,          # ...or 2,000 minutes
    tender=0.60,           # AI: tender him if he's worth at least 60% of his QO to them (it's one year, and it keeps his rights)
    two_way_value=72.0,    # AI: tender a two-way guy whose player value is at least this
    sheet_years=4,         # offer sheets: 4 years at most
    keep=1.25,             # his team pays up to 25% over what he'd be worth to it on the open market to keep a guy
                           # it drafted or developed (it knows him, it doesn't want to lose him for nothing)
    sheet_reach=0.90,      # another team makes an offer sheet if its price is at least 90% of that (or it's not worth it)
    match_days=2,
    matched_months=12,     # a matched player can't be traded for a year
)


class RFAMixin:
    # ----- who's restricted, and his QO -----
    def rfa_team(self, p):
        try:
            return int(p.info.get("rfaTeam") or 0)
        except ValueError:
            return 0

    def qualifying_offer(self, p):
        try:
            return int(float(p.info.get("qualifyingOffer") or 0))
        except ValueError:
            return 0

    def clear_rfa(self, p):
        for k in ("rfaTeam", "qualifyingOffer", "qoType", "qoChoice"):
            p.info[k] = ""

    def restricted_candidate(self, p):
        """His deal ends this season and he'd be restricted: 'rookie' / 'standard' / 'twoWay', else None."""
        if p.team not in self.teams or p.info.get("retiring") or p.info.get("retired"):
            return None
        c = C.contract(p)
        season = C.season_of(self.today)
        if c.two_way:
            ends = self.two_way_through(p) == season
        else:
            ends = c.salaries and c.last_season() == season and c.option_years == 0
        if not ends or c.type in ("qualifyingOffer", "exhibit10", "exhibit9"):
            return None
        if c.type == "rookieScale":
            return "rookie"
        if self.experience(p) + 1 > RFA["service"]:
            return None
        return "twoWay" if c.two_way else "standard"

    def draft_slot(self, p):
        """Where he was picked: draftPick if the game drafted him, else read off his rookie-scale salary."""
        try:
            return int(p.info.get("draftPick") or 0) or self._slot_from_salary(p)
        except ValueError:
            return self._slot_from_salary(p)

    def _slot_from_salary(self, p):
        c = C.contract(p)
        y4 = c.salary(c.years - 1)
        start = C.FIRST_SEASON + c.years - 4
        return min(range(1, 31), key=lambda k: abs(DR.rookie_salaries(k, start)[3] - y4))

    def starter_criteria(self):
        """Player ids who met the starter criteria in the regular season just played (kept for the day)."""
        got = self.__dict__.get("_starters")
        if got and got[0] == (self.today, id(self.schedule)):
            return got[1]
        tot = {}
        for g in self.schedule:
            res = g["result"]
            if not res or g.get("playoff") or g.get("playin"):
                continue
            for side in (res.home, res.away):
                for pid, b in side.box.items():
                    t = tot.setdefault(pid, [0, 0.0])
                    t[0] += b.gs
                    t[1] += b.sec / 60
        out = {pid for pid, (gs, mins) in tot.items() if gs >= RFA["starts"] or mins >= RFA["minutes"]}
        self._starters = ((self.today, id(self.schedule)), out)
        return out

    def qo_amount(self, p, starters=None):
        kind = self.restricted_candidate(p)
        if kind == "twoWay":
            return N.TWO_WAY_SALARY
        c = C.contract(p)
        starter = p.id in (starters if starters is not None else self.starter_criteria())
        if kind == "rookie":
            start = C.FIRST_SEASON + c.years - 4
            pct = lambda k: RFA["qo_low"] + (RFA["qo_high"] - RFA["qo_low"]) * (k - 1) / 29
            of = lambda k: int(DR.rookie_salaries(k, start)[3] * pct(k))
            k = self.draft_slot(p)
            qo = int(c.salary(c.years - 1) * pct(k))
            if k <= 14 and not starter:
                return of(15)
            if 10 <= k and starter:
                return max(qo, of(9))
            return qo
        season = C.season_of(self.today)
        grow = C.money_for(season + 1)["cap"] / C.money_for(season)["cap"]
        qo = max(int(c.salary(c.years - 1) * RFA["other"]),
                 int((N.minimum_for(self.experience(p) + 1) + RFA["other_bonus"]) * grow))
        if starter:
            qo = max(qo, int(DR.rookie_salaries(21, season - 3)[3] * (RFA["qo_low"] + 0.2 * 20 / 29)))
        return qo

    def would_tender(self, p, qo, kind):
        tid = p.team
        value = self.player_value(p, tid)
        if kind == "twoWay":
            return value >= RFA["two_way_value"]
        season = C.season_of(self.today)
        grow = C.money_for(season + 1)["cap"] / C.money_for(season)["cap"]
        worth = N.market_salary(value, self.experience(p) + 1) * grow
        return worth >= qo * RFA["tender"]

    def qo_open(self, p):
        """You can still decide his QO (his last season, through June 29)."""
        if p.team != self.team or not self.restricted_candidate(p):
            return False
        return self.today <= datetime.date(C.season_of(self.today) + 1, *C.OPTION_DAY)

    def set_qo_choice(self, p, choice):
        p.info["qoChoice"] = choice

    def my_qos_due(self, within=14):
        dl = datetime.date(C.season_of(self.today) + 1, *C.OPTION_DAY)
        if not 0 <= (dl - self.today).days <= within:
            return []
        return [p for p in self.league.team(self.team) if self.qo_open(p) and not p.info.get("qoChoice")]

    def qo_day(self):
        """June 29, end of the day: every team decides its qualifying offers."""
        if (self.today.month, self.today.day) != C.OPTION_DAY:
            return
        starters = self.starter_criteria()
        tendered, mine = 0, []
        for p in self.league.players:
            kind = self.restricted_candidate(p)
            if not kind:
                continue
            qo = self.qo_amount(p, starters)
            choice = p.info.get("qoChoice") if p.team == self.team else None
            yes = choice == "tender" if choice else self.would_tender(p, qo, kind)
            p.info["qoChoice"] = ""
            if yes:
                p.info.update(rfaTeam=str(p.team), qualifyingOffer=str(qo), qoType="twoWay" if kind == "twoWay" else "standard")
                tendered += 1
            if p.team == self.team:
                mine.append(f"{p.name} {'tendered' if yes else 'not tendered'}" + ("" if choice else " by your GM"))
        if tendered or mine:
            msg = f"Qualifying offers: {tendered} players will be restricted free agents"
            if mine:
                msg += ". Yours: " + ", ".join(mine)
            self.notice = (msg, self.today + datetime.timedelta(days=1))

    # ----- offer sheets -----
    def offer_sheets(self):
        return self.__dict__.setdefault("_offer_sheets", {})

    def match_ceiling(self, p, tid):
        """The most team tid would pay to keep him, matching an offer sheet (0 = they wouldn't)."""
        o = FA.team_offer(self, p, tid)
        if not o:
            return 0
        bird = self.bird(p, tid)
        top = bird[1] if bird else o[0]
        return int(min(top, o[0] * RFA["keep"]))

    def resolve_sheet(self, p, match):
        """His team matches (keeps him on the sheet's terms) or lets him go to the team that signed him."""
        s = self.offer_sheets().pop(p.id)
        orig, to, d = s["orig"], s["tid"], s["deal"]
        talking = self.talks.get(p.id)
        if match:
            self.sign(p, dict(d, kind="veteran"), tid=orig)
            p.info["matchedDate"] = self.today.isoformat()
            text_ = f"{abbr(orig)} matched {abbr(to)}'s offer sheet for {p.name} ({d['years']} yr, {C.money(sum(N.contract_salaries(d['salary'], d['years'])), True)})"
            if talking and to == self.team:
                talking.thread.append(("agent", f"{self.team_name(orig)} matched. He's staying there. Sorry, we tried."))
                talking.done = "gone"
                talking.gone_to = orig
        else:
            if to != self.team and (len(FA.real_roster(self, to)) >= FA.FA["roster"] or self.roster_spots(to) <= 0):
                cut = FA.room_for(self, p, to)          # full roster: the end-of-bench guy goes
                if cut:
                    self.release(cut)
                    self.transactions.append((self.today, f"{abbr(to)} waived {cut.name}"))
            self.sign(p, d, tid=to)
            text_ = f"{abbr(orig)} didn't match: {p.name} to {abbr(to)} ({d['years']} yr, {C.money(sum(N.contract_salaries(d['salary'], d['years'])), True)})"
            if talking and to == self.team:
                talking.thread.append(("agent", f"They didn't match. He's yours!"))
                talking.done = "signed"
        if talking and not talking.done and to != self.team:
            talking.done, talking.gone_to = "gone", (orig if match else to)
            talking.thread.append(("agent", f"Heads up, it's done: he's with {self.team_name(talking.gone_to)}."))
        self.transactions.append((self.today, text_))
        if self.team in (orig, to):
            self.notice = (text_, self.today)
        if self.screen == "offersheet":
            self.screen = "calendar"
        return text_

    def sheet_day(self):
        """End of the day: your offer sheets reach their 2-day mark and the AI team decides."""
        for pid, s in list(self.offer_sheets().items()):
            if s["orig"] != self.team and s["due"] <= self.today:
                p = next((q for q in self.league.players if q.id == pid), None)
                if p is None:
                    self.offer_sheets().pop(pid)
                    continue
                self.resolve_sheet(p, self.match_ceiling(p, s["orig"]) >= s["deal"]["salary"])

    def my_sheet(self):
        """An offer sheet on one of your players, waiting for you (it holds the calendar)."""
        for pid, s in self.offer_sheets().items():
            if s["orig"] == self.team:
                return pid
        return None

    def open_offer_sheet(self):
        self.screen = "offersheet"

    def draw_offer_sheet(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        pid = self.my_sheet()
        if pid is None:
            self.screen = "calendar"
            return
        p = self.player_by_id(pid)
        sh = self.offer_sheets()[pid]
        d = sh["deal"]
        sal = N.contract_salaries(d["salary"], d["years"])
        card = pygame.Rect(W // 2 - 420, 140, 840, 560)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, team_color(sh["tid"]), (card.x + 24, card.y + 26, 8, 32))
        text(s, f"Offer sheet: {p.name}", card.x + 44, card.y + 22, 28, TEXT, bold=True)
        y = card.y + 76
        lines = [f"The {self.team_name(sh['tid'])} signed {p.name} ({self.age(p)}, {self.shown_ovr(p)} overall) to an offer sheet.",
                 "Match it and he stays on exactly these terms. Let him go and you get nothing back.",
                 "A matched player can't be traded for a year."]
        for l in lines:
            text(s, l, card.x + 44, y, 17, SOFT)
            y += 28
        y += 16
        for i, v in enumerate(sal):
            season = C.season_label(C.season_of(self.today) + i)
            text(s, f"{season}   {C.money(v)}" + ("   (player option)" if d.get("option") == "player" and i == len(sal) - 1 else ""),
                 card.x + 44, y, 20, TEXT, bold=True)
            y += 32
        text(s, f"Total {C.money(sum(sal))} over {d['years']} year{'s' if d['years'] > 1 else ''}", card.x + 44, y + 6, 18, TEXT, bold=True)
        y += 50
        pay = self.team_payroll(self.team)
        text(s, f"Your payroll {C.money(pay, True)} now, {C.money(pay + sal[0], True)} if you match "
                f"(tax line {C.money(C.LEAGUE_MONEY['tax'], True)})", card.x + 44, y, 16, SOFT)
        color = team_color(self.team)
        self.button(s, mouse, (card.x + 44, card.bottom - 90, 360, 56), "Match", lambda: self.resolve_sheet(p, True),
                    color, color, WHITE, 20, 10)
        self.button(s, mouse, (card.right - 404, card.bottom - 90, 360, 56), "Let him go",
                    lambda: self.resolve_sheet(p, False), HEADER_BG, LINE, LOSS, 20, 10)

    # ----- training camp: unsigned RFAs take their QO -----
    def take_qos(self):
        took = []
        for p in list(self.league.players):
            tid = self.rfa_team(p)
            if not tid or not C.is_free_agent(p, self.teams) or p.id in self.offer_sheets():
                continue
            two = p.info.get("qoType") == "twoWay"
            if two and self.roster_counts(tid)[1] >= TWO_WAY_MAX:
                self.clear_rfa(p)         # no two-way spot left: the tender is gone, he's unrestricted
                continue
            qo = self.qualifying_offer(p)
            self.sign(p, dict(kind="twoWay" if two else "veteran", salary=qo, years=1, option="none"), tid=tid)
            if not two:
                p.info["contractType"] = "qualifyingOffer"
                p.__dict__.pop("_contract", None)
            took.append(f"{p.name} ({abbr(tid)})")
            self.transactions.append((self.today, f"{p.name} signed his qualifying offer with {abbr(tid)} ({C.money(qo, True)}, 1 yr)"))
        if took:
            self.notice = ("Signed their qualifying offers: " + ", ".join(took[:4]) + (f" +{len(took) - 4} more" if len(took) > 4 else ""),
                           self.today)
