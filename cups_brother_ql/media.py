"""Which labels each QL model takes, and the paper sizes CUPS offers for them.

brother_ql knows the models and the label rolls. A paper size here is one
label roll:

- a die-cut or round label is one size, named by brother_ql's identifier,
  such as `102x152` (DK-1241, 4 x 6 in) or `d24`;
- an endless roll is cut to the length of each page, so it is offered at a few
  lengths, such as `62_100mm` (62 mm roll, 100 mm long). The driver prints any
  page length on it; the length only tells programs what shape to lay out.
"""

from dataclasses import dataclass

POINTS_PER_MM = 72 / 25.4
ENDLESS_LENGTHS_MM = (50, 100, 150)

# Brother's names for the rolls, for the paper size list.
DK_NAMES = {
    "12": "DK-22214",
    "29": "DK-22210",
    "38": "DK-22225",
    "50": "DK-22223",
    "54": "DK-N55224",
    "62": "DK-22205",
    "62red": "DK-22251",
    "102": "DK-22243",
    "103": "DK-22246",
    "17x54": "DK-11204",
    "17x87": "DK-11203",
    "23x23": "DK-11221",
    "29x90": "DK-11201",
    "39x90": "DK-11208",
    "62x29": "DK-11209",
    "62x100": "DK-11202",
    "102x51": "DK-11240",
    "102x152": "DK-11241",
    "103x164": "DK-11247",
    "d12": "DK-11219",
    "d24": "DK-11218",
    "d58": "DK-11207",
}


@dataclass(frozen=True)
class PaperSize:
    keyword: str  # PPD PageSize name, e.g. 102x152 or 62_100mm
    media: str  # brother_ql label identifier, e.g. 102x152 or 62
    text: str  # what CUPS shows, e.g. "102 x 152 mm die-cut (DK-11241)"
    width_mm: float
    length_mm: float
    endless: bool

    @property
    def points(self):
        return (round(self.width_mm * POINTS_PER_MM, 2), round(self.length_mm * POINTS_PER_MM, 2))


def model_names():
    from brother_ql.models import ALL_MODELS

    return [model.identifier for model in ALL_MODELS]


def _model(name):
    from brother_ql.models import ALL_MODELS

    for model in ALL_MODELS:
        if model.identifier.upper() == (name or "").upper():
            return model
    raise ValueError("brother_ql does not know the printer model %r. Known: %s" % (name, ", ".join(model_names())))


def model_name(name):
    """The model's name as brother_ql spells it."""
    return _model(name).identifier


def takes(model_name_, label):
    """Whether the model takes the label roll.

    Rolls wider than 62 mm need a 102 mm printer (QL-1050, 1060N, 11xx). The
    104 mm rolls are only for the QL-11xx series. Black and red rolls need a
    two-color printer (QL-8xx). brother_ql's own per-label model lists are not
    used: they leave out some printers of the same series.
    """
    from brother_ql.labels import Color

    model = _model(model_name_)
    wide = model.number_bytes_per_row >= 162
    width = label.tape_size[0]
    if width > 62 and not wide:
        return False
    if width > 102 and not model.identifier.startswith("QL-11"):
        return False
    if label.color == Color.BLACK_RED_WHITE and not model.two_color:
        return False
    return True


def paper_sizes(model_name_):
    from brother_ql.labels import ALL_LABELS, FormFactor

    sizes = []
    for label in ALL_LABELS:
        if not takes(model_name_, label):
            continue
        dk = DK_NAMES.get(label.identifier)
        suffix = " (%s)" % dk if dk else ""
        width = label.tape_size[0]
        if label.form_factor == FormFactor.ENDLESS:
            colour = " black/red" if label.identifier.endswith("red") else ""
            for length in ENDLESS_LENGTHS_MM:
                sizes.append(
                    PaperSize(
                        "%s_%dmm" % (label.identifier, length),
                        label.identifier,
                        "%d mm%s roll, %d mm long%s" % (width, colour, length, suffix),
                        width,
                        length,
                        True,
                    )
                )
        else:
            length = label.tape_size[1]
            shape = "round" if label.form_factor == FormFactor.ROUND_DIE_CUT else "die-cut"
            text = "%d mm %s%s" % (width, shape, suffix) if shape == "round" else "%d x %d mm die-cut%s" % (width, length, suffix)
            if label.identifier == "102x152":
                text = "4 x 6 in (102 x 152 mm) die-cut%s" % suffix
            sizes.append(PaperSize(label.identifier, label.identifier, text, width, length, False))
    return sizes


def default_size(model_name_):
    """4 x 6 in on a 102 mm printer, 62 x 100 mm on the others."""
    keywords = [size.keyword for size in paper_sizes(model_name_)]
    for keyword in ("102x152", "62x100"):
        if keyword in keywords:
            return keyword
    return keywords[0]


def find_size(model_name_, wanted):
    """The paper size for a PageSize or media option: its keyword, a brother_ql
    identifier (an endless roll gets its middle length), or a PWG name such as
    oe_62x100mm_62x100mm. None when nothing matches."""
    import re

    if not wanted:
        return None
    sizes = paper_sizes(model_name_)
    for size in sizes:
        if size.keyword == wanted:
            return size
    for size in sizes:
        if size.media == wanted and size.endless and size.length_mm == ENDLESS_LENGTHS_MM[1]:
            return size
    match = re.search(r"(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)(mm|in)$", wanted)
    if match:
        factor = 25.4 if match.group(3) == "in" else 1.0
        a, b = float(match.group(1)) * factor, float(match.group(2)) * factor
        width, length = min(a, b), max(a, b)
        best = None
        for size in sizes:
            dims = sorted((size.width_mm, size.length_mm))
            off = abs(dims[0] - width) + abs(dims[1] - length)
            if off <= 4 and (best is None or off < best[0]):
                best = (off, size)
        if best:
            return best[1]
    return None


def ppd(model_name_):
    """A PPD for one printer model, offering every label roll it takes."""
    name = model_name(model_name_)
    sizes = paper_sizes(name)
    default = default_size(name)
    short = name.replace("-", "")
    lines = [
        '*PPD-Adobe: "4.3"',
        "*% Brother " + name + " label printer, printing through brother_ql.",
        "*% Made by cups-brother-ql: https://github.com/infinite-tree/cups-brother-ql",
        '*FormatVersion: "4.3"',
        '*FileVersion: "1.0"',
        "*LanguageVersion: English",
        "*LanguageEncoding: ISOLatin1",
        '*PCFileName: "%s.PPD"' % ("BQL" + short[2:])[:8].upper(),
        '*Manufacturer: "Brother"',
        '*Product: "(%s)"' % name,
        '*ModelName: "Brother %s"' % name,
        '*ShortNickName: "Brother %s brother_ql"' % name,
        '*NickName: "Brother %s, brother_ql"' % name,
        '*1284DeviceID: "MFG:Brother;MDL:%s;CMD:PT-CBP;"' % name,
        '*PSVersion: "(3010.000) 0"',
        '*LanguageLevel: "3"',
        "*ColorDevice: False",
        "*DefaultColorSpace: Gray",
        "*FileSystem: False",
        '*Throughput: "1"',
        "*LandscapeOrientation: Plus90",
        "*TTRasterizer: Type42",
        "*cupsVersion: 2.4",
        '*cupsLanguages: "en"',
        '*cupsFilter2: "application/pdf application/vnd.cups-raw 0 brother-ql-filter"',
        '*cupsFilter2: "application/vnd.cups-pdf application/vnd.cups-raw 0 brother-ql-filter"',
        "",
    ]
    for option in ("PageSize", "PageRegion"):
        lines += [
            "*OpenUI *%s/Media Size: PickOne" % option,
            "*OrderDependency: 10 AnySetup *%s" % option,
            "*Default%s: %s" % (option, default),
        ]
        for size in sizes:
            w, h = size.points
            lines.append('*%s %s/%s: "<</PageSize[%s %s]/ImagingBBox null>>setpagedevice"' % (option, size.keyword, size.text, _num(w), _num(h)))
        lines += ["*CloseUI: *%s" % option, ""]
    lines.append("*DefaultImageableArea: %s" % default)
    for size in sizes:
        w, h = size.points
        lines.append('*ImageableArea %s/%s: "0 0 %s %s"' % (size.keyword, size.text, _num(w), _num(h)))
    lines.append("*DefaultPaperDimension: %s" % default)
    for size in sizes:
        w, h = size.points
        lines.append('*PaperDimension %s/%s: "%s %s"' % (size.keyword, size.text, _num(w), _num(h)))
    lines += [
        "",
        "*OpenUI *Resolution/Resolution: PickOne",
        "*OrderDependency: 10 AnySetup *Resolution",
        "*DefaultResolution: 300dpi",
        '*Resolution 300dpi/300 dpi: "<</HWResolution[300 300]>>setpagedevice"',
        "*CloseUI: *Resolution",
        "",
        "*% Pixels darker than this percent print black. brother_ql's default is 70.",
        "*OpenUI *Threshold/Darkness: PickOne",
        "*OrderDependency: 20 AnySetup *Threshold",
        "*DefaultThreshold: 70",
        '*Threshold 40/Lightest: ""',
        '*Threshold 50/Lighter: ""',
        '*Threshold 60/Light: ""',
        '*Threshold 70/Normal: ""',
        '*Threshold 80/Dark: ""',
        '*Threshold 90/Darkest: ""',
        "*CloseUI: *Threshold",
        "",
        "*DefaultFont: Courier",
        '*Font Courier: Standard "(002.004S)" Standard ROM',
        "",
    ]
    return "\n".join(lines)


def _num(value):
    return ("%.2f" % value).rstrip("0").rstrip(".")


def ppd_value(text, keyword):
    """The value a PPD gives a main keyword, such as QL-1100 for Product or 70 for DefaultThreshold."""
    for line in (text or "").splitlines():
        if line.startswith("*%s:" % keyword):
            value = line.split(":", 1)[1].strip()
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            if value.startswith("(") and value.endswith(")"):
                value = value[1:-1]
            return value or None
    return None
