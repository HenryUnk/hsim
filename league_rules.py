"""
League rules, calendar and money, read from the sheet (leagues tab and leagueMoney tab) instead of
being written into the code. apply() pushes them into the modules that use them:

  leagues tab (one row per league):
    gamesPerTeam, playoffTeams, seriesLength            -> schedule and playoffs (hoops_game)
    seriesLengths ("7,7,7", one per round, last repeats),
    homePattern ("2-2-1-1-1"), seriesGap, roundGap (days),
    reseed (yes/no), finalsHomeCourt ("record", or a
    conference name to always host)                     -> playoff format (hoops_game)
    gamesVsDivision, gamesVsConference,
    gamesVsOtherConference                               -> how often you meet each team, as weights the
                                                            schedule scales to gamesPerTeam (hoops_game)
    openingNightGames, christmasGames, lastDayGames      -> how many games on those days (0 = no Christmas games)
    backToBacks                                          -> about how many back-to-backs each team plays
    maxTrip                                              -> longest road trip / home stand
    rematchDays                                          -> the same two teams don't meet again within this many days
    wearPerMinute, recoveryPerDay ("35%"),
    restThreshold                                        -> condition: wear per minute played, share of the
                                                            missing condition back each day, rest line (hoops_game WEAR)
    importanceRegular, importanceRace, importanceLocked,
    raceDays, importancePlayoffs ("80,85,90,100" by round),
    eliminationBonus, noRestImportance                   -> match importance 0-100 (hoops_game IMPORTANCE)
    contendWins, buyWins, rebuildWins (82-game pace),
    youngCoreAge, oldCoreAge, directionCheckDays         -> team direction: contending / buying / no direction /
                                                            selling / rebuilding, re-decided midseason (this many
                                                            days before the trade deadline) and when a team's
                                                            season ends (hoops_game DIRECTION)
    tradesOffseason, tradesInSeason, deadlineShare ("65%"),
    extensionBar, extensionAge, extensionAgeRate,
    extensionSpread                                      -> who AI teams want to extend (gm_extensions.ext_chance)
    bargainStretch                                       -> how far past budget an owner goes for a bargain (free_agency)
    upsideGrowth, upsidePeak, upsideAthletic,
    upsideHeight, upsideLength, upsideShare,
    upsideMid, upsideRamp, valueCeiling                  -> upside (things you can't teach) and how much of it counts
                                                            in player value (value.UPSIDE, VALUE["upside_share"])
    scoutRangeMin, scoutRangeMax                         -> how wide your scouts' overall range is for a player who
                                                            hasn't played in your league (game_common.SCOUT)
    scoutLoad, scoutPerMinute                            -> watch list: players each scout (and you) follow at full
                                                            speed, knowledge per minute a watched guy plays (1 = known)
    scoutStaffBase                                       -> a scouting department this good scouts at normal speed
    scoutStartDraft, scoutStartShare                     -> your watch list at the start: prospects near your projected
                                                            pick, and how much of the minutes they've played your scouts
                                                            already saw
    scoutReportTags, scoutGradesAt                       -> player page scout report (players you don't know yet): how
                                                            many strengths / concerns at full detail, and how scouted
                                                            he has to be for the scout's take
    scoutUpsideCuts ("5.5,4,2.5,1.2")                    -> the Upside grade: points still to come (value.upside minus
                                                            his overall) for Elite / Above average / Average / Below
                                                            average (lower: Weak)
    reportStrong, reportWeak                             -> scouting reports: how far above / below the NBA average
                                                            at his position a tag has to be (draft.REPORT)
    deadlineDays, tradesPerTeam, tradeMargin, tradeBlockGap                          -> AI-to-AI trades: about how many after the Finals and
                                                            in season, the share of in-season ones in the last
                                                            deadlineDays, most per team per year (ai_trades)
    extensionTradeMonths, supermaxTradeMonths,
    twoWayTradeDays                                      -> how long extended / two-way players can't be traded
  players tab: extensionDate, extensionType              -> veteran / supermax (blocked), small / rookie (not)
  teams tab: teamDirection                               -> each team's direction at the start of the save
  locations tab: latitude, longitude                     -> road trips go between nearby cities
  conferences tab: conferenceID, leagueID, name, fullName, order, playoffTeams (blank = the league's)
  divisions tab:   divisionID, conferenceID, name
  teams tab:       divisionID (its conference comes from the division), or conferenceID with no divisions
    standardRoster, twoWayRoster, offseasonRoster        -> roster limits (hoops_game)
    twoWayMaxExperience, exhibit10Max                    -> who can sign what (negotiation, contracts)
    twoWayGameLimit (50)                                 -> regular-season games a two-way player can be active for
    tradablePickYears (7)                                -> how many drafts out picks exist and can be traded
    openingNight, rosterCutDay, allStarStart/End,
    tradeDeadline, regularSeasonEnd, playoffsStart,
    offDays ("Nov 3; Nov 26")                            -> the season calendar (hoops_game, trades)
    openingWeekday ("Tuesday", or blank)                 -> opening night moves to the nearest one each year
    moneyGrowth ("7%")                                   -> how fast the cap grows past the last listed season

  leagueMoney tab (one row per league per season, season = the year it starts, 2026 = 2026-27):
    salaryCap, taxLine, firstApron, secondApron, minimumPayroll, roomException, nonTaxpayerMLE,
    taxpayerMLE, twoWaySalary, exhibit10Bonus, maxUpTo6Years, maxUpTo9Years, max10PlusYears,
    minimum0 ... minimum10 (minimum salary by years in the league, 10 = 10+)
    Any blank cell is filled in from the first season's row, scaled by the cap (the CBA ties
    minimums, the max and the exceptions to the cap). A blank minimumPayroll is 90% of the cap.

Dates are month and day with no year ("Oct 20", "10-20" or "10/20"), written for the first season
(2026-27). Every later season keeps each date on the same weekday, moved to the nearest one (Sunday
Apr 11, 2027 -> Sunday Apr 9, 2028), the way the NBA's calendar shifts. July through December falls in
the year the season starts, January through June in the next. If the league has an openingWeekday,
opening night snaps to the nearest one instead, and roster cut day moves with it. offDays can also say
"Thanksgiving" (4th Thursday of November) or "Election Day" (US general elections, even years only).
scheduleRelease ("Aug 12") is the day each next season's schedule comes out (see hoops_game).
The game's own league is the one with leagueType "top" (see structure() at the bottom).
"""

import csv
import datetime
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def _num(v):
    v = (v or "").replace(",", "").replace("$", "").strip()
    if not v:
        return None
    if v.endswith("%"):
        return float(v[:-1]) / 100
    try:
        return float(v)
    except ValueError:
        return None


def _md(v):
    """(month, day) from "Oct 20", "October 20", "10-20", "10/20" (a full date works too, its year is ignored)."""
    v = (v or "").strip()
    for fmt in ("%b %d", "%B %d", "%m-%d", "%m/%d", "%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            d = datetime.datetime.strptime(v, fmt)
            return d.month, d.day
        except ValueError:
            pass
    return None


def on(md, season):
    """The date of a (month, day) in a season that starts in `season` (July-Dec that year, Jan-June the next)."""
    if not md:
        return None
    return datetime.date(season if md[0] >= 7 else season + 1, *md)


WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def nearest(day, weekday):
    """The date closest to `day` (within 3 days) that falls on `weekday` (0 = Monday)."""
    return day + datetime.timedelta(days=(weekday - day.weekday() + 3) % 7 - 3)


def same_weekday(md, season):
    """A sheet date in this season, on the same weekday it falls on in the first season."""
    import contracts as C
    first, now = on(md, C.START_SEASON), on(md, season)
    return nearest(now, first.weekday()) if first and now else now


def holiday(name, season):
    """Thanksgiving / Election Day in this season (None if there isn't one)."""
    name = name.strip().lower()
    if name == "thanksgiving":
        nov1 = datetime.date(season, 11, 1)
        return nov1 + datetime.timedelta(days=(3 - nov1.weekday()) % 7 + 21)
    if name in ("election day", "electionday"):
        if season % 2:
            return None
        nov2 = datetime.date(season, 11, 2)       # the Tuesday after the first Monday
        return nov2 + datetime.timedelta(days=(1 - nov2.weekday()) % 7)
    return None


def season_dates(row, season):
    """Every calendar date for this league in this season: each date on the same weekday as in the first
    season (opening night on openingWeekday if the league has one)."""
    d = {k: same_weekday(_md(row.get(k)), season) for k in ("openingNight", "rosterCutDay", "allStarStart",
                                                             "allStarEnd", "tradeDeadline", "regularSeasonEnd",
                                                             "playoffsStart")}
    wd = (row.get("openingWeekday") or "").strip().lower()
    if d["openingNight"] and wd in WEEKDAYS:
        delta = (nearest(d["openingNight"], WEEKDAYS.index(wd)) - d["openingNight"]).days
        d["openingNight"] += datetime.timedelta(days=delta)
        if d["rosterCutDay"]:
            d["rosterCutDay"] += datetime.timedelta(days=delta)
    off = set()
    for x in (row.get("offDays") or "").replace(",", ";").split(";"):
        if not x.strip():
            continue
        day = holiday(x, season) if _md(x) is None else same_weekday(_md(x), season)
        if day:
            off.add(day)
    d["offDays"] = off
    return d


_RELEASE = {}


def release_day(season, league_id=None, folder=None):
    """The day this season's schedule comes out (scheduleRelease, on the same weekday every year), or None."""
    league_id = league_id if league_id is not None else top_league()
    if (season, league_id) not in _RELEASE:
        r = load(folder)[0].get(league_id) or {}
        _RELEASE[(season, league_id)] = same_weekday(_md(r.get("scheduleRelease")), season)
    return _RELEASE[(season, league_id)]


def apply_season(game_module, season, league_id=None, folder=None):
    """Set the calendar (opening night, deadlines, All-Star break, last day, playoffs, off days) for this
    season. Called at startup for the first season and on schedule release day for each new one."""
    import trades as T
    hg = game_module
    league_id = league_id if league_id is not None else top_league()
    r = load(folder)[0].get(league_id)
    if not r:
        return
    dates = season_dates(r, season)
    for key, attr, mod in (("openingNight", "OPENING_NIGHT", hg), ("rosterCutDay", "ROSTER_DEADLINE", hg),
                           ("regularSeasonEnd", "SEASON_END", hg), ("playoffsStart", "PLAYOFFS_START", hg),
                           ("tradeDeadline", "TRADE_DEADLINE", T)):
        if dates[key]:
            setattr(mod, attr, dates[key])
    if dates["allStarStart"] and dates["allStarEnd"]:
        hg.ALL_STAR_BREAK = (dates["allStarStart"], dates["allStarEnd"])
    hg.OFF_DAYS = dates["offDays"]
    if dates["openingNight"] and dates["regularSeasonEnd"]:      # on/offseason follows this year's dates
        o, e = dates["openingNight"], dates["regularSeasonEnd"]
        hg.LEAGUE_CALENDAR[league_id] = dict(opening=(o.month, o.day), regular_end=(e.month, e.day))


_ROWS = {}      # path -> ((mtime, size), rows): a tab is read once, and again only when its file changes


def _stamp(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _rows(path):
    stamp = _stamp(path)
    if stamp is None:
        return []
    hit = _ROWS.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    _ROWS[path] = (stamp, rows)
    return rows


# The contractTypes tab: one row per kind of deal (type, label, the leagues that can give it, and its terms). load()
# puts each type's terms into its leagues' rows under the names the rest of the game reads:
CONTRACT_TERMS = {
    "twoWay": dict(perTeam="twoWayRoster", maxExperience="twoWayMaxExperience", gameLimit="twoWayGameLimit",
                   tradeWaitDays="twoWayTradeDays", maxYears="maxYearsTwoWay"),
    "rookieScale": {"tradeWaitDays": "rookieTradeDays", "raise": "rookieRaise", "optionDeadline": "rookieOptionDeadline"},
    "veteran": dict(optionDeadline="optionDeadline"),
    "minimum": dict(maxYears="maxYearsMinimum"),
    "exhibit10": dict(perTeam="exhibit10Max", maxYears="maxYearsExhibit10"),
    "tenDay": dict(lengthDays="tenDayDays", perPlayer="tenDayMax", availableFrom="tenDayStart"),
    "gLeague": dict(salary="leagueSalary"),
    "scholarship": dict(perTeam="scholarships"),
}


_LOADED = {}    # folder -> (the three tabs' stamps, what load() returned): read once, again when a tab changes


def load(folder=None):
    """{leagueID: league row}, {leagueID: {season: money row}} from the data folder. (Cached: callers only read it.)"""
    folder = folder or os.path.join(HERE, "data")
    hit = _LOADED.get(folder)
    now = time.monotonic()
    if hit and now - hit[2] < 1.0:              # checked the files under a second ago
        return hit[1]
    stamps = tuple(_stamp(os.path.join(folder, n)) for n in ("leagues.csv", "leagueMoney.csv", "contractTypes.csv"))
    if hit and hit[0] == stamps:
        _LOADED[folder] = (stamps, hit[1], now)
        return hit[1]
    out = _load(folder)
    _LOADED[folder] = (stamps, out, now)
    return out


def _load(folder):
    leagues = {}
    for r in (dict(r) for r in _rows(os.path.join(folder, "leagues.csv"))):
        try:
            leagues[int(float(r.get("leagueID") or 0))] = r
        except ValueError:
            continue
    money = {}
    for r in _rows(os.path.join(folder, "leagueMoney.csv")):
        try:
            lid, season = int(float(r.get("leagueID") or 0)), int(float(r.get("season") or 0))
        except ValueError:
            continue
        money.setdefault(lid, {})[season] = r
    for t in _rows(os.path.join(folder, "contractTypes.csv")):      # each contract type's terms, into its leagues
        cols = CONTRACT_TERMS.get((t.get("type") or "").strip(), {})
        for lid in str(t.get("leagues") or "").replace(";", ",").split(","):
            try:
                row = leagues[int(float(lid))]
            except (ValueError, KeyError):
                continue
            for term, col in cols.items():
                if (t.get(term) or "").strip():
                    row[col] = t[term]
    return leagues, money


def contract_labels(folder=None):
    """{type: label} from the contractTypes tab (what screens call each kind of deal)."""
    folder = folder or os.path.join(HERE, "data")
    return {t["type"].strip(): t["label"].strip() for t in _rows(os.path.join(folder, "contractTypes.csv"))
            if (t.get("type") or "").strip() and (t.get("label") or "").strip()}


def money_tables(rows):
    """Season -> full money table, blanks filled from the first season scaled by the cap."""
    seasons = sorted(rows)
    if not seasons:
        return {}
    first = rows[seasons[0]]
    base_cap = _num(first.get("salaryCap"))
    out = {}
    prev = None
    for s in seasons:
        r = rows[s]
        cap = _num(r.get("salaryCap")) or (prev["cap"] if prev else None)
        if not cap or not base_cap:
            continue
        g = cap / base_cap
        def pick(key, scale_from=None):
            v = _num(r.get(key))
            if v is not None:
                return round(v)
            b = _num(first.get(key))
            return round(b * g) if b is not None else None
        t = dict(cap=round(cap))
        tax = _num(r.get("taxLine"))
        base_tax = _num(first.get("taxLine"))
        t["tax"] = round(tax) if tax else round(base_tax * g)
        tg = t["tax"] / base_tax if base_tax else g        # aprons move with the tax, the way the CBA does it
        for key, name in (("firstApron", "apron1"), ("secondApron", "apron2")):
            v = _num(r.get(key))
            t[name] = round(v) if v else round(_num(first.get(key)) * tg)
        mp = _num(r.get("minimumPayroll"))
        t["minimum_payroll"] = round(mp) if mp else round(cap * 0.9)
        t["exceptions"] = dict(room=pick("roomException"), nontax=pick("nonTaxpayerMLE"), taxpayer=pick("taxpayerMLE"))
        t["maximum"] = [(6, pick("maxUpTo6Years")), (9, pick("maxUpTo9Years")), (99, pick("max10PlusYears"))]
        t["minimum"] = [pick(f"minimum{i}") for i in range(11)]
        t["two_way"] = pick("twoWaySalary")
        t["exhibit10"] = pick("exhibit10Bonus")
        out[s] = t
        prev = t
    return out


def apply(game_module, folder=None, league_id=None):
    """Push the sheet's rules into the game. game_module is hoops_game (passed in to avoid a circular import)."""
    import contracts as C
    import negotiation as N
    import trades as T
    leagues, money = load(folder)
    C.TYPE_NAMES.update(contract_labels(folder))
    hg = game_module
    # every league's calendar (month, day) for on/offseason
    for lid, r in leagues.items():
        o, e = _md(r.get("openingNight")), _md(r.get("regularSeasonEnd"))
        if o and e:
            hg.LEAGUE_CALENDAR[lid] = dict(opening=o, regular_end=e)
    league_id = league_id if league_id is not None else top_league()
    r = leagues.get(league_id)
    if r:
        def num(key, cast=int):
            v = _num(r.get(key))
            return cast(v) if v is not None else None
        for key, attr in (("gamesPerTeam", "GAMES_PER_TEAM"), ("playoffTeams", "PLAYOFF_SPOTS"),
                          ("standardRoster", "STANDARD_MAX"),
                          ("twoWayRoster", "TWO_WAY_MAX"), ("offseasonRoster", "OFFSEASON_MAX")):
            v = num(key)
            if v:
                setattr(hg, attr, v)
        lengths = [int(x) for x in str(r.get("seriesLengths") or "").replace(";", ",").split(",") if x.strip().isdigit()]
        if lengths:
            hg.SERIES_LENGTHS = lengths
        elif num("seriesLength"):
            hg.SERIES_LENGTHS = [num("seriesLength")]
        if (r.get("homePattern") or "").strip():
            hg.HOME_PATTERN_TEXT = r["homePattern"].strip()
        for key, attr in (("seriesGap", "SERIES_GAP"), ("roundGap", "ROUND_GAP")):
            v = num(key)
            if v:
                setattr(hg, attr, v)
        if (r.get("reseed") or "").strip():
            hg.RESEED = r["reseed"].strip().lower() in ("yes", "y", "true", "1")
        if (r.get("finalsHomeCourt") or "").strip():
            hg.FINALS_HOME = r["finalsHomeCourt"].strip()
        for key, which in (("gamesVsDivision", "division"), ("gamesVsConference", "conference"),
                           ("gamesVsOtherConference", "other")):
            v = num(key, float)
            if v is not None:
                hg.MATCHUP_WEIGHTS[which] = v
        for key, which in (("openingNightGames", "opening_games"), ("christmasGames", "christmas_games"),
                           ("lastDayGames", "last_day_games"), ("backToBacks", "back_to_backs"),
                           ("maxTrip", "max_trip"), ("rematchDays", "rematch_days")):
            v = num(key)
            if v is not None:
                hg.SCHEDULE[which] = v
        for key, which in (("wearPerMinute", "per_minute"), ("recoveryPerDay", "recovery"),
                           ("restThreshold", "rest_threshold")):
            v = num(key, float)
            if v is not None:
                hg.WEAR[which] = v / 100 if which == "recovery" and v > 1 else v
        for key, which in (("importanceRegular", "regular"), ("importanceRace", "race"), ("importanceLocked", "locked"),
                           ("raceDays", "race_days"), ("eliminationBonus", "elimination"),
                           ("noRestImportance", "no_rest")):
            v = num(key)
            if v is not None:
                hg.IMPORTANCE[which] = v
        for key, which in (("contendWins", "contend_wins"), ("buyWins", "buy_wins"), ("rebuildWins", "rebuild_wins"),
                           ("youngCoreAge", "young_age"), ("oldCoreAge", "old_age"), ("directionCheckDays", "check_days")):
            v = num(key, float)
            if v is not None:
                hg.DIRECTION[which] = int(v) if which == "check_days" else v
        import ai_trades as AT
        for key, which in (("tradesOffseason", "offseason"), ("tradesInSeason", "in_season"),
                           ("deadlineShare", "deadline_share"), ("deadlineDays", "deadline_days"),
                           ("tradesPerTeam", "per_team")):
            v = num(key, float)
            if v is not None:
                AT.TRADES[which] = v / 100 if which == "deadline_share" and v > 1 else (
                    v if which == "deadline_share" else int(v))
        v = num("tradeMargin", float)
        if v is not None:
            AT.TRADES["share"] = v / 100 if v > 1 else v
        v = num("tradeBlockGap", float)
        if v is not None:
            AT.TRADES["block_gap"] = v
        import free_agency as FA_
        v = num("bargainStretch", float)
        if v is not None:
            FA_.FA["bargain_stretch"] = v
        for key, which in (("extensionTradeMonths", "veteran_months"), ("supermaxTradeMonths", "supermax_months"),
                           ("twoWayTradeDays", "two_way_days"), ("rookieTradeDays", "rookie_days")):
            v = num(key)
            if v is not None:
                T.EXTENSION[which] = v
        import draft as DR
        import value as V
        for key, which in (("upsideGrowth", "growth"), ("upsidePeak", "peak"), ("upsideAthletic", "athletic"),
                           ("upsideHeight", "height"), ("upsideLength", "length")):
            v = num(key, float)
            if v is not None:
                V.UPSIDE[which] = v
        for key, which in (("upsideShare", "upside_share"), ("upsideMid", "upside_mid"), ("upsideRamp", "upside_ramp"),
                           ("valueCeiling", "ceiling")):
            v = num(key, float)
            if v is not None:
                V.VALUE[which] = v
        for key, which in (("reportStrong", "strong"), ("reportWeak", "weak")):
            v = num(key, float)
            if v is not None:
                DR.REPORT[which] = v
        for key, which in (("scoutRangeMin", "range_min"), ("scoutRangeMax", "range_max"), ("scoutLoad", "load"),
                           ("scoutPerMinute", "per_minute"), ("scoutStaffBase", "staff_base"),
                           ("scoutStartDraft", "start_draft"), ("scoutStartShare", "start_share"),
                           ("scoutReportTags", "report_tags"), ("scoutGradesAt", "grades_at"),
                           ("scoutPerWeek", "per_week")):
            v = num(key, float)
            if v is not None:
                game_module.SCOUT[which] = v
        cuts = (r.get("scoutUpsideCuts") or "").strip()
        if cuts:
            try:
                game_module.SCOUT["upside_cuts"] = [float(c) for c in cuts.replace(";", ",").split(",") if c.strip()]
            except ValueError:
                pass
        apply_contract_rules(r, folder, league_id)
        if (r.get("playInTeams") or "").strip():
            hg.PLAY_IN = int(_num(r["playInTeams"]) or 0)
        if num("draftClassSize") is not None:     # 0: no generated prospects, only players from the other leagues
            DR.DRAFT["class_size"] = num("draftClassSize")
        if (r.get("draftDay") or "").strip():
            DR.DRAFT["day"] = r["draftDay"].strip()
        if (r.get("lotteryDay") or "").strip():
            DR.LOTTERY["day"] = r["lotteryDay"].strip()
        for key, which in (("draftMinAge", "min_age"), ("collegeYears", "college_years"), ("autoEligibleAge", "auto_age")):
            if num(key):
                DR.OUTSIDE[which] = num(key)
        if (r.get("earlyEntryDay") or "").strip():
            DR.OUTSIDE["entry_day"] = r["earlyEntryDay"].strip()
        odds = [_num(x) for x in str(r.get("lotteryOdds") or "").replace(";", ",").split(",")]
        if odds and all(o is not None for o in odds):
            DR.LOTTERY["odds"] = [o * 100 if o < 1 and sum(odds) <= 1.01 else o for o in odds]
        if num("lotteryPicks"):
            DR.LOTTERY["picks"] = num("lotteryPicks")
        if num("lotteryRelegated") is not None:
            DR.LOTTERY["relegated"] = num("lotteryRelegated")
        if num("lotteryRelegatedFloor"):
            DR.LOTTERY["relegated_floor"] = num("lotteryRelegatedFloor")
        rounds = [int(x) for x in str(r.get("importancePlayoffs") or "").replace(";", ",").split(",") if x.strip().isdigit()]
        if rounds:
            hg.IMPORTANCE["playoffs"] = rounds
        v = num("twoWayMaxExperience")
        if v is not None:
            N.TWO_WAY_MAX_EXP = v
        v = num("exhibit10Max")
        if v is not None:
            C.EXHIBIT10_MAX = v
        v = num("twoWayGameLimit")
        if v is not None:
            hg.TWO_WAY_GAMES = v
        v = num("tradablePickYears")
        if v is not None:
            hg.PICK_YEARS = v
        apply_season(hg, C.FIRST_SEASON, league_id, folder)     # this save's first season (later: apply_season again)
        g = _num(r.get("moneyGrowth"))
        if g is not None:
            C.YEARLY_GROWTH = g
    tables = money_tables(money.get(league_id, {}))
    if tables:
        C.MONEY_BY_SEASON.clear()
        for s, t in tables.items():
            C.MONEY_BY_SEASON[s] = {k: t[k] for k in ("cap", "tax", "apron1", "apron2", "minimum_payroll")}
        N.TABLES.clear()
        N.TABLES.update(tables)
        first = tables[min(tables)]
        N._BASE.update(cap=first["cap"], minimum=list(first["minimum"]), maximum=list(first["maximum"]),
                       exceptions=dict(first["exceptions"]), exhibit10=first["exhibit10"], two_way=first["two_way"])
        N.set_season(min(tables))


# ---------------------------------------------------------------------------------------------------------------
# The contract rulebook (top league's row on the leagues tab, and the rookieScale tab):
#   rookieOptionDeadline, optionDeadline       -> when team options on rookie deals / other options are decided
#   rookieRaise                                -> rookie scale raise in years 2 and 3 (year 4 takes the rest)
#   maxYearsCapSpace, maxYearsRoom, maxYearsNonTaxMLE, maxYearsTaxMLE, maxYearsMinimum, maxYearsTwoWay,
#   maxYearsExhibit10, maxYearsFullBird, maxYearsEarlyBird, maxYearsNonBird -> longest deal each way of paying allows
#   holdFullBelowAverage, holdFullAboveAverage, holdEarlyBird, holdNonBird   -> cap hold = last salary x this
#   rookieScale tab: leagueID, pick, year1, fourYearTotal (first-round salaries in the money table's base season)
# ---------------------------------------------------------------------------------------------------------------
def apply_contract_rules(r, folder=None, league_id=None):
    import contracts as C
    import negotiation as N
    import draft as DR
    for key, attr in (("rookieOptionDeadline", "ROOKIE_OPTION_DAY"), ("optionDeadline", "OPTION_DAY")):
        md = _md(r.get(key))
        if md:
            setattr(C, attr, md)
    v = _num(r.get("rookieRaise"))
    if v is not None:
        DR.ROOKIE_RAISE = v / 100 if v > 1 else v
    for key, which in (("maxYearsCapSpace", "space"), ("maxYearsRoom", "room"), ("maxYearsNonTaxMLE", "nontax"),
                       ("maxYearsTaxMLE", "taxpayer"), ("maxYearsMinimum", "minimum"), ("maxYearsTwoWay", "twoWay"),
                       ("maxYearsExhibit10", "exhibit10"), ("maxYearsFullBird", "bird")):
        v = _num(r.get(key))
        if v:
            N.EXCEPTION_YEARS[which] = int(v)
    for key, which in (("maxYearsFullBird", "full"), ("maxYearsEarlyBird", "early"), ("maxYearsNonBird", "non")):
        v = _num(r.get(key))
        if v:
            N.BIRD[which] = int(v)
    for key, which in (("holdFullBelowAverage", "full_low"), ("holdFullAboveAverage", "full_high"),
                       ("holdEarlyBird", "early"), ("holdNonBird", "non")):
        v = _num(r.get(key))
        if v:
            N.HOLD[which] = v
    scale = []
    for row in _rows(os.path.join(folder or os.path.join(HERE, "data"), "rookieScale.csv")):
        try:
            if int(float(row.get("leagueID") or 0)) not in (league_id, 0):
                continue
            scale.append((int(float(row["pick"])), int(float(row["year1"])), int(float(row["fourYearTotal"]))))
        except (ValueError, KeyError):
            continue
    if scale:
        DR.ROOKIE_SCALE = [(y1, total) for _, y1, total in sorted(scale)]


# ---------------------------------------------------------------------------------------------------------------
# League structure: the leagues tab says which league is the top one (leagueType "top": its teams run the cap,
# the draft, free agency, trades and the awards) and which are feeders (leagueType "feeder", parentLeague = the top
# league's id: assignments, two-ways, call-ups, the feeder draft and waivers). Any other type (or blank) is a league
# that just plays its season. Nothing in the code assumes which ids these are.
# ---------------------------------------------------------------------------------------------------------------
_STRUCTURE = None


def structure(folder=None):
    """(top league id, {feeder league id: parent league id})."""
    global _STRUCTURE
    if _STRUCTURE is None or folder:
        leagues, _ = load(folder)
        types = {lid: (r.get("leagueType") or "").strip().lower() for lid, r in leagues.items()}
        top = next((lid for lid in sorted(leagues) if types[lid] == "top"), min(leagues) if leagues else 1)
        feeders = {}
        for lid, r in leagues.items():
            if types[lid] == "feeder":
                try:
                    feeders[lid] = int(float(r.get("parentLeague") or top))
                except ValueError:
                    feeders[lid] = top
        _STRUCTURE = (top, feeders)
    return _STRUCTURE


_PACE = None


def pace(league_id):
    """The leagues tab's pace for a league (1 = NBA speed, 1.05 = 5% more possessions a game). Blank = 1."""
    global _PACE
    if _PACE is None:
        leagues, _ = load()
        _PACE = {lid: (_num(r.get("pace")) or 1.0) for lid, r in leagues.items()}
    return _PACE.get(league_id, 1.0)


_FORMAT = None


def game_format(league_id):
    """How a league's games are played (leagues tab): periods (4 quarters or 2 halves), gameMinutes (regulation),
    foulOut, threePointDistance (feet). Blank = the NBA's 4 x 12, six fouls, 23.75 ft. Overtimes are 5 minutes everywhere."""
    global _FORMAT
    if _FORMAT is None:
        leagues, _ = load()
        _FORMAT = {lid: dict(periods=int(_num(r.get("periods")) or 4), minutes=float(_num(r.get("gameMinutes")) or 48),
                             foul_out=int(_num(r.get("foulOut")) or 6),
                             three_line=float(_num(r.get("threePointDistance")) or 23.75)) for lid, r in leagues.items()}
    return dict(_FORMAT.get(league_id, dict(periods=4, minutes=48.0, foul_out=6, three_line=23.75)))


def three_per_foot():
    """Make % added to threes per foot the line is closer than the NBA's (top league's threePerFoot, in points)."""
    leagues, _ = load()
    import game_sim as sim
    v = _num(leagues.get(sim.top_league(), {}).get("threePerFoot"))
    return 1.0 if v is None else v


_UNDRAFTED = None


def undrafted_cap(league_id):
    """Leagues tab undraftedCap: an undrafted player with no years in this league asks at most this many times
    its minimum (1 = he takes the minimum). Blank = no cap."""
    global _UNDRAFTED
    if _UNDRAFTED is None:
        leagues, _ = load()
        _UNDRAFTED = {lid: _num(r.get("undraftedCap")) for lid, r in leagues.items()}
    return _UNDRAFTED.get(league_id) or None


_STAFF = None


def staff_rules(league_id):
    """Leagues tab maxStaff (head coach included) and staffFill (placeholders' rating in their areas).
    Blank: just a head coach, fill 50."""
    global _STAFF
    if _STAFF is None:
        leagues, _ = load()
        _STAFF = {lid: (int(_num(r.get("maxStaff")) or 1), _num(r.get("staffFill")) or 50.0) for lid, r in leagues.items()}
    return _STAFF.get(league_id, (1, 50.0))


_LEAGUE_ROWS = None


def _leagues():
    """The leagues tab, read once (the staff caps are asked for every possession)."""
    global _LEAGUE_ROWS
    if _LEAGUE_ROWS is None:
        _LEAGUE_ROWS = load()[0]
    return _LEAGUE_ROWS


def scout_cap(league_id):
    """Leagues tab maxScouts: jobs in a team's scouting department (director included). Blank: 0."""
    leagues = _leagues()
    return int(_num(leagues.get(league_id, {}).get("maxScouts")) or 0)


def medical_cap(league_id):
    """Leagues tab maxMedical: jobs in a team's medical staff (head trainer included). Blank: 0."""
    leagues = _leagues()
    return int(_num(leagues.get(league_id, {}).get("maxMedical")) or 0)


def extension_rules(league_id):
    """Leagues tab extensionBar, extensionAge, extensionAgeRate, extensionSpread: who a team wants to extend
    (gm_extensions.ext_chance). bar = extensionBar + extensionAgeRate x (age - extensionAge), no age part before
    extensionAge; his chance = 50% + extensionSpread x (overall + fit - bar). Blank: 83, 28, 1, 8%."""
    row = _leagues().get(league_id, {})
    get = lambda k, d: d if _num(row.get(k)) is None else _num(row.get(k))
    spread = get("extensionSpread", 0.08)
    return (float(get("extensionBar", 83.0)), float(get("extensionAge", 28.0)), float(get("extensionAgeRate", 1.0)),
            spread / 100 if spread > 1 else spread)


def staff_max(league_id):
    """Leagues tab staffMax: the top head coach salary in this league (every staff salary is a share of it).
    Blank: the NBA's $17.5M scaled by the league's cap ratio, or $250K."""
    leagues = _leagues()
    r = leagues.get(league_id, {})
    v = _num(r.get("staffMax"))
    return v if v else 250_000.0


def top_league():
    return structure()[0]


def feeder_leagues():
    return sorted(structure()[1])
