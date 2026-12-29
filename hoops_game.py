"""The game: pick your team, then the calendar.

Run it from VS Code (or a terminal) in the hoops_sim folder:
  python3 hoops_game.py

Team select: click a team.
Calendar: < and > (or the arrow keys) go through the months, Today jumps back, T does too.
The window fits your screen; drag the edge to resize, F for full screen, Esc to quit.

The Game class is split by area. This file has setup, team pick, the main draw and input handling; the rest:
  game_common.py     imports, calendar and league constants, colors, small helpers (shared by all of these)
  gm_people.py       injuries, team direction and window, player value and fit, jersey numbers, ages
  gm_contracts.py    releases, contracts ending, retirement, Bird rights and cap holds, options, cuts, payroll
  gm_season.py       schedule, game days, rest, development, play-in, playoffs, standings, simming ahead
  gm_draft.py        draft classes, lottery, draft order, pick values, draft night, draft screens
  gm_free_agency.py  free agents screen, contract talks, signing
  gm_trades.py       trade assets, protections and swaps, Stepien rule, trade value, checks, trade screen
  gm_screens.py      calendar, game, coaching, team select, stats, news, player page
  gm_career.py       career stats: the sheet's careerStats plus simmed seasons, the player page's Career view
  gm_awards.py       awards from the awards tab (MVP, All-NBA, ROY...), voted after the regular season
  gm_rights.py       draft rights: signing, stashing or letting go of your picks, AI decisions, "Your picks" tab
  gm_extensions.py   contract extensions: rookie and veteran, AI deals with their signing days, your talks
  gm_rfa.py          restricted free agency: qualifying offers, offer sheets and matching
  gm_coaches.py      the coaching market: expectations, firings, hires, the coach pool, your Coach market screen
  gm_scouting.py     scouting ranges for players who've never played in the NBA (and AI teams misjudging them)
  gm_summer.py       Summer League: rosters, games, scouting from it, stats until opening night
  gm_offers.py       trade offers from AI teams (Trades screen, Offers tab): accept, decline or negotiate
  gm_olympics.py     the Olympics: national rosters (placeholders fill out), groups, knockouts, medals"""

from game_common import *
from gm_people import PeopleMixin
from gm_contracts import ContractsMixin
from gm_season import SeasonMixin
from gm_draft import DraftMixin
from gm_free_agency import FreeAgencyMixin
from gm_trades import TradesMixin
from gm_screens import ScreensMixin
from gm_rights import RightsMixin
from gm_career import CareerMixin
from gm_awards import AwardsMixin
from gm_extensions import ExtensionsMixin
from gm_rfa import RFAMixin
from gm_coaches import CoachesMixin
from gm_owners import OwnersMixin
from gm_staff import StaffMixin
from gm_staffmarket import StaffMarketMixin
from gm_scouting import ScoutingMixin
from gm_summer import SummerMixin
from gm_cup import CupMixin
from gm_allstar import AllStarMixin, register_sides
from gm_offers import OffersMixin
from gm_olympics import OlympicsMixin
from gm_team import TeamMixin
from gm_dynamics import DynamicsMixin
from gm_ladder import LadderMixin
from gm_gleague import LeaguesMixin, OtherSeasonsMixin, OtherStandingsMixin, DevSplitMixin
from gm_assign import AssignMixin
from gm_tenday import TenDayMixin
from gm_save import SaveMixin
from gm_mock import MockMixin
from gm_recruits import RecruitsMixin
from gm_portal import PortalMixin
from gm_conferences import ConferenceMixin
from gm_faces import FaceEditorMixin
from gm_jerseys import JerseysMixin
from gm_phone import PhoneMixin

RULE_MODULES.append(sys.modules[__name__])


# screens that only make sense when you run a club (hidden in a national team save)
CLUB_SCREENS = {"contracts", "freeagents", "portal", "trades", "draft", "draftroom", "negotiate", "summer",
                "coachmarket", "offersheet", "owner", "staff", "stafftalk"}


class Game(PeopleMixin, ContractsMixin, SeasonMixin, DraftMixin, FreeAgencyMixin, TradesMixin, ScreensMixin, RightsMixin, CareerMixin, AwardsMixin, ExtensionsMixin, RFAMixin, CoachesMixin, OwnersMixin, StaffMixin, StaffMarketMixin, ScoutingMixin, SummerMixin, CupMixin, AllStarMixin, OffersMixin, OlympicsMixin, TeamMixin, DynamicsMixin, LadderMixin, LeaguesMixin, OtherSeasonsMixin, OtherStandingsMixin, DevSplitMixin, AssignMixin, TenDayMixin, SaveMixin, MockMixin, RecruitsMixin, PortalMixin, ConferenceMixin, FaceEditorMixin, JerseysMixin, PhoneMixin):
    def __init__(self):
        here = os.path.dirname(os.path.abspath(__file__))
        self.league = sim.League(os.path.join(here, "data", "players.csv"),
                                 os.path.join(here, "data", "statImpact.csv"))
        DR.refresh_positions(self.league)     # positions come from ratings (draft.py), again every Jan 1
        self.pos_year = SAVE_START.year
        # The top league's teams (leagues tab: leagueType "top"): the cap, trades, free agency, the draft and the
        # awards run on these.
        # Other leagues' clubs (the G League...) are in self.clubs, by league.
        self.teams = sorted({p.team for p in self.league.players if p.team in sim.TEAM_NAMES
                             and sim.team_league(p.team) in (sim.top_league(), None)})
        self.setup_clubs()
        self.screen = "select"      # select -> calendar
        self.team = None
        self.national = None     # national team job (International): the nation tid, and team stays None
        self.today = SAVE_START   # the game's current day
        self.save_start = SAVE_START
        self.month = (self.today.year, self.today.month)
        self.buttons = []
        self.schedule = []   # games: dict(date, home, away, score=None or (home pts, away pts), result=sim game)
        self.directions = {}     # team id -> "contending" / "buying" / "nodirection" / "selling" / "rebuilding"
        self.direction_log = []  # (day, team id, old, new, why)
        self.past_seasons = []   # finished seasons: dict(season, schedule, playoffs, seeds), oldest first
        self.open = None     # the game you clicked on (game screen)
        self.plan = None     # your coaching plan: starters, bench order, offense, defense
        self.picked = None   # coaching screen: first player clicked for a swap
        self.stats_team = None   # stats screen: which team's averages
        self.contracts_team = None   # contracts screen: which team's payroll
        self.waived = {}             # team id -> [(name, {season index: salary still owed})]  (dead money)
        self.rights_deal, self.rights_reply, self.rights_confirm = {}, None, None   # Your picks tab (gm_rights)
        self.confirm_release = None  # contracts screen: player id waiting for a second click to release
        self.confirm_decline = None  # contracts screen: player id waiting for a second click to decline his team option
        self.confirm_renounce = None # contracts screen: player id waiting for a second click to renounce his Bird rights
        self.mle_used = set()        # AI teams that used their mid-level this league year
        self.transactions = []       # (day, text): signings around the league
        self.retired = []            # retired players, slim records (see retire)
        self.notice = None           # (text, day) shown on the calendar
        self.sim_target = None       # calendar: day you picked to sim to
        self.playoffs = None         # dict(rounds=[[series, ...], ...], champion=None) once the regular season ends
        self.play_in = None          # {conf: dict(seeds=[7, 8, 9, 10], games=..., seed7, seed8)} after the regular season
        self.playoff_seed = {}       # team id -> its seed in its conference, for every playoff team
        self.talks = {}              # player id -> negotiation with his agent
        self.cooldown = {}           # player id -> day his agent will talk again (after walking away)
        self.used_mle = False        # your mid-level exception this season
        self.deal = None             # negotiation screen: dict(pid, kind, salary, years, option)
        self.picks = []              # draft picks (rows from the picks tab)
        self.trade = None            # trade screen: dict(partner, mine, theirs, reply)
        self.acquired = {}           # player id -> day he was traded for (can't be combined with other salary for 2 months)
        self.prev_roster = set()     # your roster yesterday (for the new-league-year notice)
        self.dev = None          # player development (rolled when you pick a team)
        self.player = None       # player page
        self.back_from_player = None
        self.box = None      # box score view of a played game
        self.out = {}        # injured player id -> the day he's back (None = out indefinitely)
        self.fill_club_rosters()     # clubs outside the NBA with nobody on them (G League) get generated rosters

    # ----- actions -----
    def pick_team(self, tid):
        """Start the save as the head coach of tid: an NBA team, or a national team (International: the NBA runs
        itself and you coach your country in the Olympics; its roster is picked for you)."""
        from gm_olympics import is_nation
        self.national = tid if is_nation(tid) else None
        self.team = None if self.national is not None else tid
        self.assign_numbers()
        self.screen = "calendar"
        self.today = SAVE_START
        self.month = (self.today.year, self.today.month)
        self.make_schedule()
        self.plan = self.default_plan() if self.team is not None else None
        self.sim_before_start()      # games before the start date without a real box score
        self.picked = None
        self.dev = Development(self.league.players)
        self.load_injuries()
        self.load_dead_money()
        self.load_sheet_news()
        self.start_directions()
        here = os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(here, "data", "picks.csv")
        self.picks = list(_csv.DictReader(open(path, newline="", encoding="utf-8"))) if os.path.exists(path) else []
        path = os.path.join(here, "data", "pickRules.csv")      # pick pools ("more favorable of"), see draft.py
        self.pick_rules = list(_csv.DictReader(open(path, newline="", encoding="utf-8"))) if os.path.exists(path) else []
        self.open_pick_years()
        self.trade = None
        self.draft_classes = {}
        # the real 2026 lottery's top 5 (for the repeat limits): Washington, Utah, Memphis, Chicago, Clippers
        by_abbr = {abbr(t): t for t in self.teams}
        self.lottery_history = {2026: [by_abbr[a] for a in ("WAS", "UTA", "MEM", "CHI", "LAC") if a in by_abbr]}
        self.lotteries = {}      # draft year -> dict(order=[...], before=[lottery teams by record], day)
        self.draft_results = {}  # draft year -> [dict(pick, round, owner, orig, player)]
        self.draft_live = None   # draft night in progress
        self.ensure_draft_class()
        self.seed_mocks()        # outlets with a startMock have it out from day one (the big board follows the mocks)
        self.recruit_day(force=True)   # this year's top 100 high school recruits (gm_recruits)
        self.seed_scouting()     # your scouts have already been watching some guys (prospects, or recruits)
        self.start_owner_goals()     # ownership hands you this season's goals now
        self.owner_welcome_text()    # ownership texts you (gm_phone)

    def load_sheet_news(self):
        """Real transactions from the news tab (date, text, kind) up to the start date go in the feed first."""
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "news.csv")
        rows = list(_csv.DictReader(open(path, newline="", encoding="utf-8"))) if os.path.exists(path) else []
        news = []
        for r in rows:
            try:
                day = datetime.date.fromisoformat((r.get("date") or "").strip())
            except ValueError:
                continue
            if day <= self.today and (r.get("text") or "").strip():
                kind = (r.get("kind") or "").strip()
                news.append((day, r["text"].strip()) + ((kind,) if kind else ()))
        self.transactions = sorted(news + self.transactions, key=lambda t: t[0])

    def team_name(self, tid):
        return sim.TEAM_NAMES[tid]

    def abbr(self, tid):
        return abbr(tid)

    # ----- injuries -----
    def player_by_id(self, pid):
        idx = self.__dict__.get("_pid_index")
        n = (len(self.league.players), sim.Player.roster_version)
        p = idx.get(pid) if idx is not None and self.__dict__.get("_pid_n") == n else None
        if p is None or p.id != pid:
            idx = {q.id: q for fill in (self.__dict__.get("fill") or {}).values() for q in fill}   # G League placeholders
            idx.update((q.id, q) for q in self.league.players)
            self._pid_index, self._pid_n = idx, n
            p = idx.get(pid)
            if p is None:
                raise KeyError(pid)
        return p

    # ----- drawing helpers -----
    def button(self, s, mouse, rect, label, callback, bg=BUTTON, hover=BUTTON_HOVER, fg=WHITE, size=18, radius=6):
        rect = pygame.Rect(rect)
        pygame.draw.rect(s, hover if rect.collidepoint(mouse) else bg, rect, border_radius=radius)
        text(s, label, rect.centerx, rect.y, size, fg, bold=True, align="center", h=rect.height)
        self.buttons.append((rect, callback))

    def draw(self, s, mouse):
        self.buttons = []
        self.overlays = []      # drawn last, on top of everything (open dropdowns)
        self._real_mouse = mouse
        box = getattr(self, "_dd_box", None)
        if getattr(self, "dropdown", None) and box and box.collidepoint(mouse):
            mouse = (-1, -1)    # the open list covers what's under it: no hover highlights underneath
        self._dd_box = None
        if self.__dict__.get("national") is not None and self.screen in CLUB_SCREENS:
            self.screen = "calendar"       # national team job: no club screens
        if self.screen == "select":
            self.draw_select(s, mouse)
        elif self.screen == "team" and self.__dict__.get("national") is not None:
            self.draw_national(s, mouse)
        elif self.screen == "game":
            self.draw_game(s, mouse)
        elif self.screen == "coaching":
            self.draw_coaching(s, mouse)
        elif self.screen == "stats":
            self.draw_stats(s, mouse)
        elif self.screen == "team":
            self.draw_team(s, mouse)
        elif self.screen == "player":
            self.draw_player(s, mouse)
        elif self.screen == "contracts":
            self.draw_contracts(s, mouse)
        elif self.screen == "freeagents":
            self.draw_free_agents(s, mouse)
        elif self.screen == "portal":
            self.draw_portal(s, mouse)
        elif self.screen == "news":
            self.draw_news(s, mouse)
        elif self.screen == "draft":
            self.draw_draft(s, mouse)
        elif self.screen == "draftday":
            self.draw_draft_day(s, mouse)
        elif self.screen == "draftroom":
            self.draw_draft_room(s, mouse)
        elif self.screen == "negotiate":
            self.draw_negotiate(s, mouse)
        elif self.screen == "trades":
            self.draw_trades(s, mouse)
        elif self.screen == "standings":
            self.draw_standings(s, mouse)
        elif self.screen == "olympics":
            self.draw_olympics(s, mouse)
        elif self.screen == "summer":
            self.draw_summer(s, mouse)
        elif self.screen == "coachmarket":
            self.draw_coach_market(s, mouse)
        elif self.screen == "owner":
            self.draw_owner(s, mouse)
        elif self.screen == "staff":
            self.draw_staff(s, mouse)
        elif self.screen == "scouting":
            self.draw_scouting(s, mouse)
        elif self.screen == "recruitoffer":
            self.draw_recruit_offer(s, mouse)
        elif self.screen == "stafftalk":
            self.draw_staff_talk(s, mouse)
        elif self.screen == "staffprofile":
            self.draw_staff_profile(s, mouse)
        elif self.screen == "natstaff":
            self.draw_national_staff(s, mouse)
        elif self.screen == "callup":
            self.draw_callup(s, mouse)
        elif self.screen == "offersheet":
            self.draw_offer_sheet(s, mouse)
        else:
            self.draw_calendar(s, mouse)
        self._overlay_start = len(self.buttons)
        for draw_overlay in self.overlays:
            draw_overlay()
        self.draw_phone(s, mouse)        # the phone, on top of everything (gm_phone)

    # ----- input -----
    def handle(self, event, pos):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            # an open dropdown list sits on top of the buttons under it, so its buttons go first; any click closes it
            self._dd_was, self.dropdown = getattr(self, "dropdown", None), None
            start = getattr(self, "_overlay_start", len(self.buttons))
            for rect, callback in self.buttons[start:][::-1] + self.buttons[:start]:
                if rect.collidepoint(pos):
                    callback()
                    return
        elif event.type == pygame.KEYDOWN and self.screen == "calendar":
            if event.key == pygame.K_LEFT:
                self.change_month(-1)
            elif event.key == pygame.K_RIGHT:
                self.change_month(1)
            elif event.key == pygame.K_t:
                self.go_today()
            elif event.key in (pygame.K_SPACE, pygame.K_RETURN):
                self.continue_day()
        elif event.type == pygame.MOUSEWHEEL and self.screen == "scouting":
            if self.__dict__.get("scout_view") == "recruits":
                self.scroll_recruits(-3 * event.y)
            else:
                self.scroll_scouting(-3 * event.y)
        elif event.type == pygame.MOUSEWHEEL and self.screen == "portal":
            self.scroll_portal(-3 * event.y)
        elif event.type == pygame.MOUSEWHEEL and self.screen == "freeagents":
            self.scroll_free_agents(-3 * event.y)
        elif event.type == pygame.KEYDOWN and self.screen == "freeagents":
            step = {pygame.K_DOWN: 1, pygame.K_UP: -1, pygame.K_PAGEDOWN: getattr(self, "fa_rows", 10),
                    pygame.K_PAGEUP: -getattr(self, "fa_rows", 10)}.get(event.key, 0)
            self.scroll_free_agents(step)
        elif event.type == pygame.KEYDOWN and self.screen == "draftroom" and event.key in (pygame.K_SPACE, pygame.K_RETURN):
            self.next_pick()
        elif event.type == pygame.MOUSEWHEEL and self.screen == "draftroom":
            self.dr_room_scroll = max(0, getattr(self, "dr_room_scroll", 0) - 3 * event.y)
        elif event.type == pygame.MOUSEWHEEL and self.screen == "draft":
            self.scroll_draft(-3 * event.y)
        elif event.type == pygame.KEYDOWN and self.screen == "draft":
            step = {pygame.K_DOWN: 1, pygame.K_UP: -1, pygame.K_PAGEDOWN: getattr(self, "dr_rows", 10),
                    pygame.K_PAGEUP: -getattr(self, "dr_rows", 10)}.get(event.key, 0)
            self.scroll_draft(step)
        elif event.type == pygame.MOUSEWHEEL and self.screen == "staff":
            self.scroll_staff(-event.y)
        elif event.type == pygame.MOUSEWHEEL and self.screen == "callup":
            self.scroll_callup(-3 * event.y)
        elif event.type == pygame.MOUSEWHEEL and self.screen == "news":
            self.scroll_news(-3 * event.y)
        elif event.type == pygame.KEYDOWN and self.screen == "news":
            step = {pygame.K_DOWN: 1, pygame.K_UP: -1, pygame.K_PAGEDOWN: getattr(self, "news_rows", 10),
                    pygame.K_PAGEUP: -getattr(self, "news_rows", 10)}.get(event.key, 0)
            self.scroll_news(step)
        elif event.type == pygame.MOUSEWHEEL and self.screen == "standings":
            self.scroll_standings(-event.y)
        elif event.type == pygame.KEYDOWN and self.screen == "standings":
            step = {pygame.K_DOWN: 1, pygame.K_UP: -1, pygame.K_PAGEDOWN: getattr(self, "st_rows", 10),
                    pygame.K_PAGEUP: -getattr(self, "st_rows", 10)}.get(event.key, 0)
            self.scroll_standings(step)
        elif event.type == pygame.MOUSEWHEEL and self.screen == "calendar":
            self.change_month(-1 if event.y > 0 else 1)
        elif self.screen == "game" and self.box:
            # scrolling the box score (mouse wheel, arrow keys, page up/down); space is not "sim again" here
            if event.type == pygame.MOUSEWHEEL or (event.type == pygame.KEYDOWN and event.key != pygame.K_SPACE):
                self.box.handle(event, pos)
        if self.screen == "game" and event.type == pygame.KEYDOWN and event.key == pygame.K_BACKSPACE:
            self.back_to_calendar()


def main():
    pygame.init()
    try:
        desk_w, desk_h = pygame.display.get_desktop_sizes()[0]
    except (AttributeError, IndexError):
        info = pygame.display.Info()
        desk_w, desk_h = info.current_w, info.current_h
    start_scale = min(desk_w * 0.9 / W, desk_h * 0.9 / H)
    window = pygame.display.set_mode((int(W * start_scale), int(H * start_scale)), pygame.RESIZABLE)
    pygame.display.set_caption("Hoops Sim")
    canvas = pygame.Surface((W, H))
    clock = pygame.time.Clock()
    game = Game()
    fullscreen = False
    running = True
    while running:
        area, scale = fit(window.get_size())
        for event in pygame.event.get():
            if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                running = False
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_f:
                fullscreen = not fullscreen
                if fullscreen:
                    window = pygame.display.set_mode((desk_w, desk_h), pygame.FULLSCREEN)
                else:
                    window = pygame.display.set_mode((int(W * start_scale), int(H * start_scale)), pygame.RESIZABLE)
            elif event.type == pygame.VIDEORESIZE and not fullscreen:
                window = pygame.display.set_mode(event.size, pygame.RESIZABLE)
            else:
                game.handle(event, to_canvas(pygame.mouse.get_pos(), area, scale))
        game.draw(canvas, to_canvas(pygame.mouse.get_pos(), area, scale))
        window.fill((0, 0, 0))
        window.blit(pygame.transform.smoothscale(canvas, area.size), area.topleft)
        pygame.display.flip()
        clock.tick(FPS)
    pygame.quit()
    sys.exit()


if __name__ == "__main__":
    main()
