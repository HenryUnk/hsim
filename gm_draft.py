"""The draft: draft classes, lottery, draft order, pick values, draft night and the draft screens.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too


class DraftMixin:
    # ----- draft -----
    def draft_year(self):
        """The next draft: June of the season we're in (the one after, once this June's draft is done)."""
        y = C.season_of(self.today) + 1
        return y + 1 if y in getattr(self, "draft_results", {}) else y

    def ensure_draft_class(self):
        year = self.draft_year()
        if year not in self.draft_classes:
            self.draft_classes[year] = DR.make_class(self, year, seed=random.randrange(1 << 30))
        if year not in self.__dict__.setdefault("declared", {}):     # before entry day: outside players are on the board
            DR.add_outside(self, self.draft_classes[year], year, random.Random(year * 31 + 7))
            self.mock_board_ranks(year)            # the big board follows the mocks
        DR.refresh_lines(self, self.draft_classes[year])

    def declare_day(self):
        """Early entry day: everyone's eligibility is checked as of today (seniors are in, out of eligibility), then
        the ones who can choose decide (DR.declare_chance). Until today the board and mocks list everyone who might enter."""
        year = self.draft_year()
        if year in self.__dict__.setdefault("declared", {}) or self.today != DR.entry_day(year):
            return
        self.ensure_draft_class()
        cls = self.draft_classes[year]
        rng = random.Random(year * 977)
        went, stayed = [], []
        for p in [q for q in cls if getattr(q, "outside", None)]:     # where he stands today: a senior is a senior
            p.outside = DR.outside_status(p, year) or p.outside
        for p in sorted([q for q in cls if getattr(q, "outside", None)], key=lambda q: q.rank):
            if p.outside == "early" and rng.random() >= DR.declare_chance(p):
                cls.remove(p)
                stayed.append(p)
                continue
            went.append(p)
            if p.outside == "early" or p.rank <= 30:
                where = p.college.get("school") or "his club"
                verb = "declares for" if p.outside == "early" else "enters"
                self.transactions.append((self.today, f"{p.name} ({where}) {verb} the {year} NBA Draft "
                                          f"(projected {p.band})", "draft"))
        for p in stayed:
            for k in ("outside", "rank", "band", "band_range"):
                p.__dict__.pop(k, None)
        self.declared[year] = [p.id for p in went]
        self.mock_board_ranks(year)              # the big board follows the mocks (re-ranked without those who stayed)

    def by_record(self, teams, year):
        """Worst record first; ties broken by a draw (the same draw every time you look)."""
        rec = {r["team"]: r["pct"] for r in self.standings()}
        return sorted(teams, key=lambda t: (rec.get(t, 0.0), random.Random(year * 1000 + t).random()))

    def lottery_entries(self, year):
        """The lottery: [(team, balls, floor)], best odds first. 3-2-1 system: teams out of the play-in 3
        balls, the 9 and 10 seeds 2, the 7/8 play-in losers 1; the three worst records lose a ball and can't
        fall past the relegation floor. (Before the play-in's played: the 8 seed is the projected 7/8 loser.)"""
        L = DR.LOTTERY
        this = C.season_of(self.today) == year - 1
        if not DR.ball_system():
            if self.playoff_seed and self.playoffs and this:
                out = [t for t in self.teams if t not in self.playoff_seed]
            else:
                out = []
                for conf in self.conferences():
                    out += [r["team"] for r in self.standings(conf)][self.conf_spots(conf):]
            out = self.by_record(out, year)
            odds = DR.lottery_odds(len(out))
            return [(t, o, 99) for t, o in zip(out, odds)]
        b_out, b_bubble, b_loser = L["odds"]
        balls = {}
        for conf in self.conferences():
            rows = [r["team"] for r in self.standings(conf)]
            direct = self.conf_spots(conf) - (2 if PLAY_IN else 0)
            pi = (self.play_in or {}).get(conf) if this else None
            if PLAY_IN and len(rows) >= direct + 4:
                s7, s8, s9, s10 = pi["seeds"] if pi else rows[direct:direct + 4]
                a = (pi or {}).get("games", {}).get("A")
                loser = (a["away"] if a["score"][0] > a["score"][1] else a["home"]) if a and a["score"] else s8
                balls[loser] = b_loser
                balls[s9] = balls[s10] = b_bubble
                rest = rows[direct + 4:]
            else:
                rest = rows[self.conf_spots(conf):]
            for t in rest:
                balls[t] = b_out
        worst = self.by_record([t for t, b in balls.items() if b == b_out], year)[:L["relegated"]]
        entries = []
        for t in self.by_record(list(balls), year):
            relegated = t in worst
            entries.append((t, balls[t] - (1 if relegated else 0), L["relegated_floor"] if relegated else 99))
        entries.sort(key=lambda e: -e[1])          # by balls; worst record first within the same count
        return entries

    # ----- what next June's picks are worth -----
    def season_progress(self, year):
        """{team: share of its regular season played} for the season that ends in `year`'s draft (0 for a
        season that hasn't started)."""
        if C.season_of(self.today) + 1 != year:
            return {t: 0.0 for t in self.teams}
        rows = {r["team"]: r for r in self.standings()}
        return {t: min(1.0, (rows[t]["w"] + rows[t]["l"]) / max(1, GAMES_PER_TEAM)) for t in self.teams}

    def projected_pct(self, year):
        """{team: expected final win %}: roster strength before the season, more and more the actual record
        as games are played."""
        def strength(t):
            top = sorted((p.overall for p in self.league.team(t)), reverse=True)[:8]
            return sum(top) / max(1, len(top))
        st = {t: strength(t) for t in self.teams}
        mean = sum(st.values()) / len(st)
        done = self.season_progress(year)
        rows = {r["team"]: r for r in self.standings()} if C.season_of(self.today) + 1 == year else {}
        out = {}
        for t in self.teams:
            prior = max(0.15, min(0.85, 0.5 + T.PICKS["strength_pct"] * (st[t] - mean)))
            w = done[t]
            out[t] = w * rows[t]["pct"] + (1 - w) * prior if t in rows and w > 0 else prior
        return out

    def slot_dist(self, year):
        """{team: [chance its own pick is #1, #2, ... #60]} for the next draft: the exact order once the
        lottery's done, otherwise simulated finishes (spread shrinking as the season goes) and lotteries."""
        out_years = max(0, year - self.draft_year())
        # next draft: redone daily (and after trades); later ones barely move, so every two weeks
        key = (year, self.today, len(self.transactions)) if not out_years else (year, self.today.toordinal() // 14)
        caches = self.__dict__.setdefault("_slot_caches", {})
        if year in caches and caches[year][0] == key:
            return caches[year][1]
        n_slots = 2 * len(self.teams)
        dist = {t: [0.0] * n_slots for t in self.teams}
        if year in self.lotteries:
            order = [(1, t) for t in self.teams]     # exact
            for r in self.lotteries[year]["order"]:
                dist[r["orig"]][r["pick"] - 1] = 1.0
            caches[year] = (key, dist)
            return dist
        P = T.PICKS
        base = self.projected_pct(year)
        done = self.season_progress(year)
        if out_years:     # rosters change a lot by then: pull toward .500, more spread
            base = {t: 0.5 + (v - 0.5) * T.PICKS["future_pull"] ** out_years for t, v in base.items()}
            done = {t: -T.PICKS["future_spread"] * out_years for t in self.teams}
        rng = random.Random(year * 31 + self.today.toordinal())
        bans = self.lottery_bans(year)
        L = DR.LOTTERY
        for _ in range(P["sims"]):
            pct = {t: base[t] + rng.gauss(0, P["early_noise"] + (P["late_noise"] - P["early_noise"]) * done[t])
                   for t in self.teams}
            worst_first = sorted(self.teams, key=lambda t: pct[t])
            balls = {}
            for conf in self.conferences():
                rows = sorted((t for t in self.teams if self.conference(t) == conf or conf is None), key=lambda t: -pct[t])
                direct = self.conf_spots(conf) - (2 if PLAY_IN else 0)
                if DR.ball_system() and PLAY_IN and len(rows) >= direct + 4:
                    s7, s8, s9, s10 = rows[direct:direct + 4]
                    loser = s8 if rng.random() < 0.6 else s7          # the higher seed usually wins 7 vs 8
                    balls[loser] = L["odds"][2]
                    balls[s9] = balls[s10] = L["odds"][1]
                    rest = rows[direct + 4:]
                else:
                    rest = rows[self.conf_spots(conf):]
                for t in rest:
                    balls[t] = L["odds"][0] if DR.ball_system() else 1
            if DR.ball_system():
                out3 = [t for t in worst_first if balls.get(t) == L["odds"][0]][:L["relegated"]]
                entries = [(t, balls[t] - (1 if t in out3 else 0), L["relegated_floor"] if t in out3 else 99)
                           for t in worst_first if t in balls]
                entries.sort(key=lambda e: -e[1])
                drawn = DR.draw_balls(entries, rng, *bans)
            else:
                drawn = DR.draw_lottery([t for t in worst_first if t in balls], rng)
            first = drawn + [t for t in worst_first if t not in drawn]
            for i, t in enumerate(first):
                dist[t][i] += 1.0 / P["sims"]
            for i, t in enumerate(worst_first):
                dist[t][len(self.teams) + i] += 1.0 / P["sims"]
        caches[year] = (key, dist)
        return dist

    def pick_ev(self, pick):
        """What a pick in the next draft is worth: each slot's value x the chance it lands there, with its
        protection taken into account (a protected slot is worth what the owner gets instead)."""
        year, rnd, orig = int(pick["draftYear"]), int(pick["round"]), int(pick["originalTeamID"])
        dist = self.slot_dist(year).get(orig)
        if not dist:
            return T.pick_value(pick, year)
        n = len(self.teams)
        rng = DR.prot_range(pick.get("protectedTop"), rnd)
        what = (pick.get("ifProtected") or "void").strip()
        if "noswap" in what:
            rng = None
        ev = 0.0
        for i in range(n):
            p = dist[(rnd - 1) * n + i]
            if not p:
                continue
            slot = (rnd - 1) * n + i + 1
            v = T.slot_value(slot)
            if rng and rng[0] <= slot <= rng[1]:
                first_tok = what.split(">")[0]
                if first_tok.startswith("rollover"):
                    # next year's 1st instead: a bit less if it's protected again
                    v = T.PICKS["first"] * T.PICKS["yearly"] * (0.7 if ":" in first_tok else 0.8)
                else:              # 2nds instead (toSeconds / pick:...), or nothing (void, or it goes elsewhere)
                    v = T.PICKS["second"] * (first_tok.count("pick:") + first_tok.count("toSeconds"))
            ev += p * v
        return ev * T.PICKS["yearly"] ** max(0, year - self.draft_year())

    def swap_ev(self, year, rnd, giver, holder):
        """What the right to swap is worth to the holder: how often, and by how much, the giver's pick lands
        ahead of the holder's own (from the same simulated finishes and lotteries)."""
        dist = self.slot_dist(year)
        a, b = dist.get(giver), dist.get(holder)
        if not a or not b:
            return 0.0
        n = len(self.teams)
        off = (rnd - 1) * n
        va = [(a[off + i], T.slot_value(off + i + 1)) for i in range(n) if a[off + i]]
        vb = [(b[off + j], T.slot_value(off + j + 1)) for j in range(n) if b[off + j]]
        ev = sum(pa * pb * max(0.0, x - y) for pa, x in va for pb, y in vb)
        return ev * T.PICKS["yearly"] ** max(0, year - self.draft_year())

    def lottery_bans(self, year):
        """A team's own pick can't be #1 two drafts in a row, or top 5 three in a row."""
        hist = getattr(self, "lottery_history", {})
        last, before = hist.get(year - 1, []), hist.get(year - 2, [])
        no_first = set(last[:1])
        streak = DR.LOTTERY.get("top5_streak", 3)
        no_top5 = set(last[:5]) & set(before[:5]) if streak == 3 else set()
        return no_first, no_top5

    def lottery_teams(self, year):
        return [e[0] for e in self.lottery_entries(year)]

    def draft_order(self, year):
        """[dict(pick, round, orig, owner, note)]: the real order once the lottery is done. Before that, the
        projected one: lottery teams by their odds, then by record, with protections, swaps and pick pools
        worked out as if the draft were today (on a copy, nothing changes)."""
        if year in self.lotteries:
            return self.lotteries[year]["order"]
        key = (year, self.today, len(self.transactions), len(self.picks))
        cache = getattr(self, "_order_cache", None)
        if cache and cache[0] == key:
            return cache[1]
        lot = self.lottery_teams(year)
        rest = self.by_record([t for t in self.teams if t not in lot], year)
        everyone = self.by_record(list(self.teams), year)
        order = [(1, t) for t in lot + rest] + [(2, t) for t in everyone]
        import copy
        out = DR.resolve_picks(copy.deepcopy(self.picks), year, order, abbr, getattr(self, "pick_rules", []))
        for r in out:
            k = DR.find_pick(self.picks, year, r["round"], r["orig"])
            if k and (k.get("pooled") or "").strip() and not r["note"].startswith("pick pool"):
                r["note"] = "pick pool: " + r["note"] if r["note"] else "pick pool"
        self._order_cache = (key, out)
        return out

    def run_lottery(self):
        """Lottery night: the top picks are drawn, the order is set, protections and swaps settle."""
        year = self.draft_year()
        entries = self.lottery_entries(year)
        lot = [e[0] for e in entries]
        if DR.ball_system():
            no_first, no_top5 = self.lottery_bans(year)
            drawn = DR.draw_balls(entries, random.Random(), no_first, no_top5)
        else:
            drawn = DR.draw_lottery(lot, random.Random())
        self.lottery_history = getattr(self, "lottery_history", {})
        self.lottery_history[year] = drawn[:5]
        rest = self.by_record([t for t in self.teams if t not in lot], year)
        everyone = self.by_record(list(self.teams), year)
        order = [(1, t) for t in drawn + rest] + [(2, t) for t in everyone]
        res = DR.resolve_picks(self.picks, year, order, abbr, getattr(self, "pick_rules", []))
        self.lotteries[year] = dict(order=res, before=lot, day=self.today)
        win = drawn[0]
        seed = lot.index(win) + 1
        owner = res[0]["owner"]
        who = abbr(owner) if owner == win else f"{abbr(owner)} (from {abbr(win)})"
        if DR.ball_system():
            b = dict((e[0], e[1]) for e in entries)[win]
            odds = b / sum(e[1] for e in entries) * 100
            msg = (f"Draft lottery: {who} wins the #1 pick with {b:g} ball{'s' if b != 1 else ''} ({odds:.1f}% odds). "
                   f"Top 5: " + ", ".join(abbr(t) for t in drawn[:5]) + ".")
        else:
            jumps = [f"{abbr(t)} #{i + 1}" for i, t in enumerate(drawn[:5]) if lot.index(t) > i]
            msg = (f"Draft lottery: {who} wins the #1 pick, from the {self.ordinal(seed)}-best odds."
                   + (f" Moving up: {', '.join(jumps)}." if jumps else ""))
        self.transactions.append((self.today, msg, "draft"))
        mine = [r["pick"] for r in res if r["owner"] == self.team]
        yours = (f" You pick at #{', #'.join(str(n) for n in mine)}." if mine else " You don't have a pick.")
        self.notice = (msg + yours, self.today)

    @staticmethod
    def ordinal(n):
        return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"

    # ----- draft night -----
    def draft_night_today(self):
        """Round 1 is night one, round 2 the next night (draft room either night until that round is done)."""
        year = C.season_of(self.today) + 1
        if year in self.draft_results or self.today <= SAVE_START:
            return False
        first = DR.draft_day(year)
        if self.today == first:
            return not self.round_done(1)
        return self.today == first + datetime.timedelta(days=1)

    def tonight(self):
        """Which round is being picked today (1 on night one, 2 after)."""
        year = C.season_of(self.today) + 1
        return 1 if self.today <= DR.draft_day(year) else 2

    def round_done(self, rnd):
        d = self.draft_live
        return bool(d) and all(r.get("player") for r in d["order"] if r["round"] <= rnd) or \
            bool(d) and not d["left"]

    def start_draft(self):
        if self.draft_live:
            return
        year = C.season_of(self.today) + 1
        if year not in self.lotteries:
            self.run_lottery()
        self.ensure_draft_class()
        order = [dict(r) for r in self.lotteries[year]["order"]]
        for r in order:      # a pick nobody has settled yet (owner 0 on the sheet) stays with its team
            if r["owner"] not in self.teams:
                r["note"] = (r["note"] + "; " if r["note"] else "") + "not settled, stays with " + abbr(r["orig"])
                r["owner"] = r["orig"]
        self.draft_live = dict(year=year, order=order, at=0, rng=random.Random(),
                               left=sorted(self.draft_classes[year], key=lambda p: p.rank), last=None)
        self.dr_room_scroll = 0
        self.dr_room_pick = None

    def open_draft_room(self):
        self.start_draft()
        self.screen = "draftroom"      # you step through the picks yourself (Next pick)

    def end_draft_night(self):
        """Round 1's done: back to the calendar, round 2 is tomorrow night."""
        self.screen = "calendar"
        self.notice = ("Round 1 is in the books. Round 2 is tomorrow night.", self.today)

    def on_clock(self):
        d = self.draft_live
        if not d or d["at"] >= len(d["order"]) or not d["left"]:
            return None
        r = d["order"][d["at"]]
        return r if r["round"] <= self.tonight() else None

    def open_pick_years(self):
        """Future picks: every team's 1st and 2nd exist (and can be traded) PICK_YEARS drafts out. When a draft is
        done (the night after round 1), the next year opens: after the 2027 draft, the 2034 picks. Any missing
        year inside the window is filled in (older saves stopped at 2033)."""
        if not self.teams:
            return
        y = self.today.year
        last = y if self.today > DR.draft_day(y) + datetime.timedelta(days=1) else y - 1
        want = last + PICK_YEARS
        have = {int(k["draftYear"]) for k in self.picks}
        if have and max(have) >= want and all(z in have for z in range(last + 1, want + 1)):
            return
        cols = list(self.picks[0].keys()) if self.picks else ["pickID", "draftYear", "round", "originalTeamID",
                                                               "ownerTeamID", "protectedTop", "ifProtected",
                                                               "swapTeamID", "pooled", "notes"]
        nid = max([int(k["pickID"]) for k in self.picks] + [0]) + 1
        opened = []
        for year in range(last + 1, want + 1):
            if year in have:
                continue
            for rnd in (1, 2):
                for t in sorted(self.teams):
                    row = dict.fromkeys(cols, "")
                    row.update(pickID=str(nid), draftYear=str(year), round=str(rnd), originalTeamID=str(t),
                               ownerTeamID=str(t))
                    self.picks.append(row)
                    nid += 1
            opened.append(year)
        if opened and self.today > SAVE_START:
            self.transactions.append((self.today, f"{', '.join(map(str, opened))} draft picks can now be traded", "draft"))

    def make_pick(self, p):
        """The team on the clock takes p: the team holds his rights (he signs from July 1, see gm_rights)."""
        d = self.draft_live
        r = d["order"][d["at"]]
        r["player"] = p
        d["left"].remove(p)
        d["last"] = r
        d["at"] += 1
        p.info["draftFrom"] = str(p.team)      # the club he was drafted from (college owner goals)
        self.hold_rights(p, r["owner"], r["pick"], r["round"], d["year"])
        self.add_fame(p, "DRAFTED", sim.top_league(), r["owner"], max(1, r["pick"]) ** -0.5)   # #1 all of it, #10 about a third
        pos = DR.positions(p).split(" / ")[0]
        self.transactions.append((self.today, f"Draft #{r['pick']}: {abbr(r['owner'])} selects {p.name} "
                                  f"({pos}, {p.info.get('nationality', '')})", "draft"))
        self.dr_room_pick = None
        self.dr_room_show = p           # the profile panel shows who just went

    def sim_draft(self, to_end=False, one=False):
        """AI teams pick until it's your turn (you pick yourself), or to the end (your GM picks for you)."""
        d = self.draft_live
        while self.on_clock():
            r = d["order"][d["at"]]
            if r["owner"] == self.team and not to_end:
                return
            self.make_pick(DR.choose(self, r["owner"], d["left"], d["year"], d["rng"], r["pick"]))
            if one:
                return

    def gm_pick(self):
        r = self.on_clock()
        if r:
            self.make_pick(DR.choose(self, r["owner"], self.draft_live["left"], self.draft_live["year"],
                                     self.draft_live["rng"], r["pick"]))

    def your_pick(self, p):
        self.make_pick(p)

    def next_pick(self):
        r = self.on_clock()
        if r and r["owner"] != self.team:
            self.sim_draft(one=True)

    def add_to_league(self, p):
        """A new player (draft pick or undrafted free agent) joins the league's player list."""
        if p in self.league.players:
            return
        self.league.players.append(p)
        self.league.rate_player(p)
        dv = self.dev
        dv.start.setdefault(p.id, {k: p.s(k) for k in next(iter(dv.start.values())).keys()} if dv.start else {})
        dv.start_height.setdefault(p.id, p.height_in)
        dv.growth_rolled.setdefault(p.id, set())
        dv.decline.setdefault(p.id, 1 + dv.rng.uniform(-D.DEV["decline_spread"], D.DEV["decline_spread"]))
        self._lps = (None, None)

    def draw_draft_room(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        d = self.draft_live
        if not d:
            self.screen = "draft"
            return
        year, order = d["year"], d["order"]
        r_now = self.on_clock()
        color = team_color(self.team)
        # left: every pick
        left = pygame.Rect(32, 84, 380, H - 84 - 24)
        pygame.draw.rect(s, CARD, left, border_radius=12)
        text(s, f"{year} NBA Draft", left.x + 20, left.y + 16, 24, TEXT, bold=True)
        text(s, f"Night {self.tonight()}", left.right - 20, left.y + 22, 14, SOFT, bold=True, align="right")
        row_h = 24
        y0 = left.y + 56
        rows = (left.bottom - 10 - y0) // row_h
        first = max(0, min(d["at"] - rows // 3, len(order) - rows))
        y = y0
        for r in order[first:first + rows]:
            now = r is r_now
            if now:
                pygame.draw.rect(s, hex_color("FFF4D6"), (left.x + 8, y, left.width - 16, row_h), border_radius=4)
            if r["owner"] == self.team:
                pygame.draw.rect(s, color, (left.x + 8, y + 3, 4, row_h - 6))
            text(s, r["pick"], left.x + 40, y, 13, SOFT, align="right", h=row_h)
            pygame.draw.rect(s, team_color(r["owner"]), (left.x + 50, y + 6, 5, row_h - 12))
            text(s, abbr(r["owner"]), left.x + 62, y, 13, TEXT, bold=True, h=row_h)
            if r.get("player"):
                text(s, clip(r["player"].name, 13, 180), left.x + 108, y, 13, TEXT, h=row_h)
                text(s, DR.positions(r["player"]).split(" / ")[0], left.right - 16, y, 12, SOFT, align="right", h=row_h)
            elif now:
                text(s, "On the clock", left.x + 108, y, 13, hex_color("B8860B"), bold=True, h=row_h)
            if r["round"] == 1 and r["pick"] == sum(1 for q in order if q["round"] == 1):
                pygame.draw.line(s, SOFT, (left.x + 8, y + row_h - 1), (left.right - 8, y + row_h - 1), 2)
            y += row_h
        # middle: who's up, and who's left
        mid = pygame.Rect(left.right + 16, 84, 640, H - 84 - 24)
        pygame.draw.rect(s, CARD, mid, border_radius=12)
        x = mid.x + 24
        if r_now:
            mine = r_now["owner"] == self.team
            pygame.draw.rect(s, team_color(r_now["owner"]), (x, mid.y + 20, 8, 56))
            text(s, f"Pick #{r_now['pick']}  ·  Round {r_now['round']}", x + 20, mid.y + 16, 15, SOFT, bold=True)
            text(s, ("You're on the clock" if mine else f"{sim.TEAM_NAMES[r_now['owner']]} on the clock"),
                 x + 20, mid.y + 38, 26, TEXT, bold=True)
            if r_now["orig"] != r_now["owner"]:
                text(s, f"via {abbr(r_now['orig'])}", mid.right - 24, mid.y + 22, 14, SOFT, align="right")
        elif self.tonight() == 1 and d["left"]:
            text(s, "Round 1 is done", x, mid.y + 30, 28, TEXT, bold=True)
        else:
            text(s, "Draft complete", x, mid.y + 30, 28, TEXT, bold=True)
        last = d["last"]
        if last:      # the pick is in
            p = last["player"]
            box = pygame.Rect(x, mid.y + 88, mid.width - 48, 58)
            pygame.draw.rect(s, HEADER_BG, box, border_radius=8)
            pygame.draw.rect(s, team_color(last["owner"]), (box.x, box.y, 6, box.height), border_radius=3)
            team = f"{sim.TEAM_NAMES[last['owner']]} {sim.TEAMS.get(last['owner'], {}).get('teamName', '')}".strip()
            text(s, clip(f"With the #{last['pick']} pick, the {team} select", 13, box.width - 32), box.x + 18, box.y + 6, 13, SOFT, bold=True)
            text(s, clip(f"{p.name}  ·  {DR.positions(p)}  ·  {p.info.get('nationality', '')}  ·  {p.band} on the board",
                         17, box.width - 32, True), box.x + 18, box.y + 26, 17, TEXT, bold=True)
        # buttons
        by = mid.y + 158
        if r_now and r_now["owner"] != self.team:
            self.button(s, mouse, (x, by, 170, 38), "Next pick  >", self.next_pick, ACCENT, ACCENT_HOVER, size=15)
            upcoming = any(r["owner"] == self.team for r in order[d["at"]:])
            if upcoming:
                self.button(s, mouse, (x + 182, by, 200, 38), "Sim to my pick  >>", self.sim_draft, BUTTON,
                            BUTTON_HOVER, size=15)
            self.button(s, mouse, (x + (394 if upcoming else 182), by, 170, 38), "Sim to end  >>",
                        lambda: self.sim_draft(to_end=True), BUTTON, BUTTON_HOVER, size=15)
        elif r_now:
            text(s, "Pick a player from the list, then hit Draft. Or let your GM decide.", x, by, 15, TEXT, h=38)
        elif self.tonight() == 1 and d["left"]:
            self.button(s, mouse, (x, by, 260, 38), "End night 1  >", self.end_draft_night, ACCENT, ACCENT_HOVER, size=16)
            text(s, "Round 2 is tomorrow night.", x + 276, by, 15, SOFT, h=38)
        else:
            self.button(s, mouse, (x, by, 220, 38), "Finish draft  >", self.finish_draft, ACCENT, ACCENT_HOVER, size=16)
        # available players
        y = by + 54
        pygame.draw.rect(s, HEADER_BG, (mid.x, y, mid.width, 30))
        cols = [("AGE", 50), ("POS", 110), ("HT", 55), ("PROJECTION", 125)]
        name_w = mid.width - 48 - 44 - sum(w for _, w in cols)
        text(s, "#", x, y, 13, TEXT, bold=True, h=30)
        text(s, "AVAILABLE", x + 44, y, 13, TEXT, bold=True, h=30)
        cx = x + 44 + name_w
        for label, cw in cols:
            cx += cw
            text(s, label, cx - 8, y, 13, TEXT, bold=True, align="right", h=30)
        y += 30
        avail = d["left"]
        rh = 28
        nrows = max(1, (mid.bottom - 10 - y) // rh)
        self.dr_room_scroll = max(0, min(getattr(self, "dr_room_scroll", 0), len(avail) - nrows))
        yours = bool(r_now and r_now["owner"] == self.team)
        just = getattr(self, "dr_room_show", None)
        pick = self.dr_room_pick if self.dr_room_pick in avail else (avail[0] if avail else None)
        for p in avail[self.dr_room_scroll:self.dr_room_scroll + nrows]:
            row = pygame.Rect(mid.x + 10, y, mid.width - 20, rh)
            if p is pick and (yours or self.dr_room_pick in avail or just is None):
                pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
                pygame.draw.rect(s, color, (row.x, row.y + 4, 4, rh - 8))
            elif row.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
            self.buttons.append((row, lambda pl=p: setattr(self, "dr_room_pick", pl)))
            text(s, p.rank, x, y, 14, SOFT, h=rh)
            text(s, clip(p.name, 15, name_w - 8, True), x + 44, y, 15, TEXT, bold=True, h=rh)
            n = p.height_in
            vals = [int(p.age_at_draft), DR.positions(p), f"{sim.feet_text(n)}", p.band]
            cx = x + 44 + name_w
            for (label, cw), v in zip(cols, vals):
                cx += cw
                if label == "PROJECTION":
                    text(s, v, cx - 8, y, 14, self.band_color(v), bold=True, align="right", h=rh)
                else:
                    text(s, clip(str(v), 14, cw - 8), cx - 8, y, 14, TEXT, align="right", h=rh)
            pygame.draw.line(s, LINE, (mid.x, y + rh - 1), (mid.right, y + rh - 1))
            y += rh
        # right: scouting profile, and the buttons when you're up
        right = pygame.Rect(mid.right + 16, 84, W - 32 - mid.right - 16, H - 84 - 24)
        shown = pick
        if not yours and self.dr_room_pick not in avail and just is not None and just not in avail:
            shown = just       # nothing picked to look at: show who just went
        if shown:
            self.draw_prospect(s, shown, pygame.Rect(right.x, right.y, right.width, right.height - (70 if yours else 0)))
            if yours:
                bx = right.x
                self.button(s, mouse, (bx, right.bottom - 54, right.width - 180, 50), clip(f"Draft {pick.name}", 17, right.width - 200),
                            lambda pl=pick: self.your_pick(pl), color, color, WHITE, 17)
                self.button(s, mouse, (right.right - 168, right.bottom - 54, 168, 50), "Let GM pick", self.gm_pick,
                            BUTTON, BUTTON_HOVER, size=15)

    def finish_draft(self):
        """Draft's over: undrafted players become free agents, results are kept, next year's class is out."""
        d = self.draft_live
        if not d:
            return
        for p in d["left"]:
            status = p.__dict__.pop("outside", None)
            if status in ("early", "auto"):      # an early entrant or an overseas pro nobody took: back to his team
                continue
            if status:
                DR.finish_college_year(p)
            p.team = 0
            p.info.update(teamID="0", contractType="freeAgent", faSince=self.today.isoformat(),
                          experience=p.info.get("experience", "") if status else "", draftYear=str(d["year"]))
            if hasattr(p, "_contract"):
                del p._contract
            self.add_to_league(p)
        self.draft_results[d["year"]] = [r for r in d["order"] if r.get("player")]
        mine = [f"#{r['pick']} {r['player'].name}" for r in d["order"] if r.get("player") and r["owner"] == self.team]
        self.notice = (f"The {d['year']} draft is done." + (f" You took {', '.join(mine)}: decide on them in Your picks"
                       " (deals from July 1)." if mine else "") + f" {len(d['left'])} undrafted players are free agents.", self.today)
        self.draft_live = None
        self.ensure_draft_class()      # next year's class
        if self.screen == "draftroom":
            if mine:
                self.open_rights()
            else:
                self.screen = "calendar"

    # ----- a draft night from the calendar -----
    def open_draft_day(self, year, rnd):
        """Click a draft night on the calendar: who went that night (once it's happened), else the draft board."""
        if year in self.__dict__.get("draft_results", {}):
            self.screen = "draftday"
            self.dd_year, self.dd_round = year, rnd
        else:
            self.open_draft()

    def draw_draft_day(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        year, rnd = self.dd_year, self.dd_round
        picks = [r for r in self.draft_results.get(year, []) if r.get("round") == rnd]
        text(s, f"{year} NBA Draft: round {rnd}", 40, 84, 34, TEXT, bold=True)
        for i, k in enumerate((1, 2)):              # switch nights
            on = k == rnd
            self.button(s, mouse, (W - 40 - 260 + i * 130, 88, 120, 36), f"Round {k}",
                        lambda k=k: setattr(self, "dd_round", k), BUTTON if on else HEADER_BG, BUTTON_HOVER,
                        WHITE if on else TEXT, 15, 8)
        panel = pygame.Rect(40, 138, W - 80, H - 138 - 20)
        pygame.draw.rect(s, CARD, panel, border_radius=12)
        cols = (("PICK", 70), ("TEAM", 250), ("PLAYER", 300), ("POS", 110), ("AGE", 70), ("FROM", 300), ("OVR", 70))
        x, y = panel.x + 20, panel.y + 12
        for label, cw in cols:
            text(s, label, x, y, 13, SOFT, bold=True)
            x += cw
        y += 24
        rh = max(18, min(26, (panel.bottom - 10 - y) // max(1, len(picks))))   # one night fits on the page
        for j, r in enumerate(picks):
            p = r["player"]
            yy = y + j * rh
            rect = pygame.Rect(panel.x + 10, yy, panel.width - 20, rh)
            if rect.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, rect, border_radius=4)
            self.buttons.append((rect, lambda pl=p: self.open_player(pl)))
            if r["owner"] == self.team:                  # your picks
                pygame.draw.rect(s, team_color(self.team), (panel.x + 10, yy, 4, rh))
            frm = str(p.info.get("draftFrom") or "")
            frm_name = sim.TEAM_NAMES.get(int(frm), "") if frm.isdigit() and int(frm) > 0 else (p.info.get("nationality") or "")
            age = self.age(p)
            vals = (f"#{r['pick']}", sim.TEAM_NAMES.get(r["owner"], abbr(r["owner"])), p.name,
                    "/".join(sim.position_list(p)) or "-", age if age is not None else "-", frm_name, self.shown_ovr(p))
            x = panel.x + 20
            for (label, cw), v in zip(cols, vals):
                text(s, clip(str(v), 14, cw - 10), x, yy, 14, TEXT, bold=label in ("PICK", "PLAYER"), h=rh)
                x += cw
        if not picks:
            text(s, "Nobody was taken this round.", panel.x + 20, y + 8, 16, SOFT)

    def open_draft(self):
        self.screen = "draft"
        self.dr_scroll = 0
        self.ensure_draft_class()
        cl = self.draft_classes[self.draft_year()]
        if getattr(self, "dr_pick", None) not in cl:
            self.dr_pick = min(cl, key=lambda p: p.rank)

    def scroll_draft(self, rows):
        if getattr(self, "dr_view", "board") == "mocks":
            n = len(next((m["picks"] for m in reversed(self.__dict__.get("mocks", {}).get(getattr(self, "mk_outlet", None), []))), []))
            self.mk_scroll = max(0, min(getattr(self, "mk_scroll", 0) + rows, n - getattr(self, "mk_rows", 1)))
            return
        self.dr_scroll = max(0, min(getattr(self, "dr_scroll", 0) + rows,
                                    getattr(self, "dr_count", 0) - getattr(self, "dr_rows", 1)))

    def draw_draft(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        lg = getattr(self, "dr_league", None) or self.user_league()
        if lg not in dict(self.draft_league_options()):      # leagues without a draft (college) aren't in the list
            lg = sim.top_league()
        if lg != sim.top_league():
            self.draw_gleague_draft(s, mouse, lg)
            self.draft_league_picker(s, mouse, lg)
            return
        self.draw_nba_draft(s, mouse)
        self.draft_league_picker(s, mouse, lg)

    def draft_league_picker(self, s, mouse, lg):
        """League dropdown, top right of the team bar row (the NBA draft, or another league's)."""
        if len(self.draft_league_options()) > 1:
            rect = (getattr(self, "dr_tabs_left", 470) - 10 - 130, 102, 130, 34) if lg == sim.top_league() \
                else (W - 32 - 24 - 180, 98, 180, 38)
            self.choice_dropdown(s, mouse, rect, lg, self.draft_league_options(),
                                 lambda k: setattr(self, "dr_league", k), "dr_league")

    def draw_nba_draft(self, s, mouse):
        if getattr(self, "dr_view", "board") == "order":
            self.draw_draft_order(s, mouse)
            return
        if getattr(self, "dr_view", "board") == "mocks":
            self.draw_mocks(s, mouse)
            return
        if getattr(self, "dr_view", "board") == "rights" and self.gm_mode():
            self.draw_rights(s, mouse)
            return
        year = self.draft_year()
        cl = sorted(self.draft_classes[year], key=lambda p: p.rank)
        self.dr_count = len(cl)
        # big board on the left
        card = pygame.Rect(32, 84, 930, H - 84 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, team_color(self.team), (card.x + 24, card.y + 22, 8, 32))
        text(s, f"{year} big board", card.x + 44, card.y + 18, 28, TEXT, bold=True)
        day = DR.draft_day(year)
        self.draft_tabs(s, mouse, card)
        text(s, f"{DR.class_outlook(cl)}  Draft night {day.strftime('%b')} {day.day}.", card.x + 44, card.y + 56, 15, SOFT)
        cols = [("NATION", 110), ("AGE", 50), ("POS", 120), ("HT", 55), ("PPG", 55), ("OVR", 80), ("PROJECTION", 130)]
        name_w = card.width - 48 - 50 - sum(w for _, w in cols)
        y = card.y + 88
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 32))
        text(s, "#", card.x + 24, y, 14, TEXT, bold=True, h=32)
        text(s, "PROSPECT", card.x + 74, y, 14, TEXT, bold=True, h=32)
        cx = card.x + 24 + 50 + name_w
        for label, cw in cols:
            cx += cw
            text(s, label, cx - 8, y, 14, TEXT, bold=True, align="right", h=32)
        y += 32
        row_h = 32
        self.dr_rows = max(1, (card.bottom - 8 - y) // row_h)
        self.dr_scroll = max(0, min(getattr(self, "dr_scroll", 0), len(cl) - self.dr_rows))
        first = self.dr_scroll
        if len(cl) > self.dr_rows:
            track = pygame.Rect(card.right - 10, y, 6, self.dr_rows * row_h)
            pygame.draw.rect(s, HEADER_BG, track, border_radius=3)
            th = max(30, track.height * self.dr_rows // len(cl))
            ty = track.y + (track.height - th) * first // max(1, len(cl) - self.dr_rows)
            pygame.draw.rect(s, SOFT, (track.x, ty, track.width, th), border_radius=3)
        pick = getattr(self, "dr_pick", None)
        for p in cl[first:first + self.dr_rows]:
            row = pygame.Rect(card.x + 12, y, card.width - 28, row_h)
            if p is pick:
                pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
                pygame.draw.rect(s, team_color(self.team), (row.x, row.y + 4, 4, row_h - 8))
            elif row.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
            self.buttons.append((row, lambda pl=p: setattr(self, "dr_pick", pl)))
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            text(s, p.rank, card.x + 24, y, 15, SOFT, h=row_h)
            text(s, clip(p.name, 17, name_w - 8, True), card.x + 74, y, 16, TEXT, bold=True, h=row_h)
            n = round(DR.sim.inches(p.info["height"]))
            vals = [p.info.get("nationality", ""), int(p.age_at_draft), DR.positions(p), f"{sim.feet_text(n)}",
                    p.college["ppg"], self.shown_ovr(p) if self.team is not None else "-", p.band]
            cx = card.x + 24 + 50 + name_w
            for (label, cw), v in zip(cols, vals):
                cx += cw
                if label == "PROJECTION":
                    text(s, v, cx - 8, y, 15, self.band_color(p.band), bold=True, align="right", h=row_h)
                elif label == "OVR":          # your scouts' range (team color: you're scouting him)
                    on = self.team is not None and self.watching(p)
                    text(s, v, cx - 8, y, 15, team_color(self.team) if on else TEXT, bold=True, align="right", h=row_h)
                else:
                    text(s, clip(str(v), 15, cw - 10) if label in ("NATION", "POS") else v, cx - 8, y, 15, TEXT,
                         align="right", h=row_h)
            y += row_h
        if pick in cl:
            self.draw_prospect(s, pick, pygame.Rect(card.right + 20, 84, W - 32 - card.right - 20, H - 84 - 24))

    def draft_tabs(self, s, mouse, card):
        view = getattr(self, "dr_view", "board")
        tabs = (("board", "Big board"), ("mocks", "Mock drafts"), ("order", "Draft order")) + \
            ((("rights", "Your picks"),) if self.gm_mode() else ())
        tw = 118
        self.dr_tabs_left = card.right - 24 - len(tabs) * (tw + 6) + 6     # the league picker sits just left of these
        for i, (key, label) in enumerate(tabs):
            on = view == key
            self.button(s, mouse, (self.dr_tabs_left + i * (tw + 6), card.y + 18, tw, 34), label,
                        lambda k=key: setattr(self, "dr_view", k), BUTTON if on else HEADER_BG,
                        BUTTON_HOVER if on else LINE, WHITE if on else TEXT, 15, 6)

    def draw_draft_order(self, s, mouse):
        year = self.draft_year()
        done = year in self.lotteries
        order = self.draft_order(year)
        card = pygame.Rect(32, 84, W - 64, H - 84 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, team_color(self.team), (card.x + 24, card.y + 22, 8, 32))
        text(s, f"{year} draft order", card.x + 44, card.y + 18, 28, TEXT, bold=True)
        self.draft_tabs(s, mouse, card)
        lday, dday = DR.lottery_day(year), DR.draft_day(year)
        if done:
            sub = f"Lottery done {lday.strftime('%b')} {lday.day}. Draft night {dday.strftime('%b')} {dday.day}."
        else:
            sub = (f"Projected from the standings. Lottery {lday.strftime('%b')} {lday.day}: the top "
                   f"{DR.LOTTERY['picks']} picks are drawn. Draft night {dday.strftime('%b')} {dday.day}.")
            if DR.ball_system():
                sub = (f"Projected. Lottery {lday.strftime('%b')} {lday.day}, 3-2-1 system: all {DR.LOTTERY['picks']} lottery picks "
                       f"are drawn, the 3 worst teams lose a ball and can't fall past #{DR.LOTTERY['relegated_floor']}. "
                       f"Draft {dday.strftime('%b')} {dday.day}.")
        text(s, sub, card.x + 44, card.y + 56, 15, SOFT)
        rec = {r["team"]: f"{r['w']}-{r['l']}" for r in self.standings()}
        entries = None if done else self.lottery_entries(year)
        lot = self.lotteries[year]["before"] if done else [e[0] for e in entries]
        if DR.ball_system() and entries:
            f1, f5 = DR.ball_odds(entries, *self.lottery_bans(year))
            first, top = [f1[t] for t in lot], [f5[t] for t in lot]
            nballs = {e[0]: e[1] for e in entries}
        elif entries:
            first, top = DR.top_odds(len(lot))
            nballs = {}
        half = (card.width - 72) // 2
        row_h = 22
        for col, rnd in enumerate((1, 2)):
            x = card.x + 24 + col * (half + 24)
            y = card.y + 88
            picks = [r for r in order if r["round"] == rnd]
            pygame.draw.rect(s, HEADER_BG, (x, y, half, 28))
            text(s, f"ROUND {rnd}", x + 10, y, 13, TEXT, bold=True, h=28)
            if rnd == 1:
                head = ("#1 / TOP 5 ODDS" if DR.ball_system() else "#1 / TOP 4 ODDS") if not done else "MOVE"
                text(s, head, x + half - 10, y, 13, TEXT, bold=True, align="right", h=28)
            text(s, "RECORD", x + half - (150 if rnd == 1 else 10), y, 13, TEXT, bold=True, align="right", h=28)
            y += 28
            for r in picks:
                n = r["pick"] if rnd == 1 else r["pick"] - len([q for q in order if q["round"] == 1])
                mine = r["owner"] == self.team
                if mine:
                    pygame.draw.rect(s, HOVER_BG, (x, y, half, row_h))
                    pygame.draw.rect(s, team_color(self.team), (x, y + 3, 4, row_h - 6))
                if rnd == 1 and n == len(lot):
                    pygame.draw.line(s, SOFT, (x, y + row_h - 1), (x + half, y + row_h - 1), 2)
                text(s, n, x + 30, y, 14, SOFT, align="right", h=row_h)
                settled = r["owner"] in sim.TEAM_NAMES
                if settled:
                    pygame.draw.rect(s, team_color(r["owner"]), (x + 40, y + 5, 6, row_h - 10))
                text(s, sim.TEAM_NAMES[r["owner"]] if settled else "Not settled", x + 54, y, 14,
                     TEXT if settled else SOFT, bold=mine, h=row_h)
                extra = f"via {abbr(r['orig'])}" if r["orig"] != r["owner"] else ""
                if not settled:
                    k = DR.find_pick(self.picks, year, r["round"], r["orig"])
                    extra = f"{abbr(r['orig'])}'s pick: " + ((k or {}).get("notes") or "")
                if r["note"]:
                    extra = (extra + "  ·  " if extra else "") + r["note"]
                text(s, clip(extra, 12, half - (410 if rnd == 1 else 270)), x + 200, y, 12, SOFT, h=row_h)
                text(s, rec.get(r["orig"], ""), x + half - (150 if rnd == 1 else 10), y, 14, TEXT, align="right", h=row_h)
                if rnd == 1 and r["orig"] in lot:
                    seed = lot.index(r["orig"])
                    if not done:
                        b = nballs.get(r["orig"])
                        balls = f"{b:g} ball{'s' if b != 1 else ''}  " if b is not None else ""
                        text(s, f"{balls}{first[seed] * 100:.1f}% / {top[seed] * 100:.1f}%", x + half - 10, y, 14, TEXT,
                             align="right", h=row_h)
                    else:
                        move = seed + 1 - n
                        label = f"+{move}" if move > 0 else (str(move) if move < 0 else "-")
                        text(s, label, x + half - 10, y, 14, WIN if move > 0 else (LOSS if move < 0 else SOFT),
                             bold=move != 0, align="right", h=row_h)
                y += row_h

    BAND_COLORS = {"#1 pick": "B8860B", "Top 2": "B8860B", "Top 3": "B8860B", "Top 5": "C2561A",
                   "Top 10": "C2561A", "Lottery": "2B7BD6", "Top 20": "2B7BD6", "First round": "1E9E4A"}

    def band_color(self, band):
        return hex_color(self.BAND_COLORS.get(band, "6C6D6F"))

    def draw_prospect(self, s, p, card):
        """Scouting profile: what scouts see. No ratings."""
        pygame.draw.rect(s, CARD, card, border_radius=12)
        x, y = card.x + 28, card.y + 22
        name = clip(p.name, 28, card.width - 56 - (0 if self.team is None else 120 if self.known(p) else 340), True)
        if self.team is not None:            # your scouts' read on him, and a slot to scout him
            if self.known(p):
                text(s, f"{self.shown_ovr(p)} OVR", card.right - 28, y, 22, TEXT, bold=True, align="right", h=36)
            else:
                self.scout_button(s, getattr(self, "_real_mouse", (-1, -1)), p,
                                  (card.right - 28 - 140, y, 140, 36))
                w = text(s, f"{self.knowledge(p) * 100:.0f}% scouted", card.right - 28 - 140 - 14, y, 13, SOFT,
                         align="right", h=36)
                text(s, f"{self.shown_ovr(p)} OVR", card.right - 28 - 140 - 14 - w - 10, y, 20, TEXT, bold=True,
                     align="right", h=36)
        if not getattr(p, "placeholder", False):          # his name opens his player page
            nr = pygame.Rect(x, y, font(28, True).size(name)[0], 36)
            hover = nr.collidepoint(getattr(self, "_real_mouse", (-1, -1)))
            text(s, name, x, y, 28, ACCENT if hover else TEXT, bold=True)
            pygame.draw.line(s, ACCENT if hover else LINE, (nr.x, nr.bottom), (nr.right, nr.bottom), 2)
            self.buttons.append((nr, lambda pl=p: self.open_player(pl)))
        else:
            text(s, name, x, y, 28, TEXT, bold=True)
        y += 44
        n = round(DR.sim.inches(p.info["height"]))
        w = round(DR.sim.inches(p.info["wingspan"]))
        text(s, f"{DR.positions(p)}  ·  {sim.feet_text(n)}, {p.info.get('weight', '')} lbs  ·  wingspan {sim.feet_text(w)}",
             x, y, 16, SOFT)
        y += 26
        text(s, f"{p.info.get('nationality', '')}  ·  {p.age_at_draft:.1f} on draft night  ·  {p.college.get('school') or p.college['level']}"
                + (f"  ·  {self.experience_text(p)}" if getattr(p, "outside", None) and p.college.get("level") == "College" else ""), x, y, 16, SOFT)
        y += 40
        pill = pygame.Rect(x, y, 170, 36)
        pygame.draw.rect(s, self.band_color(p.band), pill, border_radius=6)
        text(s, p.band, pill.centerx, y, 18, WHITE, bold=True, align="center", h=36)
        lo, hi = p.band_range
        avg = getattr(p, "mock_avg", None)
        lead = "Mock drafts" if avg is not None else "Scouts"
        rng = f"{lead} have him going #{lo}" if lo == hi else (
            f"{lead}: #{lo} to #{hi}" if hi < 61 else f"{lead}: #{lo} or later")
        text(s, rng, pill.right + 16, y, 16, TEXT, h=36)
        text(s, f"Consensus #{p.rank} on the big board", pill.right + 16, y + 30, 14, SOFT)
        y += 66
        # stats
        c = p.college
        text(s, f"{'College' if c['level'] == 'College' else 'Overseas pro'} stats", x, y, 16, TEXT, bold=True)
        y += 26
        stats = [("GP", c["gp"]), ("MIN", c["mpg"]), ("PTS", c["ppg"]), ("REB", c["rpg"]), ("AST", c["apg"]),
                 ("STL", c["spg"]), ("BLK", c["bpg"])]
        pct = lambda v: f"{v * 100:.1f}" if v is not None else "-"
        shoot = [("FG%", pct(c["fg"])), ("3P%", pct(c["three"])), ("3PA", c["tpa"]), ("FT%", pct(c["ft"]))]
        cw = (card.width - 56) // 7
        for row in (stats, shoot):
            pygame.draw.rect(s, HEADER_BG, (x, y, card.width - 56, 22), border_radius=4)
            for i, (lbl, v) in enumerate(row):
                text(s, lbl, x + i * cw + cw // 2, y, 12, TEXT, bold=True, align="center", h=22)
                text(s, v, x + i * cw + cw // 2, y + 22, 15, TEXT, align="center", h=24)
            y += 52
        y += 6
        # the report
        half = (card.width - 56) // 2
        text(s, "Strengths", x, y, 16, WIN, bold=True)
        text(s, "Concerns", x + half, y, 16, LOSS, bold=True)
        y += 24
        pros, cons = p.report
        for i in range(max(len(pros), len(cons))):
            if i < len(pros):
                pygame.draw.circle(s, WIN, (x + 5, y + 10), 3)
                text(s, clip(pros[i], 14, half - 24), x + 16, y, 14, TEXT, h=20)
            if i < len(cons):
                pygame.draw.circle(s, LOSS, (x + half + 5, y + 10), 3)
                text(s, clip(cons[i], 14, half - 24), x + half + 16, y, 14, TEXT, h=20)
            y += 21
        y += 10
        # scout's take
        comps = [(lbl, n) for lbl, n in zip(("Plays like", "Ceiling", "Floor"), getattr(p, "comps", None) or ()) if n]
        room = card.bottom - 12 - (34 + 20 * len(comps) if comps else 0)
        take = getattr(p, "take", "")
        if take:
            text(s, "Scout's take", x, y, 16, TEXT, bold=True)
            y += 24
            for line in wrap(take, 14, card.width - 56):
                if y + 19 > room:
                    break
                text(s, line, x, y, 14, TEXT, h=19)
                y += 19
            y += 10
        if comps:
            y = max(y, room)
            text(s, "Pro comparisons", x, y, 16, TEXT, bold=True)
            y += 24
            for lbl, n in comps:
                text(s, lbl, x, y, 14, SOFT, bold=True, h=20)
                text(s, clip(n, 14, card.width - 56 - 100), x + 100, y, 14, TEXT, h=20)
                y += 20
