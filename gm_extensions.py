"""Contract extensions (2023 CBA, kept simple).

Who can be extended:
  rookie   a first-round pick in the last year of his rookie deal (his 4th-year option picked up). Window: July 6
           (end of the moratorium) to the day before opening night. Up to 5 new years, up to the max. Not extended
           by then: he plays out the year and is a free agent next summer.
  veteran  any other standard deal (not two-way, camp or minimum) signed or last extended at least 2 years ago, with
           no option still to decide. Any time until June 30 of his last season. The new deal plus what's left on
           the old one can't run past 5 seasons. First year up to 140% of his current salary (or of the league
           average salary, whichever is higher), and never over the max.
Raises: 8% a year on rookie extensions (nearly all of them are built that way), 5% on veteran ones (like every
other deal here). Left out for now: the Rose rule (30% rookie max for award winners) and supermax extensions.

How a deal gets done (the AI teams, and your players when you text their agent):
  what he wants   his open market price for the season the new deal starts (the cap grows, so the money does too),
                  less a little for the security of signing early (EXT["security"]), and the market discount
                  (a little less to stay in a big market, a little more in a small one; see negotiation.market_pull).
                  No contender or role discount: he can still pick his team next summer. Confident guys take none of that discount: they bet on themselves.
  do they want to  a roll, once a season per player (ext_chance): bar = 83 + 1 x (age - 28) (no age part before
                  28), chance = 50% + 8% x (overall + fit - bar). Fit from the real 2025-26 extensions: good young
                  guys mostly get done, past 28 you have to be really good, a system guy the team likes (fit) can
                  still sneak in. Numbers on the leagues tab (extensionBar, extensionAge, extensionAgeRate,
                  extensionSpread)
  what they'd pay his market price the way his team values him (fit, direction), less a little for committing early
                  (EXT["caution"]), if the money fits under the owner's budget the year the deal starts (same budget
                  as re-signing their own free agents)
  the limit       if he wants more than the rules let them pay him (140% / the max), there's no extension: he waits
                  for free agency. That's why underpaid players almost never extend.
AI teams settle each eligible player once on a check-in day (July 6, Sept 15 for rookies, the 1st of every other
month for veterans). A deal gets a hidden signing day: easy deals (team would pay well above his number) tend to sign
early, close ones go late, most rookie deals land near the deadline. On that day it's checked again (traded, waived,
the numbers don't work anymore: off). No deal: the reason is kept (player page) and he's looked at again next time."""

from game_common import *
import league_rules

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too

EXT = dict(
    years_total=5,          # veteran: what's left on his deal plus the new years
    vet_left=2,             # veteran: talks only start with 2 seasons or fewer left (this one included). The rules
                            # allow earlier, but almost nobody does it: the team can't add many years and he gives up leverage
    rookie_years=5,         # rookie: most new years
    first_raise=1.40,       # veteran: first new year up to 140% of his current salary (or the average salary)
    rookie_raise=0.08,
    veteran_raise=0.05,
    anniversary=2,          # veteran: years after signing (or his last extension) before he can extend
    security=0.06,          # up to 6% off for signing early (none for the most confident players)
    caution=0.06,           # teams want a discount too for committing early (they could wait and see): a deal needs
                            # one side to give, so it happens when the team values him above his market (fit, a core
                            # piece) or he takes less for the security
    rookie_long=85.0,       # team's value of him for a 5-year rookie extension (80+: 4 years, below: 3)
    rookie_mid=80.0,
    vet_horizon=60,         # a veteran deal agreed on a check-in day signs within this many days
    late=0.2,               # signing day spread: u ** (late + slack * margin), small = late, big = early
    slack=8.0,
    rookie_slack=2.0,       # rookie deals: most go late even when they're easy (real deadline rush)
)
SMALL = dict(years=4, first=1.20, raise_=0.05)   # inside these: a "small" extension, no trade restriction (trades.py)
CHECK_ROOKIE_AGAIN = (9, 15)


class ExtensionsMixin:
    # ----- who's eligible -----
    def ext_kind(self, p, day=None):
        """'rookie' / 'veteran' if he can be extended on this day, else None."""
        day = day or self.today
        if p.team not in self.teams or p.info.get("retiring") or p.info.get("retired"):
            return None
        c = C.contract(p)
        i = C.season_of(day) - C.FIRST_SEASON
        if not c.salaries or c.salary(i) <= 0 or c.two_way or c.camp or c.type in ("minimum", "freeAgent", ""):
            return None
        if C.next_option(c) is not None and c.option_years > 0:
            return None                     # an option still to decide
        if FA.moratorium(day):
            return None
        if c.type == "rookieScale":
            if c.years - 1 != i:
                return None                 # only in the last year of the rookie deal
            return "rookie" if day <= self.rookie_deadline(day) else None
        if c.years - i > EXT["vet_left"]:
            return None                     # too much left on his deal for either side to bother yet
        last = self.last_signed(p)
        if last and day < self.add_years(last, EXT["anniversary"]):
            return None
        return "veteran"

    def last_signed(self, p):
        days = []
        for k in ("signedDate", "extensionDate"):
            try:
                days.append(datetime.date.fromisoformat((p.info.get(k) or "").strip()))
            except ValueError:
                pass
        return max(days) if days else None      # no date: on his deal since before the save, counts as long enough

    @staticmethod
    def add_years(d, n):
        try:
            return d.replace(year=d.year + n)
        except ValueError:                       # Feb 29
            return d.replace(year=d.year + n, day=28)

    def rookie_deadline(self, day=None):
        """Day before opening night of this season."""
        s = C.season_of(day or self.today)
        return datetime.date(s, ROSTER_DEADLINE.month, ROSTER_DEADLINE.day)

    def ext_deadline(self, p):
        kind = self.ext_kind(p)
        if kind == "rookie":
            return self.rookie_deadline()
        if kind == "veteran":
            return datetime.date(C.contract(p).last_season() + 1, 6, 30)
        return None

    # ----- the numbers -----
    def committed(self, tid, i, but=None):
        """Team tid's salary already on the books for season index i (dead money too)."""
        return (sum(C.contract(q).salary(i) for q in self.league.team(tid) if q is not but and not C.contract(q).two_way)
                + sum(o.get(i, 0) for _, o in self.waived.get(tid, [])))

    def ext_terms(self, p, tid=None):
        """Everything about extending him with team tid (default: his team): dict(kind, want, limit, team_price, years,
        option, raise_, start, ok, margin, reason)."""
        tid = p.team if tid is None else tid
        kind = self.ext_kind(p)
        c = C.contract(p)
        now = C.season_of(self.today)
        start = C.FIRST_SEASON + c.years                       # first season of the new deal
        grow = C.money_for(start)["cap"] / C.money_for(now)["cap"]
        exp = self.experience(p) + (start - now)
        age = (self.exact_age(p) or 27) + (start - now)
        lo = int(N.minimum_for(exp) * grow)
        market = int(N.market_salary(self.player_value(p, 0), exp) * grow)
        want = market                       # no contender / role discounts: he can still pick his team in free agency
        conf = max(0.0, min(1.0, (p.s("confidence") - 50) / 45))
        want = max(lo, int(want * (1 - EXT["security"] * (1 - conf)) * (1 - N.market_pull(sim.market_size(tid)))))
        top = int(N.maximum_for(exp) * grow)
        i = self.season_index()
        if kind == "rookie":
            limit = top
        else:
            limit = min(top, int(EXT["first_raise"] * max(c.salary(c.years - 1), self.average_salary())))
        value = self.player_value(p, tid)
        team_price = int(N.market_salary(value, exp) * grow * (1 - EXT["caution"]))
        if kind == "rookie":
            years = EXT["rookie_years"] if value >= EXT["rookie_long"] else 4 if value >= EXT["rookie_mid"] else 3
        else:
            years = max(1, min(EXT["years_total"] - (c.years - i), N.preferred_years(age)))
        option = "player" if self.player_value(p, 0) >= FA.FA["star_option"] and years >= 3 else "none"
        out = dict(kind=kind, want=want, limit=limit, team_price=team_price, years=years, option=option, start=start,
                   raise_=EXT["rookie_raise"] if kind == "rookie" else EXT["veteran_raise"], minimum=lo, market=market,
                   ok=False, margin=(team_price - want) / max(1, want), reason="")
        a, m = abbr(tid), lambda v: C.money(v, True)
        if kind is None:
            out["reason"] = "not eligible"
        elif want > limit:
            out["reason"] = f"he wants {m(want)}, {a} can only offer {m(limit)}: he'll wait for free agency"
        elif tid != self.team and not self.ext_wanted(p, tid):
            out["reason"] = f"{a} isn't ready to commit (they'd let him test free agency)"
        elif team_price < want:
            out["reason"] = f"{a} would go to {m(team_price)}, he wants {m(want)}"
        elif self.committed(tid, start - C.FIRST_SEASON, p) + want > self.payroll_target(tid) * grow + FA.bird_stretch(self, tid):
            out["reason"] = f"{a} can't fit {m(want)} under its budget for {C.season_label(start)}"
        else:
            out["ok"] = True
        return out

    def ext_chance(self, p, tid):
        """How likely team tid wants to extend him: 50% + spread x (overall + fit - bar), bar rising with age."""
        bar, from_age, rate, spread = league_rules.extension_rules(sim.team_league(tid))
        age = self.exact_age(p) or 27
        fit = V.fit(p, self.team_profile(tid, p.id if p.team == tid else None), self.league_skills())
        margin = p.overall + fit - (bar + rate * max(0.0, age - from_age))
        return max(0.0, min(1.0, 0.5 + spread * margin))

    def ext_wanted(self, p, tid):
        """One roll per player per season (the same all season: passing once means waiting until next year)."""
        u = random.Random(hash((p.id, tid, C.season_of(self.today), 73))).random()
        return u < self.ext_chance(p, tid)

    # ----- signing it -----
    def extend(self, p, d, tid=None):
        """New years added after his current deal (d: salary, years, option, raise_, ext_kind)."""
        c = C.contract(p)
        tid = p.team if tid is None else tid
        last = c.salary(c.years - 1)
        new = N.contract_salaries(d["salary"], d["years"], d.get("raise_"))
        for k, v in enumerate(new):
            p.info[f"year{c.years + k + 1}"] = str(v)
        opt = d.get("option", "none")
        p.info["optionType"] = opt if opt != "none" else "none"
        p.info["optionYears"] = "1" if opt != "none" else "0"
        p.info["guaranteed"] = str(sum(c.salaries) + sum(new) - (new[-1] if opt != "none" else 0))
        p.info["contractType"] = "veteran"
        p.info["extensionDate"] = self.today.isoformat()
        if d.get("ext_kind") == "rookie":
            p.info["extensionType"] = "rookie"
        else:
            total = c.years - self.season_index() + d["years"]
            small = total <= SMALL["years"] and d["salary"] <= last * SMALL["first"] and d.get("raise_", N.RAISE) <= SMALL["raise_"]
            p.info["extensionType"] = "small" if small else "veteran"
        del p._contract
        self.__dict__.setdefault("ext_pending", {}).pop(p.id, None)
        self.__dict__.setdefault("ext_notes", {}).pop(p.id, None)
        text_ = f"{abbr(tid)} extended {p.name} ({d['years']} yr, {C.money(sum(new), True)})"
        self.transactions.append((self.today, text_))
        if tid == self.team:
            self.notice = (f"Extended {p.name}: {d['years']} more yr{'s' if d['years'] > 1 else ''}, {C.money(sum(new), True)}",
                           self.today)
        return text_

    # ----- the AI teams, every day -----
    def check_in_day(self, day):
        """(rookies, veterans) looked at today?"""
        md = (day.month, day.day)
        july6 = md == FA.MORATORIUM
        return (july6 or md == CHECK_ROOKIE_AGAIN), (july6 or (day.day == 1 and day.month != 7))

    def extension_day(self):
        """End of the day: AI check-ins, deals reaching their signing day, and your reminders. Returns news texts."""
        pending = self.__dict__.setdefault("ext_pending", {})
        notes = self.__dict__.setdefault("ext_notes", {})
        news = []
        rookies, vets = self.check_in_day(self.today)
        if rookies or vets:
            rng = random.Random(hash((self.today.toordinal(), 41)))
            mine = []
            for p in self.league.players:
                kind = self.ext_kind(p)
                if not kind or not (rookies if kind == "rookie" else vets) or p.id in pending:
                    continue
                if p.team == self.team:
                    mine.append(p)
                    continue
                t = self.ext_terms(p)
                if not t["ok"]:
                    notes[p.id] = (self.today, t["reason"])
                    continue
                end = self.rookie_deadline() if kind == "rookie" else \
                    min(self.today + datetime.timedelta(days=EXT["vet_horizon"]), self.ext_deadline(p))
                span = max(1, (end - self.today).days)
                f = rng.random() ** (EXT["late"] + EXT["rookie_slack" if kind == "rookie" else "slack"] * max(0.0, t["margin"]))
                pending[p.id] = dict(tid=p.team, day=self.today + datetime.timedelta(days=min(span, 1 + int(f * span))),
                                     kind=kind)
                notes[p.id] = (self.today, "talks going well")
            self.ext_remind(mine)
        for pid, d in list(pending.items()):
            if d["day"] > self.today:
                continue
            del pending[pid]
            p = next((q for q in self.league.players if q.id == pid), None)
            if p is None or p.team != d["tid"] or self.ext_kind(p) != d["kind"]:
                continue
            t = self.ext_terms(p)
            if not t["ok"]:               # something changed since they agreed in principle
                notes[pid] = (self.today, "talks fell apart: " + t["reason"])
                continue
            news.append(self.extend(p, dict(salary=t["want"], years=t["years"], option=t["option"], raise_=t["raise_"],
                                            ext_kind=t["kind"])))
        return news

    def ext_remind(self, mine):
        """Tell you about your players who just became extension-eligible (once a season each)."""
        seen = self.__dict__.setdefault("ext_reminded", set())
        season = C.season_of(self.today)
        new = [p for p in mine if (p.id, season) not in seen]
        if not new:
            return
        seen.update((p.id, season) for p in new)
        dl = min(self.ext_deadline(p) for p in new)
        names = ", ".join(p.name for p in new[:4]) + (f" +{len(new) - 4} more" if len(new) > 4 else "")
        self.notice = (f"Extension eligible: {names} (until {dl.strftime('%b')} {dl.day}{', rookie deadline' if any(self.ext_kind(p) == 'rookie' for p in new) else ''})."
                       " Offer one on his player page.", self.today + datetime.timedelta(days=1))

    def my_rookie_extensions_due(self, within=7):
        """Your rookies still eligible with the deadline in the next `within` days."""
        if (self.rookie_deadline() - self.today).days > within or self.today > self.rookie_deadline():
            return []
        return [p for p in self.league.team(self.team) if self.ext_kind(p) == "rookie"]

    # ----- you: text his agent about an extension -----
    def open_extension(self, p):
        t = self.talks.get(p.id)
        terms = self.ext_terms(p)
        if not (t and getattr(t, "ext", False) and not t.done):
            role = 1.0 if p.overall >= sorted((q.overall for q in self.league.team(self.team)), reverse=True)[:8][-1] else 0.3
            t = N.Talks(p, self.player_value(p, 0), self.exact_age(p), self.experience(p), sim.TEAM_NAMES[self.team],
                        max(0.0, self.team_window(self.team)), role, seed=p.id)
            t.ext = True
            t.minimum, t.market, t.floor, t.years = terms["minimum"], terms["market"], terms["want"], terms["years"]
            t.ask = min(terms["limit"], max(t.floor, int(t.floor * N.TALKS["open_ask"])))
            first, name = p.name.split()[0], p.name.rstrip(".")
            if terms["want"] > terms["limit"]:
                t.thread = [("agent", f"Hey, it's {t.agent}. Appreciate you reaching out about {name}, but the most you can "
                                      f"offer is {C.money(terms['limit'], True)} a year and he's worth more than that on the open "
                                      f"market. He'll play it out and see what's out there.")]
                t.done = "declined"
            else:
                t.thread = [("agent", f"Hey, it's {t.agent}. You want to lock {first} up? He'd do {t.years} more year"
                                      f"{'s' if t.years > 1 else ''} at {C.money(t.ask, True)} a year, starting "
                                      f"{C.season_label(terms['start'])}. What are you thinking?")]
            self.talks[p.id] = t
        self.deal = dict(pid=p.id, kind="extension", salary=0, years=t.years or 1, option="none", ext=True,
                         raise_=terms["raise_"], limit=terms["limit"], ext_kind=terms["kind"],
                         max_years=EXT["rookie_years"] if terms["kind"] == "rookie" else
                         max(1, EXT["years_total"] - (C.contract(p).years - self.season_index())))
        self.fit_deal()
        self.back_from_talks = self.screen if self.screen != "negotiate" else "calendar"
        self.screen = "negotiate"

    def extension_button(self, s, mouse, p, rect):
        """Player page: your player can be extended right now."""
        back = self.cooldown.get(p.id)
        dl = self.ext_deadline(p)
        if back and back > self.today:
            text(s, f"Agent back {back.strftime('%b')} {back.day}", rect[0] + rect[2] // 2, rect[1], 14, OTHER_MONTH,
                 bold=True, align="center", h=rect[3])
        else:
            color = team_color(self.team)
            self.button(s, mouse, rect, "Offer extension", lambda pl=p: self.open_extension(pl), color, color, WHITE, 15, 6)
        text(s, f"Eligible until {dl.strftime('%b')} {dl.day}, {dl.year}", rect[0] + rect[2] // 2, rect[1] + rect[3] + 6, 13,
             SOFT, bold=True, align="center")

    def extension_note(self, p):
        """Short line about his extension talks (other teams' players), or None."""
        if p.id in self.__dict__.get("ext_pending", {}):
            return "Extension talks going well"
        n = self.__dict__.get("ext_notes", {}).get(p.id)
        if n and self.ext_kind(p):
            return f"No extension yet: {n[1]}"
        return None
