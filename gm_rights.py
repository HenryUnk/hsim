"""Draft rights: what a team does with its picks after the draft.

Picks don't sign on draft night. The team holds their rights, and from July 1 (the new league year) it decides:
  first-rounders:  sign the rookie scale deal, or stash him overseas (international players only)
  second-rounders: a standard deal (1-4 years, full / first-year / no guarantee), a two-way, an Exhibit 10 camp
                   deal, stash him overseas, or let him go
Rights can be traded. Second-rounders who were real prospects can turn down a two-way or a camp deal (see wants).
AI teams decide on July 1. Anything you haven't decided by training camp (Oct 1), your GM decides.
Stashed players develop overseas; every summer (July 1 to cut day) the team can bring them over.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *

RULE_MODULES.append(sys.modules[__name__])   # league rules update this file's calendar too

RIGHTS = dict(
    deadline=(10, 1),        # training camp: anything still undecided, the GM decides
    standard_pick=36,        # picked this high (early 2nd round): he wants a real deal (2+ years, some guaranteed money)...
    two_way_pick=48,         # ...this high: a two-way is fine, not a camp deal. Later than that: he takes anything
    jitter=2,                # each player's line moves a couple of spots (some agents push harder than others)
    stash_age=22.5,          # stash candidates: overseas players this young or younger
    ai_stash=0.4,            # chance an AI team stashes a young overseas 1st-rounder picked outside the top 15
    ai_stash_2nd=0.5,        # same for a second-rounder it has no room for
    bring_over_years=3,      # AI teams bring a stashed player over by then at the latest
    ready=10,                # AI: a pick who'd crack its top 10 is ready for a real deal (or to come over)...
    ready_overall=78.0,      # ...or this good, when the roster's still thin (July 1, before free agency)
)
GUARANTEES = (("full", "Full"), ("first", "1st year"), ("none", "None"))


class RightsMixin:
    # ----- who holds what -----
    def rights_team(self, p):
        try:
            return int(p.info.get("rightsTeam") or 0)
        except ValueError:
            return 0

    def rights_of(self, tid):
        """Players whose draft rights team tid holds (unsigned and stashed), best pick first."""
        return sorted((p for p in self.league.players if self.rights_team(p) == tid),
                      key=lambda p: (int(p.info.get("draftYear") or 0), int(p.info.get("draftPick") or 99)))

    def stashed(self, p):
        return p.info.get("rightsStatus") == "stashed"

    def can_stash(self, p):
        """Only players who were playing overseas (and young enough to still be developing)."""
        level = (getattr(p, "college", None) or {}).get("level", "")
        return level.startswith("Pro league") and (self.exact_age(p) or 30) <= RIGHTS["stash_age"] + (
            3 if self.stashed(p) else 0)

    def signing_open(self):
        """Deals can be signed from July 1 (the new league year) to cut day."""
        return self.big_rosters()

    def hold_rights(self, p, tid, pick, rnd, year):
        """Draft night: tid takes p. He isn't on the roster yet, the team just holds his rights. A college player
        leaves school; an overseas pro stays with his club (stashed). Outside players keep their years elsewhere."""
        club = p.team if DR.outside_kind(sim.team_league(p.team)) == "pro" else 0
        if getattr(p, "outside", None):
            DR.finish_college_year(p)
        exp = p.info.get("experience", "") if getattr(p, "outside", None) else ""
        p.__dict__.pop("outside", None)
        p.team = club
        p.info.update(teamID=str(club), experience=exp, draftYear=str(year), draftPick=str(pick), draftRound=str(rnd),
                      draftTeam=str(tid), draftRank=str(getattr(p, "rank", pick)), rightsTeam=str(tid),
                      rightsStatus="stashed" if club else "unsigned", rightsSince=str(year), contractType="draftRights",
                      optionType="none", optionYears="0", guaranteed="", signedDate="")
        for k in range(1, C.YEARS + 1):
            p.info[f"year{k}"] = ""
        if hasattr(p, "_contract"):
            del p._contract
        self.add_to_league(p)

    # ----- what he'll accept -----
    def regard(self, p):
        """0: wants a standard deal with guaranteed money, 1: a two-way or a standard deal, 2: takes anything.
        From where he was picked (not how highly he was rated: a slider who went late has no leverage), a couple
        of spots either way by agent. A stashed guy who's turned into a real player wants a real deal."""
        try:
            pick = int(p.info.get("draftPick") or 99)
        except ValueError:
            pick = 99
        pick += random.Random(hash((p.id, "agent"))).randint(-RIGHTS["jitter"], RIGHTS["jitter"])
        if pick <= RIGHTS["standard_pick"] or (self.stashed(p) and p.overall >= 76):
            return 0
        return 1 if pick <= RIGHTS["two_way_pick"] else 2

    def wants(self, p):
        if p.info.get("draftRound") == "1":
            return "Rookie scale"
        return ("Standard deal, 2+ yrs, guaranteed", "Two-way or standard", "Takes any deal")[self.regard(p)]

    def accepts(self, p, kind, years=2, guar="first"):
        """(yes?, what his agent says)."""
        tier = self.regard(p)
        if kind in ("rookie", "stash"):
            return True, ""
        if tier == 0 and (kind != "standard" or years < 2 or guar == "none"):
            return False, "He went early in the 2nd round. He wants a standard deal, at least two years, with guaranteed money."
        if tier == 1 and kind == "exhibit10":
            return False, "He won't go to camp on an Exhibit 10. A two-way or a standard deal gets it done."
        return True, ""

    def rights_room(self, p, kind):
        """None if the team can do this deal, else why not."""
        tid = self.rights_team(p)
        if kind == "stash":
            return None if self.can_stash(p) and not self.stashed(p) else "Only young players from overseas can be stashed"
        if not self.signing_open():
            return "Deals can be signed from July 1 to cut day"
        if kind in ("rookie", "standard"):
            return None if self.roster_spots(tid) > 0 else "No roster spot open"
        if kind == "twoWay":
            return None if self.roster_counts(tid)[1] < TWO_WAY_MAX and self.two_way_ok(p) else "No two-way spot open"
        if kind == "exhibit10":
            return None if self.camp_spots(tid) > 0 else "No Exhibit 10 deals left"
        return None

    def ready(self, p, tid):
        """Would he play for them now? Top 10 of their real roster (or good enough while it's still thin)."""
        roster = FA.real_roster(self, tid)
        if len(roster) < RIGHTS["ready"]:
            return p.overall >= RIGHTS["ready_overall"]
        return FA.cracks(p, roster, RIGHTS["ready"])

    # ----- doing it -----
    def offer_rights(self, p, kind, years=2, guar="first"):
        """Your offer to one of your picks. Returns (done?, message)."""
        why = self.rights_room(p, kind)
        if why:
            return False, why
        ok, reply = self.accepts(p, kind, years, guar)
        if not ok:
            return False, reply
        if kind == "stash":
            self.stash(p)
            return True, f"{p.name} stays overseas. You keep his rights."
        self.sign_rights(p, kind, years, guar)
        return True, f"{p.name} signed."

    def stash(self, p):
        p.info["rightsStatus"] = "stashed"
        p.info["rightsSince"] = str(C.season_of(self.today))
        self.transactions.append((self.today, f"{abbr(self.rights_team(p))} stash {p.name} overseas", "draft"))

    def release_rights(self, p):
        """Let him go: he's a free agent."""
        tid = self.rights_team(p)
        p.info.update(rightsTeam="", rightsStatus="", contractType="freeAgent", faSince=self.today.isoformat())
        if hasattr(p, "_contract"):
            del p._contract
        self.transactions.append((self.today, f"{abbr(tid)} let {p.name} go (draft rights)", "draft"))

    def sign_rights(self, p, kind, years=2, guar="first"):
        """He signs with the team holding his rights. kind: rookie (first-rounders), standard, twoWay, exhibit10."""
        tid = self.rights_team(p)
        season = C.season_of(self.today)
        i = season - C.FIRST_SEASON
        p.team = tid
        p.info.update(teamID=str(tid), rightsTeam="", rightsStatus="", signedDate=self.today.isoformat(),
                      optionType="none", optionYears="0", guaranteed="")
        for k in range(1, C.YEARS + 1):
            p.info[f"year{k}"] = ""
        mn = N.minimum_for(0) * C.money_for(season)["cap"] / C.LEAGUE_MONEY["cap"]
        if kind == "rookie":
            sal = DR.rookie_salaries(int(p.info.get("draftPick") or 30), season)
            p.info.update(contractType="rookieScale", optionType="team", optionYears="2", guaranteed=str(sal[0] + sal[1]))
            what = "rookie scale"
        elif kind == "twoWay":
            sal = []
            p.info.update(contractType="twoWay", twoWayThrough=str(season + 1))
            what = "two-way"
        elif kind == "exhibit10":
            sal = [round(mn)]
            p.info.update(contractType="exhibit10", guaranteed="0")
            what = "Exhibit 10"
        else:
            sal = [round(mn * 1.05 ** k) for k in range(max(1, min(4, years)))]
            g = sum(sal) if guar == "full" else sal[0] if guar == "first" else 0
            p.info.update(contractType="minimum", guaranteed=str(g))
            what = f"{len(sal)} yr, {dict(GUARANTEES)[guar].lower()} guaranteed" if guar != "full" else f"{len(sal)} yr"
        for j, v in enumerate(sal):
            p.info[f"year{i + j + 1}"] = str(v)
        if hasattr(p, "_contract"):
            del p._contract
        self.give_number(p)
        if tid == self.team and self.plan:
            self.plan["bench"].append(p.id)
        self.transactions.append((self.today, f"{abbr(tid)} sign {p.name} ({what})", "signing"))

    def default_rights(self, p, rng, ai=True):
        """What a team does with a pick when it's up to the GM (AI teams on July 1, yours at training camp).
        Returns (kind, years, guarantee) or ("release", ...) or None (leave him stashed)."""
        tid = self.rights_team(p)
        young_abroad = self.can_stash(p)
        if self.stashed(p):          # bring him over when he's ready (or after a few years), else wait
            years = C.season_of(self.today) - int(p.info.get("rightsSince") or C.season_of(self.today))
            ready = self.ready(p, tid)
            if not (ready or years >= RIGHTS["bring_over_years"] or not young_abroad):
                return None
        elif p.info.get("draftRound") == "1":
            late = int(p.info.get("draftPick") or 1) > 15
            if ai and young_abroad and late and rng.random() < RIGHTS["ai_stash"]:
                return ("stash", 0, "")
        if p.info.get("draftRound") == "1":
            return ("rookie", 4, "full")
        tier = self.regard(p)
        ready = self.ready(p, tid)
        if (ready or tier == 0) and not (young_abroad and not self.stashed(p) and not ready and rng.random() < RIGHTS["ai_stash_2nd"]):
            return ("standard", 3 if tier == 0 else 2, "first")
        if young_abroad and not self.stashed(p):
            return ("stash", 0, "")
        if tier <= 1 and not self.rights_room(p, "twoWay"):
            return ("twoWay", 2, "")
        if tier == 1:
            return ("standard", 2, "none")
        if not self.rights_room(p, "exhibit10"):
            return ("exhibit10", 1, "")
        if not self.rights_room(p, "twoWay"):
            return ("twoWay", 2, "")
        return ("release", 0, "")

    def settle_rights(self, tid, rng, ai=True):
        """Decide every unsigned pick (and bring stashed guys over when it's time). Returns news lines."""
        news = []
        for p in self.rights_of(tid):
            choice = self.default_rights(p, rng, ai)
            if choice is None:
                continue
            kind, years, guar = choice
            if kind == "release":
                self.release_rights(p)
                news.append(f"{abbr(tid)} let {p.name} go")
            elif kind == "stash":
                if not self.stashed(p):
                    self.stash(p)
                    news.append(f"{abbr(tid)} stash {p.name}")
            else:
                self.sign_rights(p, kind, years, guar)
                news.append(f"{p.name} signs with {abbr(tid)}")
        return news

    def rights_day(self):
        """July 1: AI teams decide on their picks (and stashed players). Training camp: your GM decides on yours."""
        if self.today <= SAVE_START:
            return
        rng = random.Random(hash((self.today.toordinal(), 23)))
        if (self.today.month, self.today.day) == (7, 1):
            for tid in self.teams:
                if tid != self.team:
                    self.settle_rights(tid, rng)
            if any(self.stashed(p) for p in self.rights_of(self.team)):
                self.notice = ("You have players stashed overseas. You can bring them over until cut day (Draft, Your picks).",
                               self.today)
        if (self.today.month, self.today.day) == RIGHTS["deadline"]:
            undecided = [p for p in self.rights_of(self.team) if not self.stashed(p)]
            if undecided:
                news = self.settle_rights(self.team, rng, ai=False)
                self.notice = ("Training camp: your GM decided on your picks: " + "; ".join(news), self.today)

    # ----- trades -----
    def rights_trade_value(self, p, tid):
        """His rights as a trade asset: what he's worth to them on the deal he'd sign."""
        season = max(C.season_of(self.today), int(p.info.get("draftYear") or 0))
        if p.info.get("draftRound") == "1":
            left = DR.rookie_salaries(int(p.info.get("draftPick") or 30), season)
        else:
            left = [N.minimum_for(0)] * 2
        pv = self.player_value(p, tid)
        neutral = V.player_value(p, self.exact_age(p), 0)
        v = T.player_trade_value(pv, left, N.market_salary(neutral, 0), False)   # direction is in his player value
        return v * (0.8 if self.stashed(p) else 1.0)     # a stashed guy is further away

    # ----- screen (a tab on the Draft screen: "Your picks") -----
    def open_rights(self, p=None):
        self.screen = "draft"
        self.dr_view = "rights"
        if p is not None:
            self.rights_pick = p.id

    def rights_offer(self, p, kind):
        deal = self.rights_deal.setdefault(p.id, dict(years=2, guar="first"))
        ok, msg = self.offer_rights(p, kind, deal["years"], deal["guar"])
        self.rights_reply = (p.id, ok, msg)

    def rights_let_go(self, p):
        if self.rights_confirm == p.id:
            self.release_rights(p)
            self.rights_reply = (p.id, True, f"{p.name} is a free agent.")
            self.rights_confirm = None
        else:
            self.rights_confirm = p.id

    def draw_rights(self, s, mouse):
        mine = self.rights_of(self.team)
        card = pygame.Rect(32, 84, 930, H - 84 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, team_color(self.team), (card.x + 24, card.y + 22, 8, 32))
        text(s, "Your picks", card.x + 44, card.y + 18, 28, TEXT, bold=True)
        self.draft_tabs(s, mouse, card)
        sub = ("Deals can be signed now, until cut day." if self.signing_open()
               else "Deals can be signed from July 1. You can stash overseas players any time.")
        text(s, sub + f" Undecided at training camp ({calendar.month_abbr[RIGHTS['deadline'][0]]} {RIGHTS['deadline'][1]}): your GM decides.",
             card.x + 44, card.y + 56, 15, SOFT)
        cols = [("PICK", 110), ("POS", 110), ("AGE", 50), ("OVR", 50), ("FROM", 90), ("STATUS", 120), ("WANTS", 200)]
        y = card.y + 88
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 32))
        x = card.x + 24
        name_w = card.width - 48 - sum(w for _, w in cols)
        text(s, "PLAYER", x, y, 14, TEXT, bold=True, h=32)
        x += name_w
        for label, w in cols:
            text(s, label, x, y, 14, TEXT, bold=True, h=32)
            x += w
        y += 32
        if not mine:
            text(s, "You don't hold the rights to any unsigned players.", card.x + 24, y + 16, 16, SOFT)
        sel = next((p for p in mine if p.id == getattr(self, "rights_pick", None)), mine[0] if mine else None)
        for p in mine:
            row = pygame.Rect(card.x, y, card.width, 36)
            if p is sel:
                pygame.draw.rect(s, HEADER_BG, row)
            elif row.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, row)
            self.buttons.append((row, lambda pid=p.id: setattr(self, "rights_pick", pid)))
            x = card.x + 24
            text(s, clip(p.name, 16, name_w - 10), x, y, 16, TEXT, bold=True, h=36)
            x += name_w
            rnd = "1st" if p.info.get("draftRound") == "1" else "2nd"
            stashed = self.stashed(p)
            since = int(p.info.get("rightsSince") or C.season_of(self.today))
            vals = [(f"{p.info.get('draftYear')} #{p.info.get('draftPick')} ({rnd})", TEXT),
                    (DR.positions(p).split(" / ")[0], TEXT), (str(self.age(p)), TEXT),
                    (self.shown_ovr(p), rating_color(self.seen_ovr(p))),
                    ("Overseas" if (getattr(p, "college", None) or {}).get("level", "").startswith("Pro") else "College", SOFT),
                    (f"Stashed ({max(1, C.season_of(self.today) - since + 1)} yr)" if stashed else "Unsigned",
                     RIGHTS_COLOR if stashed else TEXT),
                    (self.wants(p), SOFT)]
            for (v, col), (_, w) in zip(vals, cols):
                text(s, clip(v, 15, w - 8), x, y, 15, col, h=36)
                x += w
            pygame.draw.line(s, LINE, (card.x, y + 35), (card.right, y + 35))
            y += 36
        # right: what to do with the selected player
        panel = pygame.Rect(card.right + 20, 84, W - card.right - 52, H - 84 - 24)
        pygame.draw.rect(s, CARD, panel, border_radius=12)
        reply = self.rights_reply
        if reply and (not sel or reply[0] not in {p.id for p in mine}):     # he signed (or left): say so
            ry = panel.bottom - 30 - 22 * len(wrap(reply[2], 15, panel.width - 48))
            for ln in wrap(reply[2], 15, panel.width - 48):
                text(s, ln, panel.x + 24, ry, 15, WIN if reply[1] else LOSS, bold=True)
                ry += 22
        if not sel:
            return
        self.rights_pick = sel.id
        px, py = panel.x + 24, panel.y + 20
        text(s, clip(sel.name, 26, panel.width - 48), px, py, 26, TEXT, bold=True)
        py += 40
        first = sel.info.get("draftRound") == "1"
        line = f"{sel.info.get('draftYear')} draft, pick #{sel.info.get('draftPick')} ({'1st' if first else '2nd'} round)"
        text(s, line, px, py, 15, SOFT)
        py += 24
        text(s, f"Wants: {self.wants(sel)}", px, py, 15, TEXT, bold=True)
        py += 36
        deal = self.rights_deal.setdefault(sel.id, dict(years=2, guar="first"))
        bw = panel.width - 48

        def act(label, kind, note=None):
            nonlocal py
            why = self.rights_room(sel, kind)
            self.button(s, mouse, (px, py, bw, 38), label, lambda k=kind: self.rights_offer(sel, k),
                        LINE if why else BUTTON, LINE if why else BUTTON_HOVER, SOFT if why else WHITE, 15, 6)
            py += 42
            if why or note:
                text(s, why or note, px, py, 13, SOFT)
                py += 20
            py += 6

        if first:
            sal = DR.rookie_salaries(int(sel.info.get("draftPick") or 30), max(C.season_of(self.today), int(sel.info.get("draftYear") or 0)))
            act(f"Sign rookie deal ({C.money(sal[0], True)}, 4 yrs)", "rookie", "2 years guaranteed, team options on years 3 and 4")
        else:
            text(s, "STANDARD DEAL", px, py, 12, SOFT, bold=True)
            py += 20
            cw = (bw - 24) // 4
            for i, yrs in enumerate((1, 2, 3, 4)):
                on = deal["years"] == yrs
                self.button(s, mouse, (px + i * (cw + 8), py, cw, 30), f"{yrs} yr", lambda v=yrs: deal.update(years=v),
                            BUTTON if on else HEADER_BG, BUTTON_HOVER if on else LINE, WHITE if on else TEXT, 14, 5)
            py += 36
            gw = (bw - 16) // 3
            for i, (key, label) in enumerate(GUARANTEES):
                on = deal["guar"] == key
                self.button(s, mouse, (px + i * (gw + 8), py, gw, 30), label, lambda v=key: deal.update(guar=v),
                            BUTTON if on else HEADER_BG, BUTTON_HOVER if on else LINE, WHITE if on else TEXT, 14, 5)
            py += 36
            act("Offer standard deal (minimum)", "standard")
            act("Offer two-way", "twoWay")
            act("Offer Exhibit 10 (camp deal)", "exhibit10")
        if not self.stashed(sel) and self.can_stash(sel):
            act("Stash him overseas", "stash", "Keeps his rights while he develops overseas")
        if not first:
            sure = self.rights_confirm == sel.id
            self.button(s, mouse, (px, py, bw, 34), "Confirm: let him go" if sure else "Let him go",
                        lambda: self.rights_let_go(sel), LOSS if sure else HEADER_BG, LOSS if sure else LINE,
                        WHITE if sure else LOSS, 14, 6)
            py += 44
        reply = self.rights_reply
        if reply and reply[0] == sel.id:
            for ln in wrap(reply[2], 15, bw):
                text(s, ln, px, py, 15, WIN if reply[1] else LOSS, bold=True)
                py += 22
