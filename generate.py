#!/usr/bin/env python3
"""
generate.py — TintedBee MusicBee skin generator

Render mode (default):
    python generate.py [--palette YAML] [--images DIR] [--output XML] [--template PATH]

Extract mode — builds the .j2 template from the current rendered XML:
    python generate.py --extract [XML] [--palette YAML] [--template OUT]

Font test mode — preview all glyphs used in the template:
    python generate.py --test-font OUTPUT.png [--font FONT] [--palette YAML]

Requirements: pyyaml, jinja2, pillow
"""

import argparse
import base64
import io
import re
import subprocess
import sys
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader

# ── Palette mapping ────────────────────────────────────────────────────────────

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

    Supports both the common scheme format (colors under a 'palette' key)
    and the legacy flat format (colors as top-level keys).
    """
    with open(path) as f:
        data = yaml.safe_load(f)
    colors = data.get("palette", data)
    return {name: hex_to_rgb(colors[slot]) for slot, name in SLOT_MAP.items()}


# ── Images ─────────────────────────────────────────────────────────────────────

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp"}

# Elements with documented strict pixel dimensions.
# images.get() warns and resizes user files that don't match.
REQUIRED_SIZES: dict[str, tuple[int, int]] = {
    "FormBorderTop":              (1,  28),
    "FormBorderTopLeft":          (5,  28),
    "FormBorderTopRight":         (5,  28),
    "FormBorderLeft":             (4,  1),
    "FormBorderRight":            (4,  1),
    "FormBorderBottomLeft":       (4,  4),
    "FormBorderBottomRight":      (4,  4),
    "FormBorderBottom":           (1,  4),
    "PanelLayout":                (28, 20),
    "PanelLayoutDisabled":        (28, 20),
    "AudiobooksIcon":             (16, 16),
    "BookmarksIcon":              (16, 16),
    "DownloadsIcon":              (16, 16),
    "EditSave":                   (16, 16),
    "InboxIcon":                  (16, 16),
    "MiniPlayerNowPlaying":       (16, 16),
    "MiniPlayerNowPlayingBright": (16, 16),
    "MusicLibrary":               (16, 16),
    "MusicLibraryInTab":          (16, 16),
    "PanelBack":                  (16, 16),
    "PanelBackDisabled":          (16, 16),
    "PanelBookmark":              (16, 16),
    "PanelForward":               (16, 16),
    "PanelForwardDisabled":       (16, 16),
    "PanelNewTab":                (16, 16),
    "PanelRefresh":               (16, 16),
    "PanelStop":                  (16, 16),
    "PlayHistoryIcon":            (16, 16),
    "PlayingTrack":               (16, 16),
    "PlayingTrackInTab":          (16, 16),
    "PlaylistAutoIcon":           (16, 16),
    "PlaylistAutoDjIcon":         (16, 16),
    "PlaylistIcon":               (16, 16),
    "PlaylistMixerIcon":          (16, 16),
    "PlaylistNowPlayingIcon":     (16, 16),
    "PodcastsIcon":               (16, 16),
    "RadioIcon":                  (16, 16),
    "SearchResultsIcon":          (16, 16),
    "TrackSearchIcon":            (16, 16),
    "UpcomingReleasesIcon":       (16, 16),
    "VideoIcon":                  (16, 16),
    "Visualiser":                 (16, 16),
}


# ── Font resolution ────────────────────────────────────────────────────────────

_NERD_FONT_CANDIDATES = [
    "/usr/share/fonts/TTF/JetBrainsMonoNLNerdFontPropo-Bold.ttf",
    "/usr/share/fonts/TTF/IosevkaTermNerdFont-Medium.ttf",
    "/usr/share/fonts/TTF/UbuntuNerdFont-Regular.ttf",
    "/usr/share/fonts/TTF/BlexMonoNerdFontPropo-Regular.ttf",
]


def _resolve_font(arg: str | None) -> str:
    if arg:
        p = Path(arg)
        if p.exists():
            return str(p)
        try:
            out = subprocess.run(
                ["fc-match", f"{arg}:fontformat=TrueType", "--format=%{file}"],
                capture_output=True, text=True, check=True,
            ).stdout.strip()
            if out and Path(out).exists():
                return out
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass
        print(f"Warning: font '{arg}' not found, falling back to auto-detect", file=sys.stderr)

    for candidate in _NERD_FONT_CANDIDATES:
        if Path(candidate).exists():
            return candidate

    raise SystemExit(
        "No NerdFont TTF found. Install a Nerd Font or pass one with --font.\n"
        "  By name:  --font JetBrainsMono\n"
        "  By path:  --font /path/to/font.ttf"
    )


# ── ImageRenderer ──────────────────────────────────────────────────────────────

class ImageRenderer:
    """Passed as `images` into the Jinja2 template context."""

    def __init__(self, images_dir: Path, default_font_path: str):
        self._font_path = default_font_path
        self._cache: dict = {}
        self._user_files: dict[str, Path] = {}

        if images_dir.is_dir():
            for f in sorted(images_dir.iterdir()):
                if f.suffix.lower() in IMAGE_EXTS:
                    self._user_files[f.stem] = f

    def get(self, name: str, default: str = "") -> str:
        """Return base64 of a user-provided image file, or default."""
        f = self._user_files.get(name)
        if f is None:
            return default

        key = ("get", name)
        if key in self._cache:
            return self._cache[key]

        from PIL import Image

        img = Image.open(f)
        req = REQUIRED_SIZES.get(name)
        if req and img.size != req:
            print(
                f"Warning: {f.name} is {img.size[0]}×{img.size[1]}, "
                f"expected {req[0]}×{req[1]} — resizing",
                file=sys.stderr,
            )
            img = img.resize(req, Image.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        result = base64.b64encode(buf.getvalue()).decode("ascii")
        self._cache[key] = result
        return result

    def generate(
        self,
        glyph: str,
        color: str,
        font: str | None = None,
        size: tuple[int, int] = (16, 16),
    ) -> str:
        """Render a NerdFont glyph onto a transparent RGBA canvas."""
        font_path = _resolve_font(font) if font else self._font_path
        key = ("gen", glyph, color, font_path, size)
        if key in self._cache:
            return self._cache[key]

        from PIL import Image, ImageDraw, ImageFont

        w, h = size
        r, g, b = map(int, color.split(","))
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        font_size = int(min(w, h) * 0.8)
        fnt = ImageFont.truetype(font_path, font_size)
        bbox = draw.textbbox((0, 0), glyph, font=fnt)
        x = (w - (bbox[2] - bbox[0])) // 2 - bbox[0]
        y = (h - (bbox[3] - bbox[1])) // 2 - bbox[1]
        draw.text((x, y), glyph, fill=(r, g, b, 255), font=fnt)

        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        result = base64.b64encode(buf.getvalue()).decode("ascii")
        self._cache[key] = result
        return result

    def solid(self, color: str, size: tuple[int, int]) -> str:
        """Return a solid-color RGB PNG."""
        key = ("solid", color, size)
        if key in self._cache:
            return self._cache[key]

        from PIL import Image

        w, h = size
        r, g, b = map(int, color.split(","))
        img = Image.new("RGB", (w, h), (r, g, b))
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        result = base64.b64encode(buf.getvalue()).decode("ascii")
        self._cache[key] = result
        return result


# ── Rendering ──────────────────────────────────────────────────────────────────


def render(template_path: str, colors: dict, images: ImageRenderer) -> str:
    p = Path(template_path)
    env = Environment(
        loader=FileSystemLoader(str(p.parent)),
        keep_trailing_newline=True,
        autoescape=False,
    )
    env.filters["argb"] = lambda rgb, alpha: f"{alpha},{rgb}"
    return env.get_template(p.name).render(**colors, images=images)


# ── Font test ──────────────────────────────────────────────────────────────────

# Planned FA4.7 glyphs, label → char. Used by --test-font before the template
# has images.generate() calls, and as a reference for template authoring.
_PLANNED_GLYPHS: dict[str, str] = {
    "heart":          "",  # fa-heart
    "heart-o":        "",  # fa-heart-o
    "times":          "",  # fa-times (close ×)
    "minus":          "",  # fa-minus
    "win-max":        "",  # fa-window-maximize
    "win-restore":    "",  # fa-window-restore
    "question":       "",  # fa-question-circle
    "angle-left":     "",  # fa-angle-left
    "angle-right":    "",  # fa-angle-right
    "stop":           "",  # fa-stop
    "refresh":        "",  # fa-refresh
    "plus":           "",  # fa-plus
    "bookmark":       "",  # fa-bookmark
    "th":             "",  # fa-th (grid)
    "music":          "",  # fa-music
    "headphones":     "",  # fa-headphones
    "download":       "",  # fa-download
    "inbox":          "",  # fa-inbox
    "history":        "",  # fa-history
    "list":           "",  # fa-list
    "random":         "",  # fa-random (shuffle)
    "play":           "",  # fa-play
    "podcast":        "",  # fa-podcast
    "radio-tower":    "",  # fa-broadcast-tower
    "search":         "",  # fa-search
    "calendar":       "",  # fa-calendar
    "video":          "",  # fa-video-camera
    "save":           "",  # fa-save (floppy)
    "check":          "",  # fa-check
    "spinner":        "",  # fa-spinner
    "user":           "",  # fa-user
}


def render_font_test(
    template_path: str, font_path: str, colors: dict, out_path: str
) -> None:
    """Render a preview grid of glyphs.

    Uses glyphs found via images.generate() in the template when available,
    otherwise falls back to _PLANNED_GLYPHS.
    """
    from PIL import Image, ImageDraw, ImageFont

    content = Path(template_path).read_text(encoding="utf-8")
    template_glyphs = sorted(set(re.findall(r'images\.generate\("([^"]+)"', content)))

    if template_glyphs:
        glyph_items = [(g, g) for g in template_glyphs]
    else:
        glyph_items = [(label, ch) for label, ch in _PLANNED_GLYPHS.items()]

    cell_w, cell_h = 56, 56
    label_h = 14
    cols = 8
    rows = (len(glyph_items) + cols - 1) // cols
    img_w = cols * cell_w
    img_h = rows * (cell_h + label_h) + 8

    bg = colors.get("bg_deep", "30,30,30")
    fg = colors.get("fg_main", "200,200,200")
    r_bg, g_bg, b_bg = map(int, bg.split(","))
    r_fg, g_fg, b_fg = map(int, fg.split(","))

    img = Image.new("RGB", (img_w, img_h), (r_bg, g_bg, b_bg))
    draw = ImageDraw.Draw(img)
    glyph_font = ImageFont.truetype(font_path, 32)
    try:
        label_font = ImageFont.truetype(font_path, 8)
    except Exception:
        label_font = ImageFont.load_default()

    for i, (label, glyph) in enumerate(glyph_items):
        col = i % cols
        row = i // cols
        cx = col * cell_w
        cy = row * (cell_h + label_h)

        bbox = draw.textbbox((0, 0), glyph, font=glyph_font)
        gx = cx + (cell_w - (bbox[2] - bbox[0])) // 2 - bbox[0]
        gy = cy + (cell_h - (bbox[3] - bbox[1])) // 2 - bbox[1]
        draw.text((gx, gy), glyph, fill=(r_fg, g_fg, b_fg), font=glyph_font)

        draw.text((cx + 2, cy + cell_h + 1), label[:10], fill=(r_fg, g_fg, b_fg), font=label_font)

    img.save(out_path)
    print(f"Font test → {out_path}  ({len(glyph_items)} glyphs)", file=sys.stderr)


# ── Template extraction ────────────────────────────────────────────────────────

_ARGB_ALPHAS = (255, 220, 200, 125, 90)


def extract_template(source_xml: str, template_out: str, colors: dict) -> None:
    """Convert a rendered skin XML → Jinja2 template."""
    content = Path(source_xml).read_text(encoding="utf-8")

    # Step 1: RGBA (R,G,B,A — alpha last, e.g. ArtworkFrame bdr)
    for name, rgb in colors.items():
        content = re.sub(
            rf'(?<=["\s]){re.escape(rgb)},(\d+)(?=["\s])',
            lambda m, n=name: f"{{{{ {n} }}}},{m.group(1)}",
            content,
        )

    # Step 2: ARGB and plain RGB, longest strings first
    subs: list[tuple[str, str]] = []
    for name, rgb in colors.items():
        for alpha in _ARGB_ALPHAS:
            subs.append((f"{alpha},{rgb}", f"{{{{ {name} | argb({alpha}) }}}}"))
        subs.append((rgb, f"{{{{ {name} }}}}"))
    subs.sort(key=lambda x: len(x[0]), reverse=True)
    for old, new in subs:
        content = content.replace(f'"{old}"', f'"{new}"')

    # Step 3: Image elements → images.get() placeholders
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
    ap = argparse.ArgumentParser(description="TintedBee MusicBee skin generator")
    ap.add_argument(
        "--palette",
        default="colorschemes/oxocarbon-dark.yaml",
        help="Base16 YAML palette (default: %(default)s)",
    )
    ap.add_argument(
        "--images",
        default="images",
        help="User image directory (default: %(default)s)",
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
        "--font",
        default=None,
        metavar="FONT",
        help="NerdFont family name or TTF path (default: auto-detect)",
    )
    ap.add_argument(
        "--extract",
        nargs="?",
        const="TintedBee.xml",
        metavar="XML",
        help="Build template from XML (default: TintedBee.xml) instead of rendering",
    )
    ap.add_argument(
        "--test-font",
        metavar="OUTPUT",
        help="Render a glyph preview PNG and exit",
    )
    args = ap.parse_args()

    colors = load_palette(args.palette)

    if args.extract is not None:
        extract_template(args.extract, args.template, colors)
        return

    font_path = _resolve_font(args.font)

    if args.test_font:
        render_font_test(args.template, font_path, colors, args.test_font)
        return

    images = ImageRenderer(Path(args.images), font_path)
    result = render(args.template, colors, images)

    if args.output == "-":
        sys.stdout.write(result)
    else:
        Path(args.output).write_text(result, encoding="utf-8")
        print(f"Skin written → {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
