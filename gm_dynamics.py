"""Team screen, Dynamics view: the locker room. Who each young guy's vet is, what he's picked up from him this season,
and who is in which friend group. The rules are in locker.py."""
from game_common import *
import locker as LK

GROUP_COLORS = [hex_color(c) for c in ("2B7BD6", "E08A1E", "8E44AD", "16A085", "C0392B", "7F8C8D", "D35400", "2C3E50")]
KID_BG = hex_color("FFF4D6")


class DynamicsMixin:
    # ----- rules -----
    def locker_cutoffs(self):
        """{leagueID: (kid age cutoff, vet years cutoff)}: youngest 25% and most experienced 25%, once a day."""
        got = self.__dict__.get("_lk_cut")
        if got and got[0] == self.today:
            return got[1]
        ages, years = {}, {}
        for p in self.league.players:
            if p.team is None or p.info.get("retired") or C.is_free_agent(p, self.teams):
                continue
            lid = sim.team_league(p.team)
            if lid is not None:
                ages.setdefault(lid, []).append(self.exact_age(p))
                years.setdefault(lid, []).append(self.experience(p, lid))
        cut = {lid: (LK.young_cutoff(ages[lid]), LK.vet_cutoff(years[lid])) for lid in ages}
        self._lk_cut = (self.today, cut)
        return cut

    def locker_room(self, tid):
        """dict(kids={pid}, league_vets={pid}, vets={kid pid: [(vet, w)]}, vet={kid pid: first vet}, years, links,
        pairs (friends in groups), groups=[[p]], kid_cut, vet_cut)."""
        lid = sim.team_league(tid)
        roster = [p for p in self.league.team(tid) if not p.info.get("retired")]
        years = {p.id: self.experience(p, lid) for p in roster}
        kid_cut, vet_cut = self.locker_cutoffs().get(lid, (None, None))
        kids = {p.id for p in roster if kid_cut is not None and (self.exact_age(p) or 99) <= kid_cut}
        league_vets = {p.id for p in roster if vet_cut is not None and years[p.id] >= vet_cut and p.id not in kids}
        rel = LK.league_relations(self.league)
        types = LK.types()
        mentees = {p.id for p in roster for q in roster
                   if types.get(rel.get(p.id, {}).get(q.id), {}).get("mentor") and years[q.id] > years[p.id]}
        vets, vet = {}, {}
        for p in roster:
            if p.id in kids or p.id in mentees:
                vs = LK.pick_vets(p, roster, league_vets, rel)
                if vs:
                    vets[p.id] = vs
                    vet[p.id] = vs[0][0]
        ids = {p.id for p in roster}
        links = sorted({(min(a, b), max(a, b), t) for a in ids for b, t in rel.get(a, {}).items() if b in ids})
        grown = {(a, b) for a, b, t in links if LK.sheet_link(self.league, a, b) != t}
        by_id = {p.id: p for p in roster}
        pairs = [(by_id[a], by_id[b]) for a, b, t in links if types[t]["onCourt"] > 0 and not types[t]["mentor"]]
        enemies = {(a, b) for a, b, t in links if types[t]["onCourt"] < 0}
        hang = []                     # friend groups: close in age and passion (plus real friends and family)
        for i, a in enumerate(roster):
            for b in roster[i + 1:]:
                key = (min(a.id, b.id), max(a.id, b.id))
                if key in enemies:
                    continue
                if (abs((self.exact_age(a) or 30) - (self.exact_age(b) or 30)) <= LK.LOCKER["group_age"]
                        and abs(a.s("passion") - b.s("passion")) <= LK.LOCKER["group_passion"]):
                    hang.append((a, b))
        return dict(roster=roster, kids=kids, league_vets=league_vets, vet=vet, vets=vets, years=years,
                    pairs=pairs, hang=hang, groups=LK.hang_groups(roster, pairs + hang), links=links, grown=grown,
                    kid_cut=kid_cut, vet_cut=vet_cut)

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
        """Every team's kids learn from their vets (personality only); teammates bond weekly."""
        if self.league.__dict__.get("grown") is not self.__dict__.get("bond_types"):
            self.league.grown = self.__dict__.setdefault("bond_types", {})
            self.league.grown_ver = self.league.__dict__.get("grown_ver", 0) + 1
        if self.today.toordinal() % 7 == 0:
            self.locker_bonds()
        log = self.locker_log()["gains"]
        teams = {p.team for p in self.league.players if p.team is not None}
        for tid in teams:
            if sim.team_league(tid) is None:
                continue
            room = self.locker_room(tid)
            for kid_id, vs in room["vets"].items():
                kid = next((q for q in room["roster"] if q.id == kid_id), None)
                if kid is None or getattr(kid, "unsigned", False):
                    continue
                for stat, pts in LK.lessons(kid, vs, days=days).items():
                    kid.stats[stat] = kid.s(stat) + pts
                    mine = log.setdefault(str(kid.id), {})
                    mine[stat] = mine.get(stat, 0.0) + pts

    # ----- screen -----
    def draw_dynamics(self, s, mouse, tid):
        room = self.locker_room(tid)
        roster, kids, vet, years = room["roster"], room["kids"], room["vet"], room["years"]
        gains = self.locker_log()["gains"]
        color = team_color(tid)
        group_of = {}
        for i, g in enumerate(room["groups"]):
            for p in g:
                group_of[p.id] = i
        taught, leans = {}, {}            # taught: every kid a vet teaches; leans: kids who lean on him most
        for kid_id, vs in room["vets"].items():
            for v, w in vs:
                taught.setdefault(v.id, []).append(kid_id)
            leans.setdefault(vs[0][0].id, []).append(kid_id)
        by_id = {p.id: p for p in roster}

        # --- the web ---
        card = pygame.Rect(32, 144, 960, H - 144 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, color, (card.x + 24, card.y + 22, 8, 32))
        text(s, sim.TEAM_NAMES[tid] + "  ·  Locker room", card.x + 44, card.y + 18, 28, TEXT, bold=True)
        lx = card.x + 24
        ly = card.bottom - 34
        T = LK.types()
        tcol = lambda t: hex_color(T[t]["color"])
        legend = [("vet -> kid", color, "arrow"), ("friend group", GROUP_COLORS[0], "faint")]
        legend += [(T[t]["name"].lower(), tcol(t), "dash" if T[t]["onCourt"] < 0 else "line")
                   for t in sorted({t for _, _, t in room["links"]}) if not T[t]["mentor"]]
        legend += [("kid", KID_BG, "dot"), ("vet", color, "dot")]
        for lab, col, kind in legend:
            if kind == "arrow":
                pygame.draw.line(s, col, (lx, ly + 11), (lx + 26, ly + 11), 3)
                pygame.draw.polygon(s, col, [(lx + 30, ly + 11), (lx + 22, ly + 6), (lx + 22, ly + 16)])
            elif kind == "line":
                pygame.draw.line(s, col, (lx, ly + 11), (lx + 30, ly + 11), 4)
            elif kind == "dash":
                for d in range(0, 30, 8):
                    pygame.draw.line(s, col, (lx + d, ly + 11), (lx + d + 5, ly + 11), 3)
            elif kind == "faint":
                pygame.draw.line(s, tuple(int(c + (245 - c) * 0.55) for c in col), (lx, ly + 11), (lx + 30, ly + 11), 1)
            else:
                pygame.draw.circle(s, col, (lx + 12, ly + 11), 9)
                pygame.draw.circle(s, LINE if kind == "dot" else col, (lx + 12, ly + 11), 9, 1)
            lx += 40 + text(s, lab, lx + 38, ly, 13, SOFT, h=22) + 12
        text(s, "Bigger circle = more leadership", card.right - 24, ly, 13, SOFT, align="right", h=22)
        five = self.locker_five(tid)
        if five:
            ch = LK.chemistry(five, LK.league_relations(self.league))
            text(s, f"Starting five chemistry  {ch:+.1f}", card.right - 24, card.y + 26, 16,
                 WIN if ch > 0 else LOSS if ch < 0 else SOFT, bold=True, align="right")

        # layout, in rows: vets across the upper middle, the kids who learn from them below, everyone else along the
        # top and bottom (friend groups kept together, youngest to oldest)
        age = lambda p: self.exact_age(p) or 30
        top, bottom = card.y + 92, card.bottom - 96
        left, right = card.x + 70, card.right - 70
        pos = {}

        def row(players, y, x0=left, x1=right):
            n = len(players)
            for k, p in enumerate(players):
                pos[p.id] = (x0 + (x1 - x0) * (k + 0.5) / n, y)
        vet_list = sorted((by_id[v] for v in set(taught) | room["league_vets"]), key=lambda v: -LK.teaching(v))
        order_of = {v.id: k for k, v in enumerate(vet_list)}
        kid_list = sorted((by_id[k] for k in room["vets"]),
                          key=lambda p: (order_of.get(room["vets"][p.id][0][0].id, 99), age(p)))
        h = bottom - top
        mid_w = (right - left) * 0.18
        if vet_list:
            row(vet_list, top + h * 0.34, left + mid_w * min(1.0, 4 / max(1, len(vet_list))), right - mid_w * min(1.0, 4 / max(1, len(vet_list))))
            row(kid_list, top + h * 0.68, left + mid_w * 0.4, right - mid_w * 0.4)
        rest = [p for p in roster if p.id not in pos]
        order = []
        close = room["pairs"]
        for g in sorted(LK.friend_groups(roster, close), key=lambda g: sum(age(p) for p in g) / len(g)):
            order += [p for p in sorted(g, key=age) if p in rest and p not in order]
        order += sorted((p for p in rest if p not in order), key=age)
        if not vet_list:                               # nobody teaching: spread everyone over three rows
            third = (len(order) + 2) // 3
            row(order[:third], top)
            row(order[third:2 * third], top + h * 0.5)
            row(order[2 * third:], bottom)
        else:
            half = (len(order) + 1) // 2
            row(order[:half], top)
            row(order[half:], bottom)

        def radius(p):
            return int(13 + max(0.0, min(1.0, (p.s("leadership") - 50) / 45)) * 13)

        hover = None
        for p in roster:
            x, y = pos[p.id]
            if (mouse[0] - x) ** 2 + (mouse[1] - y) ** 2 <= (radius(p) + 4) ** 2:
                hover = p
        lit = set()
        if hover is not None:
            lit = {hover.id} | set(taught.get(hover.id, []))
            lit |= {v.id for v, _ in room["vets"].get(hover.id, [])}
            lit |= {b.id for a, b in room["pairs"] if a.id == hover.id} | {a.id for a, b in room["pairs"] if b.id == hover.id}
            lit |= {b for a, b, _ in room["links"] if a == hover.id} | {a for a, b, _ in room["links"] if b == hover.id}

        def faded(col, on):
            if on:
                return col
            return tuple(int(c + (245 - c) * 0.75) for c in col)

        for a, b in room["hang"]:
            if group_of.get(a.id, -1) != group_of.get(b.id, -2):
                continue                        # only lines inside a friend group
            on = hover is None or hover.id in (a.id, b.id)
            col = GROUP_COLORS[group_of.get(a.id, 0) % len(GROUP_COLORS)]
            pygame.draw.line(s, faded(tuple(int(c + (245 - c) * 0.5) for c in col), on), pos[a.id], pos[b.id], 1)
        for a, b, t in room["links"]:
            if T[t]["mentor"] and (any(v.id == b for v, _ in room["vets"].get(a, []))
                                   or any(v.id == a for v, _ in room["vets"].get(b, []))):
                continue                     # drawn as the vet arrow
            on = hover is None or hover.id in (a, b)
            col = faded(tcol(t), on)
            (x1, y1), (x2, y2) = pos[a], pos[b]
            if T[t]["onCourt"] < 0:
                d = math.hypot(x2 - x1, y2 - y1) or 1
                for k in range(0, int(d), 12):
                    f0, f1 = k / d, min(1.0, (k + 7) / d)
                    pygame.draw.line(s, col, (x1 + (x2 - x1) * f0, y1 + (y2 - y1) * f0),
                                     (x1 + (x2 - x1) * f1, y1 + (y2 - y1) * f1), 3)
            else:
                pygame.draw.line(s, col, (x1, y1), (x2, y2), 2 + int(T[t]["onCourt"]))
        for kid_id, v, wt in [(k, v, w) for k, vs in room["vets"].items() for v, w in vs]:
            on = hover is None or hover.id in (kid_id, v.id)
            (x1, y1), (x2, y2) = pos[v.id], pos[kid_id]
            d = math.hypot(x2 - x1, y2 - y1) or 1
            ux, uy = (x2 - x1) / d, (y2 - y1) / d
            r1, r2 = radius(v) + 2, radius(by_id[kid_id]) + 4
            sx, sy, ex, ey = x1 + ux * r1, y1 + uy * r1, x2 - ux * r2, y2 - uy * r2
            w = max(1, int(round((1 + 2 * min(1.5, LK.teaching(v, years[v.id]))) * wt)))
            col = faded(color if wt >= 0.75 else tuple(int(c + (245 - c) * 0.45) for c in color), on)
            pygame.draw.line(s, col, (sx, sy), (ex, ey), w)
            px, py = -uy, ux
            pygame.draw.polygon(s, col, [(ex, ey), (ex - ux * 11 + px * 6, ey - uy * 11 + py * 6),
                                         (ex - ux * 11 - px * 6, ey - uy * 11 - py * 6)])
        for p in roster:
            x, y = pos[p.id]
            r = radius(p)
            on = hover is None or p.id in lit
            fill = color if (p.id in taught or p.id in room["league_vets"]) else KID_BG if p.id in kids else CARD
            ring = GROUP_COLORS[group_of[p.id] % len(GROUP_COLORS)] if p.id in group_of else LINE
            pygame.draw.circle(s, faded(fill, on), (int(x), int(y)), r)
            pygame.draw.circle(s, faded(ring, on), (int(x), int(y)), r, 3)
            num = str(p.number or "")
            if num:
                text(s, num, int(x), int(y) - r, 13, faded(WHITE if fill is color else TEXT, on), bold=True,
                     align="center", h=2 * r)
            lw = font(13, True).size(p.last)[0]
            pygame.draw.rect(s, CARD, (int(x) - lw // 2 - 3, int(y) + r + 2, lw + 6, 17), border_radius=4)
            text(s, p.last, int(x), int(y) + r + 2, 13,
                 faded(TEXT, on), bold=True, align="center")
            text(s, f"{int(age(p))} · {self.experience_text(p)}", int(x), int(y) + r + 18, 11, faded(SOFT, on),
                 align="center")
            self.buttons.append((pygame.Rect(x - r, y - r, 2 * r, 2 * r), lambda pl=p: self.open_player(pl)))

        if hover is not None:
            self.locker_tip(s, hover, room, taught, gains, mouse, card)

        # --- the lists ---
        side = pygame.Rect(card.right + 24, 144, W - 32 - card.right - 24, H - 144 - 24)
        pygame.draw.rect(s, CARD, side, border_radius=12)
        x, y = side.x + 24, side.y + 18
        wide = side.width - 48
        text(s, "VETS", x, y, 14, SOFT, bold=True)
        text(s, "passion · leadership · teaching", side.right - 24, y, 12, SOFT, align="right")
        y += 26
        vets = sorted(set(taught) | room["league_vets"], key=lambda vid: -LK.teaching(by_id[vid]))
        if not vets:
            text(s, "Nobody's taking the young guys under his wing.", x, y, 14, SOFT)
            y += 24
        for vid in vets:
            v = by_id[vid]
            n = len(taught.get(vid, []))
            text(s, v.name, x, y, 15, TEXT if n else SOFT, bold=True, h=22)
            text(s, f"{n} kid{'s' if n != 1 else ''}" if n else "no match", x + 210, y, 13, SOFT, h=22)
            text(s, f"{round(v.s('passion'))}  ·  {round(v.s('leadership'))}  ·  {LK.teaching(v):.1f}x", side.right - 24, y, 14,
                 TEXT if n else SOFT, align="right", h=22)
            y += 24
        y += 8
        pygame.draw.line(s, LINE, (side.x, y), (side.right, y))
        y += 14
        text(s, "YOUNG GUYS", x, y, 14, SOFT, bold=True)
        text(s, "picked up this season", side.right - 24, y, 12, SOFT, align="right")
        y += 26
        young = sorted((by_id[k] for k in kids), key=age)
        for p in young:
            if y > side.bottom - 150:
                text(s, f"+{len(young) - young.index(p)} more", x, y, 13, SOFT)
                y += 22
                break
            vs = room["vets"].get(p.id, [])
            text(s, p.name, x, y, 15, TEXT, bold=True, h=22)
            learn = LK.learning(p)
            text(s, f"learns {learn:.1f}x", side.right - 24, y, 13, WIN if learn >= 1 else LOSS if learn < 0.5 else SOFT,
                 bold=True, align="right", h=22)
            got = gains.get(str(p.id), {})
            top = sorted(((k, g) for k, g in got.items() if g >= 0.05), key=lambda kv: -kv[1])[:4]
            line = ("from " + ", ".join(v.last for v, _ in vs[:3]) + (f" +{len(vs) - 3}" if len(vs) > 3 else "")
                    if vs else "no vet") + (
                "  ·  " + "  ".join(f"+{g:.1f} {LK.SHORT[k]}" for k, g in top) if top else "")
            text(s, clip(line, 13, wide), x + 12, y + 20, 13, SOFT)
            y += 46
        y += 8
        pygame.draw.line(s, LINE, (side.x, y), (side.right, y))
        y += 14
        if room["links"]:
            text(s, "RELATIONSHIPS", x, y, 14, SOFT, bold=True)
            text(s, "on court", side.right - 24, y, 12, SOFT, align="right")
            y += 26
            for a, b, t in room["links"]:
                if y > side.bottom - 80:
                    break
                pygame.draw.circle(s, tcol(t), (x + 6, y + 11), 6)
                tag = "  (this save)" if (a, b) in room["grown"] else ""
                text(s, clip(f"{by_id[a].last} & {by_id[b].last}  ·  {T[t]['name']}{tag}", 14, wide - 60), x + 20, y, 14,
                     TEXT, h=22)
                v = T[t]["onCourt"]
                text(s, f"{v:+g}", side.right - 24, y, 14, WIN if v > 0 else LOSS, bold=True, align="right", h=22)
                y += 24
            y += 10
            pygame.draw.line(s, LINE, (side.x, y), (side.right, y))
            y += 14
        text(s, "FRIEND GROUPS", x, y, 14, SOFT, bold=True)
        y += 26
        if not room["groups"]:
            text(s, "Nobody yet.", x, y, 14, SOFT)
        for i, g in enumerate(room["groups"]):
            if y > side.bottom - 26:
                break
            pygame.draw.circle(s, GROUP_COLORS[i % len(GROUP_COLORS)], (x + 6, y + 11), 6)
            names = ", ".join(p.last for p in sorted(g, key=age))
            text(s, clip(names, 14, wide - 22), x + 20, y, 14, TEXT, h=22)
            y += 26

    def locker_five(self, tid):
        """His team's starting five: your plan's starters, else the best five by overall."""
        roster = [p for p in self.league.team(tid) if not getattr(p, "injured", False)]
        return sorted(roster, key=lambda p: -p.overall)[:5]

    def locker_tip(self, s, p, room, taught, gains, mouse, card):
        """Hover card for a player in the web."""
        lines = [(p.name, 16, TEXT, True),
                 (f"{int(self.exact_age(p) or 0)} yrs old  ·  {room['years'][p.id]} in this league", 13, SOFT, False),
                 (f"Leadership {round(p.s('leadership'))}  ·  focus {round(p.s('focus'))}  ·  passion {round(p.s('passion'))}",
                  13, SOFT, False)]
        if p.id in taught:
            lines.append((f"Vet to {len(taught[p.id])}  ·  teaches at {LK.teaching(p, room['years'][p.id]):.1f}x", 13, TEXT, True))
        if p.id in room["vets"]:
            vs = room["vets"][p.id]
            lines.append(("Learns from " + ", ".join(f"{v.last}" + ("" if w >= 0.99 else f" ({w:.0%})") for v, w in vs[:4])
                          + f"  ·  {LK.learning(p):.1f}x", 13, TEXT, True))
            now = LK.lessons(p, vs, days=365)
            if now:
                lines.append(("This year's pace: " + "  ".join(f"+{g:.1f} {LK.SHORT[k]}" for k, g in
                              sorted(now.items(), key=lambda kv: -kv[1])[:4]), 13, SOFT, False))
        elif p.id in room["kids"]:
            lines.append(("No vet to learn from", 13, LOSS, True))
        T = LK.types()
        by_id = {q.id: q for q in room["roster"]}
        for a, b, t in room["links"]:
            if p.id in (a, b):
                q = by_id[b if a == p.id else a]
                grown = " (this save)" if (a, b) in room["grown"] else ""
                lines.append((f"{T[t]['name']}{grown}: {q.name}  ({T[t]['onCourt']:+g} on court)", 13,
                              hex_color(T[t]["color"]), True))
        bonds = self.__dict__.get("bonds") or {}
        today = self.today.toordinal()
        close = []
        for q in room["roster"]:
            if q.id != p.id:
                e = bonds.get(f"{min(p.id, q.id)}-{max(p.id, q.id)}")
                if e:
                    close.append((LK.bond_value(e, today), q))
        close.sort(key=lambda vq: -vq[0])
        if close and close[0][0] >= 5:
            lines.append(("Closest: " + ",  ".join(f"{q.last} {v:.0f}" for v, q in close[:3] if v >= 5)
                          + f"   (friends at {LK.BONDS['friend']:.0f})", 13, SOFT, False))
        got = gains.get(str(p.id), {})
        if got:
            lines.append(("So far: " + "  ".join(f"+{g:.1f} {LK.SHORT[k]}" for k, g in
                          sorted(got.items(), key=lambda kv: -kv[1])[:4] if g >= 0.05), 13, WIN, True))
        w = max(font(sz, b).size(t)[0] for t, sz, _, b in lines) + 28
        h = sum(sz + 8 for _, sz, _, _ in lines) + 16
        bx = min(mouse[0] + 18, card.right - w - 8)
        by = min(mouse[1] + 18, card.bottom - h - 8)
        box = pygame.Rect(bx, by, w, h)
        pygame.draw.rect(s, CARD, box, border_radius=8)
        pygame.draw.rect(s, LINE, box, 1, border_radius=8)
        yy = by + 10
        for t, sz, col, b in lines:
            text(s, t, bx + 14, yy, sz, col, bold=b)
            yy += sz + 8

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
            text(s, q.name, x + 26, y, 15, TEXT, bold=True, h=30)
            text(s, clip(label, 13, w - 300), x + 236, y, 13, SOFT, h=30)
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

        # 2) locker room: vets or kids
        c = cols[1]
        x, y, w = c.x + 20, c.y + 16, c.width - 40
        text(s, "LOCKER ROOM", x, y, 14, SOFT, bold=True)
        y += 28
        if p.team is None or sim.team_league(p.team) is None:
            text(s, "Not on a team.", x, y, 13, SOFT)
        else:
            room = self.locker_room(p.team)
            years = room["years"]
            mine = room["vets"].get(p.id, [])
            kids = [k for k, vs in room["vets"].items() if any(v.id == p.id for v, _ in vs)]
            if mine:
                text(s, f"Learns from  ·  picks things up at {LK.learning(p):.1f}x", x, y, 13, TEXT, bold=True)
                y += 24
                for v, wt in mine:
                    row(x - 8, y, w + 16, v, f"LDR {round(v.s('leadership'))}  ·  {LK.teaching(v, years[v.id]):.1f}x",
                        team_color(p.team), f"{wt:.0%}")
                    y += 32
                got = self.locker_log()["gains"].get(str(p.id), {})
                top = sorted(((k, g) for k, g in got.items() if g >= 0.05), key=lambda kv: -kv[1])
                if top:
                    text(s, "This season: " + "  ".join(f"+{g:.1f} {LK.SHORT[k]}" for k, g in top), x, y + 4, 13, WIN,
                         bold=True)
                    y += 28
                y += 10
            if kids:
                text(s, f"Vet to  ·  teaches at {LK.teaching(p, years[p.id]):.1f}x (leadership {round(p.s('leadership'))})",
                     x, y, 13, TEXT, bold=True)
                y += 24
                for k in kids:
                    if y > c.bottom - 40:
                        break
                    q = next(r for r in room["roster"] if r.id == k)
                    row(x - 8, y, w + 16, q, f"kid  ·  {int(self.exact_age(q) or 0)} yrs old", KID_BG)
                    y += 32
            if not mine and not kids:
                if p.id in room["kids"]:
                    text(s, f"One of the league's kids, but no vet on his team is within "
                            f"{LK.LOCKER['passion_match']:.0f} of his passion ({round(p.s('passion'))}).", x, y, 13, SOFT)
                elif p.id not in room["league_vets"]:
                    text(s, f"Not a vet: vets are the top 25% in years in this league ({room['vet_cut']}+ years; "
                            f"he has {years.get(p.id, 0)}).", x, y, 13, SOFT)
                else:
                    text(s, f"A vet, but no kid on his team is within {LK.LOCKER['passion_match']:.0f} of his passion "
                            f"({round(p.s('passion'))}).", x, y, 13, SOFT)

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
