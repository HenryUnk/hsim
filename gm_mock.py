"""Mock drafts: media outlets (media tab) and their writers (writers tab) put out mock drafts through the year.

Each outlet's mock is player value (overall and age) with a little randomness (less for a better outlet,
mockQuality), plus what each team needs, pick by pick in the draft order: the projected one until the lottery, then the real one.

Part of the Game class (hoops_game.py), split out by area. Methods are used through Game."""

from game_common import *

# Everything else (who, when, how often, how good) is on the media tab.
MOCK = dict(
    noise=1.5,          # how far off a mock can be (sd of player value) at mockQuality 0; at 100, none
    keep=40,            # mocks kept per outlet (the latest ones: a whole draft cycle)
)


def _rows(name):
    import league_rules as LR
    return LR._rows(os.path.join(LR.HERE, "data", name))


def _date(text, year):
    try:
        d = datetime.datetime.strptime(text.strip(), "%b %d")
        return datetime.date(year, d.month, d.day)
    except (ValueError, AttributeError):
        return None


def _quality(v):
    """mockQuality 0-100 (blank = 50) as 0-1."""
    try:
        return max(0.0, float(v)) / 100
    except (TypeError, ValueError):
        return 0.5


def outlets():
    """[{id, name, writer, dates, rounds}] for outlets with mockDraft = yes. mockDates: when they put one out, a list
    of dates and events (see MockMixin.mock_days)."""
    writers = {r.get("writerID", "").strip(): r.get("name", "").strip() for r in _rows("writers.csv")}
    out = []
    for r in _rows("media.csv"):
        if (r.get("mockDraft") or "").strip().lower() not in ("yes", "y", "true", "1"):
            continue
        try:
            rounds = max(1, int(float(r.get("mockRounds") or 1)))
        except ValueError:
            rounds = 1
        dates = [x.strip().lower() for x in (r.get("mockDates") or "draft; lottery; draft day").split(";") if x.strip()]
        out.append(dict(id=r.get("mediaID", "").strip(), name=r.get("name", "").strip(), dates=dates,
                        writer=writers.get((r.get("mockWriter") or "").strip(), ""), rounds=rounds,
                        quality=_quality(r.get("mockQuality")), start=parse_start(r.get("startMock"))))
    return out


def name_key(name):
    """A name for matching: no accents, dots, apostrophes or Jr/Sr/II/III, lower case."""
    import unicodedata
    n = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    n = n.replace(".", "").replace("'", "").replace("-", " ")
    words = [w for w in n.split() if w not in ("jr", "sr", "ii", "iii", "iv")]
    return " ".join(words)


def parse_start(text):
    """startMock (media tab): "1 Tyran Stokes, 2 Bruce Branch III, 4 ..." as {pick: name}. A number with no name,
    or a skipped number, is an empty slot."""
    out = {}
    for part in (text or "").split(","):
        bits = part.strip().split(None, 1)
        if len(bits) == 2 and bits[0].isdigit():
            out[int(bits[0])] = bits[1].strip()
    return out


class MockMixin:
    def mock_days(self, o, year):
        """The days outlet o puts out a mock for the `year` draft, from its mockDates:
        draft = the day after the year before's draft (way-too-early), "Oct 15" = a date (Jul-Dec: the fall before,
        Jan-Jun: draft year), entry = the day after the early-entry deadline, lottery = the day after the lottery,
        withdraw = the withdrawal deadline (10 days before the draft), draft day = draft morning (the final one),
        every 14 = every 14 days from the day after the year before's draft."""
        draft, prev = DR.draft_day(year), DR.draft_day(year - 1)
        days = set()
        for t in o["dates"]:
            if t.startswith("every"):
                try:
                    step = max(1, int(t.split()[1]))
                except (IndexError, ValueError):
                    continue
                d = prev + datetime.timedelta(days=1)
                while d <= draft:
                    days.add(d)
                    d += datetime.timedelta(days=step)
                continue
            if t == "draft":
                d = prev + datetime.timedelta(days=1)
            elif t in ("draft day", "final"):
                d = draft
            elif t == "entry":
                d = DR.entry_day(year) + datetime.timedelta(days=1)
            elif t == "lottery":
                d = DR.lottery_day(year) + datetime.timedelta(days=1)
            elif t in ("withdraw", "withdrawal"):
                d = draft - datetime.timedelta(days=10)
            else:
                d = _date(t.title(), year - 1)
                if d is not None and d <= prev:
                    d = _date(t.title(), year)
            if d is not None and prev < d <= draft:
                days.add(d)
        return days

    def seed_mocks(self):
        """A new save: outlets with a startMock (media tab) have it out on the first day. The rest wait for their
        next date (mockDates)."""
        year = self.draft_year()
        if self.today >= DR.draft_day(year):
            return
        mocks = self.__dict__.setdefault("mocks", {})
        new = False
        for o in outlets():
            if o.get("start") and not any(m["year"] == year for m in mocks.get(o["id"], [])):
                self.publish_mock(o, year, news=False, start=True)
                new = True
        if new:
            self.mock_board_ranks(year)

    def mock_day(self):
        """Daily: outlets whose day it is put out a mock."""
        year = self.draft_year()
        mocks = self.__dict__.setdefault("mocks", {})
        for o in outlets():
            mine = [m for m in mocks.get(o["id"], []) if m["year"] == year]
            days = self.mock_days(o, year)
            due = self.today in days
            if due and not any(m["date"] == self.today.isoformat() for m in mine):
                self.publish_mock(o, year)
                fresh = True
        if locals().get("fresh"):
            self.mock_board_ranks(year)

    def mock_board(self, prospects, o, seed):
        """{player id: score} outlet o's read: player value (overall and age, value.player_value) straight up, plus a
        little randomness, less the better the outlet (mockQuality)."""
        sd = MOCK["noise"] * max(0.0, 1 - o.get("quality", 0.5))
        return {p.id: V.player_value(p, p.age_at_draft) + random.Random(f"{seed}|{p.id}").gauss(0, sd) for p in prospects}

    def publish_mock(self, o, year, news=True, start=False):
        """Outlet o's mock today: slot by slot in the (projected) draft order, the best on its board for that team
        (its read of each player, plus how well he fills the team's needs: value.fit x the draft's need weight).
        start: a new save's first mock, which is the outlet's startMock (media tab) if it has one."""
        self.ensure_draft_class()
        order = [r for r in self.draft_order(year) if r["round"] <= o["rounds"]]
        days_left = (DR.draft_day(year) - self.today).days
        left = list(self.draft_classes[year])
        read = self.mock_board(left, o, f"{o['id']}|{self.today.isoformat()}")
        league = self.league_skills()
        fixed = {}                     # pick -> player, from startMock
        if start and o.get("start"):
            by = {}
            for q in left:
                by.setdefault(name_key(q.name), q)
            for pk, name in sorted(o["start"].items()):
                q = by.get(name_key(name))
                if q is None:
                    print(f"startMock ({o['name']}): no {year} prospect called {name} (#{pk}), skipped")
                elif q not in fixed.values():
                    fixed[pk] = q
        picks = []
        for r in order:
            if not left:
                break
            tid = r["owner"] if r["owner"] in sim.TEAM_NAMES else r["orig"]
            if r["pick"] in fixed:
                p = fixed[r["pick"]]
                left.remove(p)
                picks.append([r["pick"], tid, p.id])
                continue
            if fixed:                  # a startMock slot with nobody listed (or not in the game) stays empty
                picks.append([r["pick"], tid, None])
                continue
            profile = self.team_profile(tid)

            def need(p):
                try:
                    return V.fit(p, profile, league)
                except Exception:
                    return 0.0
            p = max(left, key=lambda q: read[q.id] + DR.PICKING["need"] * need(q))
            left.remove(p)
            picks.append([r["pick"], tid, p.id])
        mocks = self.__dict__.setdefault("mocks", {})
        mine = mocks.setdefault(o["id"], [])
        n = max([m["n"] for m in mine if m["year"] == year], default=0) + 1
        mine.append(dict(year=year, date=self.today.isoformat(), n=n, picks=picks))
        del mine[:-MOCK["keep"]]
        if picks and news:
            top = self.mock_player(picks[0][2])
            staff = not o["writer"] or "staff" in o["writer"].lower()
            who = o["name"] if staff else f"{o['writer']} ({o['name']})"
            final = " (final)" if days_left <= 0 else ""
            self.transactions.append((self.today, f"{who}: {year} mock draft {n}.0{final}, "
                                      f"{top.name if top else '?'} goes #1 to {abbr(picks[0][1])}", "draft"))

    def latest_mocks(self, year):
        """Each outlet's newest mock for the `year` draft."""
        out = []
        for ms in self.__dict__.get("mocks", {}).values():
            mine = [m for m in ms if m["year"] == year]
            if mine:
                out.append(mine[-1])
        return out

    def mock_board_ranks(self, year):
        """The big board is the consensus of the mocks: each player's average pick across every outlet's latest mock
        (left out of one = the pick after its last), his range (best to worst), and the band from the average.
        Players in no mock come after, by the scouts' grades. No mocks out yet: the scouts' board (DR.rank_class)."""
        cls = self.draft_classes.get(year)
        if not cls:
            return
        DR.rank_class(cls)
        mocks = self.latest_mocks(year)
        for p in cls:
            p.mock_avg = None
        if not mocks:
            return
        spots = {}
        for m in mocks:
            for pk, _, pid in m["picks"]:
                if pid is None:
                    continue
                spots.setdefault(pid, {})[id(m)] = pk
        inn = [p for p in cls if p.id in spots]
        for p in inn:
            got = [spots[p.id].get(id(m), len(m["picks"]) + 1) for m in mocks]
            p.mock_avg = sum(got) / len(got)
            missed = any(id(m) not in spots[p.id] for m in mocks)
            p.band_range = (min(got), 61 if missed else max(got))
            p.band = next((lbl for lbl, last in DR.BANDS if math.ceil(p.mock_avg - 1e-9) <= last), DR.BANDS[-1][0])
        inn.sort(key=lambda p: (p.mock_avg, -p.scout))
        out = [p for p in cls if p.id not in spots]
        out.sort(key=lambda p: -p.scout)
        for i, p in enumerate(inn + out):
            p.rank = i + 1
        for p in out:          # past everyone the mocks have: at best right after them
            lo, hi = p.band_range
            p.band_range = (max(lo, len(inn) + 1), max(hi, len(inn) + 1))
            p.band = next((lbl for lbl, last in DR.BANDS if p.band_range[1] <= last), DR.BANDS[-1][0])

    def mock_player(self, pid):
        cache = getattr(self, "_mock_ids", None)
        if cache is None or cache[0] != len(self.league.players):
            ids = {p.id: p for p in self.league.players}
            for cl in self.draft_classes.values():
                for p in cl:
                    ids.setdefault(p.id, p)
            cache = self._mock_ids = (len(self.league.players), ids)
        p = cache[1].get(pid)
        if p is None:
            for cl in self.draft_classes.values():
                for q in cl:
                    if q.id == pid:
                        return q
        return p

    # ----- the Mock drafts tab on the Draft screen -----
    def draw_mocks(self, s, mouse):
        year = self.draft_year()
        card = pygame.Rect(32, 84, 930, H - 84 - 24)
        pygame.draw.rect(s, CARD, card, border_radius=12)
        pygame.draw.rect(s, team_color(self.team), (card.x + 24, card.y + 22, 8, 32))
        text(s, f"{year} mock drafts", card.x + 44, card.y + 18, 28, TEXT, bold=True)
        self.draft_tabs(s, mouse, card)
        outs = outlets()
        mocks = self.__dict__.get("mocks", {})
        if not outs:
            text(s, "No outlets put out mock drafts (media tab: mockDraft).", card.x + 44, card.y + 70, 16, SOFT)
            return
        ids = [o["id"] for o in outs]
        cur = getattr(self, "mk_outlet", None)
        if cur not in ids:
            cur = self.mk_outlet = ids[0]
        o = outs[ids.index(cur)]
        mine = [m for m in mocks.get(cur, []) if m["year"] == year]
        ver = getattr(self, "mk_version", None)
        if ver is None or ver > len(mine) or ver < 1:
            ver = len(mine)
        m = mine[ver - 1] if mine else None
        prev = mine[ver - 2] if ver >= 2 else None
        who = f"{o['name']}  ·  {o['writer']}" if o["writer"] else o["name"]
        if m:
            d = datetime.date.fromisoformat(m["date"])
            sub = f"{who}  ·  mock {m['n']}.0, {d.strftime('%b')} {d.day}, {d.year}"
        else:
            nxt = min((d for d in self.mock_days(o, year) if d >= self.today), default=None)
            sub = f"{who}  ·  first mock " + (f"{nxt.strftime('%b')} {nxt.day}" if nxt else "soon")
        text(s, sub, card.x + 44, card.y + 56, 15, SOFT)
        # pickers: outlet, version
        # pickers on their own row under the title (the tabs and the league picker sit up top)
        self.choice_dropdown(s, mouse, (card.x + 44, card.y + 86, 180, 32), cur, [(o2["id"], o2["name"]) for o2 in outs],
                             lambda k: (setattr(self, "mk_outlet", k), setattr(self, "mk_version", None)), "mk_outlet")
        if len(mine) > 1:
            opts = [(i + 1, f"Mock {mm['n']}.0") for i, mm in enumerate(mine)][::-1]
            self.choice_dropdown(s, mouse, (card.x + 234, card.y + 86, 140, 32), ver, opts,
                                 lambda k: setattr(self, "mk_version", k), "mk_version")
        if not m:
            return
        before = {pid: pk for pk, _, pid in prev["picks"]} if prev else {}
        y = card.y + 130
        pygame.draw.rect(s, HEADER_BG, (card.x, y, card.width, 30))
        cols = (("PICK", 24), ("TEAM", 80), ("PLAYER", 170), ("POS", 520), ("SCHOOL", 640), ("MOVE", card.width - 30))
        for label, x in cols:
            text(s, label, card.x + x, y, 13, TEXT, bold=True, h=30, align="right" if label == "MOVE" else "left")
        y += 30
        row_h = 26
        rows = m["picks"]
        self.mk_rows = max(1, (card.bottom - 8 - y) // row_h)
        self.mk_scroll = max(0, min(getattr(self, "mk_scroll", 0), len(rows) - self.mk_rows))
        pick = getattr(self, "dr_pick", None)
        for pk, tid, pid in rows[self.mk_scroll:self.mk_scroll + self.mk_rows]:
            p = self.mock_player(pid)
            row = pygame.Rect(card.x + 12, y, card.width - 28, row_h)
            if p is not None and p is pick:
                pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
            elif row.collidepoint(mouse):
                pygame.draw.rect(s, HOVER_BG, row, border_radius=4)
            if p is not None:
                self.buttons.append((row, lambda pl=p: setattr(self, "dr_pick", pl)))
            if tid == self.team:
                pygame.draw.rect(s, team_color(self.team), (row.x, row.y + 4, 4, row_h - 8))
            pygame.draw.line(s, LINE, (card.x, y + row_h - 1), (card.right, y + row_h - 1))
            text(s, pk, card.x + 24, y, 15, SOFT, h=row_h)
            pygame.draw.rect(s, team_color(tid), (card.x + 80, y + 6, 6, row_h - 12))
            text(s, abbr(tid), card.x + 94, y, 15, TEXT, bold=tid == self.team, h=row_h)
            text(s, clip(p.name if p else ("" if pid is None else "?"), 16, 340, True), card.x + 170, y, 16, TEXT, bold=True, h=row_h)
            if p is not None:
                text(s, clip(DR.positions(p), 14, 110), card.x + 520, y, 14, TEXT, h=row_h)
                school = (getattr(p, "college", None) or {}).get("school") or p.info.get("nationality", "")
                text(s, clip(school, 14, card.width - 30 - 640 - 70), card.x + 640, y, 14, SOFT, h=row_h)
            if prev:
                was = before.get(pid)
                if was is None:
                    label, col = "NEW", ACCENT
                elif was == pk:
                    label, col = "-", SOFT
                else:
                    label, col = (f"+{was - pk}", WIN) if was > pk else (f"{was - pk}", LOSS)
                text(s, label, card.right - 30, y, 14, col, bold=label != "-", align="right", h=row_h)
            y += row_h
        if pick is not None and pick in self.draft_classes.get(year, []):
            self.draw_prospect(s, pick, pygame.Rect(card.right + 20, 84, W - 32 - card.right - 20, H - 84 - 24))
