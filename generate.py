#!/usr/bin/env python3
"""
generate.py — TintedBee MusicBee skin generator

Render mode (default):
    python generate.py [--palette YAML] [--images DIR] [--output XML] [--template PATH]

Extract mode — builds the .j2 template from the current rendered XML:
    python generate.py --extract [XML] [--palette YAML] [--template OUT]

Requirements: pyyaml, jinja2, pillow
"""

import argparse
import base64
import io
import re
import sys
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader

# ── Palette mapping ────────────────────────────────────────────────────────────

# base16 slot → semantic variable name used in the template
SLOT_MAP = {
    "base00": "bg_deep",
    "base01": "bg_base",
    "base02": "bg_elevated",
    "base03": "bg_subtle",
    "base04": "fg_dim",
    "base05": "fg_main",
    "base06": "fg_bright",
    "base07": "accent_teal",
    "base08": "accent_cyan",
    "base09": "accent_blue",
    "base0A": "accent_pink",
    "base0B": "accent_blue2",
    "base0C": "accent_pink2",
    "base0D": "accent_green",
    "base0E": "accent_purple",
    "base0F": "accent_lblue",
}


def hex_to_rgb(h: str) -> str:
    h = h.lstrip("#")
    return f"{int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)}"


def load_palette(path: str) -> dict:
    """Return {semantic_name: 'R,G,B'} from a base16 YAML file.

    Supports both the current common scheme format (colors under a 'palette' key)
    and the legacy flat format (colors as top-level keys).
    """
    with open(path) as f:
        data = yaml.safe_load(f)
    colors = data.get("palette", data)
    return {name: hex_to_rgb(colors[slot]) for slot, name in SLOT_MAP.items()}


# ── Images ─────────────────────────────────────────────────────────────────────

# Solid-color border image dimensions: element_id → (width_px, height_px)
BORDER_SIZES = {
    "FormBorderTop": (1, 28),
    "FormBorderTopLeft": (5, 28),
    "FormBorderTopRight": (5, 28),
    "FormBorderLeft": (4, 1),
    "FormBorderRight": (4, 1),
    "FormBorderBottomLeft": (4, 4),
    "FormBorderBottomRight": (4, 4),
    "FormBorderBottom": (1, 4),
}

# Map lowercase filename stems → the element IDs they supply.
# One file can satisfy multiple element IDs (e.g. close.png → both button states).
FILE_TO_ELEMENTS: dict[str, list[str]] = {
    "splashscreen": ["SplashScreen"],
    "close": ["FormCloseButton", "FormCloseHighlightButton"],
    "maximize": ["FormMaximiseButton", "FormMaximiseHighlightButton"],
    "minimize": ["FormMinimiseButton", "FormMinimiseHighlightButton"],
    "restore": ["FormRestoreButton", "FormRestoreHighlightButton"],
    "lastfmlove": ["LastFmLove"],
    "lastfmnotlove": ["LastFmNotLove"],
    "lastfmloveselected": ["LastFmLoveSelected"],
    "playerlastfmlove": ["PlayerLastFmLove"],
    "playerlastfmnotlove": ["PlayerLastFmNotLove"],
    "miniplayerlastfmnotlove": ["MiniPlayerLastFmNotLove"],
    "miniplayerlastfmlove": ["MiniPlayerLastFmLove"],
    "miniplayerlastfmlovebright": ["MiniPlayerLastFmLoveBright"],
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp"}


def _solid_png_b64(width: int, height: int, rgb_str: str) -> str:
    """Return a base64-encoded solid-color PNG (requires Pillow)."""
    from PIL import Image

    r, g, b = map(int, rgb_str.split(","))
    img = Image.new("RGB", (width, height), (r, g, b))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def load_images(images_dir: str, colors: dict) -> dict:
    """
    Return {element_id: base64_string} for all image elements.

    Priority:
      1. Files in images_dir whose lowercase stem matches a FILE_TO_ELEMENTS key
         (or an exact element ID, case-insensitive).
      2. Border images auto-generated from bg_deep using Pillow.
    """
    result: dict[str, str] = {}

    dir_path = Path(images_dir)
    if dir_path.is_dir():
        for f in sorted(dir_path.iterdir()):
            if f.suffix.lower() not in IMAGE_EXTS:
                continue
            b64 = base64.b64encode(f.read_bytes()).decode("ascii")
            stem = f.stem.lower()
            targets = FILE_TO_ELEMENTS.get(stem, [])
            if not targets:
                # Fall back to using the stem as the element ID directly
                targets = [f.stem]
            for elem_id in targets:
                result[elem_id] = b64

    bg = colors.get("bg_deep", "0,0,0")
    for elem_id, (w, h) in BORDER_SIZES.items():
        if elem_id not in result:
            result[elem_id] = _solid_png_b64(w, h, bg)

    return result


# ── Rendering ──────────────────────────────────────────────────────────────────


def render(template_path: str, colors: dict, images: dict) -> str:
    p = Path(template_path)
    env = Environment(
        loader=FileSystemLoader(str(p.parent)),
        keep_trailing_newline=True,
        autoescape=False,
    )
    # Filter: {{ some_rgb | argb(alpha) }} → "alpha,R,G,B"
    env.filters["argb"] = lambda rgb, alpha: f"{alpha},{rgb}"
    return env.get_template(p.name).render(**colors, images=images)


# ── Template extraction ────────────────────────────────────────────────────────

# ARGB alpha prefixes to detect (A,R,G,B format used by MetroButton etc.)
_ARGB_ALPHAS = (255, 220, 200, 125, 90)


def extract_template(source_xml: str, template_out: str, colors: dict) -> None:
    """
    Convert a rendered skin XML → Jinja2 template by substituting known
    color values with {{ variable }} placeholders.

    Handles three color formats found in MusicBee skin XML:
      • R,G,B          plain color attribute  → {{ name }}
      • A,R,G,B        ARGB (MetroButton)     → {{ name | argb(A) }}
      • R,G,B,A        RGBA (ArtworkFrame)    → {{ name }},A
    """
    content = Path(source_xml).read_text(encoding="utf-8")

    # ── Step 1: RGBA  (R,G,B,digits  — alpha last, e.g. ArtworkFrame bdr) ──
    # Must run before plain-RGB replacements to avoid partial clobbering.
    for name, rgb in colors.items():
        content = re.sub(
            rf'(?<=["\s]){re.escape(rgb)},(\d+)(?=["\s])',
            lambda m, n=name: f"{{{{ {n} }}}},{m.group(1)}",
            content,
        )

    # ── Step 2: ARGB and plain RGB, longest strings first ──────────────────
    subs: list[tuple[str, str]] = []
    for name, rgb in colors.items():
        for alpha in _ARGB_ALPHAS:
            subs.append((f"{alpha},{rgb}", f"{{{{ {name} | argb({alpha}) }}}}"))
        subs.append((rgb, f"{{{{ {name} }}}}"))
    subs.sort(key=lambda x: len(x[0]), reverse=True)

    for old, new in subs:
        content = content.replace(f'"{old}"', f'"{new}"')

    # ── Step 3: Image elements — replace base64 body with images.get() call ─
    # Matches elements that have their content on separate lines (not self-closing).
    def _replace_img(m: re.Match) -> str:
        eid = m.group(1)
        return f'<element id="{eid}">\n{{{{ images.get("{eid}", "") }}}}\n</element>'

    content = re.sub(
        r'<element id="([^"]+)">\n[\s\S]*?\n</element>',
        _replace_img,
        content,
    )

    Path(template_out).write_text(content, encoding="utf-8")
    print(f"Template written → {template_out}", file=sys.stderr)


# ── CLI ────────────────────────────────────────────────────────────────────────


def main() -> None:
    ap = argparse.ArgumentParser(description="Carbonbee MusicBee skin generator")
    ap.add_argument(
        "--palette",
        default="colorschemes/oxocarbon-dark.yaml",
        help="Base16 YAML palette (default: %(default)s)",
    )
    ap.add_argument(
        "--images",
        default="images",
        help="Source image directory (default: %(default)s)",
    )
    ap.add_argument(
        "--template",
        default="TintedBee.xml.j2",
        help="Jinja2 template file (default: %(default)s)",
    )
    ap.add_argument(
        "--output",
        default="TintedBee.xml",
        help="Output XML path, or - for stdout (default: %(default)s)",
    )
    ap.add_argument(
        "--extract",
        nargs="?",
        const="TintedBee.xml",
        metavar="XML",
        help="Build template from XML (default: TintedBee.xml) instead of rendering",
    )
    args = ap.parse_args()

    colors = load_palette(args.palette)

    if args.extract is not None:
        extract_template(args.extract, args.template, colors)
        return

    images = load_images(args.images, colors)
    result = render(args.template, colors, images)

    if args.output == "-":
        sys.stdout.write(result)
    else:
        Path(args.output).write_text(result, encoding="utf-8")
        print(f"Skin written → {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
