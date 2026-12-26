"""The phone (calendar screen only): sits in the bottom right corner with its top peeking up. Click it and it slides up, click anywhere
off it and it slides back down. Art: assets/phone/ (phone.png, and app1.png, app2.png ... in order on
the home screen, 3 to a row). APPS says which app file opens what; the others don't do anything yet.

Messages: texts people send you (self.texts: sender, date, body, read), one thread per sender. What they say comes
from the texts tab (texts_table): ownership texts you when you start a save (owners, newSave). Click the home bar at the bottom of the phone to go home."""
import csv
import os
import random

import pygame

from game_common import *

HERE = os.path.dirname(os.path.abspath(__file__))
PHONE_DIR = os.path.join(HERE, "assets", "phone")

PHONE = dict(
    scale=16,          # canvas pixels per phone pixel
    screen=(4, 3, 17, 30),   # the phone art's screen, in phone pixels: x, y, width, height
    content=(7, 31),   # rows of the screen an open app uses (under the notch, above the home bar), in phone pixels
    peek=112,          # how much of the phone shows when it's down (canvas pixels)
    margin=30,         # gap to the right edge, and to the bottom when it's up
    app=60,            # app icon size (canvas pixels, the art is 10x10, so 6x)
    cols=3,            # apps per row
    app_top=5,         # first row of apps, in phone pixels from the top of the screen (under the notch)
    speed=0.25,        # how fast it slides (share of the way per frame)
)
APPS = {2: "messages"}           # app file number -> what it opens

SKY = {(64, 196, 255), (128, 216, 255), (0, 176, 255), (224, 247, 250)}   # the wallpaper's colors in phone.png
APP_BG = (255, 255, 255)
BUBBLE = hex_color("E9E9EB")     # their texts
INK = hex_color("1C1C1E")
SOFT = hex_color("8E8E93")
UNREAD = hex_color("0A84FF")
BADGE = hex_color("FF3B30")



def texts_table():
    """The texts tab: one row per line of a text (textFrom, when, content, if, quotes, responses, quotes2)."""
    path = os.path.join(HERE, "data", "texts.csv")
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if (r.get("textFrom") or "").strip()]


def text_rows(sender, when, vals):
    """The texts tab rows for this sender and moment whose if is true (blank = always), in row order."""
    rows = []
    for r in texts_table():
        if r["textFrom"].strip() != sender or (r.get("when") or "").strip() != when:
            continue
        cond = (r.get("if") or "").strip()
        try:
            if not cond or eval(cond, {"__builtins__": {}}, dict(vals)):
                rows.append(r)
        except Exception as e:          # a typo in the tab: skip the line, say which
            print(f"texts tab: skipped a {sender}/{when} line ({cond}): {e}")
    return rows


def pick_line(cell, vals, rng=random):
    """One of a cell's options (split by |), with {team}, {goals}... filled in."""
    options = [q.strip() for q in (cell or "").split("|") if q.strip()]
    if not options:
        return ""
    try:
        return rng.choice(options).format(**vals).replace("..", ".")     # "Jr.." when a name ends a sentence
    except (KeyError, IndexError, ValueError) as e:
        print(f"texts tab: can't fill in {e} in: {cell}")
        return ""


def build_text(sender, when, vals, col="quotes"):
    """Each matching row adds one line from its column (quotes: their first text, quotes2: their answer)."""
    return " ".join(x for x in (pick_line(r.get(col), vals) for r in text_rows(sender, when, vals)) if x)


def say_goals(goals):
    """Owner goals the way he would put them in a text, like: win 29 games, keep payroll where it is and extend Michael Porter Jr."""
    parts = []
    for g in goals:
        if g.get("kind") == "budget":
            t = "stay within the budget" if "budget" in g["text"].lower() and "add" not in g["text"].lower() \
                else "keep payroll where it is"
        else:
            t = g["text"].split(" (")[0].strip()
            t = t[0].lower() + t[1:] if t[:2] != t[:2].upper() else t      # "Win 29 games" -> "win 29 games"
        parts.append(t)
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


class PhoneMixin:
    # ----- texts -----
    def send_text(self, sender, body, me=False):
        """A text in sender's thread (me: one you sent, on the right)."""
        self.__dict__.setdefault("texts", []).append(dict(sender=sender, date=self.today, body=body, read=me, me=me))

    def start_owner_goals(self):
        """A new save: ownership hands you this season's goals now (not next opening night)."""
        if self.team is None:
            return
        st = self.owners()[self.team]
        if not st["goals"]:
            st["season"], st["goals"] = self.schedule_season(self.schedule), self.make_goals(self.team)

    def owner_welcome_text(self):
        """Ownership's first text when you take the job (texts tab: owners, newSave), with reply buttons."""
        if self.team is None:
            return
        o, (w, l) = self.owner(self.team), self.record()
        goals = self.owners()[self.team]["goals"]
        vals = dict(o, team=self.jersey_team(self.team), city=sim.TEAM_NAMES.get(self.team, ""), owner=o["ownership"],
                    w=w, l=l, games=w + l, pct=w / (w + l) if w + l else 0.0, goals=say_goals(goals))
        self.start_conversation(o["ownership"], "owners", "newSave", vals)

    def start_conversation(self, sender, who, when, vals):
        """Their first text (quotes), and your reply buttons (responses) if the tab has any."""
        rows = text_rows(who, when, vals)
        body = " ".join(x for x in (pick_line(r.get("quotes"), vals) for r in rows) if x)
        if not body:
            return
        self.send_text(sender, body)
        options = [o for r in rows for o in [q.strip() for q in (r.get("responses") or "").split("|")] if o]
        if options:
            self.__dict__.setdefault("text_replies", {})[sender] = dict(
                options=[o.format(**vals) for o in options][:3], who=who, when=when, vals=vals)

    def reply_text(self, sender, i):
        """You tap a reply: it goes in the thread, and they answer (quotes2)."""
        pending = self.__dict__.get("text_replies", {}).pop(sender, None)
        if not pending:
            return
        self.send_text(sender, pending["options"][i], me=True)
        answer = build_text(pending["who"], pending["when"], pending["vals"], col="quotes2")
        if answer:
            self.send_text(sender, answer)
            self.texts[-1]["read"] = True       # you're looking at it

    def threads(self):
        """[(sender, [texts])], newest conversation first."""
        by = {}
        for t in self.__dict__.get("texts", []):
            by.setdefault(t["sender"], []).append(t)
        return sorted(by.items(), key=lambda kv: kv[1][-1]["date"], reverse=True)

    def unread_texts(self):
        return sum(1 for t in self.__dict__.get("texts", []) if not t["read"])

    # ----- art -----
    def _phone_art(self):
        art = self.__dict__.get("_phone_imgs")
        if art is None:
            k = PHONE["scale"]
            raw = pygame.image.load(os.path.join(PHONE_DIR, "phone.png")).convert_alpha()
            body = pygame.transform.scale(raw, (raw.get_width() * k, raw.get_height() * k))
            # an open app: the wallpaper turns white, status lights and home bar go dark so they still show
            sx, sy, sw, sh = PHONE["screen"]
            app_raw = raw.copy()
            for x in range(sx, sx + sw):
                for y in range(sy, sy + sh + 1):
                    c = tuple(app_raw.get_at((x, y)))[:3]
                    if c in SKY:
                        app_raw.set_at((x, y), APP_BG)
                    elif c in ((255, 255, 255), (238, 238, 238)):
                        app_raw.set_at((x, y), INK)
            app_body = pygame.transform.scale(app_raw, body.get_size())
            apps, i = [], 1
            while os.path.exists(os.path.join(PHONE_DIR, f"app{i}.png")):
                img = pygame.image.load(os.path.join(PHONE_DIR, f"app{i}.png")).convert_alpha()
                apps.append(pygame.transform.scale(img, (PHONE["app"], PHONE["app"])))
                i += 1
            art = self.__dict__["_phone_imgs"] = (body, app_body, apps)
        return art

    # ----- clicks -----
    def toggle_phone(self):
        self.phone_open = not self.__dict__.get("phone_open", False)

    def close_phone(self):
        self.phone_open = False

    def phone_go(self, app=None, thread=None):
        self.phone_app, self.phone_thread = app, thread
        if thread is not None:
            for t in self.__dict__.get("texts", []):
                if t["sender"] == thread:
                    t["read"] = True

    # ----- drawing -----
    def draw_phone(self, s, mouse):
        if self.screen != "calendar":      # the phone only lives on the calendar
            self.phone_open = False
            self.__dict__.pop("_phone_y", None)
            return
        body, app_body, apps = self._phone_art()
        k, W, H = PHONE["scale"], s.get_width(), s.get_height()
        x = W - PHONE["margin"] - body.get_width()
        down, up = H - PHONE["peek"], H - PHONE["margin"] - body.get_height()
        is_open = self.__dict__.get("phone_open", False)
        target = up if is_open else down
        y = self.__dict__.get("_phone_y", down)
        y += (target - y) * PHONE["speed"]
        if abs(target - y) < 1:
            y = target
        self._phone_y = y
        rect = pygame.Rect(x, round(y), body.get_width(), body.get_height())
        if not is_open and rect.collidepoint(mouse):
            rect.y -= 12           # lifts a little when you hover it
        if not is_open:
            self.buttons.append((rect.clip(pygame.Rect(0, 0, W, H)), self.toggle_phone))
            if y >= down - 1:      # down: just the top of the phone, and a badge if there's a new text
                s.blit(body, rect.topleft)
                n = self.unread_texts()
                if n:
                    self.phone_badge(s, rect.right - 14, rect.y + 14, n)
                return
        else:
            self.buttons.append((pygame.Rect(0, 0, W, H), self.close_phone))   # clicking off the phone puts it away
            self.buttons.append((rect, lambda: None))                          # clicks on it stay on it
        sx, sy, sw, _ = PHONE["screen"]
        top, bottom = PHONE["content"]
        area = pygame.Rect(rect.x + sx * k, rect.y + top * k, sw * k, (bottom - top) * k)
        app = self.__dict__.get("phone_app")
        if app is None:
            s.blit(body, rect.topleft)
            self.draw_home(s, mouse, rect, apps)
        else:
            s.blit(app_body, rect.topleft)
            if app == "messages":
                self.draw_messages(s, mouse, area)
            if is_open:            # the home bar takes you home
                self.buttons.append((pygame.Rect(rect.x + 8 * k, rect.y + 31 * k, 9 * k, 2 * k), self.phone_go))

    def phone_badge(self, s, cx, cy, n):
        pygame.draw.circle(s, BADGE, (cx, cy), 13)
        text(s, str(n), cx, cy - 13, 15, WHITE, bold=True, align="center", h=26)

    def draw_home(self, s, mouse, rect, apps):
        k = PHONE["scale"]
        sx, sy, sw, _ = PHONE["screen"]
        size, cols = PHONE["app"], PHONE["cols"]
        gap = (sw * k - cols * size) / (cols + 1)
        for i, img in enumerate(apps):
            r, c = divmod(i, cols)
            ax = round(rect.x + sx * k + gap + c * (size + gap))
            ay = round(rect.y + (sy + PHONE["app_top"]) * k + r * (size + gap))
            s.blit(img, (ax, ay))
            app = APPS.get(i + 1)
            if app:
                self.buttons.append((pygame.Rect(ax, ay, size, size), lambda a=app: self.phone_go(a)))
            if app == "messages" and self.unread_texts():
                self.phone_badge(s, ax + size - 4, ay + 4, self.unread_texts())

    def draw_messages(self, s, mouse, area):
        thread = self.__dict__.get("phone_thread")
        pad = 12
        if thread is None:
            text(s, "Messages", area.x + pad, area.y + 4, 26, INK, bold=True)
            yy = area.y + 46
            for sender, texts in self.threads():
                row = pygame.Rect(area.x, yy, area.width, 64)
                if row.bottom > area.bottom:
                    break
                if row.collidepoint(mouse):
                    pygame.draw.rect(s, hex_color("F2F2F7"), row)
                last = texts[-1]
                if any(not t["read"] for t in texts):
                    pygame.draw.circle(s, UNREAD, (row.x + 9, row.y + 17), 5)
                when = f"{last['date'].strftime('%b')} {last['date'].day}"
                wd = text(s, when, row.right - pad, row.y + 9, 13, SOFT, align="right")
                text(s, clip(sender, 16, row.width - 18 - pad - wd - 8, True), row.x + 18, row.y + 7, 16, INK, bold=True)
                lines = wrap(("You: " if last.get("me") else "") + last["body"], 14, row.width - 18 - pad)
                for j, ln in enumerate(lines[:2]):
                    if j == 1 and len(lines) > 2:
                        ln = clip(ln + " ...", 14, row.width - 18 - pad)
                    text(s, ln, row.x + 18, row.y + 27 + 16 * j, 14, SOFT)
                pygame.draw.line(s, hex_color("E5E5EA"), (row.x + 18, row.bottom - 1), (row.right, row.bottom - 1))
                self.buttons.append((row, lambda t=sender: self.phone_go("messages", t)))
                yy += 64
            if not self.__dict__.get("texts"):
                text(s, "No messages", area.centerx, area.y + 120, 15, SOFT, align="center")
            return
        # one conversation: back arrow, who it is, their texts (newest at the bottom)
        back = pygame.Rect(area.x, area.y, 40, 36)
        text(s, "<", back.x + pad, back.y, 24, UNREAD, bold=True, h=back.height)
        self.buttons.append((back, lambda: self.phone_go("messages")))
        text(s, clip(thread, 15, area.width - 90, True), area.centerx, area.y, 15, INK, bold=True, align="center", h=36)
        pygame.draw.line(s, hex_color("E5E5EA"), (area.x, area.y + 38), (area.right, area.y + 38))
        texts = next((t for snd, t in self.threads() if snd == thread), [])
        width = int(area.width * 0.78)
        blocks, last_day = [], None
        for t in texts:
            if t["date"] != last_day:
                blocks.append(("day", f"{t['date'].strftime('%b')} {t['date'].day}, {t['date'].year}", False))
                last_day = t["date"]
            blocks.append(("text", wrap(t["body"], 14, width - 24), t.get("me", False)))
        heights = [22 if kind == "day" else 18 * len(v) + 20 for kind, v, _ in blocks]

        # your reply buttons, at the bottom
        pending = self.__dict__.get("text_replies", {}).get(thread)
        buttons = []
        if pending:
            yb = area.bottom - 6
            for i, opt in reversed(list(enumerate(pending["options"]))):
                lines = wrap(opt, 13, area.width - 2 * pad - 20)
                r = pygame.Rect(area.x + pad, yb - (16 * len(lines) + 14), area.width - 2 * pad, 16 * len(lines) + 14)
                buttons.append((r, lines, i))
                yb = r.y - 6
            reply_top = yb - 4
        else:
            reply_top = area.bottom

        view = pygame.Rect(area.x, area.y + 40, area.width, reply_top - area.y - 40)
        yy = min(view.y + 8, view.bottom - 8 - sum(heights))      # too long: the newest stay in view
        old = s.get_clip()
        s.set_clip(view)
        for (kind, v, me), h in zip(blocks, heights):
            if kind == "day":
                text(s, v, area.centerx, yy + 2, 12, SOFT, align="center")
            else:
                bw = max(font(14).size(ln)[0] for ln in v) + 24
                bx = area.right - pad - bw if me else area.x + pad
                bubble = pygame.Rect(bx, yy, bw, h - 6)
                pygame.draw.rect(s, UNREAD if me else BUBBLE, bubble, border_radius=14)
                for j, ln in enumerate(v):
                    text(s, ln, bubble.x + 12, bubble.y + 7 + 18 * j, 14, WHITE if me else INK)
            yy += h
        s.set_clip(old)
        for r, lines, i in buttons:
            hover = r.collidepoint(mouse)
            pygame.draw.rect(s, hex_color("EAF3FF") if hover else APP_BG, r, border_radius=12)
            pygame.draw.rect(s, UNREAD, r, 2, border_radius=12)
            for j, ln in enumerate(lines):
                text(s, ln, r.centerx, r.y + 7 + 16 * j, 13, UNREAD, bold=True, align="center")
            self.buttons.append((r, lambda t=thread, n=i: self.reply_text(t, n)))
