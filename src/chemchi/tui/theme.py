"""Theme colours, WCAG readability adjustment and summary pane rendering."""
from __future__ import annotations

import re

from rich.console import Group
from rich.table import Table
from rich.text import Text
from textual.app import App
from textual.color import Color

from ..core.report import Line


def pickable_themes(app: App) -> list[str]:
    """The themes the picker offers: every built-in theme except the two
    ANSI ones, whose surface and text are the terminal's own colours, so the
    chart and the geometry pane have no colour of their own to draw with."""
    return sorted(name for name in app.available_themes
                  if not name.startswith("ansi-"))


def _luminance(rgb: tuple[int, int, int]) -> float:
    """The WCAG relative luminance of an sRGB colour (0.0 black, 1.0 white)."""
    channels = []
    for value in rgb:
        c = value / 255
        channels.append(c / 12.92 if c <= 0.03928
                        else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast(a: str, b: str) -> float:
    """The WCAG contrast ratio of two `hex` colours (1.0 to 21.0)."""
    first, second = _luminance(Color.parse(a).rgb), _luminance(Color.parse(b).rgb)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


def readable(hex_color: str, surface_hex: str, minimum: float = 3.0) -> str:
    """`hex_color` made readable on `surface_hex`: the colour unchanged
    when its contrast with the surface is already `minimum`, else stepped
    away from the surface (darkened on a light surface, lightened on a dark
    one) up to 20 times, stopping at the first step that reaches `minimum`."""
    color = Color.parse(hex_color)
    if contrast(color.hex, surface_hex) >= minimum:
        return color.hex
    light_surface = _luminance(Color.parse(surface_hex).rgb) > 0.5
    for _ in range(20):
        color = color.darken(0.05) if light_surface else color.lighten(0.05)
        if contrast(color.hex, surface_hex) >= minimum:
            break
    return color.hex


def theme_palette(app: App) -> dict[str, str]:
    """The style words `core/report.py` uses, mapped to the current theme's
    colours: Rich's `red`, `green`, `yellow` and `cyan` become the
    theme's `error`, `success`, `warning` and `primary`, each made readable
    against the theme's surface."""
    v = app.theme_variables
    return {"red": readable(v["error"], v["surface"]),
            "green": readable(v["success"], v["surface"]),
            "yellow": readable(v["warning"], v["surface"]),
            "cyan": readable(v["primary"], v["surface"])}


def themed(style: str, palette: dict[str, str]) -> str:
    """A style with each of its words that names a palette colour replaced by
    that colour; a word the palette does not know (`bold`, `dim`) stays."""
    return " ".join(palette.get(word, word) for word in style.split())


def themed_markup(markup: str, palette: dict[str, str]) -> str:
    """A Rich markup string from `core/report.py`, with every tag's style
    themed. A bracket escaped as `\\[` is left alone."""
    return re.sub(
        r"(?<!\\)\[(/?)([a-z][a-z #0-9]*)\]",
        lambda m: f"[{m.group(1)}{themed(m.group(2), palette)}]",
        markup,
    )


def summary_renderable(lines: list[Line], palette: dict[str, str]) -> Group:
    """The summary pane's rows as Rich renderables: every labelled row is a
    two-column grid whose value wraps under itself, not under the label."""
    items = []
    for key, segs in lines:
        assembled = [(t, themed(s, palette)) if s else t for t, s in segs]
        if key in ("flag", "crash"):
            items.append(Text.assemble(*assembled))
            continue
        table = Table.grid(padding=0)
        table.add_column(width=9, no_wrap=True)
        table.add_column(ratio=1)
        table.add_row(Text(segs[0][0].rstrip()),
                      Text.assemble(*assembled[1:]))
        items.append(table)
    return Group(*items)
