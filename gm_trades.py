"""Trades: assets, protections and swaps, the Stepien rule, trade value, rule checks, making deals and the trade screen.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *

BLOCK_COLOR = hex_color("E07A2E")      # trade block tag

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too


class TradesMixin:
    # ----- trades -----
    def open_trades(self):
        self.screen = "trades"
        if not self.trade:
            partner = next(t for t in self.teams if t != self.team)
            self.trade = dict(partner=partner, mine=set(), theirs=set(), reply=None)

    def set_partner(self, tid):
        self.trade = dict(partner=tid, mine=set(), theirs=set(), reply=None)

    def trade_block_until(self, p):
        """Day a player can first be traded, if he can't be yet: newly signed (Dec 15 or 3 months; two-way
        30 days) or just extended (veteran 6 months, supermax a year)."""
        def day(key):
            raw = (p.info.get(key) or "").strip()
            try:
                return datetime.date.fromisoformat(raw) if raw else None
            except ValueError:
                return None
        signed = day("signedDate")
        if signed and C.contract(p).two_way:
            until = signed + datetime.timedelta(days=T.EXTENSION["two_way_days"])
        elif signed and ((p.info.get("contractType") or "") == "rookieScale"
                         or (p.info.get("draftRound") and self.experience(p) == 0
                             and signed.year == int(p.info.get("draftYear") or 0))):     # draft pick: 30 days
            until = signed + datetime.timedelta(days=T.EXTENSION["rookie_days"])
        else:
            until = T.tradeable_from(signed)
        ext = T.extension_until(day("extensionDate"), p.info.get("extensionType"))
        matched = day("matchedDate")             # matched an offer sheet: a year
        matched = T.add_months(matched, 12) if matched else None
        dates = [d for d in (until, ext, matched) if d and d > self.today]
        return max(dates) if dates else None

    def toggle_asset(self, side, key):
        if key[0] == "p" and key not in self.trade[side] and self.trade_block_until(self.asset(key)):
            return     # newly signed: can't be added yet
        group = self.trade[side]
        group.symmetric_difference_update({key})
        if key not in group and key[0] == "k":
            self.trade.setdefault("terms", {}).pop(key[1], None)
        self.trade["reply"] = None

    def team_picks(self, tid):
        """Picks this team owns for drafts still to come (next June's and later)."""
        next_draft = C.season_of(self.today) + 1
        return sorted((k for k in self.picks if int(k["ownerTeamID"]) == tid and int(k["draftYear"]) >= next_draft
                       and not (k.get("pooled") or "").strip()),          # pooled picks are decided on lottery night
                      key=lambda k: (int(k["draftYear"]), int(k["round"]), int(k["originalTeamID"])))

    def asset(self, key):
        kind, ident = key
        if kind in ("p", "r"):          # a player, or the draft rights to one
            return self.player_by_id(ident)
        if kind == "w":       # swap right: "year:round:giver:holder"
            y, r, gv, hd = (int(v) for v in ident.split(":"))
            return dict(kind="swap", year=y, round=r, giver=gv, holder=hd)
        return next(k for k in self.picks if k["pickID"] == ident)

    def swap_label(self, w):
        return f"{w['year']} {abbr(w['holder'])} can swap {'1sts' if w['round'] == 1 else '2nds'} with {abbr(w['giver'])}"

    def clean_pick(self, k):
        """A pick with no conditions on it (no protection, swap or pool) that its own team still holds."""
        return (int(k["ownerTeamID"]) == int(k["originalTeamID"]) and not (k.get("protectedTop") or "").strip()
                and not (k.get("swapTeamID") or "").strip() and not (k.get("pooled") or "").strip())

    def swap_options(self, giver, holder):
        """Swap rights giver could hand to holder: years where both still hold their own clean 1st."""
        out = []
        for y in range(self.draft_year(), self.draft_year() + 7):
            a, b = DR.find_pick(self.picks, y, 1, giver), DR.find_pick(self.picks, y, 1, holder)
            if a and b and self.clean_pick(a) and self.clean_pick(b) and y not in self.lotteries:
                out.append(("w", f"{y}:1:{giver}:{holder}"))
        return out

    # protection options you can put on a pick you're trading (the 2023 CBA bans top-12 to top-15 on new deals)
    PROTECT_1 = ["", "1-1", "1-3", "1-4", "1-5", "1-8", "1-10", "1-11"]

    PROTECT_2 = ["", "31-45", "31-55"]

    FALLBACKS = [("rollover", "rolls to next year, unprotected"), ("rollover:same>rollover", "rolls over twice, then free"),
                 ("toSeconds", "becomes a 2nd"), ("void", "is gone")]

    def cycle_protect(self, pid):
        tr = self.trade
        k = self.asset(("k", pid))
        opts = self.PROTECT_1 if int(k["round"]) == 1 else self.PROTECT_2
        cur = tr.setdefault("terms", {}).get(pid, ("", self.FALLBACKS[0][0]))
        nxt = opts[(opts.index(cur[0]) + 1) % len(opts)] if cur[0] in opts else opts[1]
        if nxt:
            tr["terms"][pid] = (nxt, cur[1] if int(k["round"]) == 1 else "void")
        else:
            tr["terms"].pop(pid, None)
        tr["reply"] = None

    def cycle_fallback(self, pid):
        tr = self.trade
        if pid not in tr.get("terms", {}):
            return
        rng, fb = tr["terms"][pid]
        keys = [f for f, _ in self.FALLBACKS]
        tr["terms"][pid] = (rng, keys[(keys.index(fb) + 1) % len(keys)] if fb in keys else keys[0])
        tr["reply"] = None

    def term_tokens(self, rng, fb):
        """The ifProtected text for a protection set in a trade."""
        return fb.replace("same", rng) if "same" in fb else fb

    def firsts_by_year(self, tid, moves=()):
        """{draft year: does tid have a 1st that year} over the next 7 drafts (pooled picks count for the
        teams the pool can hand them to). moves: (pick id, new owner) to try a trade first."""
        moved = dict(moves)
        first = self.draft_year()
        years = range(first, first + 7)
        have = set()
        for k in self.picks:                      # one pass over the pick list
            if int(k["round"]) == 1 and int(moved.get(k["pickID"], k["ownerTeamID"])) == tid \
                    and not (k.get("protectedTop") or "").strip():
                have.add(int(k["draftYear"]))
        me = abbr(tid)
        for r in getattr(self, "pick_rules", []):
            if int(r["round"]) == 1 and r["recipient"].strip() == me:
                have.add(int(r["draftYear"]))
        return {y: y in have for y in years}

    def stepien_problem(self, tid, moves):
        """The Stepien rule: a team can't be left without a 1st in back-to-back future drafts (a trade can't
        create a gap that wasn't there; protected picks count as gone). The next draft doesn't count once
        its lottery is done."""
        before = self.firsts_by_year(tid)
        after = self.firsts_by_year(tid, moves)
        years = sorted(after)
        for y0, y1 in zip(years, years[1:]):
            if not after[y0] and not after[y1] and (before[y0] or before[y1]):
                return f"{sim.TEAM_NAMES[tid]} would have no 1st in {y0} or {y1} (Stepien rule)"
        return None

    def trade_value(self, key, tid, terms=None):
        """What one player, pick or swap right is worth to team tid. terms: protections being added to
        picks in this deal ({pick id: (range, fallback)})."""
        kind, _ = key
        x = self.asset(key)
        if kind == "r":
            return self.rights_trade_value(x, tid)
        lean = T.pick_lean(self.team_window(tid))
        if kind == "w":                                     # the right to swap
            return self.swap_ev(x["year"], x["round"], x["giver"], x["holder"]) * lean
        if kind == "k":
            if terms and x["pickID"] in terms:
                rng, fb = terms[x["pickID"]]
                x = dict(x, protectedTop=rng, ifProtected=fb)
            return self.pick_ev(x) * lean      # where it's likely to land (all years, later ones fuzzier)
        pv = self.player_value(x, tid)        # his value to this team: age by its direction, fit, money, ...
        c = C.contract(x)
        left = [] if c.two_way else [c.salary(i) for i in range(self.season_index(), c.years)]
        po = bool(left) and c.option_in(c.years - 1) == "player"
        return T.player_trade_value(pv, left, None, po)

    def money_gain(self, tid, out, inc):
        """What a deal does to team tid's books, in trade value: this season's payroll before and after, against its
        payroll target. Under the target money is no worry; every $1M over it costs, and more past the 2nd apron.
        So a team over its line gains by dumping salary, and one with room can take it on."""
        before = self.team_payroll(tid)
        after = before - self.salary_of(out) + self.salary_of(inc)
        target = self.payroll_target(tid)
        def cost(pay):
            return (max(0, pay - target) * T.TRADE["money_over"]
                    + max(0, pay - C.LEAGUE_MONEY["apron2"]) * T.TRADE["money_apron2"]) / 1e6
        return cost(before) - cost(after)

    def salary_of(self, keys):
        first = self.season_index()
        return sum(C.contract(self.asset(k)).salary(first) for k in keys if k[0] == "p")

    def trade_open(self):
        """Trades are allowed up to the deadline, then shut until the Finals are over."""
        if self.today <= T.TRADE_DEADLINE:
            return True
        return bool(self.playoffs and self.playoffs.get("champion") is not None)

    def trade_problems(self):
        """Rule checks for your trade: the window, salary matching and roster limits for both teams."""
        tr = self.trade
        problems = []
        if not self.trade_open():
            d = T.TRADE_DEADLINE
            problems.append(f"The trade deadline passed ({d.strftime('%b')} {d.day}). Trades reopen after the Finals")
        problems += self.trade_check(self.team, tr["mine"], tr["partner"], tr["theirs"], terms=tr.get("terms"))
        if not tr["mine"] and not tr["theirs"]:
            problems.append("Nothing in the deal yet")
        return problems

    def trade_check(self, a, out_a, b, out_b, detail=False, terms=None):
        """Salary matching, aprons, roster limits and trade restrictions for team a sending out_a to team b
        for out_b (sets of ("p", player id) / ("k", pick id)). Empty list = legal."""
        problems = []
        def add(tid, msg):
            problems.append((tid, msg) if detail else msg)
        sides = ((a, out_a, out_b), (b, out_b, out_a))
        for tid, out, inc in sides:
            out_sal, in_sal = self.salary_of(out), self.salary_of(inc)
            after = self.team_payroll(tid) - out_sal + in_sal
            name = sim.TEAM_NAMES[tid]
            if after > C.LEAGUE_MONEY["apron2"]:
                # second apron: no taking back more, no combining salaries, frozen 1st seven drafts out
                if in_sal > out_sal:
                    add(tid, f"{name} would be over the 2nd apron, so can't take back more salary than it sends")
                if sum(1 for k in out if k[0] == "p" and self.salary_of({k}) > 0) >= 2 and in_sal > 0:
                    add(tid, f"{name} would be over the 2nd apron, so can't combine players' salaries")
                frozen = C.season_of(self.today) + T.FROZEN_PICK_YEARS
                for k in out:
                    if k[0] == "k" and int(self.asset(k)["round"]) == 1 and int(self.asset(k)["draftYear"]) == frozen:
                        add(tid, f"{name} is over the 2nd apron, so its {frozen} 1st is frozen")
            else:
                limit = T.max_incoming(out_sal, after, after <= C.LEAGUE_MONEY["cap"])
                if in_sal > limit:
                    add(tid, f"{name} can only take back {C.money(limit, True)} for {C.money(out_sal, True)} going out")
            std, two = self.roster_counts(tid)
            for k in out:
                if k[0] == "p":
                    if C.contract(self.asset(k)).two_way: two -= 1
                    else: std -= 1
            for k in inc:
                if k[0] == "p":
                    if C.contract(self.asset(k)).two_way: two += 1
                    else: std += 1
            if self.big_rosters():
                if std + two > OFFSEASON_MAX:
                    add(tid, f"{sim.TEAM_NAMES[tid]} would have more than {OFFSEASON_MAX} players")
            elif std > STANDARD_MAX or two > TWO_WAY_MAX:
                add(tid, f"{sim.TEAM_NAMES[tid]} would be over the roster limit")
        # picks: protections and swaps added in this deal, and the Stepien rule
        moves = [(k[1], b) for k in out_a if k[0] == "k"] + [(k[1], a) for k in out_b if k[0] == "k"]
        for tid, out in ((a, out_a), (b, out_b)):
            for k in out:
                if k[0] == "k" and terms and k[1] in terms:
                    pk = self.asset(k)
                    rng, fb = terms[k[1]]
                    if not self.clean_pick(pk) and (pk.get("protectedTop") or pk.get("swapTeamID") or pk.get("pooled")):
                        add(tid, f"{T.pick_label(pk, abbr)} already has conditions, so it can't get new protection")
                    if fb.startswith("rollover"):
                        for extra in range(1, 3 if ">" in fb else 2):
                            nxt = DR.find_pick(self.picks, int(pk["draftYear"]) + extra, int(pk["round"]), int(pk["originalTeamID"]))
                            if not nxt or not self.clean_pick(nxt) or int(nxt["ownerTeamID"]) != tid:
                                add(tid, f"To roll over, {sim.TEAM_NAMES[tid]} needs its own clean "
                                         f"{int(pk['draftYear']) + extra} pick")
                                break
                if k[0] == "w":
                    w = self.asset(k)
                    for t in (w["giver"], w["holder"]):
                        pk = DR.find_pick(self.picks, w["year"], w["round"], t)
                        if not pk or not self.clean_pick(pk):
                            add(tid, f"{sim.TEAM_NAMES[t]} doesn't hold a clean {w['year']} pick to swap")
                            break
            msg = self.stepien_problem(tid, moves) if moves else None
            if msg:
                add(tid, msg)
        for tid, out in ((a, out_a), (b, out_b)):
            salaried = [k for k in out if k[0] == "p" and self.salary_of({k}) > 0]
            if len(salaried) >= 2:
                for k in salaried:
                    got = self.acquired.get(k[1])
                    if got and T.add_months(got, T.AGGREGATE_WAIT_MONTHS) > self.today:
                        until = T.add_months(got, T.AGGREGATE_WAIT_MONTHS)
                        add(tid, f"{self.asset(k).name} was just traded for, so he can't be combined with other "
                                        f"salary until {until.strftime('%b')} {until.day}")
            for k in out:
                if k[0] == "p":
                    until = self.trade_block_until(self.asset(k))
                    if until:
                        add(tid, f"{self.asset(k).name} signed or extended recently and can't be traded until {until.strftime('%b')} {until.day}")
        return problems

    def propose_trade(self):
        tr = self.trade
        problems = self.trade_problems()
        if problems:
            tr["reply"] = ("no", problems[0] + ".")
            return
        partner = tr["partner"]
        terms = tr.get("terms")
        gain = (sum(self.trade_value(k, partner, terms) for k in tr["mine"])
                - sum(self.trade_value(k, partner, terms) for k in tr["theirs"])
                + self.money_gain(partner, tr["theirs"], tr["mine"]) + self.gm_risk_edge(partner))
        if gain >= T.TRADE["accept_margin"]:
            self.do_trade()
            tr["reply"] = ("yes", "Deal. We'll send the paperwork over to the league office.")
        elif gain > -3:
            tr["reply"] = ("no", "We're close. Add a little something and we can do it.")
        elif gain > -12:
            tr["reply"] = ("no", "Not enough for us. You'll have to do better than that.")
        else:
            tr["reply"] = ("no", "We're not interested.")

    def do_trade(self):
        tr = self.trade
        moved = self.execute_trade(self.team, tr["mine"], tr["partner"], tr["theirs"], tr.get("terms"))
        self.trade_offers()[:] = [o for o in self.trade_offers() if self.offer_still_good(o)[0]]   # offers it broke are gone
        self.notice = (f"Trade with {sim.TEAM_NAMES[tr['partner']]}: " + ", ".join(moved), self.today)
        tr["mine"], tr["theirs"], tr["terms"] = set(), set(), {}

    def asset_names(self, keys, terms=None):
        """Players first (best first), then picks, then swap rights."""
        ps = sorted((self.asset(k) for k in keys if k[0] == "p"), key=lambda p: -p.overall)
        ks = sorted((self.with_terms(self.asset(k), terms) for k in keys if k[0] == "k"),
                    key=lambda k: (int(k["draftYear"]), int(k["round"])))
        ws = [self.swap_label(self.asset(k)) for k in keys if k[0] == "w"]
        rs = [f"the rights to {self.asset(k).name}" for k in keys if k[0] == "r"]
        return [p.name for p in ps] + rs + [T.pick_label(k, abbr) for k in ks] + ws

    def with_terms(self, pick, terms):
        if terms and pick["pickID"] in terms:
            rng, fb = terms[pick["pickID"]]
            return dict(pick, protectedTop=rng, ifProtected=self.term_tokens(rng, fb))
        return pick

    def execute_trade(self, a, out_a, b, out_b, terms=None):
        """Team a sends out_a to team b for out_b. Logs it in the news. Returns what moved (names).
        terms: protections put on picks in this deal; swap rights in it are written onto the giver's pick."""
        self._lps = (None, None)   # rosters changed: positional strength needs a redo
        sent, got = self.asset_names(out_a, terms), self.asset_names(out_b, terms)
        self.transactions.append((self.today, f"{abbr(a)} trades {', '.join(sent) or 'nothing'} to {abbr(b)} for "
                                              f"{', '.join(got) or 'nothing'}", "trade"))
        moved = []
        for keys, to in ((out_a, b), (out_b, a)):
            for k in keys:
                x = self.asset(k)
                if k[0] == "p":
                    if x.team == self.team and self.plan:
                        self.plan["starters"] = [i for i in self.plan["starters"] if i != x.id]
                        self.plan["bench"] = [i for i in self.plan["bench"] if i != x.id]
                    x.team = to
                    self.acquired[x.id] = self.today
                    if to == self.team and self.plan:
                        self.plan["bench"].append(x.id)
                    moved.append(x.name)
                elif k[0] == "r":
                    x.info["rightsTeam"] = str(to)
                    moved.append(f"the rights to {x.name}")
                elif k[0] == "w":
                    pk = DR.find_pick(self.picks, x["year"], x["round"], x["giver"])
                    pk["swapTeamID"] = str(x["holder"])
                    pk["notes"] = f"{abbr(x['holder'])} can swap (traded {self.today.isoformat()})"
                    moved.append(self.swap_label(x))
                else:
                    x["ownerTeamID"] = str(to)
                    if terms and x["pickID"] in terms:
                        rng, fb = terms[x["pickID"]]
                        x["protectedTop"], x["ifProtected"] = rng, self.term_tokens(rng, fb)
                        x["notes"] = f"Protected {rng} (traded {self.today.isoformat()})"
                    moved.append(T.pick_label(x, abbr))
        for keys in (out_a, out_b):     # new teams: keep the number if it's free there
            for k in keys:
                if k[0] == "p":
                    self.give_number(self.asset(k))
        return moved

    def draw_trade_side(self, s, mouse, tid, side, box):
        tr = self.trade
        color = team_color(tid)
        pygame.draw.rect(s, CARD, box, border_radius=12)
        pygame.draw.rect(s, color, (box.x + 20, box.y + 18, 6, 26))
        text(s, ("You: " if tid == self.team else "") + sim.TEAM_NAMES[tid], box.x + 36, box.y + 14, 22, TEXT, bold=True)
        light = tuple(min(255, c + (255 - c) * 80 // 100) for c in color)
        first = self.season_index()
        y = box.y + 58
        players = sorted(self.league.team(tid), key=lambda p: (C.contract(p).two_way, -C.contract(p).salary(first)))
        mine = tid == self.team
        shopping = self.trade_block(tid)
        for p in players:
            key = ("p", p.id)
            on = key in tr[side]
            row = pygame.Rect(box.x + 12, y, box.width - 24, 22)
            if on:
                pygame.draw.rect(s, light, row, border_radius=4)
            elif row.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
            # trade block tag: yours you click on and off, theirs just shows
            tag = pygame.Rect(row.x + 4, y + 3, 46, 16)
            listed = p.id in shopping
            if listed:
                pygame.draw.rect(s, BLOCK_COLOR, tag, border_radius=4)
                text(s, "BLOCK", tag.centerx, tag.y, 10, WHITE, bold=True, align="center", h=16)
            elif mine:
                pygame.draw.rect(s, BLOCK_COLOR if tag.collidepoint(mouse) else LINE, tag, 1, border_radius=4)
                text(s, "block", tag.centerx, tag.y, 10, SOFT, align="center", h=16)
            if mine:
                self.buttons.append((tag, lambda q=p: self.toggle_block(q)))     # before the row: it wins the click
            self.buttons.append((row, lambda k=key, sd=side: self.toggle_asset(sd, k)))
            c = C.contract(p)
            blocked = self.trade_block_until(p)
            text(s, clip(p.name, 14, row.width - 300), row.x + 58, y, 14, OTHER_MONTH if blocked else TEXT, bold=on, h=22)
            if blocked:
                text(s, f"until {blocked.strftime('%b')} {blocked.day}", row.right - 230, y, 12, OTHER_MONTH, align="right", h=22)
            text(s, self.age(p), row.right - 190, y, 14, SOFT, align="right", h=22)
            text(s, self.shown_ovr(p), row.right - 140, y, 14, rating_color(self.seen_ovr(p)), bold=True, align="right", h=22)
            text(s, "Two-way" if c.two_way else C.money(c.salary(first), True), row.right - 8, y, 14,
                 SOFT if c.two_way else TEXT, align="right", h=22)
            y += 22
        for p in self.rights_of(tid):        # draft rights: unsigned picks and stashed players
            key = ("r", p.id)
            on = key in tr[side]
            row = pygame.Rect(box.x + 12, y, box.width - 24, 22)
            if on:
                pygame.draw.rect(s, light, row, border_radius=4)
            elif row.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
            self.buttons.append((row, lambda k=key, sd=side: self.toggle_asset(sd, k)))
            text(s, p.name, row.x + 8, y, 14, RIGHTS_COLOR, bold=on, h=22)
            text(s, self.age(p), row.right - 190, y, 14, SOFT, align="right", h=22)
            text(s, self.shown_ovr(p), row.right - 140, y, 14, rating_color(self.seen_ovr(p)), bold=True, align="right", h=22)
            text(s, "Stashed" if self.stashed(p) else "Draft rights", row.right - 8, y, 13, RIGHTS_COLOR, align="right", h=22)
            y += 22
        y += 12
        text(s, "PICKS", box.x + 20, y, 12, SOFT, bold=True)
        y += 20
        cw = (box.width - 24 - 16) // 3
        other = tr["partner"] if tid == self.team else self.team
        chips = [(("k", k["pickID"]), T.pick_label(k, abbr)) for k in self.team_picks(tid)]
        chips += [(w, f"Swap {w[1][:4]} 1sts") for w in self.swap_options(tid, other)]
        for i, (key, label) in enumerate(chips):
            on = key in tr[side]
            chip = pygame.Rect(box.x + 12 + (i % 3) * (cw + 8), y + (i // 3) * 28, cw, 24)
            if chip.bottom > box.bottom - 6:
                break
            swap = key[0] == "w"
            bg = light if on else (HOVER_BG if chip.collidepoint(mouse) else (hex_color("F3EEFB") if swap else HEADER_BG))
            pygame.draw.rect(s, bg, chip, border_radius=5)
            text(s, clip(label, 12, cw - 8), chip.centerx, chip.y, 12, hex_color("6B4FA0") if swap and not on else TEXT,
                 bold=on, align="center", h=24)
            self.buttons.append((chip, lambda kk=key, sd=side: self.toggle_asset(sd, kk)))

    def draw_trades(self, s, mouse):
        if not self.gm_mode():
            return self.draw_trade_log(s, mouse)
        self.draw_trade_machine(s, mouse)

    def draw_trade_log(self, s, mouse):
        """A G League coach can't trade: the trades around the league instead (pick the league)."""
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        opts = self.standings_league_options()
        lg = getattr(self, "trades_league", None) or self.user_league()
        if lg not in dict(opts):
            lg = sim.top_league()
        text(s, "League:", 32, 84, 16, SOFT, bold=True, h=44)
        card = pygame.Rect(32, 144, W - 64, H - 144 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        text(s, f"{self.league_name(lg)} trades", card.x + 28, card.y + 18, 28, TEXT, bold=True)
        items = [x for x in reversed(self.transactions) if self.news_kind(x) == "trade" and lg in self.news_leagues(x)]
        y = card.y + 70
        row_h = 34
        if not items:
            text(s, "No trades yet." if lg == sim.top_league() else "No trades in this league yet.", card.x + 28, y + 8, 18, SOFT)
        for item in items[:max(1, (card.bottom - 12 - y) // row_h)]:
            day = item[0]
            text(s, f"{day.strftime('%b')} {day.day}, {day.year}", card.x + 28, y, 15, SOFT, h=row_h)
            text(s, item[1], card.x + 180, y, 16, TEXT, h=row_h)
            pygame.draw.line(s, LINE, (card.x + 20, y + row_h - 1), (card.right - 20, y + row_h - 1))
            y += row_h
        self.choice_dropdown(s, mouse, (110, 84, 220, 44), lg, opts, lambda k: setattr(self, "trades_league", k),
                             "trades_league")

    def draw_trade_machine(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        tr = self.trade
        # Build a trade / Offers tabs
        view = self.__dict__.get("trade_view", "build")
        n = len(self.trade_offers())
        color = team_color(self.team)
        for i, (key, label) in enumerate((("build", "Build a trade"), ("offers", f"Offers ({n})"))):
            on = view == key
            self.button(s, mouse, (W - 32 - 2 * 170 - 8 + i * 178, 84, 170, 40), label,
                        (self.open_offers if key == "offers" else lambda: setattr(self, "trade_view", "build")),
                        color if on else HEADER_BG, color if on else LINE,
                        WHITE if on else TEXT, 15, 8)
        if view == "offers":
            text(s, "Trade offers", 32, 84, 24, TEXT, bold=True, h=40)
            self.draw_trade_offers(s, mouse)
            return
        x = 32
        text(s, "Trade with:", x, 84, 16, SOFT, bold=True, h=40)
        x += 110
        self.team_dropdown(s, mouse, (x, 84, 260, 40), tr["partner"], [t for t in self.teams if t != self.team],
                           self.set_partner, "trades")
        top = 140
        side_w = 500
        self.draw_trade_side(s, mouse, self.team, "mine", pygame.Rect(32, top, side_w, H - top - 20))
        self.draw_trade_side(s, mouse, tr["partner"], "theirs", pygame.Rect(W - 32 - side_w, top, side_w, H - top - 20))

        mid = pygame.Rect(32 + side_w + 20, top, W - 64 - 2 * side_w - 40, H - top - 20)
        pygame.draw.rect(s, CARD, mid, border_radius=12)
        x0, y = mid.x + 22, mid.y + 18
        text(s, "The deal", x0, y, 22, TEXT, bold=True)
        y += 44
        for title, keys in (("YOU SEND", tr["mine"]), ("YOU GET", tr["theirs"])):
            text(s, title, x0, y, 12, SOFT, bold=True)
            y += 20
            items = sorted(keys, key=lambda k: (k[0] != "p", str(k[1])))
            if not items:
                text(s, "Nothing yet. Click players or picks.", x0, y, 14, OTHER_MONTH)
                y += 22
            terms = tr.setdefault("terms", {})
            for k in items:
                a = self.asset(k)
                if k[0] == "w":
                    label = self.swap_label(a)
                elif k[0] == "k":
                    label = T.pick_label(self.with_terms(a, terms), abbr)
                else:
                    label = a.name
                sal = self.salary_of({k})
                text(s, clip(label, 15, mid.width - 44, True), x0, y, 15, TEXT, bold=True)
                if sal:
                    text(s, C.money(sal, True), mid.right - 22, y, 15, SOFT, align="right")
                y += 22
                if k[0] == "k" and self.clean_pick(a) or (k[0] == "k" and k[1] in terms):
                    rng, fb = terms.get(k[1], ("", self.FALLBACKS[0][0]))
                    prot = "No protection" if not rng else (f"Top {rng.split('-')[1]} protected" if rng.startswith("1-")
                                                             else f"Protected {rng}")
                    self.button(s, mouse, (x0 + 12, y, 150, 22), prot, lambda pid=k[1]: self.cycle_protect(pid),
                                HEADER_BG, LINE, TEXT, 12, 5)
                    if rng:
                        what = dict(self.FALLBACKS).get(fb, fb)
                        self.button(s, mouse, (x0 + 170, y, mid.width - 44 - 170, 22), f"If it hits: {what}",
                                    lambda pid=k[1]: self.cycle_fallback(pid), HEADER_BG, LINE, TEXT, 12, 5)
                    y += 26
            text(s, f"Salary: {C.money(self.salary_of(keys), True)}", mid.right - 22, y + 2, 14, TEXT, bold=True, align="right")
            y += 36
        problems = self.trade_problems() if (tr["mine"] or tr["theirs"]) else []
        for msg in problems[:3]:
            text(s, msg, x0, y, 13, LOSS, bold=True)
            y += 20
        if tr["reply"]:
            ok, msg = tr["reply"]
            box = pygame.Rect(x0, mid.bottom - 160, mid.width - 44, 70)
            pygame.draw.rect(s, hex_color("E8F5EC") if ok == "yes" else hex_color("FDECEA"), box, border_radius=10)
            words, lines, line = msg.split(), [], ""
            f = font(15, True)
            for w in words:
                test = (line + " " + w).strip()
                if f.size(test)[0] > box.width - 24:
                    lines.append(line); line = w
                else:
                    line = test
            lines.append(line)
            for i, l in enumerate(lines[:3]):
                text(s, l, box.x + 12, box.y + 10 + i * 20, 15, WIN if ok == "yes" else LOSS, bold=True)
        self.button(s, mouse, (x0, mid.bottom - 74, mid.width - 44, 52), "Propose trade", self.propose_trade,
                    ACCENT, ACCENT_HOVER, WHITE, 18, 10)
