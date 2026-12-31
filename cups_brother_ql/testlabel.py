"""A test label for one paper size: a border just inside the label, and its name."""


def _font(size):
    from PIL import ImageFont

    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow before 10.1 has one small built-in font
        return ImageFont.load_default()


def test_label(size, path, dpi=300):
    """Write a one-page PDF the size of the label to path."""
    from PIL import Image, ImageDraw

    width = round(size.width_mm / 25.4 * dpi)
    height = round(size.length_mm / 25.4 * dpi)
    page = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(page)
    inset = round(3 / 25.4 * dpi)
    line = max(2, dpi // 100)
    if size.keyword.startswith("d"):
        draw.ellipse([inset, inset, width - inset, height - inset], outline=0, width=line)
    else:
        draw.rectangle([inset, inset, width - inset, height - inset], outline=0, width=line)
    text = ["Test label", size.keyword]
    font_size = max(10, min(width, height) // 8)
    font = _font(font_size)
    y = inset * 2
    for row in text:
        box = draw.textbbox((0, 0), row, font=font)
        draw.text(((width - (box[2] - box[0])) // 2, y), row, fill=0, font=font)
        y += (box[3] - box[1]) + font_size // 2
    page.save(path, "PDF", resolution=dpi)
    return path
