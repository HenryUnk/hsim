"""Team screen, Dynamics view: the locker room as friend groups (similar mentals), who's rubbing off on who, and
relationships. The rules are in locker.py."""
from game_common import *
import locker as LK

GROUP_COLORS = [hex_color(c) for c in ("2B7BD6", "E08A1E", "8E44AD", "16A085", "C0392B", "7F8C8D", "D35400", "2C3E50")]


class DynamicsMixin:
    # ----- rules -----
    def locker_room(self, tid):
        """dict(roster, groups=[[p]], group_of={pid: index}, mentor={kid pid: mentor}, links=[(a, b, type)],
        grown={(a, b)} from this save)."""
        roster = [p for p in self.league.team(tid) if not p.info.get("retired")]
        rel = LK.league_relations(self.league)
        types = LK.types()
        by_id = {p.id: p for p in roster}
        together = [(by_id[a], by_id[b]) for a in by_id for b, t in rel.get(a, {}).items()
                    if b in by_id and a < b and types[t]["onCourt"] > 0 and not types[t]["mentor"]]
        groups = LK.make_groups(roster, together, self.exact_age)
        group_of = {p.id: i for i, g in enumerate(groups) for p in g}
        picks = self.__dict__.setdefault("mentors", {})
        mentor = {}
        for p in roster:
            mid = picks.get(str(p.id))
            if mid == 0:                               # the team said no mentor
                continue
            m = by_id.get(mid)
            if m is not None and LK.can_mentor(p, m, self.exact_age):
                mentor[p.id] = m
                continue
            for q in roster:                           # a mentor on the sheet, if the team hasn't picked anyone
                t = rel.get(p.id, {}).get(q.id)
                if t is not None and types[t]["mentor"] and LK.can_mentor(p, q, self.exact_age):
                    mentor[p.id] = q
                    break
        ids = set(by_id)
        links = sorted({(min(a, b), max(a, b), t) for a in ids for b, t in rel.get(a, {}).items() if b in ids})
        grown = {(a, b) for a, b, t in links if LK.sheet_link(self.league, a, b) != t}
        return dict(roster=roster, groups=groups, group_of=group_of, mentor=mentor, links=links, grown=grown)

    def mentor_options(self, p):
        """Teammates who could mentor him, best fit first."""
        mates = [q for q in self.league.team(p.team) if not q.info.get("retired")] if p.team is not None else []
        return sorted((q for q in mates if LK.can_mentor(p, q, self.exact_age)), key=lambda q: -LK.mentor_fit(p, q))

    def set_mentor(self, p, m):
        """Your pick (m None = no mentor)."""
        self.__dict__.setdefault("mentors", {})[str(p.id)] = m.id if m is not None else 0

    def locker_assign(self):
        """Other teams give their young guys (auto_age and under) the best-fit mentor; picks for guys who changed teams
        are dropped."""
        picks = self.__dict__.setdefault("mentors", {})
        by_id = {p.id: p for p in self.league.players}
        for key, mid in list(picks.items()):
            k, m = by_id.get(int(key)), by_id.get(mid)
            if k is None or (mid and (m is None or m.team != k.team)):
                del picks[key]
        teams = {p.team for p in self.league.players if p.team is not None}
        for tid in teams:
            if tid == self.team or sim.team_league(tid) is None:
                continue
            room = self.locker_room(tid)
            for p in room["roster"]:
                if p.id in room["mentor"] or str(p.id) in picks or (self.exact_age(p) or 99) > LK.LOCKER["auto_age"]:
                    continue
                opts = self.mentor_options(p)
                if opts:
                    picks[str(p.id)] = opts[0].id

    def locker_log(self):
        """This season's lessons: {"season": year, "gains": {kid pid: {stat: points}}}."""
        season = C.season_of(self.today)
        log = self.__dict__.get("locker_gains")
        if not isinstance(log, dict) or log.get("season") != season:
            log = self.locker_gains = {"season": season, "gains": {}}
        return log

    def locker_bonds(self):
        """Weekly: every pair of teammates bonds a little (locker.BONDS); then which bonds are friendships now."""
        bonds = self.__dict__.setdefault("bonds", {})
        today = self.today.toordinal()
        teams = {}
        for p in self.league.players:
            if p.team is not None and not getattr(p, "unsigned", False) and not p.info.get("retired"):
                teams.setdefault(p.team, []).append(p)
        for tid, roster in teams.items():
            if sim.team_league(tid) is None:
                continue
            ages = {p.id: self.exact_age(p) or 25 for p in roster}
            for i, a in enumerate(roster):
                for b in roster[i + 1:]:
                    key = f"{min(a.id, b.id)}-{max(a.id, b.id)}"
                    older = max(ages[a.id], ages[b.id])
                    pts = LK.BONDS["rate"] * 7 * LK.bond_youth(older)
                    bonds[key] = LK.bond_add(bonds.get(key), pts, older, today, LK.bond_ceiling(a, b))
        grown = {}
        for key in list(bonds):
            v = LK.bond_value(bonds[key], today)
            if v < 3 and today - bonds[key][2] > 365:
                del bonds[key]                       # forgotten
                continue
            t = LK.bond_type(v)
            if t:
                grown[key] = t
        self.bond_types = grown
        self.league.grown = grown
        self.league.grown_ver = self.league.__dict__.get("grown_ver", 0) + 1

    def locker_day(self, days=1):
        """Peer pressure in friend groups and mentors rubbing off (habits, good or bad); bonds and mentor picks weekly."""
        if self.league.__dict__.get("grown") is not self.__dict__.get("bond_types"):
            self.league.grown = self.__dict__.setdefault("bond_types", {})
            self.league.grown_ver = self.league.__dict__.get("grown_ver", 0) + 1
        if self.today.toordinal() % 7 == 0:
            self.locker_bonds()
            self.locker_assign()
        log = self.locker_log()["gains"]
        teams = {p.team for p in self.league.players if p.team is not None}
        for tid in teams:
            if sim.team_league(tid) is None:
                continue
            room = self.locker_room(tid)
            for p in room["roster"]:
                if getattr(p, "unsigned", False):
                    continue
                for stat, pts in self.locker_change(p, room, days).items():
                    p.stats[stat] = max(1.0, min(99.0, p.s(stat) + pts))
                    mine = log.setdefault(str(p.id), {})
                    mine[stat] = mine.get(stat, 0.0) + pts

    def locker_change(self, p, room, days):
        """{stat: points} from his friend group (peer pressure) and his mentor."""
        age = self.exact_age(p) or 25
        out = {}
        gi = room["group_of"].get(p.id)
        if gi is not None:
            for k, v in LK.peer_pull(p, room["groups"][gi], age, days).items():
                out[k] = out.get(k, 0.0) + v
        m = room["mentor"].get(p.id)
        if m is not None:
            for k, v in LK.rub_off(p, [m], age, days).items():
                out[k] = out.get(k, 0.0) + v
        return out

    def locker_five(self, tid):
        """His team's five best healthy players."""
        roster = [p for p in self.league.team(tid) if not getattr(p, "injured", False)]
        return sorted(roster, key=lambda p: -p.overall)[:5]

    def pace_text(self, p, room, n=3):
        """'+1.2 DISC  -0.4 HUS': this year's pace from his friend group and mentor."""
        now = self.locker_change(p, room, 365)
        top = sorted(((k, g) for k, g in now.items() if abs(g) >= 0.1), key=lambda kv: -abs(kv[1]))[:n]
        return "  ".join(f"{g:+.1f} {LK.SHORT[k]}" for k, g in top), sum(now.values())

    # ----- screen -----
    def draw_dynamics(self, s, mouse, tid):
        room = self.locker_room(tid)
        color = team_color(tid)
        groups = room["groups"]
        teachers = {m.id for m in room["mentor"].values()}
        age = lambda p: self.exact_age(p) or 30

        card = pygame.Rect(32, 144, 1040, H - 144 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, color, (card.x + 24, card.y + 22, 8, 32))
        text(s, sim.TEAM_NAMES[tid] + "  ·  Friend groups", card.x + 44, card.y + 18, 28, TEXT, bold=True)
        text(s, "Similar passion and age hang together, and habits rub off inside a group. Mentors (right) rub off most, good or bad.",
             card.x + 24, card.y + 62, 13, SOFT)

        # boxes flow into three columns, shortest column first
        cols = 3
        gap = 14
        bw = (card.width - 48 - gap * (cols - 1)) // cols
        col_y = [card.y + 92] * cols
        loners = [p for p in room["roster"] if p.id not in room["group_of"]]
        boxes = [(i, g) for i, g in enumerate(groups)] + ([(None, loners)] if loners else [])
        for gi, g in boxes:
            members = sorted(g, key=lambda p: -age(p))
            h = 44 + 40 * len(members)
            c = min(range(cols), key=lambda k: col_y[k])
            if col_y[c] + h > card.bottom - 14:
                h = card.bottom - 14 - col_y[c]
            if h < 84:
                continue
            box = pygame.Rect(card.x + 24 + c * (bw + gap), col_y[c], bw, h)
            col_y[c] += h + gap
            gc = GROUP_COLORS[gi % len(GROUP_COLORS)] if gi is not None else LINE
            pygame.draw.rect(s, PAGE_BG, box, border_radius=10)
            pygame.draw.rect(s, gc, (box.x, box.y, box.width, 6), border_top_left_radius=10, border_top_right_radius=10)
            if gi is None:
                title = f"On their own  ·  {len(members)}"
            else:
                label, habits = LK.group_label(g)
                pas = sum(p.s("passion") for p in g) / len(g)
                title = f"{label}  ·  {len(members)} guys  ·  passion {pas:.0f}"
            text(s, title, box.x + 14, box.y + 12, 14, TEXT, bold=True)
            y = box.y + 40
            for p in members:
                if y + 38 > box.bottom:
                    text(s, f"+{len(members) - members.index(p)} more", box.x + 14, y, 12, SOFT)
                    break
                r = pygame.Rect(box.x + 6, y, box.width - 12, 38)
                if r.collidepoint(mouse):
                    pygame.draw.rect(s, HOVER_BG, r, border_radius=6)
                star = p.id in teachers
                name = ("* " if star else "") + p.name
                text(s, clip(name, 14, box.width - 80), box.x + 14, y + 1, 14, TEXT, bold=True)
                text(s, f"{int(age(p))}", box.right - 14, y + 1, 14, SOFT, align="right")
                pace, net = self.pace_text(p, room, 3)
                if pace:
                    text(s, clip(pace, 12, box.width - 28), box.x + 26, y + 19, 12,
                         WIN if net > 0.05 else LOSS if net < -0.05 else SOFT, bold=True)
                elif star:
                    text(s, f"mentor  ·  leadership {round(p.s('leadership'))}", box.x + 26, y + 19, 12, SOFT)
                self.buttons.append((r, lambda pl=p: self.open_player(pl)))
                y += 40
        if not boxes:
            text(s, "No friend groups: everyone's too different.", card.x + 24, card.y + 100, 15, SOFT)
        text(s, "* mentor  ·  numbers: this year's pace from his group and mentor", card.x + 24, card.bottom - 2 - 18, 12, SOFT)

        # --- side: chemistry + relationships ---
        side = pygame.Rect(card.right + 24, 144, W - 32 - card.right - 24, H - 144 - 24)
        pygame.draw.rect(s, CARD, side, border_radius=12)
        x, y, wide = side.x + 24, side.y + 18, side.width - 48
        T = LK.types()
        by_id = {p.id: p for p in room["roster"]}
        five = self.locker_five(tid)
        ch = LK.chemistry(five, LK.league_relations(self.league)) if five else 0.0
        text(s, "STARTING FIVE CHEMISTRY", x, y, 14, SOFT, bold=True)
        text(s, f"{ch:+.1f}", side.right - 24, y - 4, 22, WIN if ch > 0 else LOSS if ch < 0 else SOFT, bold=True,
             align="right")
        y += 40
        pygame.draw.line(s, LINE, (side.x, y), (side.right, y))
        y += 14
        text(s, "MENTORS", x, y, 14, SOFT, bold=True)
        text(s, "pick yours on a player's Relationships tab" if tid == self.team else "picked by the team", side.right - 24,
             y, 12, SOFT, align="right")
        y += 28
        pairs = sorted(room["mentor"].items(), key=lambda kv: (kv[1].name, -(self.exact_age(by_id[kv[0]]) or 0)))
        if not pairs:
            text(s, "Nobody has a mentor.", x, y, 14, SOFT)
            y += 26
        for kid_id, m in pairs:
            if y > side.bottom - 160:
                text(s, f"+{len(pairs) - pairs.index((kid_id, m))} more", x, y, 13, SOFT)
                y += 22
                break
            k = by_id[kid_id]
            r = pygame.Rect(side.x + 12, y, side.width - 24, 42)
            if r.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, r, border_radius=6)
            text(s, clip(f"{m.last}  ->  {k.name}", 14, wide - 40), x, y + 2, 14, TEXT, bold=True)
            text(s, f"{int(self.exact_age(k) or 0)}", side.right - 24, y + 2, 13, SOFT, align="right")
            now = LK.rub_off(k, [m], self.exact_age(k) or 25, 365)
            top = sorted(((st, g) for st, g in now.items() if abs(g) >= 0.1), key=lambda kv: -abs(kv[1]))[:4]
            net = sum(now.values())
            if top:
                text(s, "  ".join(f"{g:+.1f} {LK.SHORT[st]}" for st, g in top), x + 12, y + 22, 12,
                     WIN if net > 0 else LOSS, bold=True)
            self.buttons.append((r, lambda pl=k: self.open_player(pl)))
            y += 44
        y += 6
        pygame.draw.line(s, LINE, (side.x, y), (side.right, y))
        y += 14
        text(s, "RELATIONSHIPS", x, y, 14, SOFT, bold=True)
        text(s, "on court", side.right - 24, y, 12, SOFT, align="right")
        y += 28
        if not room["links"]:
            text(s, "None on this team.", x, y, 14, SOFT)
        for a, b, t in room["links"]:
            if y > side.bottom - 30:
                break
            pygame.draw.circle(s, hex_color(T[t]["color"]), (x + 6, y + 11), 6)
            tag = "  (this save)" if (a, b) in room["grown"] else ""
            text(s, clip(f"{by_id[a].last} & {by_id[b].last}  ·  {T[t]['name']}{tag}", 14, wide - 50), x + 20, y, 14,
                 TEXT, h=22)
            v = T[t]["onCourt"]
            text(s, f"{v:+g}", side.right - 24, y, 14, WIN if v > 0 else LOSS, bold=True, align="right", h=22)
            y += 26

    # ----- player page: Relationships tab -----
    def draw_relations(self, s, mouse, p, box):
        """His relationships (sheet + grown in this save), his vets or kids on his team, and who he's closest to."""
        T = LK.types()
        rel = LK.league_relations(self.league).get(p.id, {})
        by_id = {q.id: q for q in self.league.players}
        bonds = self.__dict__.get("bonds") or {}
        today = self.today.toordinal()

        def bond(q):
            e = bonds.get(f"{min(p.id, q.id)}-{max(p.id, q.id)}")
            return LK.bond_value(e, today) if e else 0.0

        def team_tag(q):
            if q.team is None or q.team not in sim.TEAM_NAMES or q.info.get("retired"):
                return "retired" if q.info.get("retired") else "free agent"
            return ("teammate" if q.team == p.team else sim.TEAM_NAMES[q.team])

        def row(x, y, w, q, label, col, right="", right_col=SOFT):
            r = pygame.Rect(x, y, w, 30)
            if r.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, r, border_radius=6)
            pygame.draw.circle(s, col, (x + 12, y + 15), 6)
            nw = text(s, q.name, x + 26, y, 15, TEXT, bold=True, h=30)
            lx = max(x + 26 + nw + 14, x + 190)
            text(s, clip(label, 13, max(40, r.right - lx - (50 if right else 8))), lx, y, 13, SOFT, h=30)
            if right:
                text(s, right, r.right - 10, y, 14, right_col, bold=True, align="right", h=30)
            self.buttons.append((r, lambda pl=q: self.open_player(pl)))

        gap = 16
        cw = (box.width - 2 * gap) // 3
        cols = [pygame.Rect(box.x + i * (cw + gap), box.y, cw, box.height) for i in range(3)]
        for c in cols:
            pygame.draw.rect(s, CARD, c, border_radius=12)

        # 1) relationships
        c = cols[0]
        x, y, w = c.x + 20, c.y + 16, c.width - 40
        text(s, "RELATIONSHIPS", x, y, 14, SOFT, bold=True)
        text(s, "on court", c.right - 20, y, 12, SOFT, align="right")
        y += 28
        items = []
        for oid, t in rel.items():
            q = by_id.get(oid)
            if q is None:
                continue
            src = "" if LK.sheet_link(self.league, p.id, oid) == t else "  (this save)"
            items.append((-T[t]["onCourt"] if T[t]["onCourt"] > 0 else 99 + T[t]["onCourt"], q, t, src))
        items.sort(key=lambda it: (it[0], it[1].name))
        if not items:
            text(s, "None yet. Add them in the relationships column of the players tab,", x, y, 13, SOFT)
            text(s, "or they grow from time spent as teammates.", x, y + 20, 13, SOFT)
        for _, q, t, src in items:
            if y > c.bottom - 40:
                break
            v = T[t]["onCourt"]
            row(x - 8, y, w + 16, q, f"{T[t]['name']}{src}  ·  {team_tag(q)}", hex_color(T[t]["color"]),
                f"{v:+g}", WIN if v > 0 else LOSS)
            y += 32

        # 2) friend group and mentor
        c = cols[1]
        x, y, w = c.x + 20, c.y + 16, c.width - 40
        text(s, "FRIEND GROUP", x, y, 14, SOFT, bold=True)
        y += 28
        if p.team is None or sim.team_league(p.team) is None:
            text(s, "Not on a team.", x, y, 13, SOFT)
        else:
            room = self.locker_room(p.team)
            gi = room["group_of"].get(p.id)
            if gi is None:
                text(s, "On his own: nobody close to his passion and age.", x, y, 13, SOFT)
                y += 24
            else:
                mates = sorted((q for q in room["groups"][gi] if q is not p), key=lambda q: -(self.exact_age(q) or 0))
                label, _ = LK.group_label(room["groups"][gi])
                text(s, f"{label}  ·  {len(mates) + 1} guys", x, y, 13, TEXT, bold=True)
                y += 22
                shown = mates[:6]
                text(s, clip(", ".join(f"{q.last} {int(self.exact_age(q) or 0)}" for q in shown)
                             + (f" +{len(mates) - 6}" if len(mates) > 6 else ""), 13, w), x, y, 13, SOFT)
                y += 24
            pace, net = self.pace_text(p, room, 4)
            if pace:
                text(s, "This year's pace:  " + pace, x, y, 13, WIN if net > 0 else LOSS, bold=True)
                y += 20
            got = self.locker_log()["gains"].get(str(p.id), {})
            top = sorted(((k, g) for k, g in got.items() if abs(g) >= 0.05), key=lambda kv: -abs(kv[1]))
            if top:
                text(s, "This season so far:  " + "  ".join(f"{g:+.1f} {LK.SHORT[k]}" for k, g in top[:4]), x, y, 13,
                     TEXT, bold=True)
                y += 20
            y += 12
            pygame.draw.line(s, LINE, (c.x, y), (c.right, y))
            y += 12
            text(s, "MENTOR", x, y, 14, SOFT, bold=True)
            y += 26
            mine = p.team == self.team
            m = room["mentor"].get(p.id)
            if m is not None:
                row(x - 8, y, w - 112, m, f"{int(self.exact_age(m) or 0)}  ·  leadership {round(m.s('leadership'))}",
                    team_color(p.team))
                if mine:
                    self.button(s, mouse, (c.right - 110, y, 90, 30), "Remove", lambda: self.set_mentor(p, None),
                                HEADER_BG, LINE, TEXT, 13)
                y += 36
            else:
                text(s, "None.", x, y, 13, SOFT)
                y += 24
            kids = [by_id[k] for k, mm in room["mentor"].items() if mm is p and k in by_id]
            if kids:
                text(s, "Mentors " + ", ".join(q.name for q in kids), x, y, 13, TEXT, bold=True)
                y += 24
            if mine:
                opts = [q for q in self.mentor_options(p) if q is not m][:max(0, int((c.bottom - y - 40) // 34))]
                if opts:
                    text(s, "Pick a mentor (best fit first: leadership, passion, country, position)", x, y + 4, 12, SOFT)
                    y += 26
                for q in opts:
                    row(x - 8, y, w - 112, q, f"{int(self.exact_age(q) or 0)} · LDR {round(q.s('leadership'))} · "
                        f"PAS {round(q.s('passion'))}", LINE)
                    self.button(s, mouse, (c.right - 110, y, 90, 30), "Mentor", lambda mm=q: self.set_mentor(p, mm),
                                team_color(p.team), team_color(p.team), WHITE, 13)
                    y += 34
                if not opts and m is None:
                    text(s, f"Nobody on the team is {LK.LOCKER['older_by']:.0f}+ years older.", x, y, 13, SOFT)

        # 3) closest teammates (bonds)
        c = cols[2]
        x, y, w = c.x + 20, c.y + 16, c.width - 40
        text(s, "CLOSEST TEAMMATES", x, y, 14, SOFT, bold=True)
        text(s, f"bond (friends at {LK.BONDS['friend']:.0f}, good friends at {LK.BONDS['good']:.0f})", c.right - 20, y, 12,
             SOFT, align="right")
        y += 28
        mates = [q for q in self.league.players if q.team == p.team and q.id != p.id and p.team is not None]
        close = sorted(((bond(q), q) for q in mates), key=lambda bq: -bq[0])
        close = [(b, q) for b, q in close if b >= 1][:12]
        if not close:
            text(s, "No bonds yet: they build week by week as teammates.", x, y, 13, SOFT)
        for b, q in close:
            if y > c.bottom - 40:
                break
            ceil = LK.bond_ceiling(p, q)
            row(x - 8, y, w + 16, q, f"could get to {ceil:.0f}", GROUP_COLORS[0] if b >= LK.BONDS["friend"] else LINE,
                f"{b:.0f}", WIN if b >= LK.BONDS["friend"] else TEXT)
            y += 32
