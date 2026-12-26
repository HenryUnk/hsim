"""Save and load: the whole league, written as the same tabs as the Google Sheet.

A save is a folder (saves/<team>_<date>/) holding every tab as a CSV, in the sheet's layout, so it can be pasted
into the sheet, read by a person, or loaded back into the game:

  players.csv     every player the game knows: the league (pool = league) and everyone else it's holding on to
                  (draft prospects, Olympic placeholders: pool = extra). Ratings, contracts, team, injury are the
                  normal columns; anything else the game tracks on a player goes in the state column.
  staff.csv       every coach (teams and the coaching pool), coachKey to tell them apart, extras in state.
  picks.csv       who owns every pick now.
  schedule.csv    every game the save remembers: date, teams, score, what kind of game (info) and the box score
                  (box, one cell per game like careerStats). Older seasons keep scores only.
  news.csv        the news feed (transactions): date, text, kind.
  gameState.csv   one row per system (key, value): the calendar, your team and coaching plan, standings history,
                  contract and extension timers, the coaching market, development, Summer League, Olympics...
                  Values are JSON. A new system is saved here automatically if its data is plain numbers, text,
                  lists and dicts (players, coaches and games inside it are saved as references).
  ...and every rules tab (teams, leagues, awards, ...) copied as it was, so a save is complete on its own.

Blank state means "fresh": the sheet itself is a save from the first day.
Saving works from the calendar on a normal day (not during draft night, a negotiation or a live trade)."""
import csv as _csv
import datetime
import json
import os
import random
import shutil
import types
import zipfile
import sys
from collections import defaultdict

from game_common import *
import quick_sim
import development as _dev

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
SAVES = os.path.join(HERE, "saves")
if getattr(sys, "frozen", False):       # the packaged app: its own folder may be read-only, so saves go in the user's home
    SAVES = os.path.join(os.path.expanduser("~"), "Hoops Sim Saves")

# things on the Game that aren't saved: the league itself (players/coaches tabs), tabs of their own, screens and
# caches that rebuild themselves
SKIP = {"league", "picks", "transactions", "buttons", "overlays", "open", "box", "player", "back_from_player",
        "picked", "deal", "trade", "confirm_release", "confirm_decline", "confirm_renounce", "rights_confirm",
        "rights_reply", "sim_target", "draft_live", "talks", "dropdown", "_dd_box", "_dd_was", "_real_mouse",
        "_pid_index", "_lps", "_avg", "_holds", "_holds_key", "_payroll_cache", "_tradeable_cache", "_slot_caches",
        "_profiles", "_skills_day", "_bird_ver", "_cat", "_cat_key", "_stat_ranks", "_stat_rank_key",
        "_team_cache", "_skill_tab", "_skill_key", "_awards", "_awards_by", "_ladders", "_starters", "_depth", "_oly_names", "_dressed", "_lower", "_league_played", "_news_lg", "_staff_dev", "_gm_noise", "_ph_preview", "_blocks", "_rec_key", "_rec_cache", "_pid_n", "_sched_season", "_fame_market", "_jersey_pts", "_phone_imgs", "_phone_y"}
# a game result keeps what the box score, stats and awards read; play-by-play isn't kept
SIDE_KEEP = ["id", "name", "score", "fbp", "breaks", "team_fouls"]
SIDE_PLAYERS = ["roster", "starters", "out", "rested"]
# league averages from the save's first day (players' composites are measured against these, see League.refresh)
LEAGUE_KEEP = ["mean", "run_mean", "quick_mean", "foot_mean", "back_mean",
               "coaches",      # which coach runs each team (a fired coach can still carry his old team id)
               "assistants",   # each team's assistant coaches
               "front_office",  # each team's GM and scouts
               "medical"]       # each team's medical staff


class SavedSide:
    pass


class SavedGame:
    """A finished game read back from a save: the same parts of a result the game uses after it's played."""
    log = ()


def _rating_columns(header):
    a, b = header.index("threeShooting"), header.index("stamina") + 1
    return header[a:b]


def _fresh_keys():
    """Attributes a player gets from his row and the league's rating (they're rebuilt on load, not saved)."""
    keys = {"name", "first", "last", "id", "_team", "number", "info", "height_in", "wing_in", "stats", "comfort", "injury", "injured",
            "score", "lean", "usage", "foul_draw", "spacing", "helps", "fit", "off_comp", "jump_share", "def_comp",
            "overall", "_contract", "_born", "_skill", "_scout", "coach_skill"}
    return keys


FRESH = _fresh_keys()
COACH_FRESH = {"name", "first", "last", "team", "role", "nationality", "offense", "defense", "rotation", "ratings", "o", "d"}


def _inches(n):
    n = int(round(n))
    return f"{n // 12}'{n % 12}"


class Codec:
    """Turns the game's objects into plain JSON and back. Players, coaches and games become references; the
    objects themselves are written to their own tabs."""

    def __init__(self, g):
        self.g = g
        self.league_ids = {p.id for p in g.league.players}
        self.extra = {}             # player id -> Player not in the league (prospects, placeholders...)
        self.coach_key = {}         # id(coach) -> key
        self.coaches = []
        self.game_id = {}           # id(game dict) -> game id
        self.games = []
        # the same dict/list reached from two places (a playoff series from its games and from the bracket) must
        # load back as one object: a first pass counts, the real pass writes shared ones once ($id) then $ref
        self.counting = True
        self.seen = defaultdict(int)
        self.keep = []              # holds every container so ids can't be reused mid-save
        self.defined = {}

    # ----- registries -----
    def add_coach(self, c):
        k = self.coach_key.get(id(c))
        if k is None:
            k = self.coach_key[id(c)] = len(self.coaches) + 1
            self.coaches.append(c)
        return k

    def add_games(self, games, label):
        for gm in games:
            if id(gm) not in self.game_id:
                self.game_id[id(gm)] = len(self.games) + 1
                self.games.append((gm, label))

    # ----- encode -----
    def enc(self, v, path="state"):
        if v is None or isinstance(v, (bool, int, float, str)):
            return v
        if isinstance(v, datetime.datetime):
            return {"$dt": v.isoformat()}
        if isinstance(v, datetime.date):
            return {"$d": v.isoformat()}
        if isinstance(v, sim.Player):
            if v.id not in self.league_ids:
                self.extra.setdefault(v.id, v)
            return {"$p": v.id}
        if isinstance(v, sim.Coach):
            return {"$c": self.add_coach(v)}
        if isinstance(v, dict) and id(v) in self.game_id:
            return {"$g": self.game_id[id(v)]}
        if isinstance(v, (dict, list, set, frozenset)):
            oid = id(v)
            if self.counting:
                self.seen[oid] += 1
                if self.seen[oid] > 1:
                    return None
                self.keep.append(v)
                return self.container(v, path)
            if self.seen.get(oid, 0) > 1:
                if oid in self.defined:
                    return {"$ref": self.defined[oid]}
                n = self.defined[oid] = len(self.defined) + 1
                return {"$id": n, "v": self.container(v, path)}
            return self.container(v, path)
        if isinstance(v, tuple):
            return {"$t": [self.enc(x, f"{path}()") for x in v]}
        if isinstance(v, random.Random):
            return {"$rng": self.enc(v.getstate(), path)}
        if isinstance(v, sim.Line):
            return {"$line": self.line(v)}
        if isinstance(v, (sim.Game, SavedGame, quick_sim.QResult)):
            return {"$res": self.result(v, True)}
        if isinstance(v, _dev.Development):
            return {"$obj": "Development", "d": self.enc(v.__dict__, path + ".dev")}
        if isinstance(v, quick_sim.Profile):          # a quick sim profile: kept, so a load doesn't re-measure every club
            return {"$obj": "Profile", "d": self.enc({k: x for k, x in v.__dict__.items() if k != "_team"}, path + ".prof")}
        raise TypeError(f"can't save {type(v).__name__} at {path}")

    def container(self, v, path):
        if isinstance(v, dict):
            if all(isinstance(k, str) for k in v):
                return {k: self.enc(x, f"{path}.{k}") for k, x in v.items()}
            return {"$m": [[self.enc(k, path), self.enc(x, f"{path}[{k}]")] for k, x in v.items()]}
        if isinstance(v, list):
            return [self.enc(x, f"{path}[]") for x in v]
        try:
            items = sorted(v)                       # stable order, so the same league saves the same file
        except TypeError:
            items = list(v)
        return {"$s": [self.enc(x, f"{path}{{}}") for x in items]}

    def line(self, b):
        return [getattr(b, f, 0) for f in sim.Line.FIELDS] + [dict(getattr(b, "reps", {}) or {})]

    def result(self, res, box=True):
        out = dict(q=getattr(res, "quarter", 4), per=getattr(res, "periods", 4))
        for key in ("home", "away"):
            s = getattr(res, key)
            d = {k: getattr(s, k, None) for k in SIDE_KEEP}
            c = getattr(s, "coach", None)
            known = c is not None and id(c) in self.coach_key       # a team's or the pool's coach (not a stand-in)
            d["coach"] = self.coach_key[id(c)] if known else None
            if box:
                d["box"] = {str(pid): self.line(b) for pid, b in s.box.items()}
                for k in SIDE_PLAYERS:
                    d[k] = [p.id for p in getattr(s, k, []) or []]
                d["hurt"] = {str(k): v for k, v in (getattr(s, "hurt", {}) or {}).items()}
                d["plays"] = getattr(s, "plays", {}) or {}
                d["inactive"] = self.enc(getattr(s, "inactive", []) or [], "inactive")
            out[key] = d
        return out


# ---------------------------------------------------------------------------
# Save
# ---------------------------------------------------------------------------
class SaveMixin:
    def can_save(self):
        return ((self.team is not None or self.__dict__.get("national") is not None) and self.screen == "calendar"
                and not getattr(self, "draft_live", None))

    def load_save(self, name):
        """Load a save folder (saves/<name>) into this game."""
        g = load_game(os.path.join(SAVES, name), type(self))
        self.__dict__.clear()
        self.__dict__.update(g.__dict__)
        self.notice = (f"Loaded {name}", self.today)

    def save_game(self, folder=None):
        """Write the whole league as sheet tabs into a save folder (and a zip of it to send). Returns the folder."""
        who = self.team if self.team is not None else self.__dict__.get("national")
        name = f"{abbr(who)}_{self.today.isoformat()}"
        folder = folder or os.path.join(SAVES, name)
        tmp = folder + ".tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        for f in os.listdir(DATA):          # the rules tabs, as they are
            if f.endswith(".csv"):
                shutil.copy(os.path.join(DATA, f), os.path.join(tmp, f))
        cx = Codec(self)
        # every game the save remembers: this season, past seasons, Summer League, Olympics
        cx.add_games(self.schedule, "season")
        for ps in self.past_seasons:
            cx.add_games(ps.get("schedule") or [], f"season {ps.get('season')}")
        for key, label in (("_summer", "summer"), ("_olympics", "olympics"), ("_cup", "cup"), ("_allstar", "allstar")):
            st = self.__dict__.get(key)
            if st:
                cx.add_games(st.get("games") or [], label)
        staff = [c for key in ("assistants", "front_office", "medical") for cs in self.league.__dict__.get(key, {}).values() for c in cs]
        for c in list(self.league.coaches.values()) + staff + list((self.__dict__.get("_coaching") or {}).get("pool", [])):
            cx.add_coach(c)

        for counting in (True, False):      # pass 1 finds shared containers, pass 2 writes
            cx.counting = counting
            state, rows, prow, crow = self._encode_all(cx)
        _write(os.path.join(tmp, "schedule.csv"), ["gameID", "competition", "date", "home", "away", "homeScore",
                                                    "awayScore", "info", "box"], rows)
        header = next(_csv.reader(open(os.path.join(DATA, "players.csv"), encoding="utf-8")))
        more = sorted({k for r in prow for k in r} - set(header) - {"pool", "state"})
        cols = [c for c in header if c not in ("pool", "state")] + more + ["pool", "state"]
        _write(os.path.join(tmp, "players.csv"), cols, prow)
        ch = next(_csv.reader(open(sim.staff_file(DATA), encoding="utf-8")))
        more = sorted({k for r in crow for k in r} - set(ch) - {"coachKey", "state"})
        cols = [c for c in ch if c not in ("coachKey", "state")] + more + ["coachKey", "state"]
        _write(os.path.join(tmp, "staff.csv"), cols, crow)


        # picks, news, state
        if self.picks:
            cols = list(dict.fromkeys(k for r in self.picks for k in r))
            _write(os.path.join(tmp, "picks.csv"), cols, self.picks)
        news = [dict(date=t[0].isoformat(), text=t[1], kind=t[2] if len(t) > 2 else "") for t in self.transactions]
        _write(os.path.join(tmp, "news.csv"), ["date", "text", "kind"], news)
        _write(os.path.join(tmp, "gameState.csv"), ["key", "value"], [dict(key=k, value=v) for k, v in state])

        shutil.rmtree(folder, ignore_errors=True)
        os.replace(tmp, folder)
        with zipfile.ZipFile(folder + ".zip", "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(os.listdir(folder)):
                z.write(os.path.join(folder, f), os.path.join(os.path.basename(folder), f))
        self.notice = (f"Saved: saves/{os.path.basename(folder)} (send the .zip to share it)", self.today)
        return folder

    def _encode_all(self, cx):
        """Every tab's rows, encoded (run twice, see Codec.counting)."""
        # gameState: one row per system
        state = []
        for k, v in sorted(self.__dict__.items()):
            if k in SKIP or callable(v):
                continue
            state.append((k, json.dumps(cx.enc(v, k), separators=(",", ":"))))
        lg = {k: getattr(self.league, k) for k in LEAGUE_KEEP}
        state.append(("league", json.dumps(cx.enc(lg, "league"), separators=(",", ":"))))
        state.append(("seasons", json.dumps(dict(first=C.FIRST_SEASON, start=C.START_SEASON))))   # year1's season
        state.append(("version", json.dumps(1)))

        # schedule (encoding a game can reach players/coaches, so before those tabs)
        keep_box = {"season", f"season {self.past_seasons[-1]['season']}" if self.past_seasons else "", "summer", "olympics", "cup", "allstar"}
        rows = []
        for gm, label in cx.games:
            info = {k: v for k, v in gm.items() if k not in ("date", "home", "away", "score", "result")}
            res = gm.get("result")
            sc = gm.get("score") or ("", "")
            rows.append(dict(gameID=cx.game_id[id(gm)], competition=label, date=gm["date"].isoformat(),
                             home=gm["home"], away=gm["away"], homeScore=sc[0], awayScore=sc[1],
                             info=json.dumps(cx.enc(info, "game"), separators=(",", ":")) if info else "",
                             box=json.dumps(cx.result(res, label in keep_box), separators=(",", ":")) if res else ""))

        # players: the league, then everyone else the save holds on to (registering one can reach another)
        header = next(_csv.reader(open(os.path.join(DATA, "players.csv"), encoding="utf-8")))
        rating_cols = _rating_columns(header)
        prow, done = [], set()
        def player_row(p, pool):
            row = dict(p.info)
            for k in rating_cols:
                if k in p.stats:
                    row[k] = f"{p.stats[k]:.2f}".rstrip("0").rstrip(".")
            row.update(firstName=p.first, lastName=p.last, playerID=str(p.id), teamID=str(p.team), number=str(p.number or ""),
                       height=_inches(p.height_in), wingspan=_inches(p.wing_in),
                       weight=f"{p.stats.get('weight', 0) / 0.4:.1f}".rstrip("0").rstrip("."),
                       injured=p.injury or "healthy", pool=pool,
                       overall=f"{p.overall:.1f}")       # his overall on the save's day (the sheet's is just for reading)
            for slot in sim.SLOTS:
                row[slot] = f"{p.comfort.get(slot, 0):.2f}".rstrip("0").rstrip(".")
            extra = {k: v for k, v in p.__dict__.items() if k not in FRESH and not (k == "two_way" and pool == "league")}
            extra["height_in"], extra["wing_in"] = p.height_in, p.wing_in
            row["state"] = json.dumps(cx.enc(extra, f"player {p.id}"), separators=(",", ":"))
            return row
        for p in self.league.players:
            prow.append(player_row(p, "league"))
            done.add(p.id)
        while True:
            todo = [p for pid, p in cx.extra.items() if pid not in done]
            if not todo:
                break
            for p in todo:
                prow.append(player_row(p, "extra"))
                done.add(p.id)

        # coaches
        crow, i = [], 0
        while i < len(cx.coaches):
            c = cx.coaches[i]
            i += 1
            row = {k: (f"{v:.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else v) for k, v in c.ratings.items()}
            row.update(coachKey=cx.coach_key[id(c)], firstName=c.first, lastName=c.last, teamID=c.team, role=c.role, nationality=c.__dict__.get("nationality", ""), offensiveCoachingStyle=c.offense,
                       defensiveCoachingStyle=c.defense)
            extra = {k: v for k, v in c.__dict__.items() if k not in COACH_FRESH}
            row["state"] = json.dumps(cx.enc(extra, f"coach {c.name}"), separators=(",", ":"))
            crow.append(row)
        return state, rows, prow, crow



def _write(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = _csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})


WEB = sys.platform == "emscripten"     # the browser version (main.py): no saves


def list_saves():
    """Save folders, newest first."""
    if WEB or not os.path.isdir(SAVES):
        return []
    out = [d for d in os.listdir(SAVES) if os.path.isfile(os.path.join(SAVES, d, "gameState.csv"))]
    return sorted(out, key=lambda d: os.path.getmtime(os.path.join(SAVES, d)), reverse=True)


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------
def load_game(folder, game_cls):
    """A Game rebuilt from a save folder."""
    _csv.field_size_limit(1 << 30)
    rd = lambda name: list(_csv.DictReader(open(os.path.join(folder, name), newline="", encoding="utf-8")))
    state = [(r["key"], json.loads(r["value"])) for r in rd("gameState.csv")]
    g = game_cls.__new__(game_cls)
    g.__dict__.update(buttons=[], overlays=[])
    g.league = sim.League(os.path.join(folder, "players.csv"), os.path.join(folder, "statImpact.csv"),
                          sim.staff_file(folder))
    players = {p.id: p for p in g.league.players}
    prow = rd("players.csv")
    by_row = {}
    for r in prow:
        if (r.get("pool") or "league") != "league" and sim.has_name(r):
            p = sim.Player(r)
            players[p.id] = p
        by_row[int(r["playerID"])] = r
    coaches, crows = {}, rd(os.path.basename(sim.staff_file(folder)))
    for r in crows:
        c = sim.Coach(r)
        coaches[int(r["coachKey"])] = c
    games = {}
    for r in rd("schedule.csv"):
        gm = dict(date=datetime.date.fromisoformat(r["date"]), home=int(r["home"]), away=int(r["away"]),
                  score=(int(r["homeScore"]), int(r["awayScore"])) if r["homeScore"] != "" else None, result=None)
        games[int(r["gameID"])] = (gm, r)
    dx = Decoder(players, coaches, {k: v[0] for k, v in games.items()})
    # decoded in the order they were saved (a shared dict is written in full the first time, then referenced)
    for k, v in state:
        if k == "league":
            for kk, vv in dx.dec(v).items():
                setattr(g.league, kk, vv)
        elif k == "seasons":
            C.FIRST_SEASON, C.START_SEASON = v["first"], v["start"]
        elif k not in ("version", "startDate"):      # startDate: only for starting a new save
            setattr(g, k, dx.dec(v))
    for gm, r in games.values():          # game details and box scores
        if r["info"]:
            gm.update(dx.dec(json.loads(r["info"])))
        if r["box"]:
            gm["result"] = dx.result(json.loads(r["box"]))
    for r in prow:                        # what the game tracks on top of the row
        if not sim.has_name(r):
            continue
        p = players[int(r["playerID"])]
        p.info.pop("state", None)
        p.info.pop("pool", None)
        st = dx.dec(json.loads(r.get("state") or "{}"))
        p.height_in, p.wing_in = st.pop("height_in", p.height_in), st.pop("wing_in", p.wing_in)
        p.__dict__.update(st)
    for r in crows:
        c = coaches[int(r["coachKey"])]
        c.__dict__.update(dx.dec(json.loads(r.get("state") or "{}")))
    if not any(k == "league" and "front_office" in v for k, v in state):     # a save from before front offices
        g.league.front_office = sim.load_staff(sim.staff_file(DATA))[2]
    g.league.refresh()
    for p in players.values():
        if p.id not in {q.id for q in g.league.players}:
            g.league.rate_player(p)
    g.picks = rd("picks.csv") if os.path.exists(os.path.join(folder, "picks.csv")) else []
    g.transactions = [(datetime.date.fromisoformat(r["date"]), r["text"]) + ((r["kind"],) if r["kind"] else ())
                      for r in rd("news.csv")]
    g.talks = {}
    for k in SKIP - {"league", "picks", "transactions", "buttons", "overlays", "talks"}:
        if not k.startswith("_"):
            g.__dict__.setdefault(k, None)
    g.screen = "calendar"
    sim.Player.roster_version += 1
    # league-wide numbers that live outside the game object: this season's cap/tax and its calendar
    import negotiation as N
    import league_rules
    N.set_season(C.season_of(g.today))
    season = g.schedule_season(g.schedule) if g.schedule else C.season_of(g.today)
    for m in RULE_MODULES:
        league_rules.apply_season(m, season)
    g.open_pick_years()        # older saves: fill in the years that never opened
    sim.add_missing_teams(os.path.join(DATA, "teams.csv"))
    import gm_allstar
    if sim.CONFERENCES:            # the All-Star sides' names (the save's teams tab reloads team names)
        gm_allstar.register_sides()
    g.setup_clubs()
    g.fill_club_rosters()      # older saves (or a club added to the teams tab since): generated rosters
    if "pos_year" not in g.__dict__:      # older saves: positions were the sheet's, switch to the formula once
        DR.refresh_positions(g.league)
        g.pos_year = g.today.year
    return g


class Decoder:
    def __init__(self, players, coaches, games):
        self.players, self.coaches, self.games = players, coaches, games
        self.shared = {}

    def dec(self, v):
        if isinstance(v, list):
            return [self.dec(x) for x in v]
        if not isinstance(v, dict):
            return v
        if len(v) in (1, 2) and next(iter(v)).startswith("$"):
            k = next(iter(v))
            x = v[k]
            if k == "$ref":
                return self.shared[x]
            if k == "$id":
                inner = v["v"]
                if isinstance(inner, list):
                    obj = self.shared[x] = []
                    obj.extend(self.dec(a) for a in inner)
                elif "$s" in inner:
                    obj = self.shared[x] = set()
                    obj.update(self.dec(a) for a in inner["$s"])
                elif "$m" in inner:
                    obj = self.shared[x] = {}
                    for a, b in inner["$m"]:
                        obj[self.dec(a)] = self.dec(b)
                else:
                    obj = self.shared[x] = {}
                    for a, b in inner.items():
                        obj[a] = self.dec(b)
                return obj
            if k == "$d":
                return datetime.date.fromisoformat(x)
            if k == "$dt":
                return datetime.datetime.fromisoformat(x)
            if k == "$p":
                return self.players.get(x)
            if k == "$c":
                return self.coaches.get(x)
            if k == "$g":
                return self.games[x]
            if k == "$m":
                return {self.dec(a): self.dec(b) for a, b in x}
            if k == "$t":
                return tuple(self.dec(a) for a in x)
            if k == "$s":
                return set(self.dec(a) for a in x)
            if k == "$rng":
                r = random.Random()
                r.setstate(_tuples(self.dec(x)))
                return r
            if k == "$line":
                return self.line(x)
            if k == "$res":
                return self.result(x)
            if k == "$obj":
                cls = quick_sim.Profile if v.get("$obj") == "Profile" else _dev.Development
                obj = cls.__new__(cls)
                obj.__dict__.update(self.dec(v["d"]))
                return obj
        return {k: self.dec(x) for k, x in v.items()}

    def line(self, x):
        b = sim.Line()
        reps = x[-1] if x and isinstance(x[-1], dict) else {}
        vals = x[:-1] if x and isinstance(x[-1], dict) else x
        for f, val in zip(sim.Line.FIELDS, vals):     # older saves have fewer fields: the new ones stay 0
            setattr(b, f, val)
        b.reps = defaultdict(int, reps)
        return b

    def result(self, d):
        res = SavedGame()
        res.quarter = d.get("q", 4)
        res.periods = d.get("per", 4)
        for key in ("home", "away"):
            s, side = d[key], SavedSide()
            for k in SIDE_KEEP:
                setattr(side, k, s.get(k))
            side.coach = self.coaches.get(s.get("coach")) or sim.Coach({"teamID": side.id})
            side.box = {int(pid): self.line(x) for pid, x in (s.get("box") or {}).items()}
            for k in SIDE_PLAYERS:
                setattr(side, k, [self.players[i] for i in s.get(k, []) if i in self.players])
            side.hurt = {int(k): v for k, v in (s.get("hurt") or {}).items()}
            side.plays = s.get("plays") or {}
            side.inactive = self.dec(s.get("inactive") or [])
            setattr(res, key, side)
        return res


def _tuples(x):
    """Random's state is nested tuples (lists after JSON)."""
    if isinstance(x, (list, tuple)):
        return tuple(_tuples(a) for a in x)
    return x
