from __future__ import annotations

import asyncio
import io
import math
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from core.config import NAME_WORLD

if TYPE_CHECKING:
    from services.seed_finder import PinRecord, StructureHit

MAP_WIDTH = 1054
MAP_HEIGHT = 798

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
FONT_TITLE = DATA_DIR / "fonts" / "mc-ten-lowercase-alt.ttf"
FONT_BODY = DATA_DIR / "fonts" / "Minecraft.ttf"
COMPASS_PATH = DATA_DIR / "static" / "img" / "overworld_0_0_2048(1).png"

PANEL_WIDTH = 308
PANEL_HEADER = 56
PANEL_LINE = 20
PANEL_HEADER_COLOR = (47, 1, 89, 255)
PANEL_BODY_COLOR = (194, 181, 209, 255)
MAX_LEGEND_STRUCTURES = 3
MAX_LEGEND_PINS = 10

BIOME_COLORS: dict[str, tuple[int, int, int]] = {
    "ocean": (0, 0, 112),
    "deep_ocean": (0, 0, 48),
    "warm_ocean": (0, 0, 172),
    "lukewarm_ocean": (0, 0, 144),
    "cold_ocean": (32, 32, 112),
    "frozen_ocean": (112, 112, 214),
    "deep_warm_ocean": (0, 0, 80),
    "deep_lukewarm_ocean": (0, 0, 64),
    "deep_cold_ocean": (32, 32, 56),
    "deep_frozen_ocean": (64, 64, 144),
    "river": (0, 0, 255),
    "frozen_river": (160, 160, 255),
    "beach": (250, 222, 85),
    "snowy_beach": (250, 240, 192),
    "stony_shore": (162, 162, 132),
    "plains": (141, 179, 96),
    "sunflower_plains": (181, 219, 136),
    "meadow": (96, 164, 69),
    "forest": (5, 102, 33),
    "flower_forest": (45, 142, 73),
    "birch_forest": (48, 116, 68),
    "old_growth_birch_forest": (88, 156, 108),
    "dark_forest": (64, 81, 26),
    "pale_garden": (105, 109, 149),
    "cherry_grove": (255, 145, 200),
    "taiga": (11, 106, 95),
    "snowy_taiga": (49, 85, 74),
    "old_growth_pine_taiga": (89, 102, 81),
    "old_growth_spruce_taiga": (129, 142, 121),
    "grove": (71, 114, 108),
    "snowy_plains": (255, 255, 255),
    "ice_spikes": (180, 220, 220),
    "snowy_slopes": (196, 196, 196),
    "jagged_peaks": (220, 220, 200),
    "frozen_peaks": (176, 179, 206),
    "stony_peaks": (123, 143, 116),
    "windswept_hills": (96, 96, 96),
    "windswept_gravelly_hills": (136, 136, 136),
    "windswept_forest": (91, 115, 82),
    "desert": (250, 148, 24),
    "savanna": (189, 178, 95),
    "savanna_plateau": (167, 157, 100),
    "windswept_savanna": (229, 218, 135),
    "badlands": (217, 69, 21),
    "wooded_badlands": (176, 151, 101),
    "eroded_badlands": (255, 109, 61),
    "jungle": (80, 123, 10),
    "sparse_jungle": (96, 147, 15),
    "bamboo_jungle": (132, 149, 0),
    "swamp": (7, 249, 178),
    "mangrove_swamp": (44, 204, 142),
    "mushroom_fields": (255, 0, 255),
    "dripstone_caves": (78, 48, 18),
    "lush_caves": (40, 60, 0),
    "deep_dark": (3, 31, 41),
    # Biomas sem cor na paleta de referência
    "dappled_forest": (92, 128, 52),
    "ice_caves": (150, 200, 220),
    "sulfur_caves": (190, 180, 70),
}

UNKNOWN_BIOME_COLOR = (128, 128, 128)

PIN_DIAMOND_COLORS: tuple[tuple[int, int, int, int], ...] = (
    (34, 211, 238, 255),   # ciano
    (250, 204, 21, 255),   # amarelo
    (74, 222, 128, 255),   # verde
    (244, 114, 182, 255),  # rosa
    (167, 139, 250, 255),  # roxo
    (251, 146, 60, 255),   # laranja
)


@dataclass(frozen=True)
class BiomeSample:
    x: int
    z: int
    biome: str


def extract_biome_name(payload: Any) -> str | None:
    if isinstance(payload, str):
        val = payload.strip()
        return val or None
    if isinstance(payload, dict):
        for key in ("biome", "name", "type", "id"):
            val = payload.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
            if isinstance(val, dict):
                nested = extract_biome_name(val)
                if nested:
                    return nested
        data = payload.get("data") or payload.get("result")
        if data is not None:
            return extract_biome_name(data)
    return None


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size=size)


def _font_for(text: str, size: int = 16) -> ImageFont.FreeTypeFont:
    # Minecraft.ttf não possui acentos; nesses casos usa a mc-ten
    return _font(FONT_BODY if text.isascii() else FONT_TITLE, size)


def _biome_color(name: str) -> tuple[int, int, int]:
    key = name.strip().lower().replace("minecraft:", "")
    return BIOME_COLORS.get(key, UNKNOWN_BIOME_COLOR)


def _pin_diamond_color(pin: PinRecord) -> tuple[int, int, int, int]:
    key = f"{pin.name}:{pin.author_id}".encode("utf-8")
    idx = sum(key) % len(PIN_DIAMOND_COLORS)
    return PIN_DIAMOND_COLORS[idx]


def _get_pin_icon_url(pin: PinRecord) -> str:
    for attr in ("icon_url", "pin_icon_url"):
        val = getattr(pin, attr, "")
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _fetch_icon_sync(url: str, target_size: int = 24) -> Image.Image | None:
    """Baixa e normaliza um ícone PNG (idealmente 16x16 ou 32x32 transparente)."""
    if not url.startswith(("http://", "https://")):
        return None
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "LobinhoDiscordBot/1.0"},
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            raw = resp.read()
        img = Image.open(io.BytesIO(raw)).convert("RGBA")
        # Mantém pixel-art nítida ao escalar para 20-24px
        img = img.resize((target_size, target_size), Image.Resampling.NEAREST)
        return img
    except Exception:
        return None


def _fetch_icon_sync(url: str, target_size: int = 24) -> Image.Image | None:
    """Baixa e normaliza um ícone PNG (idealmente 16x16 ou 32x32 transparente)."""
    if not url.startswith(("http://", "https://")):
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "LobinhoDiscordBot/1.0"})
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            raw = resp.read()
        img = Image.open(io.BytesIO(raw)).convert("RGBA")
        return img.resize((target_size, target_size), Image.Resampling.NEAREST)
    except Exception:
        return None


# Ícones 8x8 das estruturas: "#" contorno, "o" preenchimento
_ICON_SHAPES: dict[str, tuple[str, ...]] = {
    "house": ("...##...", "..#oo#..", ".#oooo#.", "########", ".#oooo#.", ".#o##o#.", ".#o##o#.", ".######."),
    "temple": ("...##...", "...##...", "..#oo#..", "..#oo#..", ".#oooo#.", ".#o##o#.", "#oo##oo#", "########"),
    "portal": (".######.", ".#oooo#.", ".#o..o#.", ".#o..o#.", ".#o..o#.", ".#o..o#.", ".#oooo#.", ".######."),
    "ship": ("...#....", "...##...", "...###..", "...#....", "########", "#oooooo#", ".#oooo#.", "..####.."),
    "chest": ("........", ".######.", "#oooooo#", "########", "#oo##oo#", "#oooooo#", "########", "........"),
    "mark": ("..####..", ".#oooo#.", "#oo##oo#", "#o####o#", "#o####o#", "#oo##oo#", ".#oooo#.", "..####.."),
}

_STRUCTURE_ICONS: dict[str, tuple[str, tuple[int, int, int]]] = {
    "village": ("house", (245, 158, 11)),
    "igloo": ("house", (225, 240, 250)),
    "witch": ("house", (150, 90, 190)),
    "mansion": ("house", (140, 90, 50)),
    "camp": ("house", (170, 190, 90)),
    "outpost": ("temple", (150, 150, 160)),
    "temple": ("temple", (230, 200, 110)),
    "pyramid": ("temple", (230, 200, 110)),
    "monument": ("temple", (60, 190, 180)),
    "portal": ("portal", (160, 70, 230)),
    "city": ("portal", (40, 130, 140)),
    "ship": ("ship", (170, 120, 70)),
    "treasure": ("chest", (250, 204, 21)),
    "mine": ("chest", (160, 160, 160)),
    "trial": ("chest", (230, 120, 60)),
}


def _structure_icon(name: str, size: int) -> Image.Image:
    key = name.lower()
    shape, color = next(
        (style for word, style in _STRUCTURE_ICONS.items() if word in key),
        ("mark", (235, 235, 235)),
    )
    icon = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    pixels = icon.load()
    for y, row in enumerate(_ICON_SHAPES[shape]):
        for x, char in enumerate(row):
            if char == "#":
                pixels[x, y] = (20, 16, 28, 255)
            elif char == "o":
                pixels[x, y] = (*color, 255)
    return icon.resize((size, size), Image.Resampling.NEAREST)


def _pin_marker(pin: PinRecord, icons: dict[str, Image.Image], size: int) -> Image.Image:
    icon = icons.get(pin.name)
    if icon is not None:
        return icon.resize((size, size), Image.Resampling.NEAREST)
    marker = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    mid, end = size // 2, size - 1
    ImageDraw.Draw(marker).polygon(
        [(mid, 0), (end, mid), (mid, end), (0, mid)],
        fill=_pin_diamond_color(pin),
        outline=(15, 23, 42, 255),
    )
    return marker


def _load_compass(size: int = 80) -> Image.Image:
    img = Image.open(COMPASS_PATH).convert("RGBA")
    img = img.crop(img.getchannel("A").getbbox())

    # Preenche de branco o miolo vazado, como na referência
    padded = Image.new("L", (img.width + 2, img.height + 2), 0)
    padded.paste(img.getchannel("A").point(lambda a: 255 if a > 127 else 0), (1, 1))
    ImageDraw.floodfill(padded, (0, 0), 128)
    inner = padded.crop((1, 1, img.width + 1, img.height + 1)).point(lambda v: 255 if v == 0 else 0)
    base = Image.new("RGBA", img.size, (0, 0, 0, 0))
    base.paste((255, 255, 255, 255), (0, 0), inner)
    base.alpha_composite(img)
    base = base.resize((size, size), Image.Resampling.LANCZOS)

    # Contorno claro para não sumir sobre biomas escuros
    framed = Image.new("RGBA", (size + 6, size + 6), (0, 0, 0, 0))
    framed.paste(base, (3, 3))
    halo = framed.getchannel("A").filter(ImageFilter.MaxFilter(5))
    result = Image.new("RGBA", framed.size, (255, 255, 255, 0))
    result.putalpha(halo)
    result.alpha_composite(framed)
    return result


def _biome_layer(samples: list[BiomeSample], min_x: float, min_z: float, bpp: float) -> Image.Image:
    size = (MAP_WIDTH, MAP_HEIGHT)
    fill = (*UNKNOWN_BIOME_COLOR, 255)
    if not samples:
        return Image.new("RGBA", size, fill)

    xs = sorted({s.x for s in samples})
    zs = sorted({s.z for s in samples})
    step = min((b - a for a, b in zip(xs, xs[1:])), default=16)
    x0, z0 = xs[0], zs[0]
    cols = (xs[-1] - x0) // step + 1
    rows = (zs[-1] - z0) // step + 1

    grid = Image.new("RGBA", (cols, rows), fill)
    pixels = grid.load()
    for s in samples:
        pixels[(s.x - x0) // step, (s.z - z0) // step] = (*_biome_color(s.biome), 255)

    ratio = bpp / step
    return grid.transform(
        size,
        Image.Transform.AFFINE,
        (ratio, 0, (min_x - x0) / step + 0.5, 0, ratio, (min_z - z0) / step + 0.5),
        resample=Image.Resampling.NEAREST,
        fillcolor=fill,
    )


def _draw_grid(canvas: Image.Image, min_x: float, min_z: float, bpp: float) -> None:
    spacing = next((s for s in (128, 256, 512, 1024, 2048, 4096) if s / bpp >= 90), 8192)
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    for vertical, start, length in ((True, min_x, MAP_WIDTH), (False, min_z, MAP_HEIGHT)):
        value = math.ceil(start / spacing) * spacing
        while value < start + length * bpp:
            pos = round((value - start) / bpp)
            line = [(pos, 0), (pos, MAP_HEIGHT)] if vertical else [(0, pos), (MAP_WIDTH, pos)]
            is_axis = value == 0
            draw.line(line, fill=(0, 0, 0, 120 if is_axis else 65), width=3 if is_axis else 1)
            draw.line(line, fill=(255, 255, 255, 120 if is_axis else 55), width=1)
            value += spacing

    canvas.alpha_composite(overlay)


def _draw_origin(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    draw.ellipse([x - 9, y - 9, x + 9, y + 9], fill=(15, 20, 28, 220))
    draw.ellipse([x - 7, y - 7, x + 7, y + 7], outline=(255, 255, 255, 255), width=2)
    draw.ellipse([x - 2, y - 2, x + 2, y + 2], fill=(255, 255, 255, 255))


def _overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> int:
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _draw_label(
    draw: ImageDraw.ImageDraw,
    px: int,
    py: int,
    text: str,
    occupied: list[tuple[int, int, int, int]],
) -> None:
    """Posiciona o rótulo ao redor do marcador, no lado com menor sobreposição."""
    font = _font_for(text)
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    w, h = right - left + 10, bottom - top + 8

    options = (
        (px + 15, py - h // 2),
        (px - 15 - w, py - h // 2),
        (px - w // 2, py + 15),
        (px - w // 2, py - 15 - h),
        (px + 10, py + 10),
        (px - 10 - w, py - 10 - h),
    )
    boxes = []
    for x, y in options:
        x = max(2, min(MAP_WIDTH - w - 2, x))
        y = max(2, min(MAP_HEIGHT - h - 2, y))
        boxes.append((x, y, x + w, y + h))

    box = min(boxes, key=lambda b: sum(_overlap(b, other) for other in occupied))
    occupied.append(box)
    draw.rectangle(box, fill=(20, 12, 34, 215))
    draw.text((box[0] + 5 - left, box[1] + 4 - top), text, font=font, fill=(255, 255, 255, 255))


def _fit_text(draw: ImageDraw.ImageDraw, name: str, suffix: str, max_width: int) -> str:
    text = f"{name}{suffix}"
    while len(name) > 1 and draw.textlength(text, font=_font_for(text)) > max_width:
        name = name[:-1]
        text = f"{name}...{suffix}"
    return text


def _display_name(name: str) -> str:
    return name.replace("_", " ").title()


def _panel_rows(
    hits: list[StructureHit],
    pins: list[PinRecord],
    allow_structures: bool,
    pin_icons: dict[str, Image.Image],
) -> list[tuple[Image.Image | None, str, str]]:
    """Linhas da legenda no formato (ícone, texto, sufixo com coordenadas)."""
    rows: list[tuple[Image.Image | None, str, str]] = [(None, "Legenda:", "")]

    if allow_structures:
        for hit in hits[:MAX_LEGEND_STRUCTURES]:
            rows.append((_structure_icon(hit.name, 16), _display_name(hit.name), f" ({hit.x}, {hit.z})"))
        if not hits:
            rows.append((None, "Nenhuma estrutura", ""))
        elif len(hits) > MAX_LEGEND_STRUCTURES:
            rows.append((None, f"+{len(hits) - MAX_LEGEND_STRUCTURES}", ""))

    rows.append((None, "WAYPOINT (PINS)", ""))
    for pin in pins[:MAX_LEGEND_PINS]:
        rows.append((_pin_marker(pin, pin_icons, 16), pin.name, f" ({pin.x}, {pin.z})"))
    if not pins:
        rows.append((None, "Nenhum pin salvo", ""))
    elif len(pins) > MAX_LEGEND_PINS:
        rows.append((None, f"+{len(pins) - MAX_LEGEND_PINS}", ""))

    return rows


def _draw_panel(canvas: Image.Image, rows: list[tuple[Image.Image | None, str, str]]) -> None:
    draw = ImageDraw.Draw(canvas)
    draw.fontmode = "1"
    left = MAP_WIDTH - PANEL_WIDTH
    height = PANEL_HEADER + len(rows) * PANEL_LINE + 6

    draw.rectangle([left, 0, MAP_WIDTH, PANEL_HEADER - 1], fill=PANEL_HEADER_COLOR)
    draw.rectangle([left, PANEL_HEADER, MAP_WIDTH, height], fill=PANEL_BODY_COLOR)

    title = str(NAME_WORLD)
    size = 28
    while size > 14 and draw.textlength(title, font=_font(FONT_TITLE, size)) > PANEL_WIDTH - 20:
        size -= 2
    center = left + PANEL_WIDTH // 2
    draw.text(
        (center, PANEL_HEADER // 2),
        title,
        font=_font(FONT_TITLE, size),
        fill=(255, 255, 255, 255),
        anchor="mm",
    )

    for index, (icon, name, suffix) in enumerate(rows):
        y = PANEL_HEADER + 2 + index * PANEL_LINE
        icon_space = 22 if icon is not None else 0
        text = _fit_text(draw, name, suffix, PANEL_WIDTH - 16 - icon_space)
        font = _font_for(text)
        x = center - int(draw.textlength(text, font=font) + icon_space) // 2
        if icon is not None:
            canvas.alpha_composite(icon, (x, y + 2))
        draw.text((x + icon_space, y + PANEL_LINE // 2), text, font=font, fill=PANEL_HEADER_COLOR, anchor="lm")


def _render_sync(
    *,
    center_x: int,
    center_z: int,
    radius: int,
    samples: list[BiomeSample],
    hits: list[StructureHit],
    pins: list[PinRecord],
    allow_structures: bool = True,
    pin_icons: dict[str, Image.Image] | None = None,
) -> bytes:
    # Mesma escala nos dois eixos: o raio define a altura, a largura se estende
    bpp = max(1, radius * 2) / MAP_HEIGHT
    min_x = center_x - bpp * MAP_WIDTH / 2
    min_z = center_z - bpp * MAP_HEIGHT / 2
    icons = pin_icons or {}

    def to_px(wx: float, wz: float) -> tuple[int, int]:
        return int((wx - min_x) / bpp), int((wz - min_z) / bpp)

    def inside(px: int, py: int) -> bool:
        return 0 <= px < MAP_WIDTH and 0 <= py < MAP_HEIGHT

    def distance(item: Any) -> float:
        return math.hypot(item.x - center_x, item.z - center_z)

    hits = sorted(hits, key=distance) if allow_structures else []
    pins = sorted((p for p in pins if inside(*to_px(p.x, p.z))), key=distance)
    hits = [h for h in hits if inside(*to_px(h.x, h.z))]

    canvas = _biome_layer(samples, min_x, min_z, bpp)
    _draw_grid(canvas, min_x, min_z, bpp)

    rows = _panel_rows(hits, pins, allow_structures, icons)
    panel_box = (MAP_WIDTH - PANEL_WIDTH, 0, MAP_WIDTH, PANEL_HEADER + len(rows) * PANEL_LINE + 6)
    compass = _load_compass()
    compass_box = (14, 14, 14 + compass.width, 14 + compass.height)

    draw = ImageDraw.Draw(canvas, "RGBA")
    draw.fontmode = "1"
    origin_x, origin_y = to_px(center_x, center_z)
    _draw_origin(draw, origin_x, origin_y)

    markers = [(to_px(p.x, p.z), _pin_marker(p, icons, 24), p.name[:18], p.x, p.z) for p in pins]
    markers += [
        (to_px(h.x, h.z), _structure_icon(h.name, 24), _display_name(h.name), h.x, h.z) for h in hits
    ]

    occupied = [panel_box, compass_box, (origin_x - 10, origin_y - 10, origin_x + 10, origin_y + 10)]
    occupied += [(px - 12, py - 12, px + 12, py + 12) for (px, py), *_ in markers]

    # Ícones primeiro; pins têm prioridade na escolha da posição do rótulo
    for (px, py), icon, *_ in reversed(markers):
        canvas.paste(icon, (px - icon.width // 2, py - icon.height // 2), icon)
    for (px, py), _, name, wx, wz in markers:
        _draw_label(draw, px, py, f"{name} ({wx}, {wz})", occupied)

    _draw_panel(canvas, rows)
    canvas.alpha_composite(compass, compass_box[:2])

    if not samples:
        _draw_label(draw, MAP_WIDTH // 2, MAP_HEIGHT - 40, "Sem amostras de bioma da API", [])

    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


async def render_overworld_map(
    *,
    seed: str,
    edition: str,
    version: str,
    center_x: int,
    center_z: int,
    radius: int,
    samples: list[BiomeSample],
    hits: list[StructureHit],
    pins: list[PinRecord],
    allow_structures: bool = True,
) -> bytes:
    def _load_icons_sync() -> dict[str, Image.Image]:
        icons: dict[str, Image.Image] = {}
        for pin in pins:
            url = _get_pin_icon_url(pin)
            if not url:
                continue
            img = _fetch_icon_sync(url, target_size=24)
            if img is not None:
                icons[pin.name] = img
        return icons

    pin_icons = await asyncio.to_thread(_load_icons_sync)

    return await asyncio.to_thread(
        _render_sync,
        center_x=center_x,
        center_z=center_z,
        radius=radius,
        samples=samples,
        hits=hits,
        pins=pins,
        allow_structures=allow_structures,
        pin_icons=pin_icons,
    )