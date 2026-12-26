"""The transfer portal (leagues tab, the college league's row). Only the schools in the game.

When (the real 2026 rules): the window opens portalOpen (Apr 7, the day after the title game) and entries close
portalClose (Apr 21). Players can pick a school any time after they enter; everyone left decides by
portalDeadline (Jun 1). Transfers join their new school Aug 1, with the recruits.

Who enters: every player who'd be back next season (not seniors, not first-rounders) rolls once on portalOpen:
  chance = portalBase
         + portalMinutes x how short he was of portalMinutesLine mpg (0 at the line or more, all of it at 0 mpg)
         + portalPay     x how underpaid he is (1 - his NIL / his worth, counted fully once his worth is $1M+)
         + portalCoach   if his head coach changed since the season started (Oct 1)
  Minutes: his real minutes this season, or where he sits on the depth chart if his league played no games.
  Entering: a random day in the window.
Worth (his NIL value as a transfer): portalNil70 x e^(portalNilGrowth x (player value - 70)), fitted to the
sheet's college NIL ($400k at 70, about $3M at 80, $7M+ at 85).
Ranked: by player value, with clear overalls (he's played college ball, no scouting ranges).

Picking a school: the recruiting interest (NIL, coach, program, location, gut; gm_recruits) blended with playing
time: interest = (1 - portalPlayTime) x recruiting interest + portalPlayTime x minutes, where
minutes = 100 x e^(-0.5 x players at his position who are better than him there next season). He decides
about portalDecideDays after entering (sooner for the top 10); no offers yet: he looks again in 5 days.
Deadline: everyone left picks; no offers: he goes back to his school if it has room, otherwise he leaves the game.
AI schools offer his worth to transfers who'd make their rotation (better than their 9th man), for their open
spots, the same way they recruit.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

import math

from game_common import *
from gm_recruits import college_league
import gm_recruits as GR

PORTAL = dict(open="Apr 7", close="Apr 21", deadline="Jun 1", base=0.05, minutes=0.35, minutes_line=20.0,
              pay=0.25, coach=0.4, play_time=0.25, nil70=400_000.0, nil_growth=0.19, decide_days=10.0)
PCOLS = dict(open="portalOpen", close="portalClose", deadline="portalDeadline", base="portalBase",
             minutes="portalMinutes", minutes_line="portalMinutesLine", pay="portalPay", coach="portalCoach",
             play_time="portalPlayTime", nil70="portalNil70", nil_growth="portalNilGrowth",
             decide_days="portalDecideDays")
DEPTH_MPG = (32, 32, 30, 28, 26, 22, 18, 14, 10, 6)     # no games to go on: minutes by depth chart spot


def portal_rules():
    """PORTAL, with the college league's row on top."""
    import league_rules as LR
    out = dict(PORTAL)
    lid = college_league()
    row = LR.load()[0].get(lid, {}) if lid is not None else {}
    for k, col in PCOLS.items():
        v = (row.get(col) or "").strip()
        if not v:
            continue
        if k in ("open", "close", "deadline"):
            out[k] = v
        else:
            try:
                out[k] = float(v.replace(",", ""))
            except ValueError:
                pass
    return out


def on(year, md, fallback):
    try:
        t = datetime.datetime.strptime(md, "%b %d")
        return datetime.date(year, t.month, t.day)
    except ValueError:
        return datetime.date(year, *fallback)


class PortalMixin:
    # ----- who's in it -----
    def portal_dates(self, year, P=None):
        P = P or portal_rules()
        return on(year, P["open"], (4, 7)), on(year, P["close"], (4, 21)), on(year, P["deadline"], (6, 1))

    def portal_players(self):
        """Everyone in the portal now (entered this year, not settled yet). Cached like the recruiting board."""
        c = self._rcache()
        if "portal_now" not in c:
            c["portal_now"] = [p for p in self.league.players if p.__dict__.get("in_portal")]
        return list(c["portal_now"])

    def portal_ranked(self):
        """The portal, best first (player value). Cached."""
        c = self._rcache()
        if "portal" not in c:
            c["portal"] = sorted(self.portal_players(), key=lambda p: -V.player_value(p, self.exact_age(p) or 21))
        return c["portal"]

    def portal_rank(self, p):
        r = self.portal_ranked()
        return r.index(p) + 1 if p in r else None

    def portal_signed(self, tid):
        """Transfers committed to tid who haven't moved yet."""
        return [p for p in self.portal_players() if p.__dict__.get("commit") == tid]

    def portal_worth(self, p, P=None):
        """His NIL value as a transfer (see the module notes)."""
        P = P or portal_rules()
        v = V.player_value(p, self.exact_age(p) or 21)
        return round(P["nil70"] * math.exp(P["nil_growth"] * (v - 70)) / 25_000) * 25_000

    def portal_open_now(self):
        P = portal_rules()
        o, _, dl = self.portal_dates(self.today.year, P)
        return o <= self.today <= dl

    # ----- entering -----
    def season_minutes(self, p, mpg):
        """His minutes a game this season: the box scores, else his depth chart spot."""
        if mpg.get(p.id):
            return mpg[p.id]
        mates = sorted(self.league.team(p.team), key=lambda q: -q.overall)
        i = mates.index(p) if p in mates else len(mates)
        return DEPTH_MPG[i] if i < len(DEPTH_MPG) else 2.0

    def coach_left(self, tid):
        snap = self.__dict__.get("portal_coaches") or {}
        c = self.league.coaches.get(tid)
        return tid in snap and snap[tid] != (c.name if c is not None else None)

    def portal_chance(self, p, mpg, P):
        short = max(0.0, (P["minutes_line"] - self.season_minutes(p, mpg)) / max(1.0, P["minutes_line"]))
        worth = self.portal_worth(p, P)
        under = max(0.0, 1 - DR.nil_now(p) / max(1.0, worth)) * min(1.0, worth / 1_000_000)
        return P["base"] + P["minutes"] * short + P["pay"] * under + (P["coach"] if self.coach_left(p.team) else 0.0)

    def roll_portal(self, year, P):
        """portalOpen: who's going in, and the day each one does."""
        o, cl, _ = self.portal_dates(year, P)
        lid = college_league()
        mpg = self.league_minutes(lid)[0] if lid is not None else {}
        rng = random.Random(self.recruit_seed() + year * 977)
        span = max(0, (cl - o).days)
        for tid in self.college_schools():
            for p in self.returning(tid):
                if rng.random() < self.portal_chance(p, mpg, P):
                    p.portal_entry = o + datetime.timedelta(days=rng.randint(0, span))

    def enter_portal(self, p, P):
        p.in_portal = self.today.year
        p.portal_from = p.team
        p.__dict__.pop("portal_entry", None)
        p.offers, p.commit = {}, None
        self._rec_changed()
        rng = random.Random(hash((p.id, self.recruit_seed(), 41)))
        days = max(2, round(rng.expovariate(1 / max(1.0, P["decide_days"]))))
        if V.player_value(p, self.exact_age(p) or 21) >= 78:          # the top guys go fast
            days = max(2, days // 2)
        p.decide = self.today + datetime.timedelta(days=days)
        self.transactions.append((self.today, f"{p.name} ({self.club_name(p.team)}, {p.overall:.0f} overall) "
                                              f"enters the transfer portal", "draft"))
        if p.team == self.team:
            self.notice = (f"{p.name} entered the transfer portal", self.today)

    # ----- picking a school -----
    def playing_time(self, p, tid):
        """0-100: how many players at his spot would be better than him there next season."""
        pos = sim.position_list(p)[0]
        roster = [q for q in self.returning(tid) + self.signed(tid) if q is not p]
        better = sum(1 for q in roster if pos in sim.position_list(q)[:2] and q.overall > p.overall)
        return 100 * math.exp(-0.5 * better)

    def rotation_line(self, tid):
        """The overall a transfer has to beat to be worth an offer: its 9th man next season."""
        ovr = sorted((q.overall for q in self.returning(tid) + self.signed(tid)), reverse=True)
        return ovr[8] if len(ovr) > 8 else 0.0

    def portal_ai_offers(self, P):
        """AI schools offer his worth to the transfers they want most (target_score) who'd make their rotation, two
        offers out per open spot, not out of reach, and not their own guys."""
        import gm_recruits as GR
        R = GR.rules()
        pool = [p for p in self.portal_players() if p.__dict__.get("commit") is None]
        for tid in self.college_schools():
            if tid == self.team:
                continue
            spots = self.open_spots(tid)
            out = sum(1 for p in pool if tid in p.offers)
            if spots <= 0 or out >= 2 * spots:
                continue
            line = self.rotation_line(tid)
            board = sorted((p for p in pool if tid not in p.offers and p.portal_from != tid and p.overall > line),
                           key=lambda p: -self.target_score(p, tid, R))
            for p in board:
                if out >= 2 * spots:
                    break
                v = self.portal_worth(p, P)
                if v > 2.5 * self.nil_left(tid) / max(1.0, spots):
                    continue
                others = [iv for t, iv in self.recruit_choices(p, R).items() if t != tid]
                if others and self.interest(p, tid, v, R) < max(others) - R["margin"]:
                    continue
                if self.make_offer(p, tid, v):
                    out += 1

    def portal_commit(self, p, tid):
        p.commit = tid
        self._rec_changed()
        back = " (back to his school)" if tid == p.portal_from else ""
        self.transactions.append((self.today, f"Transfer: {p.name} ({self.club_name(p.portal_from)}) commits to "
                                              f"{self.club_name(tid)}{back}"
                                  + f" ({GR.offer_text(p.offers.get(tid, 0))})", "draft"))

    def portal_decide(self, final=False):
        import gm_recruits as GR
        R = GR.rules()
        for p in self.portal_ranked():
            if p.__dict__.get("commit") is not None:
                continue
            if not final and self.today < p.decide:
                continue
            ch = self.recruit_choices(p, R)
            if ch:
                self.portal_commit(p, max(ch, key=ch.get))
            elif not final:
                p.decide = self.today + datetime.timedelta(days=5)
            else:
                self.portal_unsigned(p)

    def portal_unsigned(self, p):
        """The deadline, no offers: back to his school if it has room, else he leaves the game."""
        old = p.portal_from
        self.portal_clear(p)
        self._rec_changed()
        if self.open_spots(old) > 0:
            self.transactions.append((self.today, f"{p.name} withdraws from the portal and stays at "
                                                  f"{self.club_name(old)}", "draft"))
            return
        self.transactions.append((self.today, f"{p.name} ({self.club_name(old)}) found no school and leaves the game",
                                  "draft"))
        if p in self.league.players:
            self.league.players.remove(p)
            self._lps = (None, None)
            sim.Player.roster_version += 1

    def portal_clear(self, p):
        for k in ("in_portal", "portal_from", "portal_entry", "offers", "commit", "decide"):
            p.__dict__.pop(k, None)

    def portal_join(self):
        """Aug 1: committed transfers move to their new schools (NIL from their offer)."""
        for p in list(self.portal_players()):
            tid = p.__dict__.get("commit")
            if tid is None:
                continue
            nil = p.offers.get(tid, 0)
            self.portal_clear(p)
            p.team = tid
            p.info.update(teamID=str(tid), contractType="nil" if nil else "scholarship", year1=str(nil) if nil else "")
            if hasattr(p, "_contract"):
                del p._contract
        self._rec_changed()

    # ----- the daily step -----
    def portal_day(self):
        """Daily: Oct 1 notes every school's head coach; portalOpen rolls who goes in; entries through portalClose;
        offers and decisions every day to portalDeadline, when everyone left settles."""
        if college_league() is None:
            return
        P = portal_rules()
        if "portal_coaches" not in self.__dict__ or (self.today.month, self.today.day) == (10, 1):
            self.portal_coaches = {t: (c.name if c is not None else None)
                                   for t, c in ((t, self.league.coaches.get(t)) for t in self.college_schools())}
        o, _, dl = self.portal_dates(self.today.year, P)
        if self.today < o or self.today > dl:
            return
        if self.today == o:
            self.roll_portal(self.today.year, P)
        for p in list(self.league.players):
            e = p.__dict__.get("portal_entry")
            if e is not None and e <= self.today:
                self.enter_portal(p, P)
        self.portal_ai_offers(P)
        self.portal_decide(final=self.today == dl)

    # ----- the Portal tab (the free agents tab, when you run a college) -----
    def open_portal(self):
        self.screen = "portal"
        self.portal_scroll = 0

    def scroll_portal(self, rows):
        n = len(self.portal_ranked())
        self.portal_scroll = max(0, min(getattr(self, "portal_scroll", 0) + rows, n - getattr(self, "portal_rows", 1)))

    def draw_portal(self, s, mouse):
        import gm_recruits as GR
        R, P = GR.rules(), portal_rules()
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        card = pygame.Rect(32, 84, W - 64, H - 84 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, team_color(self.team), (card.x + 24, card.y + 22, 8, 32))
        w = text(s, "Transfer portal", card.x + 44, card.y + 18, 28, TEXT, bold=True)
        pool = self.portal_ranked()
        o, cl, dl = self.portal_dates(self.today.year, P)
        if not pool:
            nxt = o if self.today < o else self.portal_dates(self.today.year + 1, P)[0]
            text(s, f"The portal opens {nxt.strftime('%b')} {nxt.day}, {nxt.year}.", card.x + 24, card.y + 80, 16, SOFT)
            return
        mine = self.team
        window = f"entries close {cl.strftime('%b')} {cl.day}" if self.today <= cl else "entries closed"
        text(s, f"{len(pool)} players   ·   {window}   ·   decisions by {dl.strftime('%b')} {dl.day}   ·   "
                f"NIL left {C.money(max(0, self.nil_left(mine)), True)}   ·   {max(0, self.open_spots(mine))} open scholarships",
             card.x + 44 + w + 20, card.y + 28, 15, SOFT)
        cols = [("FROM", 170), ("POS", 90), ("HT", 60), ("AGE", 60), ("OVR", 60), ("WORTH", 90),
                ("YOUR OFFER", 140), ("INTEREST", 110), ("STATUS", 220)]
        name_w = card.width - 48 - 50 - sum(c[1] for c in cols)
        y = card.y + 72
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 32))
        text(s, "RK", card.x + 24, y, 13, TEXT, bold=True, h=32)
        text(s, "PLAYER", card.x + 74, y, 13, TEXT, bold=True, h=32)
        cx = card.x + 24 + 50 + name_w
        for label, cw in cols:
            text(s, label, cx, y, 13, TEXT, bold=True, h=32)
            cx += cw
        y += 32
        row_h = 34
        self.portal_rows = max(1, (card.bottom - 12 - y) // row_h)
        self.portal_scroll = max(0, min(getattr(self, "portal_scroll", 0), len(pool) - self.portal_rows))
        for i, p in enumerate(pool[self.portal_scroll:self.portal_scroll + self.portal_rows]):
            rank = self.portal_scroll + i + 1
            name_rect = pygame.Rect(card.x + 12, y, 50 + name_w, row_h)
            if name_rect.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, name_rect, border_radius=4)
            self.buttons.append((name_rect, lambda pl=p: self.open_player(pl)))
            text(s, rank, card.x + 24, y, 15, SOFT, h=row_h)
            text(s, clip(p.name, 16, name_w - 8, True), card.x + 74, y, 16, TEXT, bold=True, h=row_h)
            commit = p.__dict__.get("commit")
            offer = p.offers.get(mine, 0)
            if commit is None:
                ranked = sorted(self.recruit_choices(p, R).items(), key=lambda kv: -kv[1])
                place = next((k + 1 for k, (t, _) in enumerate(ranked) if t == mine), None)
                status = ("Leaning " + abbr(ranked[0][0])) if ranked else "No offers yet"
                you = f"{self.interest(p, mine, None, R):.0f}" + (f" ({place})" if place else "")
            else:
                status = ("Back to " if commit == p.portal_from else "Committed: ") + self.club_name(commit)
                you = "-"
            n = round(p.height_in)
            age = self.exact_age(p)
            vals = [abbr(p.portal_from), " / ".join(sim.position_list(p)[:2]), f"{sim.feet_text(n)}",
                    f"{age:.0f}" if age else "-", f"{p.overall:.0f}", C.money(self.portal_worth(p, P), True), None, you, status]
            cx = card.x + 24 + 50 + name_w
            for (label, cw), v in zip(cols, vals):
                if label == "YOUR OFFER":
                    rect = (cx, y + 4, cw - 14, row_h - 8)
                    if commit is None and p.portal_from != mine:
                        on_ = mine in p.offers
                        c = team_color(mine)
                        self.button(s, mouse, rect, GR.offer_text(offer, True) if on_ else "Offer", lambda pl=p: self.open_offer(pl),
                                    c if on_ else BUTTON, c if on_ else BUTTON_HOVER, WHITE, 13)
                    else:
                        text(s, GR.offer_text(offer, True) if mine in p.offers else "-", cx, y, 15, SOFT, h=row_h)
                else:
                    fg = (WIN if label == "STATUS" and commit == mine else
                          LOSS if label == "STATUS" and commit not in (None, mine) else TEXT)
                    text(s, v, cx, y, 15, fg, bold=label in ("OVR", "STATUS") and (label == "OVR" or commit is not None), h=row_h)
                cx += cw
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            y += row_h
