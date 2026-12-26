"""Trade offers: AI teams come to you with deals (Trades screen, Offers tab).

They're built the same way AI-to-AI trades are (ai_trades.Talks.build): a team targets a player worth more to the
side getting him than to the side giving him up, matches salary and adds what the other side wants until both come
out ahead by their own values. Both directions happen: a team wants one of your guys, or it's shopping one of its own
to you. So an offer is fair or slightly in their favor by their numbers, and not bad for you by yours (they can still
misread what you want: some offers will be meh). Every offer passes the trade rules.

Trade block: put your players on it (Trades screen, the tag by each name) and teams call more often (block_calls),
mostly about them (block_share). Theirs: players they value less than the league does (gm_people.trade_block).

How many: about as often as AI-to-AI trades happen that day (busiest before the deadline and right after the Finals).
Each lasts 4 days, at most 5 open, one per team. A player who was the target of an offer isn't the target of another
one for 30 days (so it's not the same guy every week). Accept (checked again: still legal, they still want it),
decline, or negotiate (the deal goes into the trade builder for you to change and propose).

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too

OFFERS = dict(share=1.0, days=4, max_open=5, tries=40, repeat_days=30,
              block_calls=2.0,     # players on your trade block: teams call this many times as often...
              block_share=0.75)    # ...and this share of the calls are about your block (the rest: their own block)


class OffersMixin:
    def trade_offers(self):
        return self.__dict__.setdefault("_trade_offers", [])

    def owns(self, tid, key):
        """Does team tid still have this asset?"""
        kind = key[0]
        if kind == "p":
            try:
                return self.asset(key).team == tid
            except KeyError:          # he's gone (retired, or left the game's player list): the offer's off
                return False
        if kind == "r":
            return self.rights_team(self.asset(key)) == tid
        if kind == "k":
            return any(k["pickID"] == key[1] for k in self.team_picks(tid))
        return False

    def offer_still_good(self, o):
        """(ok, why not): still theirs and yours, still legal, they still want it."""
        if not self.trade_open():
            return False, "The trade window is closed."
        if not all(self.owns(self.team, k) for k in o["give"]) or not all(self.owns(o["partner"], k) for k in o["get"]):
            return False, "Someone in this deal has moved."
        problems = self.trade_check(self.team, o["give"], o["partner"], o["get"])
        if problems:
            return False, problems[0] + "."
        theirs = (sum(self.trade_value(k, o["partner"]) for k in o["give"])
                  - sum(self.trade_value(k, o["partner"]) for k in o["get"]) + self.money_gain(o["partner"], o["get"], o["give"]))
        if theirs < 0:
            return False, "They've changed their mind."
        return True, ""

    def offer_day(self):
        """End of the day: old offers expire, and maybe a team calls with a new one (only when you run an NBA team:
        a G League club or a national team doesn't trade)."""
        if self.team is None:
            return
        if not self.gm_mode():
            self.trade_offers().clear()
            return
        offers = self.trade_offers()
        offers[:] = [o for o in offers if o["expires"] >= self.today and self.offer_still_good(o)[0]]
        if not self.trade_open() or len(offers) >= OFFERS["max_open"]:
            return
        rng = random.Random(hash((self.today.toordinal(), 83)))
        block = self.trade_block(self.team)
        lam = AT.expected_today(self) * OFFERS["share"] * (OFFERS["block_calls"] if block else 1.0)
        if rng.random() > 1 - math.exp(-lam):
            return
        busy = {o["partner"] for o in offers}
        ai = [t for t in self.teams if t != self.team and t not in busy]
        if not ai:
            return
        talks = AT.Talks(self, rng)
        self._payroll_cache, self._tradeable_cache = {}, {}
        try:
            for _ in range(OFFERS["tries"]):
                partner = rng.choices(ai, [AT.ACTIVE.get(self.directions.get(t, "nodirection"), 1.0) for t in ai])[0]
                if rng.random() < (OFFERS["block_share"] if block else 0.5):
                    seller, buyer = self.team, partner      # they want one of yours (off your block, if you have one)
                else:
                    seller, buyer = partner, self.team      # they're shopping one of theirs (off their block)
                recent = {k for k, d in self.__dict__.setdefault("_offer_targets", {}).items()
                          if (self.today - d).days < OFFERS["repeat_days"]}
                deal = talks.build(seller, buyer, avoid=recent, only=(block or None) if seller == self.team else None)
                if not deal:
                    continue
                out_s, out_b = deal
                give, get = (out_s, out_b) if seller == self.team else (out_b, out_s)
                o = dict(partner=partner, give=set(give), get=set(get), made=self.today,
                         expires=self.today + datetime.timedelta(days=OFFERS["days"]))
                if not self.offer_still_good(o)[0]:
                    continue
                offers.append(o)
                for k in out_s:          # the player(s) the deal was built around: not again for a while
                    if k[0] == "p":
                        self._offer_targets[k] = self.today
                want = ", ".join(self.asset_names(get)[:2])
                self.notice = (f"Trade offer from the {sim.TEAM_NAMES[partner]}: {want}" + (" and more" if len(get) > 2 else "")
                               + " for " + ", ".join(self.asset_names(give)[:2]) + ". See Trades, Offers.",
                               self.today + datetime.timedelta(days=1))
                return
        finally:
            self._payroll_cache = self._tradeable_cache = None

    # ----- your answers -----
    def open_offers(self):
        """Offers tab: drop offers that don't work anymore (players moved in a trade you made, rules, minds changed)."""
        self.trade_offers()[:] = [o for o in self.trade_offers() if self.offer_still_good(o)[0]]
        self.trade_view = "offers"

    def accept_offer(self, o):
        ok, why = self.offer_still_good(o)
        if not ok:
            o["reply"] = why
            return
        moved = self.execute_trade(self.team, o["give"], o["partner"], o["get"])
        self.trade_offers().remove(o)
        self.notice = (f"Trade with {sim.TEAM_NAMES[o['partner']]}: " + ", ".join(moved), self.today)
        # anything else that counted on those players or picks is off the table
        self.trade_offers()[:] = [x for x in self.trade_offers() if self.offer_still_good(x)[0]]

    def decline_offer(self, o):
        self.trade_offers().remove(o)

    def negotiate_offer(self, o):
        self.trade = dict(partner=o["partner"], mine=set(o["give"]), theirs=set(o["get"]), reply=None, terms={})
        self.trade_view = "build"

    # ----- the Offers tab -----
    def draw_trade_offers(self, s, mouse):
        offers = self.trade_offers()
        top = 140
        if not offers:
            text(s, "No offers right now. Teams call when they have something: most often right after the Finals, "
                    "during the draft and in the weeks before the deadline.", W // 2, top + 60, 17, SOFT, align="center")
            return
        card_h = min(220, (H - top - 20 - 12 * (len(offers) - 1)) // len(offers))
        y = top
        for o in list(offers):
            card = pygame.Rect(32, y, W - 64, card_h)
            pygame.draw.rect(s, CARD, card, border_radius=12)
            pygame.draw.rect(s, team_color(o["partner"]), (card.x, card.y, 10, card.height),
                             border_top_left_radius=12, border_bottom_left_radius=12)
            left = (o["expires"] - self.today).days
            text(s, f"{sim.TEAM_NAMES[o['partner']]}", card.x + 32, card.y + 14, 22, TEXT, bold=True)
            text(s, f"{self.direction_label(o['partner'])}   ·   {'expires today' if left <= 0 else f'{left} day' + ('s' if left > 1 else '') + ' left'}",
                 card.x + 32, card.y + 46, 14, SOFT)
            col_w = (card.width - 380) // 2
            for i, (title, keys) in enumerate((("YOU GET", o["get"]), ("YOU SEND", o["give"]))):
                x = card.x + 300 + i * col_w
                text(s, title, x, card.y + 14, 12, SOFT, bold=True)
                yy = card.y + 34
                for k in sorted(keys, key=lambda k: (k[0] != "p", str(k[1]))):
                    if yy + 20 > card.bottom - 26:
                        text(s, "...", x, yy, 14, SOFT)
                        break
                    if k[0] == "p":
                        p = self.asset(k)
                        label = f"{p.name}  ({self.shown_ovr(p)}, {self.age(p)})"
                    else:
                        label = self.asset_names({k})[0]
                    text(s, clip(label, 15, col_w - 20), x, yy, 15, TEXT, bold=k[0] == "p")
                    yy += 20
                sal = self.salary_of(keys)
                text(s, f"Salary {C.money(sal, True)}", x, card.bottom - 24, 13, SOFT)
            bx = card.right - 24 - 150
            by = card.y + 14
            self.button(s, mouse, (bx, by, 150, 34), "Accept", lambda oo=o: self.accept_offer(oo), WIN, WIN, WHITE, 15, 8)
            self.button(s, mouse, (bx, by + 42, 150, 34), "Negotiate", lambda oo=o: self.negotiate_offer(oo),
                        HEADER_BG, LINE, TEXT, 15, 8)
            self.button(s, mouse, (bx, by + 84, 150, 34), "Decline", lambda oo=o: self.decline_offer(oo),
                        HEADER_BG, LINE, LOSS, 15, 8)
            if o.get("reply"):
                text(s, o["reply"], bx - 16, card.bottom - 26, 13, LOSS, bold=True, align="right")
            y += card_h + 12
