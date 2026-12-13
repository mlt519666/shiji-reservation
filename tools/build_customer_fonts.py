"""Build the customer fonts from the OFL Noto Sans SC variable TTF."""

import argparse
from pathlib import Path

from fontTools import subset
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
import pathops


ROOT = Path(__file__).resolve().parents[1]
FONTS = (
    ("Street Ink", "street-ink", 900),
    ("Glitch Drive", "glitch-drive", 850),
    ("Street Text", "street-text", 520),
    ("Ticket Price", "ticket-price", 820),
)


def customer_characters():
    sources = [ROOT / "README.md", *ROOT.glob("*.py")]
    sources.extend(
        path for path in (ROOT / "public").iterdir()
        if path.suffix in (".js", ".html", ".css")
    )
    sources.append(ROOT / "deploy" / "mobile_preview.py")
    chars = set(chr(code) for code in range(32, 127))
    for source in sources:
        chars.update(char for char in source.read_text(encoding="utf-8-sig") if char.isprintable())
    return "".join(sorted(chars))


def polygon(points):
    path = pathops.Path()
    pen = path.getPen()
    pen.moveTo(points[0])
    for point in points[1:]:
        pen.lineTo(point)
    pen.closePath()
    return path


def slice_band(outline, bounds, low, high):
    left, _, right, _ = bounds
    clip = polygon([(left - 5, low), (right + 5, low), (right + 5, high), (left - 5, high)])
    return pathops.op(outline, clip, pathops.PathOp.INTERSECTION)


def ink_outline(outline):
    left, bottom, right, top = outline.bounds
    width, height = right - left, top - bottom
    # Taper the cut at both ends like a blade lifting from a stroke.
    slash = polygon([
        (left + width * .05, bottom + height * .29),
        (left + width * .49, bottom + height * .35),
        (right + 10, bottom + height * .48),
        (left + width * .55, bottom + height * .315),
    ])
    torn_corner = polygon([
        (right - width * .23, top + 10),
        (right + 10, top + 10),
        (right + 10, top - height * .17),
    ])
    outline = pathops.op(outline, slash, pathops.PathOp.DIFFERENCE)
    return pathops.op(outline, torn_corner, pathops.PathOp.DIFFERENCE)


def cut_glyph(glyph, glyph_set, style, is_han):
    pen = TTGlyphPen(None)
    outline = pathops.Path()
    glyph.draw(outline.getPen(glyph_set))
    left, bottom, right, top = outline.bounds
    height = top - bottom
    shear = {"street-ink": .20, "glitch-drive": .13, "street-text": 0, "ticket-price": .14}[style]
    if style == "ticket-price" and height > 350:
        bevel = polygon([
            (right - (right - left) * .22, top + 4),
            (right + 6, top + 4),
            (right + 6, top - height * .14),
        ])
        outline = pathops.op(outline, bevel, pathops.PathOp.DIFFERENCE)
    if style == "street-ink" and is_han and height > 350:
        outline = ink_outline(outline)
    if style == "glitch-drive" and is_han and height > 350:
        # Move solid bands of the real outline, with two narrow gaps between them.
        cut = bottom + height * .43
        upper = bottom + height * .73
        bounds = left, bottom, right, top
        for start, end, offset in (
            (bottom - 5, cut - 12, -29), (cut + 10, upper - 9, 22), (upper + 7, top + 5, 1),
        ):
            band = slice_band(outline, bounds, start, end)
            band.draw(TransformPen(pen, (1, 0, shear, 1, offset - 350 * shear, 0)))
    else:
        outline.draw(TransformPen(pen, (1, 0, shear, 1, -350 * shear, 0)))
    return pen.glyph()


def rename(font, family):
    postscript = family.replace(" ", "")
    names = {
        1: f"Shiji {family}", 2: "Regular", 3: f"Shiji-{postscript}-1",
        4: f"Shiji {family}", 6: f"Shiji-{postscript}",
        16: f"Shiji {family}", 17: "Regular",
    }
    table = font["name"]
    for record in table.names:
        if record.nameID in names:
            record.string = names[record.nameID]


def build(source, family, style, weight):
    options = subset.Options()
    options.hinting = False
    options.flavor = "woff"
    with TTFont(source) as font:
        selection = subset.Subsetter(options=options)
        selection.populate(text="¥￥0123456789.,/元每抽积分" if style == "ticket-price" else customer_characters())
        selection.subset(font)
        instantiateVariableFont(font, {"wght": weight}, inplace=True)
        rename(font, family)
        glyf = font["glyf"]
        glyph_set = font.getGlyphSet()
        han = {
            glyph for code, glyph in font.getBestCmap().items()
            if 0x3400 <= code <= 0x9FFF
        }
        replacements = {}
        for name in glyph_set:
            if not glyf[name].numberOfContours:
                continue
            try:
                replacements[name] = cut_glyph(glyph_set[name], glyph_set, style, name in han)
            except pathops.PathOpsError:
                fallback_style = "street-text" if style == "ticket-price" else style
                replacements[name] = cut_glyph(glyph_set[name], glyph_set, fallback_style, False)
        for name, glyph in replacements.items():
            glyf[name] = glyph
            glyph.recalcBounds(glyf)
            if glyph.numberOfContours:
                advance, _ = font["hmtx"][name]
                font["hmtx"][name] = advance, glyph.xMin
        subset.save_font(font, ROOT / "public" / "fonts" / f"shiji-{style}.woff", options)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Official NotoSansSC[wght].ttf")
    args = parser.parse_args()
    for settings in FONTS:
        build(args.source, *settings)
