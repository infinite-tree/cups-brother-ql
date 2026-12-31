"""Talk to a Brother QL printer with brother_ql: build the raster, send it, wait.

The parts here that are not plain brother_ql calls work around two things seen
on real printers:

- brother_ql marks every page of a multi-page job as the first page and ends
  each with the final-page command. Some models (seen on a QL-800) then print
  all but the last label and hold it. `stack_pages` builds one job the way the
  printer expects instead.
- pyusb gives up on one long write after 15 seconds and reports the bytes it
  managed as a success, so a long job lost its tail. `send_job` writes in small
  pieces, reads the printer's status between them, and returns only once every
  label is out.
"""

import time


class PrinterError(Exception):
    """printed counts the labels that came out before the job stopped."""

    def __init__(self, message="", printed=0):
        super().__init__(message)
        self.printed = int(printed or 0)


def describe_error(exc, name="printer"):
    """A sentence for the CUPS printer status. CUPS retries the job by itself."""
    text = str(exc or "").lower()
    if any(phrase in text for phrase in ("end of media", "out of paper", "replace media", "no media", "empty")):
        return f"The {name} is out of labels. Load a roll and the job will print."
    if any(phrase in text for phrase in ("wrong media", "media size", "wrong roll", "tape")):
        return f"The labels in the {name} do not match the paper size chosen for this printer."
    if any(phrase in text for phrase in ("not found", "not connected", "no printer", "disconnected", "no such device")):
        return f"The {name} is not connected. Check the USB cable and that it is on."
    if "did not finish" in text:
        return f"The {name} stopped before all the labels came out. Restart it."
    detail = str(exc).strip()
    if detail:
        return f"The {name} did not print. {detail}"
    return f"The {name} did not print."


def usb_identifier(identifier):
    """usb://0x04f9:0x20a7 from what brother_ql lists (it may add _SERIAL or /SERIAL)."""
    text = str(identifier or "")
    if text.startswith("usb://"):
        text = text[6:]
    text = text.split("/")[0].split("_")[0]
    if not text:
        return ""
    return "usb://" + text


_STATUS = b"\x1b\x69\x53"
_MEDIA = b"\x1b\x69\x7a"
_FORM_FEED = b"\x0c"
_END_JOB = b"\x1a"


def _page(instructions):
    """The single page of a one-label job, from its status request to before its end byte.

    Returns (preamble, (first_page, later_page)). later_page has the media
    command's page flag set to "not the first page".
    """
    start = instructions.find(_STATUS)
    if start < 0 or not instructions.endswith(_END_JOB):
        return None, None
    page = instructions[start:-1]
    later = page[len(_STATUS):]
    media_at = later.find(_MEDIA)
    if media_at < 0 or media_at + 12 > len(later):
        return None, None
    later = bytearray(later)
    later[media_at + 11] = 1
    return instructions[:start], (page, bytes(later))


def stack_pages(jobs, copies):
    """One print job holding every copy of every label in jobs, in order.

    jobs are one-label jobs, such as the pages of a PDF. Each copy prints them
    in turn: page 1, page 2, page 1, page 2. Pages before the last end with a
    form feed, only the last page uses the final-page command, and only the
    first page asks for status.
    """
    copies = max(1, int(copies or 1))
    jobs = list(jobs)
    if len(jobs) == 1 and copies == 1:
        return jobs[0]
    split = [_page(job) for job in jobs]
    if any(pages is None for _, pages in split):
        if len(jobs) == 1:
            return jobs[0]
        raise PrinterError("The labels could not be put into one print job.")
    order = [pages for _ in range(copies) for _, pages in split]
    parts = [split[0][0]]
    for index, (first, later) in enumerate(order):
        parts.append(first if index == 0 else later)
        parts.append(_END_JOB if index == len(order) - 1 else _FORM_FEED)
    return b"".join(parts)


def red_roll(media):
    """True for a black and red roll such as DK-2251, which brother_ql calls 62red."""
    from brother_ql.labels import ALL_LABELS, Color

    for label in ALL_LABELS:
        if label.identifier == media:
            return label.color == Color.BLACK_RED_WHITE
    return False


_BLACK_CUTOFF = 76


def _black_only(image):
    """Black where brother_ql's black-only job would print a dot: 30% grey or darker."""
    from PIL import Image

    rgba = image.convert("RGBA")
    flat = Image.new("RGB", rgba.size, (255, 255, 255))
    flat.paste(rgba, mask=rgba.split()[-1])
    return flat.convert("L").point(lambda x: 0 if 255 - x >= _BLACK_CUTOFF else 255)


def build_job(image, model, media, threshold=None):
    """Raster for one label, from a PNG path or a PIL image already sized to the label.

    On a black and red roll such as DK-2251 the job is sent in two-color mode,
    because a black-only job there makes the printer flash its wrong-paper
    light. The image is made pure black and white first, so the red layer is
    empty and everything prints black. Every job uses the high quality (slow)
    setting.
    """
    from PIL import Image
    from brother_ql.conversion import convert
    from brother_ql.raster import BrotherQLRaster

    two_color = red_roll(media)
    if two_color:
        if isinstance(image, str):
            with Image.open(image) as opened:
                image = _black_only(opened)
        else:
            image = _black_only(image)
    raster = BrotherQLRaster(model)
    raster.exception_on_warning = True
    convert(
        raster,
        [image],
        media,
        cut=True,
        rotate="0",
        red=two_color,
        hq=True,
        **({"threshold": float(threshold)} if threshold is not None else {}),
    )
    return raster.data


_CHUNK = 4096
_STALL_SECONDS = 60


def _status(device):
    from brother_ql.reader import interpret_response
    import usb.core

    try:
        raw = bytes(device.read_dev.read(32, 20))
    except usb.core.USBTimeoutError:
        return None
    if len(raw) < 32:
        return None
    try:
        return interpret_response(raw)
    except ValueError:
        return None


def open_device(identifier):
    from brother_ql.backends.pyusb import BrotherQLBackendPyUSB

    return BrotherQLBackendPyUSB(identifier)


def send_job(identifier, instructions, labels, device=None):
    """Write the whole job, then wait until `labels` labels have come out."""
    import usb.core

    if device is None:
        try:
            device = open_device(identifier)
        except Exception as exc:
            raise PrinterError(str(exc) or "not connected") from exc
    printed = 0
    ready = False
    try:
        sent = 0
        moved = time.monotonic()
        while sent < len(instructions) or printed < labels or not ready:
            if time.monotonic() - moved > _STALL_SECONDS:
                raise PrinterError("did not finish the labels", printed)
            if sent < len(instructions):
                try:
                    count = device.write_dev.write(instructions[sent:sent + _CHUNK], 1000)
                except usb.core.USBTimeoutError:
                    count = 0
                if count:
                    sent += count
                    moved = time.monotonic()
            status = _status(device)
            if status is None:
                continue
            moved = time.monotonic()
            if status.get("errors"):
                raise PrinterError(", ".join(str(item) for item in status["errors"]), printed)
            if status.get("status_type") == "Printing completed":
                printed += 1
                ready = False
            if status.get("status_type") == "Phase change" and status.get("phase_type") == "Waiting to receive":
                ready = printed > 0
    finally:
        device.dispose()


def find_printers():
    """Every Brother QL on USB: [(usb://0x04f9:0x20a7, "QL-1100" or None)]."""
    from brother_ql.backends.pyusb import list_available_devices

    found = []
    for item in list_available_devices():
        identifier = usb_identifier(item.get("identifier"))
        if not identifier:
            continue
        found.append((identifier, model_from_usb(item.get("instance"))))
    return found


def model_from_usb(device):
    """The brother_ql model name from the printer's USB product string, if it gives one."""
    from brother_ql.models import ALL_MODELS

    try:
        product = (device.product or "").strip()
    except Exception:
        return None
    names = sorted((model.identifier for model in ALL_MODELS), key=len, reverse=True)
    for name in names:
        if product.upper().replace(" ", "") == name.upper():
            return name
    for name in names:
        if name.upper() in product.upper().replace(" ", ""):
            return name
    return None
