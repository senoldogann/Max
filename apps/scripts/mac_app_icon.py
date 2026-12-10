"""Build the macOS app icon set from the square avatar.

macOS icons sit on a transparent 1024 px canvas as an 824 px rounded square, and the asset
catalog needs every size from 16 to 1024 px. Run from the repository root after the avatar
changes:

    uv run --with pillow apps/scripts/mac_app_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

SOURCE = Path("assets/brand/avatar/max-avatar-1024.png")
OUTPUT = Path("apps/mac/Assets.xcassets/AppIcon.appiconset")
CANVAS = 1024
ARTWORK = 824
RADIUS = 185
SUPERSAMPLE = 4
POINT_SIZES = (16, 32, 128, 256, 512)


def rounded_artwork(source: Image.Image) -> Image.Image:
    """The avatar scaled into the macOS icon grid and clipped to its rounded square."""
    artwork = source.convert("RGBA").resize((ARTWORK, ARTWORK), Image.Resampling.LANCZOS)
    big = ARTWORK * SUPERSAMPLE
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big - 1, big - 1), RADIUS * SUPERSAMPLE, fill=255)
    artwork.putalpha(mask.resize((ARTWORK, ARTWORK), Image.Resampling.LANCZOS))
    canvas = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    offset = (CANVAS - ARTWORK) // 2
    canvas.paste(artwork, (offset, offset), artwork)
    return canvas


def main() -> None:
    icon = rounded_artwork(Image.open(SOURCE))
    entries: list[str] = []
    for points in POINT_SIZES:
        for scale in (1, 2):
            pixels = points * scale
            name = f"icon_{points}x{points}@{scale}x.png"
            icon.resize((pixels, pixels), Image.Resampling.LANCZOS).save(OUTPUT / name, optimize=True)
            entries.append(
                f'    {{ "filename" : "{name}", "idiom" : "mac", "scale" : "{scale}x", '
                f'"size" : "{points}x{points}" }}'
            )
    contents = '{\n  "images" : [\n' + ",\n".join(entries) + '\n  ],\n  "info" : { "author" : "xcode", "version" : 1 }\n}\n'
    (OUTPUT / "Contents.json").write_text(contents)


if __name__ == "__main__":
    main()
