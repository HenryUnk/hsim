"""Free agency: the free agents screen, contract talks and signing.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too


class FreeAgencyMixin:
    def open_free_agents(self):
        self.screen = "freeagents"
        self.fa_scroll = 0

    def scroll_free_agents(self, rows):
        self.fa_scroll = max(0, min(getattr(self, "fa_scroll", 0) + rows,
                                    getattr(self, "fa_count", 0) - getattr(self, "fa_rows", 1)))

    def draw_free_agents(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        card = pygame.Rect(32, 84, W - 64, H - 84 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, hex_color("555555"), (card.x + 24, card.y + 22, 8, 32))
        text(s, "Free agents", card.x + 44, card.y + 18, 28, TEXT, bold=True)
        fas = [p for p in self.league.players if C.is_free_agent(p, self.teams)]
        fas.sort(key=lambda p: -self.seen_ovr(p))
        self.fa_count = len(fas)

        def spots(p):
            return " / ".join(sim.position_list(p))

        def feet(inches):
            n = int(round(inches))
            return f"{sim.feet_text(n)}"

        def last_team(p):
            if p.id in self.offer_sheets():
                return f"{abbr(self.rfa_team(p))} RFA, sheet"
            if self.rfa_team(p):
                return f"{abbr(self.rfa_team(p))}  (RFA)"
            tid = self.bird_team(p)
            if not tid:
                return "-"
            return f"{abbr(tid)}  ({N.BIRD_NAMES[p.info.get('birdType') or 'non'].replace(' rights', '')})" if tid == self.team else abbr(tid)
        cols = [("AGE", 70), ("POS", 150), ("HEIGHT", 100), ("EXP", 80), ("LAST TEAM", 200), ("STATUS", 200), ("OVR", 90), ("", 200)]
        name_w = card.width - 48 - sum(w for _, w in cols)
        y = card.y + 76
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 34))
        text(s, "PLAYER", card.x + 24, y, 14, TEXT, bold=True, h=34)
        cx = card.x + 24 + name_w
        for label, cw in cols:
            cx += cw
            text(s, label, cx - 8, y, 14, TEXT, bold=True, align="right", h=34)
        y += 34
        row_h = 34
        # scrolling: mouse wheel or the arrow keys (up/down, page up/down)
        self.fa_rows = max(1, (card.bottom - 8 - y) // row_h)
        self.fa_scroll = max(0, min(getattr(self, "fa_scroll", 0), len(fas) - self.fa_rows))
        first = self.fa_scroll
        shown = fas[first:first + self.fa_rows]
        label = f"{len(fas)} available" if len(fas) <= self.fa_rows else \
            f"{first + 1}-{first + len(shown)} of {len(fas)}  ·  scroll for more"
        text(s, label, card.right - 24, card.y + 26, 18, SOFT, align="right")
        if len(fas) > self.fa_rows:   # scrollbar on the right edge
            track = pygame.Rect(card.right - 10, y, 6, self.fa_rows * row_h)
            pygame.draw.rect(s, HEADER_BG, track, border_radius=3)
            th = max(30, track.height * self.fa_rows // len(fas))
            ty = track.y + (track.height - th) * first // max(1, len(fas) - self.fa_rows)
            pygame.draw.rect(s, SOFT, (track.x, ty, track.width, th), border_radius=3)
        for p in shown:
            if y + row_h > card.bottom - 8:
                break
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            name_rect = pygame.Rect(card.x + 16, y, name_w, row_h)
            if name_rect.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, name_rect, border_radius=4)
            text(s, p.name, card.x + 24, y, 17, TEXT, bold=True, h=row_h)
            self.buttons.append((name_rect, lambda pl=p: self.open_player(pl)))
            exp = self.experience(p)
            vals = [self.age(p) if self.age(p) is not None else "-", spots(p) or "-", feet(p.height_in),
                    "R" if not exp else exp, last_team(p), "Healthy" if not p.injured else f"Out ({p.injury})", self.shown_ovr(p)]
            cx = card.x + 24 + name_w
            for (label, cw), v in zip(cols, vals):
                cx += cw
                if label == "OVR":
                    text(s, v, cx - 8, y, 18 if self.known(p) else 15, rating_color(self.seen_ovr(p)), bold=True, align="right", h=row_h)
                else:
                    yours = label == "LAST TEAM" and self.bird_team(p) == self.team
                    text(s, v, cx - 8, y, 16, LOSS if label == "STATUS" and p.injured else (team_color(self.team) if yours else TEXT),
                         bold=yours, align="right", h=row_h)
            self.talk_button(s, mouse, p, (card.right - 24 - 170, y + 4, 170, row_h - 8))
            y += row_h
        if not fas:
            text(s, "Nobody's out there right now.", card.centerx, card.y + 160, 18, SOFT, align="center")

    # ----- free agent negotiation -----
    def talk_button(self, s, mouse, p, rect):
        if not self.gm_mode():              # you run a G League club: claim him (if he'd come)
            if self.team is not None:
                self.claim_button(s, mouse, p, rect)
            return
        if p.id in self.offer_sheets():
            text(s, "Offer sheet pending", rect[0] + rect[2] // 2, rect[1], 14, OTHER_MONTH, bold=True, align="center", h=rect[3])
            return
        back = self.cooldown.get(p.id)
        if back and back > self.today:
            text(s, f"Agent back {back.strftime('%b')} {back.day}", rect[0] + rect[2] // 2, rect[1], 14, OTHER_MONTH,
                 bold=True, align="center", h=rect[3])
            return
        color = team_color(self.team)
        self.button(s, mouse, rect, "Text his agent", lambda pl=p: self.open_talks(pl), color, color, WHITE, 15, 6)

    def rooms_for(self, p):
        """Ways you can pay him right now (two-way only if he's young enough and you have a spot)."""
        d = self.deal
        if d and d.get("ext") and d.get("pid") == p.id and not C.is_free_agent(p, self.teams):      # extension talks: one way, the extension rules
            return [("extension", d["limit"], d["max_years"])]
        std, two = self.roster_counts(self.team)
        two_spots = TWO_WAY_MAX - two
        if self.big_rosters():
            two_spots = min(two_spots, OFFSEASON_MAX - std - two)
        return N.spending_room(self.team_payroll(self.team), self.roster_spots(self.team), self.used_mle,
                               two_spots, self.experience(p), self.cap_holds(self.team, but=p), self.bird(p, self.team),
                               self.camp_spots(self.team))

    def camp_spots(self, tid):
        """Exhibit 10 deals a team can still give out (offseason and camp only)."""
        if not self.big_rosters():
            return 0
        return C.EXHIBIT10_MAX - sum(C.contract(p).exhibit10 for p in self.league.team(tid))

    def roster_spots(self, tid):
        """Open standard roster spots (preseason: up to OFFSEASON_MAX on the roster, after cut day: STANDARD_MAX)."""
        std, two = self.roster_counts(tid)
        if self.big_rosters():
            return OFFSEASON_MAX - std - two
        return STANDARD_MAX - std

    def open_talks(self, p):
        cooling = FA.cooling(self, p)
        if (p.id not in self.talks or self.talks[p.id].done or getattr(self.talks[p.id], "ext", False)
                or self.talks[p.id].cooling - cooling > 0.05):
            role = 1.0 if p.overall >= sorted((q.overall for q in self.league.team(self.team)), reverse=True)[:8][-1] else 0.3
            neutral = V.player_value(p, self.exact_age(p), self.experience(p))   # his market value, not your view of him
            self.talks[p.id] = N.Talks(p, neutral, self.exact_age(p), self.experience(p), sim.TEAM_NAMES[self.team],
                                       max(0.0, self.team_window(self.team)), role, seed=p.id, cooling=cooling,
                                       market=sim.market_size(self.team), cap=self.undrafted_rookie_cap(p))
        t = self.talks[p.id]
        rooms = self.rooms_for(p)
        kind = rooms[-1][0] if rooms else None
        self.deal = dict(pid=p.id, kind=kind, salary=0, years=t.years or 1, option="none")
        self.fit_deal()
        self.back_from_talks = self.screen if self.screen != "negotiate" else "freeagents"
        self.screen = "negotiate"

    def deal_limits(self):
        """(lowest, highest first-year salary, max years) for the way you're paying him."""
        d, t = self.deal, self.talks[self.deal["pid"]]
        rooms = {k: (cap, yrs) for k, cap, yrs in self.rooms_for(t.p)}
        if d["kind"] not in rooms:
            return None
        cap, yrs = rooms[d["kind"]]
        if self.rfa_team(t.p) not in (0, self.team) and not d.get("ext"):
            yrs = min(yrs, FA.RFA_SHEET_YEARS)        # an offer sheet: 4 years at most
        if d["kind"] == "twoWay":
            return N.TWO_WAY_SALARY, N.TWO_WAY_SALARY, yrs
        if d["kind"] in ("minimum", "exhibit10"):
            return t.minimum, t.minimum, yrs
        return t.minimum, max(t.minimum, int(cap)), yrs

    def fit_deal(self):
        lim = self.deal_limits() if self.deal["kind"] else None
        if not lim:
            return
        lo, hi, yrs = lim
        d, t = self.deal, self.talks[self.deal["pid"]]
        if not d["salary"]:
            d["salary"] = t.ask
        d["salary"] = max(lo, min(hi, d["salary"]))
        d["years"] = max(1, min(yrs, d["years"]))
        if d["years"] == 1 or d["kind"] == "twoWay":
            d["option"] = "none"

    def nudge(self, key, amount):
        if key == "salary":
            self.deal["salary"] += amount
        else:
            self.deal[key] = amount
        self.fit_deal()

    def send_offer(self):
        d = self.deal
        t = self.talks[d["pid"]]
        if t.done:
            return
        if t.offer(d["salary"], d["years"], d["option"], d["kind"]):
            orig = self.rfa_team(t.p)
            if d.get("ext"):
                self.extend(t.p, d)
            elif orig and orig != self.team:      # restricted: an offer sheet, his team has 2 days to match
                self.offer_sheets()[t.p.id] = dict(tid=self.team, orig=orig, deal=dict(d),
                                                   due=self.today + datetime.timedelta(days=2))
                t.thread[-1] = ("agent", f"He signed the offer sheet. {self.team_name(orig)} has 2 days to match.")
                t.done = "sheet"
                text_ = f"{t.p.name} signed an offer sheet with {abbr(self.team)}"
                self.transactions.append((self.today, text_))
                self.notice = (text_ + f": {abbr(orig)} has 2 days to match", self.today)
            elif not self.weighs(t, d):
                self.sign(t.p, d)
        elif t.done == "walked":
            self.cooldown[t.p.id] = self.today + datetime.timedelta(days=N.TALKS["cooldown"])

    # ----- he weighs your offer against the others -----
    def fa_pending(self):
        """player id -> your offer on the table: dict(deal, due, made). He decides by `due` (FA think days)."""
        return self.__dict__.setdefault("pending_offers", {})

    def weighs(self, t, d):
        """Your offer meets his price. A real player doesn't just sign: it goes on the table with everyone else's
        and he decides within a few days (free_agency.ai_day). Minimum and fringe guys sign right away."""
        p = t.p
        value = FA.market_for(self, p)[0]
        if d["kind"] in ("minimum", "twoWay", "exhibit10") or value < N.TALKS["legit"]:
            return False
        pending = self.fa_pending()
        old = pending.get(p.id)
        days = FA.think_days(value)
        due = old["due"] if old else self.today + datetime.timedelta(days=days)
        pending[p.id] = dict(deal=dict(d), due=due, made=self.today)
        t.done = None
        left = max(1, (due - self.today).days)
        t.thread[-1] = ("agent", "Better. We'll put that on the table with the others." if old else
                        f"That's a real offer, we'll take it seriously. He's got other teams calling, "
                        f"he'll decide in the next {left} day{'s' if left > 1 else ''}.")
        self.notice = (f"Offer made to {p.name}: he'll decide within {left} day{'s' if left > 1 else ''}", self.today)
        return True

    def pending_pull(self, p, mine):
        """How your offer looks to him next to the others (same scale: what you pay over what he'd want from you)."""
        d = mine["deal"]
        t = self.talks.get(p.id)
        if t is None:
            self.open_talks(p)
            t = self.talks[p.id]
        want = t.wants(d["years"], d["option"])
        return d["salary"] / max(1, want) * (FA.FA["loyalty"] if self.bird_team(p) == self.team else 1.0)

    def agent_update(self, p, yours, offers):
        """Between days: his agent tells you who else is in (up to 2 teams, the best ones) and roughly where you stand."""
        t = self.talks.get(p.id)
        if t is None or t.done:
            return
        rng = random.Random(hash((p.id, self.today.toordinal(), 3)))
        best = offers[0][0] if offers else 0
        names = [self.team_name(o[1]) for o in offers[:2]]
        if not offers:
            msg = "Not much out there yet. You're in a good spot."
        elif rng.random() < 0.3:
            msg = "A few teams are calling. He's taking his time."
        else:
            who = " and ".join(names)
            if yours >= best * 1.03:
                where = "Right now you're out in front."
            elif yours >= best * 0.97:
                where = "You're in the mix."
            else:
                where = "You'll need to do better than that."
            msg = f"He's hearing from {who}. {where}"
        if not t.thread or t.thread[-1] != ("agent", msg):
            t.thread.append(("agent", msg))

    def take_pending(self, p, mine):
        """He picked you. If you can't fit it anymore (cap space spent), the deal falls through."""
        self.fa_pending().pop(p.id, None)
        d = mine["deal"]
        t = self.talks.get(p.id)
        ok = any(kind == d["kind"] and (kind == "minimum" or d["salary"] <= cap) for kind, cap, _ in self.rooms_for(p))
        if not ok or self.roster_spots(self.team) <= 0:
            if t:
                t.done = "walked"
                t.thread.append(("agent", "He wanted to come, but you don't have the room for that deal anymore."))
            self.notice = (f"{p.name} picked you, but the deal no longer fits: he's back on the market", self.today)
            return []
        if t:
            t.done = "signed"
            t.thread.append(("agent", f"He's in. {p.name.split()[0]} picked you, sending it over now."))
        self.sign(p, d)
        total = sum(N.contract_salaries(d["salary"], d["years"]))
        text = f"{p.name} to {abbr(self.team)} ({d['years']} yr, {C.money(total, True)})"
        self.transactions.append((self.today, text))
        return [text]

    def lost_pending(self, p, tid):
        self.fa_pending().pop(p.id, None)
        self.notice = (f"{p.name} chose {self.team_name(tid)} over your offer", self.today)

    def sign(self, p, d, tid=None):
        """Contract signed: he joins the team (yours unless tid says otherwise) on the deal agreed.
        During the moratorium (July 1-5) it's agreed now and official July 6."""
        mine = tid is None or tid == self.team
        tid = self.team if tid is None else tid
        first = self.season_index()
        salaries = N.contract_salaries(d["salary"], d["years"])
        if p.__dict__.get("assigned"):
            self.set_assigned(p, None)
        p.team = tid
        self.give_number(p)
        p.info["signedDate"] = FA.official_date(self.today).isoformat()   # newly signed: can't be traded right away
        for k in ("birdTeam", "birdType", "lastSalary"):     # he signed: nobody holds his Bird rights now
            p.info[k] = ""
        self.clear_rfa(p)
        self.bird_changed()
        if hasattr(self, "_lps"):
            del self._lps
        verb = "Agreed to terms with" if FA.moratorium(self.today) else "Signed"
        if d["kind"] == "twoWay":   # two-way: no cap hit, shows as Two-way on the contracts page
            p.info.update(contractType="twoWay", optionType="", optionYears="", guaranteed="",
                          twoWayThrough=str(C.season_of(self.today) + d["years"] - 1))
            for i in range(1, C.YEARS + 1):
                p.info[f"year{i}"] = ""
            if hasattr(p, "_contract"):
                del p._contract
            if mine:
                if self.plan:
                    self.plan["bench"].append(p.id)
                self.notice = (f"{verb} {p.name} on a two-way deal", self.today)
            return
        p.info["contractType"] = d["kind"] if d["kind"] in ("minimum", "exhibit10") else "veteran"
        p.info["optionType"] = d["option"] if d["option"] != "none" else "none"
        p.info["optionYears"] = "1" if d["option"] != "none" else "0"
        for i in range(1, C.YEARS + 1):
            j = i - 1 - first
            p.info[f"year{i}"] = str(salaries[j]) if 0 <= j < len(salaries) else ""
        p.info["guaranteed"] = ("0" if d["kind"] == "exhibit10"
                                else str(sum(salaries[:d["years"] - (1 if d["option"] != "none" else 0)])))
        if hasattr(p, "_contract"):
            del p._contract
        if not mine:
            if d["kind"] in ("nontax", "taxpayer"):
                self.mle_used.add(tid)
            return
        if d["kind"] in ("nontax", "taxpayer"):
            self.used_mle = True
        if self.plan:
            self.plan["bench"].append(p.id)
        self.notice = (f"{verb} {p.name}: {d['years']} yr{'s' if d['years'] > 1 else ''}, {C.money(sum(salaries), True)}", self.today)

    def draw_negotiate(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        d = self.deal
        t = self.talks[d["pid"]]
        p = t.p
        color = team_color(self.team)
        self.button(s, mouse, (32, 80, 120, 36), "<  Back", lambda: setattr(self, "screen", self.back_from_talks),
                    HEADER_BG, LINE, TEXT, 15)

        # ----- the text thread (left) -----
        phone = pygame.Rect(32, 128, 760, H - 128 - 24)
        pygame.draw.rect(s, CARD, phone, border_radius=16)
        pygame.draw.rect(s, HEADER_BG, (phone.x, phone.y, phone.width, 76), border_top_left_radius=16, border_top_right_radius=16)
        pygame.draw.circle(s, hex_color("8E8E93"), (phone.x + 50, phone.y + 38), 24)
        initials = "".join(w[0] for w in t.agent.split()[:2])
        text(s, initials, phone.x + 50, phone.y + 26, 16, WHITE, bold=True, align="center")
        text(s, t.agent, phone.x + 88, phone.y + 14, 20, TEXT, bold=True)
        text(s, f"Agent for {p.name}", phone.x + 88, phone.y + 42, 14, SOFT)
        f = font(16)
        bubbles = []
        for who, msg in t.thread:
            words, lines, line = msg.split(), [], ""
            for w in words:
                test = (line + " " + w).strip()
                if f.size(test)[0] > 440:
                    lines.append(line)
                    line = w
                else:
                    line = test
            lines.append(line)
            bubbles.append((who, lines))
        # newest messages that fit, like a phone scrolled to the bottom
        room, shown = phone.bottom - 80 - (phone.y + 96), []
        for who, lines in reversed(bubbles):
            room -= len(lines) * 22 + 28
            if room < 0:
                break
            shown.insert(0, (who, lines))
        y = phone.y + 96
        for who, lines in shown:
            bw = max(f.size(l)[0] for l in lines) + 32
            bh = len(lines) * 22 + 18
            bx = phone.x + 24 if who == "agent" else phone.right - 24 - bw
            pygame.draw.rect(s, hex_color("E9E9EB") if who == "agent" else color, (bx, y, bw, bh), border_radius=18)
            for i, l in enumerate(lines):
                text(s, l, bx + 16, y + 9 + i * 22, 16, TEXT if who == "agent" else WHITE, h=22)
            y += bh + 10
        if t.done == "signed":
            text(s, "Contract signed", phone.centerx, phone.bottom - 48, 18, WIN, bold=True, align="center")
        elif t.done == "walked":
            text(s, f"{t.agent} stopped answering", phone.centerx, phone.bottom - 48, 18, LOSS, bold=True, align="center")
        elif t.done == "gone":
            text(s, f"Signed with {sim.TEAM_NAMES[t.gone_to]}", phone.centerx, phone.bottom - 48, 18, LOSS, bold=True, align="center")
        elif t.done == "declined":
            text(s, "No extension", phone.centerx, phone.bottom - 48, 18, LOSS, bold=True, align="center")
        elif t.done == "sheet":
            text(s, f"Offer sheet signed: {abbr(self.rfa_team(p))} has 2 days to match", phone.centerx, phone.bottom - 48, 18,
                 SOFT, bold=True, align="center")

        # ----- your offer (right) -----
        panel = pygame.Rect(phone.right + 24, 128, W - 32 - phone.right - 24, H - 128 - 24)
        pygame.draw.rect(s, CARD, panel, border_radius=12)
        x0, y = panel.x + 28, panel.y + 22
        text(s, p.name, x0, y, 26, TEXT, bold=True)
        exp = self.experience(p)
        info = f"Age {self.age(p)}   ·   {self.shown_ovr(p)} overall   ·   " + ("Rookie" if exp == 0 else f"{exp} yr{'s' if exp > 1 else ''} in the league")
        text(s, info, x0, y + 38, 15, SOFT)
        payroll = self.team_payroll(self.team)
        std, two = self.roster_counts(self.team)
        text(s, f"Your payroll {C.money(payroll, True)}   ·   roster {std} + {two} two-way", x0, y + 62, 15, SOFT)
        y += 100

        if t.done:
            if t.done == "signed":
                c = C.contract(p)
                text(s, "SIGNED", x0, y, 13, SOFT, bold=True)
                y += 26
                if c.two_way:
                    text(s, f"Two-way contract, {C.money(N.TWO_WAY_SALARY)} a year, no cap hit", x0, y, 18, TEXT, bold=True)
                    y += 30
                for i, sal in enumerate(c.salaries[self.season_index():]):
                    season = C.season_label(C.FIRST_SEASON + self.season_index() + i)
                    opt = c.option_in(self.season_index() + i)
                    text(s, f"{season}   {C.money(sal)}" + (f"   ({opt} option)" if opt else ""), x0, y, 18, TEXT, bold=True)
                    y += 30
            elif t.done == "gone":
                text(s, f"He signed with {sim.TEAM_NAMES[t.gone_to]}.", x0, y, 16, LOSS, bold=True)
                y += 40
            elif t.done == "declined":
                text(s, "He won't extend. He'll play out his deal and test free agency.", x0, y, 16, LOSS, bold=True)
                y += 40
            elif t.done == "sheet":
                text(s, f"Offer sheet signed. {self.team_name(self.rfa_team(p))} has 2 days to match.", x0, y, 16, TEXT, bold=True)
                y += 40
            else:
                text(s, f"Talks are off. His agent will pick up again in {N.TALKS['cooldown']} days.", x0, y, 16, LOSS, bold=True)
                y += 40
            back = self.back_from_talks or "freeagents"
            self.button(s, mouse, (x0, panel.bottom - 80, panel.width - 56, 52),
                        "Back to free agents" if back == "freeagents" else "Back",
                        lambda: setattr(self, "screen", back), HEADER_BG, LINE, TEXT, 18, 10)
            return
        rooms = self.rooms_for(p)
        text(s, "HOW YOU'RE PAYING HIM", x0, y, 13, SOFT, bold=True)
        y += 24
        if not rooms:
            text(s, "No roster spot open. Release someone first.", x0, y, 16, LOSS, bold=True)
            y += 26
            if self.experience(p) > N.TWO_WAY_MAX_EXP:
                text(s, f"(Two-way deals are only for players with under {N.TWO_WAY_MAX_EXP + 1} years in the league.)", x0, y, 14, SOFT)
            return
        if self.deal_limits() is None:
            self.deal["kind"] = rooms[-1][0]
            self.fit_deal()
        for kind, cap, yrs in rooms:
            on = d["kind"] == kind
            amount = C.money(N.TWO_WAY_SALARY, True) + ", no cap hit" if kind == "twoWay" else (
                C.money(t.minimum, True) + ", non-guaranteed" if kind == "exhibit10" else
                f"up to {C.money(cap, True)}" if cap else C.money(t.minimum, True))
            name = N.BIRD_NAMES[p.info.get("birdType") or "non"] if kind == "bird" else N.ROOM_NAMES[kind]
            label = f"{name}  {amount},  {yrs} yr max"
            self.button(s, mouse, (x0, y, panel.width - 56, 36), label, lambda k=kind: (self.deal.update(kind=k), self.fit_deal()),
                        color if on else HEADER_BG, color if on else LINE, WHITE if on else TEXT, 15, 8)
            y += 44
        y += 12
        lo, hi, max_years = self.deal_limits()

        raise_ = d.get("raise_", N.RAISE)
        text(s, f"SALARY (FIRST YEAR, +{raise_ * 100:.0f}% A YEAR AFTER)" + (f", STARTS {C.season_label(C.FIRST_SEASON + C.contract(p).years)}" if d.get("ext") else ""),
             x0, y, 13, SOFT, bold=True)
        y += 26
        bx = x0
        for label, amt in (("-1M", -1_000_000), ("-250K", -250_000)):
            self.button(s, mouse, (bx, y, 76, 44), label, lambda a=amt: self.nudge("salary", a), HEADER_BG, LINE, TEXT, 15, 8)
            bx += 84
        text(s, C.money(d["salary"]), bx + 110, y, 26, TEXT, bold=True, align="center", h=44)
        bx += 220
        for label, amt in (("+250K", 250_000), ("+1M", 1_000_000)):
            self.button(s, mouse, (bx, y, 76, 44), label, lambda a=amt: self.nudge("salary", a), HEADER_BG, LINE, TEXT, 15, 8)
            bx += 84
        y += 64

        text(s, "YEARS", x0, y, 13, SOFT, bold=True)
        y += 24
        for n in range(1, max_years + 1):
            on = d["years"] == n
            self.button(s, mouse, (x0 + (n - 1) * 70, y, 60, 40), str(n), lambda n=n: self.nudge("years", n),
                        color if on else HEADER_BG, color if on else LINE, WHITE if on else TEXT, 17, 8)
        y += 60
        text(s, "OPTION ON THE LAST YEAR", x0, y, 13, SOFT, bold=True)
        y += 24
        for i, (label, opt) in enumerate((("None", "none"), ("Player option", "player"), ("Team option", "team"))):
            on = d["option"] == opt
            usable = d["years"] > 1 or opt == "none"
            self.button(s, mouse, (x0 + i * 160, y, 150, 40), label, (lambda o=opt: self.nudge("option", o)) if usable else (lambda: None),
                        color if on else HEADER_BG, color if on else LINE, WHITE if on else (TEXT if usable else OTHER_MONTH), 15, 8)
        y += 64
        total = sum(N.contract_salaries(d["salary"], d["years"], d.get("raise_")))
        text(s, f"Total: {C.money(total)} over {d['years']} year{'s' if d['years'] > 1 else ''}", x0, y, 18, TEXT, bold=True)
        y += 44
        self.button(s, mouse, (x0, y, panel.width - 56, 52), "Send offer", self.send_offer, ACCENT, ACCENT_HOVER, WHITE, 18, 10)
