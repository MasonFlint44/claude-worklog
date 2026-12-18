"""Draw the plugin's icon: a timeline of log entries on a rounded square.

    uv run --with pillow scripts/make_icon.py

Writes plugin/.claude-plugin/icon.png, 1024 px square. Drawn at 4x and scaled down for
smooth edges. Pillow is used only here, never by the plugin.
"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "plugin" / ".claude-plugin" / "icon.png"
SIZE, SCALE = 1024, 4
BACKGROUND = (24, 39, 58)  # deep blue
LINE = (70, 96, 125)  # the timeline
DOT = (245, 166, 35)  # amber
BAR = (232, 238, 245)  # near white


def main() -> None:
    s = SIZE * SCALE
    image = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.22), fill=BACKGROUND)

    x = int(s * 0.25)  # the timeline's centre, so the whole sits centred
    rows = [0.30, 0.50, 0.70]
    lengths = [0.48, 0.36, 0.42]  # as a share of the width
    width = int(s * 0.035)
    draw.rounded_rectangle(
        (x - width // 2, int(s * rows[0]), x + width // 2, int(s * rows[-1])),
        radius=width // 2,
        fill=LINE,
    )
    radius, bar = int(s * 0.06), int(s * 0.075)
    for row, length in zip(rows, lengths, strict=True):
        y = int(s * row)
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=DOT)
        left = x + int(s * 0.11)
        draw.rounded_rectangle(
            (left, y - bar // 2, left + int(s * length), y + bar // 2), radius=bar // 2, fill=BAR
        )

    image.resize((SIZE, SIZE), Image.LANCZOS).save(OUT, optimize=True)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
