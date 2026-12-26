"""The browser version (built with pygbag, see .github/workflows/build.yml). Same game as hoops_game.py, with an
async main loop so the browser can draw between frames, and no saves. Also runs on a computer: python main.py"""
import asyncio
import sys

import pygame

import hoops_game as HG

LOADING = "Starting your season... this can take a minute or two in the browser."


async def main():
    pygame.init()
    W, H = HG.W, HG.H
    window = pygame.display.set_mode((W, H))      # the page scales the canvas to fit
    pygame.display.set_caption("Hoops Sim")
    font = pygame.font.Font(None, 40)
    # the league loads before the first frame: show something while it does
    window.fill((12, 18, 32))
    window.blit(font.render("Loading the league...", True, (235, 235, 235)), (60, H // 2 - 20))
    pygame.display.flip()
    await asyncio.sleep(0)
    game = HG.Game()
    # picking a team sims the league up to today, which is slow in a browser: draw a message first, then do it
    pick = game.pick_team
    pending = []
    game.pick_team = lambda tid: pending.append(tid)
    clock = pygame.time.Clock()
    while True:
        if pending:
            window.fill((12, 18, 32))
            window.blit(font.render(LOADING, True, (235, 235, 235)), (60, H // 2 - 20))
            pygame.display.flip()
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            pick(pending.pop())
        mouse = pygame.mouse.get_pos()
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit()
                return
            game.handle(event, mouse)
        game.draw(window, mouse)
        pygame.display.flip()
        clock.tick(HG.FPS)
        await asyncio.sleep(0)


asyncio.run(main())
