"""Click play: pick two teams by number and sim a game (or a bunch of them).

Uses everything in game_sim.py, so any change there shows up here.
"""
import os

import game_sim as g

HERE = os.path.dirname(os.path.abspath(__file__))


def ask_team(prompt, teams, taken=None):
    while True:
        raw = input(prompt).strip()
        if raw.isdigit() and int(raw) in teams and int(raw) != taken:
            return int(raw)
        if raw.isdigit() and int(raw) == taken:
            print("  Pick a different team.")
        else:
            print("  Type one of the team numbers above.")


def main():
    league = g.League(os.path.join(HERE, "data", "players.csv"), os.path.join(HERE, "data", "statImpact.csv"))
    teams = sorted({p.team for p in league.players if p.team != 0})
    print("\nTeams:")
    for t in teams:
        coach = league.coaches.get(t)
        print(f"  {t}  {g.TEAM_NAMES.get(t, f'Team {t}')}" + (f"  ({coach.name})" if coach else ""))
    print()
    home = ask_team("Home team number: ", teams)
    away = ask_team("Away team number: ", teams, taken=home)
    raw = input("How many games? (Enter for 1): ").strip()
    n = int(raw) if raw.isdigit() and int(raw) > 0 else 1
    print()
    if n == 1:
        game = g.Game(league, home, away).play()
        game.print_pbp()
        game.print_box()
    else:
        g.many(league, home, away, n, None)
    input("\nPress Enter to close.")


if __name__ == "__main__":
    main()
