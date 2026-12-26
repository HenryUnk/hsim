"""Player faces: 40x40 pixel art, stacked in layers, scaled up crisp.

Parts: assets/faces/<layer>/<number>.png (body, head, nose, eyes, mouth, beard, hair, accessory; drawn in that order, all 40x40 so
they line up; the body is the same for everyone). The players tab says which part each player has (head, nose, eyes, mouth, hair, beard, accessory: the file's number,
blank = none; head, nose, eyes and mouth default to 1 once he has any look at all).

Colors: a part is drawn in three grays (#404040 dark, #808080 medium, #C0C0C0 light) wherever it should be colored;
the game paints them in his colors. The head, nose and mouth (lips) in his skinTone (skinTones tab), the hair and
beard in his hairColor (hairColors tab), and the jersey's white (body) in his team's primary color: each row is the dark, medium and light shade. Anything else (outlines, eyes, accessories like the headband) stays
as drawn. skinTone / hairColor can be the row's number or its name.
A player with no look set (every appearance column blank) has no face. Players the game makes up (draft prospects,
walk-ons, fill-ins) get a random one when they're made (random_look)."""
import csv
import os
import random

import pygame

from game_common import W, H, text, CARD, PAGE_BG, HEADER_BG, LINE, TEXT, SOFT, BUTTON, BUTTON_HOVER, WHITE

HERE = os.path.dirname(os.path.abspath(__file__))
FACE_DIR = os.path.join(HERE, "assets", "faces")
SIZE = 40
LAYERS = ("body", "head", "nose", "eyes", "mouth", "beard", "hair", "accessory")     # body under the head (his arms are on the head layer)
COLOR_OF = {"head": "skinTone", "nose": "skinTone", "mouth": "skinTone", "beard": "hairColor", "hair": "hairColor"}
JERSEY_KEY = (255, 255, 255)     # white on the body = his team's primary color (no team: gray)
NO_TEAM = (138, 138, 138)
KEYS = ((64, 64, 64), (128, 128, 128), (192, 192, 192))      # the grays that get painted
DEFAULT_ONE = ("head", "nose", "eyes", "mouth")


def _hex(v):
    v = (v or "").strip().lstrip("#")
    try:
        return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def _ramps(name, key):
    """{"3": (dark, medium, light), "brown": ...} from data/<name>.csv: by number and by name."""
    out = {}
    try:
        with open(os.path.join(HERE, "data", f"{name}.csv"), newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                ramp = tuple(_hex(r.get(k)) for k in ("dark", "medium", "light"))
                if None in ramp:
                    continue
                out[(r.get(key) or "").strip()] = ramp
                out[(r.get("name") or "").strip().lower()] = ramp
    except OSError:
        pass
    return out


RAMPS = {"skinTone": _ramps("skinTones", "skinTone"), "hairColor": _ramps("hairColors", "hairColor")}
_parts, _faces = {}, {}


def _part(layer, num):
    """The part's 40x40 image (None if there's no such file)."""
    key = (layer, num)
    if key not in _parts:
        path = os.path.join(FACE_DIR, layer, f"{num}.png")
        img = None
        if os.path.exists(path):
            img = pygame.image.load(path)
            try:
                img = img.convert_alpha()
            except pygame.error:          # no window yet
                pass
        _parts[key] = img
    return _parts[key]


def _paint(img, ramp, keys=KEYS):
    """A copy with the key colors (the three grays) swapped for the ramp's shades."""
    out = img.copy()
    swap = dict(zip(keys, ramp))
    for y in range(out.get_height()):
        for x in range(out.get_width()):
            c = out.get_at((x, y))
            if c.a and (c.r, c.g, c.b) in swap:
                r, g, b = swap[(c.r, c.g, c.b)]
                out.set_at((x, y), (r, g, b, c.a))
    return out


# ----- making a look for a player who has none -----
# (choice, weight) lists. Skin tones 1-2 / 3-9 pick from different hair styles; hair color goes by skin tone too.
NOSE = [("1", 70), ("2", 30)]
EYES = [("1", 60), ("2", 40)]
MOUTH = [("1", 80), ("2", 10), ("3", 10)]
HAIR_LIGHT = ["", "1", "3", "6", "9"]                                        # skin tones 1-2 ("" = bald)
HAIR_DARK = ["", "2", "3", "4", "5", "7", "8", "9", "10", "11", "12"]       # skin tones 3-9
COLOR_LIGHT = [("1", 1), ("2", 1), ("3", 1), ("4", 1), ("5", 1), ("6", 1)]  # skin 1-2: any but grey/white
COLOR_MID = [("1", 24.25), ("2", 24.25), ("3", 24.25), ("4", 24.25), ("5", 1.5), ("6", 1.5)]   # skin 3-5: 3% red/blonde
COLOR_DEEP = [("1", 49), ("2", 49), ("5", 2)]                               # skin 6-9: 2% blonde
BEARD_NONE = 50          # % with no beard (the rest: any beard)
ACCESSORY = 15           # % with a headband


def _pick(rng, pairs):
    return rng.choices([c for c, _ in pairs], [w for _, w in pairs])[0]


def random_look(pid=None):
    """A random look {field: value}. Same player id, same look."""
    rng = random.Random(pid)
    skin = rng.randint(1, 9)
    beards = sorted(os.listdir(os.path.join(FACE_DIR, "beard")))
    return dict(
        skinTone=str(skin),
        nose=_pick(rng, NOSE), eyes=_pick(rng, EYES), mouth=_pick(rng, MOUTH),
        hair=rng.choice(HAIR_LIGHT if skin <= 2 else HAIR_DARK),
        hairColor=_pick(rng, COLOR_LIGHT if skin <= 2 else COLOR_MID if skin <= 5 else COLOR_DEEP),
        beard="" if rng.random() * 100 < BEARD_NONE else rng.choice(beards).split(".")[0],
        accessory="1" if rng.random() * 100 < ACCESSORY else "")


def look(p):
    """{layer: part number, "skinTone": .., "hairColor": ..} or None if he has no look set."""
    info = p.info
    vals = {k: (info.get(k) or "").strip() for k in ("skinTone", "head", "nose", "eyes", "mouth", "hair", "hairColor", "beard", "accessory")}
    if not any(vals.values()):
        return None
    for k in DEFAULT_ONE:
        vals[k] = vals[k] or "1"
    vals["body"] = "1"          # everyone has the same body (assets/faces/body/1.png) for now
    vals["jersey"] = _jersey(p)
    return vals


def _jersey(p):
    """His team's primary color as a hex string (the cache key), gray with no team."""
    import game_sim as sim
    from game_common import team_color
    c = team_color(p.team) if p.team in sim.TEAM_NAMES else NO_TEAM
    return "%02X%02X%02X" % tuple(c[:3])


def face(p, scale=3):
    """His face as a surface (SIZE*scale square), or None."""
    lk = look(p)
    if lk is None:
        return None
    key = (tuple(sorted(lk.items())), scale)
    if key not in _faces:
        canvas = pygame.Surface((SIZE, SIZE), pygame.SRCALPHA)
        for layer in LAYERS:
            if not lk.get(layer):
                continue
            img = _part(layer, lk[layer])
            if img is None:
                continue
            if layer == "body":
                jersey = tuple(int(lk["jersey"][i:i + 2], 16) for i in (0, 2, 4))
                canvas.blit(_paint(img, (jersey,), (JERSEY_KEY,)), (0, 0))
                continue
            col = COLOR_OF.get(layer)
            ramp = RAMPS[col].get(lk.get(col, "")) or RAMPS[col].get(lk.get(col, "").lower()) if col else None
            canvas.blit(_paint(img, ramp) if ramp else img, (0, 0))
        _faces[key] = pygame.transform.scale(canvas, (SIZE * scale, SIZE * scale))     # nearest: stays crisp
    return _faces[key]


def draw_face(s, p, x, y, scale=3):
    """Draw his face at (x, y); returns its width (0 if he has none)."""
    img = face(p, scale)
    if img is None:
        return 0
    s.blit(img, (x, y))
    return img.get_width()


# ---------------------------------------------------------------------------
# In-game editor: "Edit look" on a player's page. Changes stay in the save (the sheet is where looks start).
# No head option here: head comes from the players tab (blank = 1).
# ---------------------------------------------------------------------------
FIELDS = (("skinTone", "Skin tone"), ("nose", "Nose"), ("eyes", "Eyes"), ("mouth", "Mouth"), ("hair", "Hair"),
          ("hairColor", "Hair color"), ("beard", "Beard"), ("accessory", "Accessory"))


def _color_options(name, key):
    try:
        with open(os.path.join(HERE, "data", f"{name}.csv"), newline="", encoding="utf-8") as f:
            return [((r.get(key) or "").strip(), (r.get("name") or "").strip()) for r in csv.DictReader(f)
                    if (r.get(key) or "").strip()]
    except OSError:
        return []


def options(field):
    """[(value, label)] for one look field, in order (hair and beard start with none)."""
    if field == "skinTone":
        return _color_options("skinTones", "skinTone")
    if field == "hairColor":
        return _color_options("hairColors", "hairColor")
    folder = os.path.join(FACE_DIR, field)
    nums = sorted((f[:-4] for f in os.listdir(folder) if f.endswith(".png") and f[:-4].isdigit()), key=int) \
        if os.path.isdir(folder) else []
    out = [(n, n) for n in nums]
    return ([("", "None")] + out) if field in ("hair", "beard", "accessory") else out


class _Look:
    """Stand-in player for the editor's option tiles (just what face() reads)."""
    def __init__(self, info, team):
        self.info, self.team = info, team


class FaceEditorMixin:
    def open_look_editor(self, p):
        """Start editing his look (a player with none starts from the first of everything, no hair or beard)."""
        if look(p) is None:
            for field, _ in FIELDS:
                opts = options(field)
                p.info[field] = opts[0][0] if opts and field not in ("hair", "beard", "accessory") else ""
        self.look_editing = p
        self.look_tab = getattr(self, "look_tab", None) or FIELDS[0][0]

    def step_look(self, p, field, step):
        opts = options(field)
        if not opts:
            return
        now = (p.info.get(field) or "").strip()
        vals = [v for v, _ in opts]
        i = vals.index(now) if now in vals else next((k for k, (_, lab) in enumerate(opts) if lab.lower() == now.lower()), -1)
        p.info[field] = vals[(i + step) % len(vals)]

    def look_button(self, s, mouse, p, rect):
        self.button(s, mouse, rect, "Edit look", lambda: self.open_look_editor(p), HEADER_BG, LINE, TEXT, 15)
        if getattr(self, "look_editing", None) is p:
            self.overlays.append(lambda: self.draw_look_editor(s, self._real_mouse, p))

    def draw_look_editor(self, s, mouse, p):
        """Full-page look editor: pick a part on the left, then click any option on the right.
        Every option is drawn on his own face, so you see exactly what you'd get."""
        s.fill(PAGE_BG)
        self.buttons.append((pygame.Rect(0, 0, W, H), lambda: None))       # clicks don't reach the page underneath
        tab = getattr(self, "look_tab", None) or FIELDS[0][0]
        text(s, f"{p.name}: look", 40, 28, 30, TEXT, bold=True)
        text(s, "Saved with this game. New parts: assets/faces/<part>/<number>.png. Colors: skinTones / hairColors tabs.",
             40, 70, 14, SOFT)

        # left: his face now, big
        preview = pygame.Rect(40, 110, SIZE * 8, SIZE * 8)
        pygame.draw.rect(s, CARD, preview, border_radius=12)
        draw_face(s, p, preview.x, preview.y, 8)
        self.button(s, mouse, (40, preview.bottom + 24, 152, 46), "Done",
                    lambda: setattr(self, "look_editing", None), BUTTON, BUTTON_HOVER, WHITE, 17)
        self.button(s, mouse, (208, preview.bottom + 24, 152, 46), "No face",
                    lambda: self.clear_look(p), HEADER_BG, LINE, TEXT, 16)

        # middle: the parts, each with what he has now
        x0, y = preview.right + 32, 110
        for field, label in FIELDS:
            opts = dict(options(field))
            now = (p.info.get(field) or "").strip()
            shown = opts.get(now) or next((lab for v, lab in opts.items() if lab.lower() == now.lower()), now or "None")
            r = pygame.Rect(x0, y, 230, 54)
            on = field == tab
            pygame.draw.rect(s, BUTTON if on else (LINE if r.collidepoint(mouse) else CARD), r, border_radius=8)
            text(s, label, r.x + 16, r.y, 17, WHITE if on else TEXT, bold=True, h=r.height)
            text(s, shown, r.right - 16, r.y, 15, WHITE if on else SOFT, align="right", h=r.height)
            self.buttons.append((r, lambda f=field: setattr(self, "look_tab", f)))
            y += 62

        # right: every option for that part, on his face
        gx = x0 + 230 + 32
        tile_w, tile_h, gap, sc = 136, 164, 12, 3
        cols = max(1, (W - 40 - gx + gap) // (tile_w + gap))
        now = (p.info.get(tab) or "").strip()
        base = dict(p.info)
        if look(p) is None:            # no face yet: show the options on a plain default face
            for f, _ in FIELDS:
                o = options(f)
                base[f] = o[0][0] if o and f not in ("hair", "beard", "accessory") else ""
        for i, (val, lab) in enumerate(options(tab)):
            r = pygame.Rect(gx + (i % cols) * (tile_w + gap), 110 + (i // cols) * (tile_h + gap), tile_w, tile_h)
            picked = val == now or (val and lab.lower() == now.lower())
            pygame.draw.rect(s, CARD, r, border_radius=10)
            if picked or r.collidepoint(mouse):
                pygame.draw.rect(s, BUTTON if picked else LINE, r, 3, border_radius=10)
            info = dict(base)
            info[tab] = val
            img = face(_Look(info, p.team), sc)
            if img is not None:
                s.blit(img, (r.centerx - img.get_width() // 2, r.y + 8))
            text(s, lab, r.centerx, r.bottom - 30, 15, TEXT, bold=picked, align="center", h=24)
            self.buttons.append((r, lambda v=val: self.pick_look(p, tab, v)))

    def pick_look(self, p, field, value):
        if look(p) is None:            # first pick on a faceless player: start him from the defaults
            for f, _ in FIELDS:
                o = options(f)
                p.info[f] = o[0][0] if o and f not in ("hair", "beard", "accessory") else ""
        p.info[field] = value

    def clear_look(self, p):
        for field in [f for f, _ in FIELDS] + ["head"]:
            p.info[field] = ""
        self.look_editing = None
