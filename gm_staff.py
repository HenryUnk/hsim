"""The Staff screen: everyone working for your team (front office, head coach, assistants, and the placeholders
holding open jobs), a scrolling list on the left, the one you click on the right with all his ratings.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *
import contracts as C

RULE_MODULES.append(sys.modules[__name__])

ROLE_NAMES = {
    "generalManager": "General Manager", "headCoach": "Head Coach", "leadAssistant": "Lead Assistant",
    "offensiveCoordinator": "Offensive Coordinator", "defensiveCoordinator": "Defensive Coordinator",
    "playerDevelopment": "Player Development", "shootingCoach": "Shooting Coach", "skillsCoach": "Skills Coach",
    "bigsCoach": "Bigs Coach", "videoCoordinator": "Video Coordinator", "strengthConditioning": "Strength & Conditioning",
    "directorOfScouting": "Director of Scouting", "localScout": "Local Scout", "internationalScout": "International Scout",
    "proScout": "Pro Scout", "analyst": "Analyst",
    "headTrainer": "Head Trainer", "physicalTherapist": "Physical Therapist", "sportsScientist": "Sports Scientist",
}
STAT_NAMES = {
    "offensiveKnowledge": "Offensive knowledge", "defensiveKnowledge": "Defensive knowledge", "gamePrep": "Game prep",
    "development": "Development", "lockerRoomManagement": "Locker room", "motivating": "Motivating",
    "demanding": "Demanding", "adaptability": "Adaptability", "conditioning": "Conditioning",
    "shotCoaching": "Shot coaching", "skillsCoaching": "Skills coaching", "bigManCoaching": "Big man coaching",
    "talentEvaluation": "Talent evaluation", "characterEvaluation": "Character evaluation", "analytics": "Analytics",
    "business": "Business", "riskTaking": "Risk taking",
    "injuryPrevention": "Injury prevention", "rehab": "Rehab",
}
# the stats shown in the list for each job (the detail panel shows everything)
KEY_STATS = {
    "generalManager": ("talentEvaluation", "analytics", "business"),
    "headCoach": ("offensiveKnowledge", "defensiveKnowledge", "development"),
}


class StaffMixin:
    def open_staff(self):
        self.screen = "staff"
        self.staff_scroll = 0

    def scroll_staff(self, rows):
        self.staff_scroll = max(0, min(getattr(self, "staff_scroll", 0) + rows,
                                       getattr(self, "staff_count", 0) - getattr(self, "staff_rows", 1)))

    def my_staff(self):
        """[(section, person)] for your team: front office, head coach, assistants, open jobs (placeholders)."""
        tid, lg = self.team, self.league
        out = [("Front office", c) for c in lg.__dict__.get("front_office", {}).get(tid, []) if c.role == "generalManager"]
        scouts = lg.scout_staff(tid)
        out += [("Scouting", c) for c in scouts if not getattr(c, "placeholder", False)]
        if lg.coaches.get(tid) is not None:
            out.append(("Head coach", lg.coaches[tid]))
        coaching = lg.team_staff(tid)
        out += [("Assistants", c) for c in coaching if not getattr(c, "placeholder", False)]
        out += [("Open coaching jobs", c) for c in coaching if getattr(c, "placeholder", False)]
        medical = lg.medical_staff(tid)
        out += [("Medical", c) for c in medical if not getattr(c, "placeholder", False)]
        out += [("Open scouting jobs", c) for c in scouts if getattr(c, "placeholder", False)]
        out += [("Open medical jobs", c) for c in medical if getattr(c, "placeholder", False)]
        return out

    def select_staff(self, c):
        self.staff_pick = c
        self.staff_confirm = False

    def hire_into(self, c, role):
        self.hire_staff(self.team, c, role)
        self.staff_pick = c

    def let_go(self, c):
        if not self.__dict__.get("staff_confirm"):
            self.staff_confirm = True
            return
        self.staff_confirm = False
        self.release_staff(self.team, c)
        self.staff_pick = None

    def staff_age(self, c):
        return self.coach_age(c)

    def draw_staff(self, s, mouse):
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        people = self.my_staff()
        pick = getattr(self, "staff_pick", None)
        if pick is None or all(c is not pick for _, c in people):
            pick = self.staff_pick = people[0][1] if people else None
        # the list
        card = pygame.Rect(32, 84, 900, H - 84 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, team_color(self.team), (card.x + 24, card.y + 22, 8, 32))
        text(s, f"{sim.TEAM_NAMES[self.team]} staff", card.x + 44, card.y + 18, 26, TEXT, bold=True)
        self.staff_setup()
        m = lambda v: C.money(v, True)
        budget, spent = self.staff_budget(self.team), self.staff_payroll(self.team)
        text(s, f"Staff budget {m(budget)}  ·  spent {m(spent)}  ·  room {m(budget - spent)}", card.right - 24, card.y + 24, 15,
             TEXT if budget >= spent else LOSS, align="right")
        y0 = card.y + 70
        cols = (("NAME", 20), ("JOB", 230), ("AGE", 420), ("REP", 465), ("SALARY", 515), ("THRU", 600), ("KEY STATS", 660))
        for lbl, dx in cols:
            text(s, lbl, card.x + dx, y0, 12, SOFT, bold=True)
        y = y0 + 24
        row_h = 38
        rows = []
        last = None
        mc = self.my_contract()
        rows.append(("Front office", None))
        rows.append(("Front office", "you"))
        last = "Front office"
        for sec, c in people:          # section headers take a row too
            if sec != last:
                rows.append((sec, None))
                last = sec
            rows.append((sec, c))
        self.staff_rows = max(1, (card.bottom - 12 - y) // row_h)
        self.staff_count = len(rows)
        first = max(0, min(getattr(self, "staff_scroll", 0), len(rows) - self.staff_rows))
        for sec, c in rows[first:first + self.staff_rows]:
            r = pygame.Rect(card.x + 12, y, card.width - 24, row_h)
            if c is None:
                text(s, sec.upper(), card.x + 20, y + 8, 13, SOFT, bold=True, h=row_h - 8)
                y += row_h
                continue
            if c == "you":
                text(s, "You", card.x + 20, y, 16, TEXT, bold=True, h=row_h)
                text(s, "General Manager", card.x + 230, y, 15, TEXT, h=row_h)
                text(s, f"{self.my_rep():.0f}", card.x + 465, y, 15, TEXT, h=row_h)
                text(s, m(mc["salary"]), card.x + 515, y, 15, TEXT, h=row_h)
                text(s, f"{mc['end'] + 1}", card.x + 600, y, 15, TEXT, h=row_h)
                pygame.draw.line(s, LINE, (card.x + 20, y + row_h - 1), (card.right - 20, y + row_h - 1))
                y += row_h
                continue
            ph = getattr(c, "placeholder", False)
            if c is pick:
                pygame.draw.rect(s, HEADER_BG, r, border_radius=6)
            elif r.collidepoint(mouse):
                pygame.draw.rect(s, LINE, r, border_radius=6)
            name = "Open job: click to hire" if ph else c.name
            text(s, name, card.x + 20, y, 16, SOFT if ph else TEXT, bold=not ph, h=row_h)
            text(s, ROLE_NAMES.get(c.role, c.role), card.x + 230, y, 15, TEXT, h=row_h)
            age = None if ph else self.staff_age(c)
            text(s, str(age) if age else "-", card.x + 420, y, 15, TEXT, h=row_h)
            text(s, "-" if ph else f"{c.r('reputation', 0):.0f}", card.x + 465, y, 15, TEXT, h=row_h)
            text(s, "-" if ph else m(self.staff_salary(c)), card.x + 515, y, 15, TEXT, h=row_h)
            end = int(c.r("contractEnd", 0) or 0)
            final = not ph and end and end <= self.staff_season()
            text(s, "-" if ph or not end else f"{end + 1}", card.x + 600, y, 15, LOSS if final else TEXT, bold=bool(final), h=row_h)
            keys = KEY_STATS.get(c.role) or sim.STAFF_ROLES.get(c.role, ())
            stats = "  ".join(f"{STAT_NAMES[k].split()[0]} {c.r(k, 0):.0f}" for k in keys[:3])
            text(s, stats, card.x + 660, y, 13, SOFT, h=row_h)
            pygame.draw.line(s, LINE, (card.x + 20, y + row_h - 1), (card.right - 20, y + row_h - 1))
            self.buttons.append((r, lambda c=c: self.select_staff(c)))
            y += row_h
        # the one you clicked
        box = pygame.Rect(card.right + 16, 84, W - 32 - card.right - 16, H - 84 - 24)
        pygame.draw.rect(s, CARD, box, border_radius=12)
        if pick is None:
            text(s, "No staff yet.", box.x + 24, box.y + 24, 18, SOFT)
            return
        if getattr(pick, "placeholder", False):
            self.draw_hire_list(s, mouse, box, pick.role)
            return
        nw = text(s, pick.name, box.x + 24, box.y + 18, 24, TEXT, bold=True)
        self.buttons.append((pygame.Rect(box.x + 24, box.y + 18, nw, 30), lambda c=pick: self.open_staff_profile(c)))
        age = self.staff_age(pick)
        sub = f"{ROLE_NAMES.get(pick.role, pick.role)}   ·   {pick.r('reputation', 0):.0f} reputation"
        if age:
            sub += f"   ·   age {age}"
        text(s, sub, box.x + 24, box.y + 54, 15, SOFT)
        end = int(pick.r("contractEnd", 0) or 0)
        text(s, f"{C.money(self.staff_salary(pick), True)} a year" + (f", through {end}-{str(end + 1)[2:]}" if end else ""),
             box.x + 24, box.y + 76, 15, TEXT)
        if pick.role not in ("headCoach", "generalManager"):
            label = "Sure? He's still owed his deal" if self.__dict__.get("staff_confirm") else "Let go"
            self.button(s, mouse, (box.right - 24 - 230, box.y + 16, 230, 34), label, lambda c=pick: self.let_go(c),
                        LOSS if self.__dict__.get("staff_confirm") else HEADER_BG, LINE, WHITE if self.__dict__.get("staff_confirm") else TEXT, 13)
        elif pick.role == "headCoach":
            text(s, "Hire / fire on Coaching > Coach market", box.right - 24, box.y + 22, 13, SOFT, align="right")
        if pick.role != "generalManager" and int(pick.r("contractEnd", 0) or 0) <= self.staff_season() + 1:
            cost = self.extension_cost(pick, self.team)
            new = C.money(max(self.staff_salary(pick), self.staff_ask(pick, pick.role, self.team)), True)
            if self.can_extend(pick, self.team):
                self.button(s, mouse, (box.right - 24 - 230, box.y + 56, 230, 34), f"Extend at {new}/yr",
                            lambda c=pick: self.my_extend(c), BUTTON, BUTTON_HOVER, WHITE, 13)
            else:
                text(s, f"Extending costs {new}/yr: over budget", box.right - 24, box.y + 62, 13, LOSS, align="right")
        y = box.y + 110
        if pick.role != "generalManager":
            text(s, f"Styles: {pick.offense} offense, {pick.defense} defense", box.x + 24, y, 15, TEXT)
            y += 34
        groups = (("COACHING", sim.COACH_HEAD), ("SPECIALTIES", sim.COACH_ASSISTANT), ("FRONT OFFICE", sim.FRONT_ATTRS), ("MEDICAL", sim.MEDICAL_ATTRS))
        if pick.role == "generalManager":
            groups = (groups[2], groups[0], groups[1], groups[3])
        for title, keys in groups:
            text(s, title, box.x + 24, y, 13, SOFT, bold=True)
            y += 24
            for k in keys:
                v = pick.r(k, 0)
                text(s, STAT_NAMES[k], box.x + 24, y, 15, TEXT, h=26)
                bar = pygame.Rect(box.x + 230, y + 8, box.width - 230 - 70, 10)
                pygame.draw.rect(s, HEADER_BG, bar, border_radius=5)
                pygame.draw.rect(s, WIN if v >= 75 else team_color(self.team) if v >= 50 else LOSS,
                                 (bar.x, bar.y, int(bar.width * v / 100), bar.height), border_radius=5)
                text(s, f"{v:.0f}", box.right - 24, y, 15, TEXT, bold=True, align="right", h=26)
                y += 26
            y += 10

    def draw_hire_list(self, s, mouse, box, role):
        """An open job: the best fits in the staff pool, what they ask, and a Hire button for each you can afford."""
        import gm_staffmarket as SM
        m = lambda v: C.money(v, True)
        text(s, f"Hire a {ROLE_NAMES.get(role, role).lower()}", box.x + 24, box.y + 18, 22, TEXT, bold=True)
        keys = sim.STAFF_ROLES.get(role, ())
        text(s, "Fit = average of " + ", ".join(STAT_NAMES[k].lower() for k in keys), box.x + 24, box.y + 52, 13, SOFT)
        room = self.staff_room(self.team)
        pool = sorted(self.hire_candidates(role, self.team),
                      key=lambda c: (not self.considers(c, role, self.team), -SM.role_fit(c, role, self.team)))[:16]
        y = box.y + 84
        for lbl, dx in (("NAME", 0), ("FIT", 200), ("REP", 250), ("WANTS", 300)):
            text(s, lbl, box.x + 24 + dx, y, 12, SOFT, bold=True)
        y += 22
        for c in pool:
            want = self.staff_want(c, role, self.team)
            ok = self.considers(c, role, self.team)
            label = c.name + (f" ({abbr(c.team)})" if c.team else "")      # on a staff now: a step up for him
            nw = text(s, label, box.x + 24, y, 14, TEXT if ok else SOFT, h=34)
            self.buttons.append((pygame.Rect(box.x + 24, y, nw, 34), lambda c=c: self.open_staff_profile(c)))
            text(s, f"{SM.role_fit(c, role, self.team):.0f}", box.x + 224, y, 14, TEXT, bold=True, h=34)
            text(s, f"{c.r('reputation', 0):.0f}", box.x + 274, y, 14, TEXT, h=34)
            text(s, m(want) if ok else "-", box.x + 324, y, 14, TEXT if want <= room else LOSS, h=34)
            if not ok:
                text(s, "Beneath him", box.right - 24, y, 12, SOFT, align="right", h=34)
            elif self.walked(c):
                text(s, "Walked away", box.right - 24, y, 12, LOSS, align="right", h=34)
            elif want <= room:
                self.button(s, mouse, (box.right - 24 - 70, y + 4, 70, 26), "Talk", lambda c=c: self.open_staff_talks(c, role),
                            BUTTON, BUTTON_HOVER, WHITE, 13)
            y += 34
            if y > box.bottom - 40:
                break

    # ----- staff profile (like the player page) -----
    def open_staff_profile(self, c):
        if getattr(c, "placeholder", False):
            return
        self.staff_person = c
        if self.screen != "staffprofile":
            self.back_from_staff = self.screen
        self.screen = "staffprofile"

    def close_staff_profile(self):
        self.screen = self.__dict__.get("back_from_staff") or "staff"

    def draw_staff_profile(self, s, mouse):
        import gm_staffmarket as SM
        s.fill(PAGE_BG)
        self.draw_team_bar(s, mouse)
        c = self.__dict__.get("staff_person")
        if c is None:
            self.screen = "staff"
            return
        self.button(s, mouse, (32, 80, 120, 36), "<  Back", self.close_staff_profile, HEADER_BG, LINE, TEXT, 15)
        tid = c.team if c.team else None
        color = team_color(tid) if tid else hex_color("777777")
        # header
        head = pygame.Rect(32, 128, W - 64, 120)
        pygame.draw.rect(s, CARD, head, border_radius=12)
        pygame.draw.rect(s, color, (head.x + 24, head.y + 22, 8, 76))
        text(s, c.name, head.x + 44, head.y + 16, 30, TEXT, bold=True)
        where = sim.TEAM_NAMES.get(tid, "") if tid else "Free agent (staff pool)"
        text(s, f"{ROLE_NAMES.get(c.role, c.role)}   ·   {where}", head.x + 44, head.y + 56, 17, TEXT)
        age = self.coach_age(c)
        try:
            born = datetime.date(int(c.r("birthYear")), int(c.r("birthMonth")), int(c.r("birthDay"))).strftime("%b %d, %Y").replace(" 0", " ")
        except (TypeError, ValueError):
            born = "-"
        bits = [f"Age {age}" if age else None, f"Born {born}", (c.__dict__.get("nationality") or (sim.staff_sheet_row(c.first, c.last) or {}).get("nationality") or None),
                f"Reputation {c.r('reputation', 0):.0f}", f"Standing {self.standing(c):.0f}"]
        if c.team:
            end = int(c.r("contractEnd", 0) or 0)
            bits.append(f"{C.money(self.staff_salary(c), True)} a year" + (f" through {end}-{str(end + 1)[2:]}" if end else ""))
        text(s, "   ·   ".join(b for b in bits if b), head.x + 44, head.y + 86, 15, SOFT)
        # ratings
        box = pygame.Rect(32, 264, 760, H - 264 - 24)
        pygame.draw.rect(s, CARD, box, border_radius=12)
        y = box.y + 18
        if c.role != "generalManager" or c.r("offensiveKnowledge", 0) >= 50:
            text(s, f"Styles: {c.offense} offense, {c.defense} defense", box.x + 24, y, 15, TEXT)
            y += 30
        groups = (("COACHING", sim.COACH_HEAD), ("SPECIALTIES", sim.COACH_ASSISTANT), ("FRONT OFFICE", sim.FRONT_ATTRS), ("MEDICAL", sim.MEDICAL_ATTRS))
        if c.role == "generalManager":
            groups = (groups[2], groups[0], groups[1], groups[3])
        for title, keys in groups:
            text(s, title, box.x + 24, y, 13, SOFT, bold=True)
            y += 22
            for k in keys:
                v = c.r(k, 0)
                text(s, STAT_NAMES[k], box.x + 24, y, 15, TEXT, h=25)
                bar = pygame.Rect(box.x + 250, y + 8, box.width - 250 - 70, 10)
                pygame.draw.rect(s, HEADER_BG, bar, border_radius=5)
                pygame.draw.rect(s, WIN if v >= 75 else color if v >= 50 else LOSS,
                                 (bar.x, bar.y, int(bar.width * v / 100), bar.height), border_radius=5)
                text(s, f"{v:.0f}", box.right - 24, y, 15, TEXT, bold=True, align="right", h=25)
                y += 25
            y += 8
        # job fits + career
        side = pygame.Rect(box.right + 16, 264, W - 32 - box.right - 16, H - 264 - 24)
        pygame.draw.rect(s, CARD, side, border_radius=12)
        text(s, "JOB FIT", side.x + 24, side.y + 18, 13, SOFT, bold=True)
        y = side.y + 42
        fits = sorted(((SM.role_fit(c, r, c.team or self.team), r) for r in ROLE_NAMES), reverse=True)
        for v, r in fits:
            text(s, ROLE_NAMES[r], side.x + 24, y, 15, TEXT, h=26)
            text(s, f"{v:.0f}", side.x + 300, y, 15, WIN if v >= 75 else TEXT, bold=True, align="right", h=26)
            y += 26
        y += 14
        text(s, "CAREER", side.x + 24, y, 13, SOFT, bold=True)
        y += 24
        hist = list(c.__dict__.get("history", []))
        if not hist:
            text(s, "No moves yet in this save.", side.x + 24, y, 14, SOFT)
        for season, t, role in reversed(hist[-8:]):
            text(s, f"{season}-{str(season + 1)[2:]}   {abbr(t) if t else '-'}   {ROLE_NAMES.get(role, role)}", side.x + 24, y, 14, TEXT, h=24)
            y += 24
        pc = self.playing_career(c)
        if pc:
            y += 14
            text(s, "PLAYING CAREER", side.x + 24, y, 13, SOFT, bold=True)
            y += 24
            for line in pc:
                text(s, line, side.x + 24, y, 14, TEXT, h=24)
                y += 24

    def playing_career(self, c):
        """An ex-player's career in a few lines (from the retired players' records), or []."""
        pid = c.__dict__.get("ex_player")
        rec = next((r for r in getattr(self, "retired", []) if r.get("id") == pid), None) if pid is not None else None
        if not rec:
            return []
        rows = [r for r in rec.get("career") or [] if not r.get("lg")]          # NBA seasons
        gp = sum(r.get("gp", 0) or 0 for r in rows)
        avg = lambda k: sum((r.get(k) or 0) * (r.get("gp") or 0) for r in rows) / gp if gp else 0.0
        teams = list(dict.fromkeys(t for r in rows for t in str(r.get("team", "")).split("-") if t))
        out = [f"{len(rows)} NBA seasons" + (f" ({rows[0]['season']} to {rows[-1]['season']})" if rows else ""),
               f"{gp} games:  {avg('p'):.1f} pts  {avg('r'):.1f} reb  {avg('a'):.1f} ast"]
        if teams:
            out.append("Teams: " + ", ".join(teams[:6]) + (" ..." if len(teams) > 6 else ""))
        out.append(f"Retired {rec.get('retired', '')[:4]} at {rec.get('age', '-')}")
        return out
