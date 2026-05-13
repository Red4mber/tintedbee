# TintedBee

A MusicBee skin generator. Point it at a [base16](https://github.com/tinted-theming/home) color scheme and it renders a complete `TintedBee.xml` skin — colors, borders, and all icons.

Icons are rendered from a Nerd Font installed on your system, so they match whatever font you use in your terminal.

---

## Requirements

- Python 3.10+
- [uv](https://docs.astral.sh/uv/) (or pip)
- A [Nerd Font](https://www.nerdfonts.com/) TTF installed (auto-detected, or pass `--font`)

---

## Installation

```bash
git clone ...
cd Carbonbee
uv sync
```

---

## Usage

### Render a skin

```bash
uv run generate.py
```

Uses `colorschemes/oxocarbon-dark.yaml` by default. Output: `TintedBee.xml`.

```bash
uv run generate.py --palette colorschemes/my-theme.yaml --output ~/MusicBee/Skins/TintedBee.xml
```

### Preview glyphs before rendering

Renders a PNG grid of every icon used in the template, each in its actual palette color. Run this after changing `--font` or editing the template to verify coverage.

```bash
uv run generate.py --test-font preview.png
uv run generate.py --test-font preview.png --font "JetBrainsMono"
```

### All options

```
--palette PATH    Base16 YAML palette  (default: colorschemes/oxocarbon-dark.yaml)
--output PATH     Output XML path, or - for stdout  (default: TintedBee.xml)
--template PATH   Jinja2 template  (default: TintedBee.xml.j2)
--images DIR      User image directory  (default: images/)
--font FONT       Nerd Font family name or TTF path  (default: auto-detect)
--test-font PATH  Write glyph preview PNG and exit
--extract [XML]   Reverse-engineer a rendered XML back into a .j2 template
```

---

## Color schemes

Any base16 YAML is accepted — both the flat format (top-level `base00`…`base0F` keys) and the nested format (`palette:` key). A large collection is available from [tinted-theming/tinted-schemes](https://github.com/tinted-theming/tinted-schemes).

The base16 slots map to semantic names used in the template:

| Slot | Name | Role |
|---|---|---|
| base00 | `bg_deep` | Deepest background |
| base01 | `bg_base` | Base background |
| base02 | `bg_elevated` | Elevated / selected |
| base03 | `bg_subtle` | Subtle highlight |
| base04 | `fg_dim` | Dimmed foreground |
| base05 | `fg_main` | Main foreground |
| base06 | `fg_bright` | Bright foreground |
| base07 | `accent_teal` | |
| base08 | `accent_cyan` | |
| base09 | `accent_blue` | |
| base0A | `accent_pink` | |
| base0B | `accent_blue2` | |
| base0C | `accent_pink2` | |
| base0D | `accent_green` | |
| base0E | `accent_purple` | |
| base0F | `accent_lblue` | |

---

## User images

Drop image files into `images/`. The filename (without extension) must match the MusicBee element ID exactly — e.g. `SplashScreen.png`. Files in `images/` override the auto-generated fallback for any element.

Currently only `SplashScreen` has no auto-generated fallback and must be provided manually.

---

## Template authoring

The template (`TintedBee.xml.j2`) is Jinja2. Color variables and an `images` object are available in scope.

### `images.get(name, default="")`

Returns a base64-encoded image from `images/`. Validates the size and resizes with LANCZOS if it doesn't match the required dimensions for that element.

```jinja2
{{ images.get("SplashScreen", "") }}
```

### `images.generate(glyph, color, font=None, size=(16,16))`

Renders a single glyph onto a transparent RGBA canvas and returns it as base64.

```jinja2
{{ images.generate("fa-heart", accent_pink) }}
{{ images.generate("fa-th", fg_main, size=(28, 20)) }}
{{ images.generate("fa-music", accent_teal, font="IosevkaTerm") }}
```

**Glyph formats accepted:**

| Format | Example | Notes |
|---|---|---|
| Font glyph name | `"fa-heart"` | Looked up in the font's cmap at startup |
| Backslash escape | `""` | Resolved to the codepoint |
| Hex notation | `"U+F004"` | Case-insensitive |
| Literal character | `""` | Passed through as-is |

Use `--test-font` to verify that your chosen font has the glyphs you need before rendering.

### `images.solid(color, size)`

Returns a solid-color RGB PNG. Used for border elements.

```jinja2
{{ images.solid(bg_deep, size=(1, 28)) }}
```

### Color filter

Colors are passed as `"R,G,B"` strings. The `argb` filter converts to MusicBee's `A,R,G,B` format:

```jinja2
{{ fg_main | argb(255) }}   {# → "255,R,G,B" #}
```
