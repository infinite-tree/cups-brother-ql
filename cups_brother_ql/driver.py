"""The CUPS filter and backend.

- The filter (`brother-ql-filter`) gets the PDF a browser or `lp` printed,
  draws each page at 300 dpi to fit the chosen label, and has brother_ql turn
  it into the printer's raster. All pages and copies go out as one job.
- The backend (`brotherql`) sends that job over USB and waits until every
  label is out. When the printer is out of labels or unplugged, the job stays
  queued with the reason on the printer's status, and CUPS tries it again.
  `brotherql:file:/path` writes the job to a file instead, to check it
  without a printer. With no arguments it lists the printers it can see.

The printer model comes from the PPD's *Product line and the label from the
PageSize option (see media.py).
"""

import os
import subprocess
import tempfile

from . import media as media_
from . import printer as printer_

DPI = 300

# The filter puts this line before the raster so the backend knows how many labels to
# wait for. The backend takes it off before anything reaches the printer.
_HEADER = b"BROTHER-QL-CUPS labels="

# CUPS backend exit codes (man backend).
CUPS_BACKEND_OK = 0
CUPS_BACKEND_FAILED = 1
CUPS_BACKEND_RETRY_CURRENT = 7


class JobError(Exception):
    pass


def parse_options(text):
    """CUPS passes job options as one string: `copies=1 Threshold=60 noCollate`."""
    options = {}
    for part in (text or "").split():
        key, sep, value = part.partition("=")
        options[key] = value if sep else "true"
    return options


def _read_ppd(path):
    if not path:
        return ""
    try:
        with open(path, encoding="latin-1") as handle:
            return handle.read()
    except OSError:
        return ""


def job_settings(options, ppd_text):
    """(model, PaperSize, threshold) for a job: job options first, then the printer's defaults."""
    model = options.get("model") or media_.ppd_value(ppd_text, "Product")
    if not model:
        raise JobError("The printer's PPD does not name a Brother QL model.")
    model = media_.model_name(model)
    size = None
    for wanted in (options.get("PageSize"), options.get("media"), media_.ppd_value(ppd_text, "DefaultPageSize")):
        size = media_.find_size(model, wanted)
        if size:
            break
    if size is None:
        size = media_.find_size(model, media_.default_size(model))
    threshold = options.get("Threshold") or options.get("threshold") or media_.ppd_value(ppd_text, "DefaultThreshold")
    return model, size, threshold


def _draw_pages(pdf_path, work_dir):
    base = os.path.join(work_dir, "page")
    try:
        result = subprocess.run(
            ["pdftoppm", "-r", str(DPI), "-gray", "-png", pdf_path, base],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise JobError("pdftoppm is not installed (apt install poppler-utils).") from exc
    if result.returncode != 0:
        raise JobError("The page could not be drawn. " + (result.stderr or "").strip())
    names = [name for name in os.listdir(work_dir) if name.startswith("page-") and name.endswith(".png")]
    names.sort(key=lambda name: int(name[len("page-"):-len(".png")]))
    if not names:
        raise JobError("The job had no pages.")
    return [os.path.join(work_dir, name) for name in names]


def label_image(page, model, size):
    """One page fitted to the label, as brother_ql wants it.

    Die-cut: the page is turned to match the label's shape (portrait or
    landscape), then scaled to fit the printable area without stretching,
    centered on white. Endless: a landscape page is turned upright, then scaled
    to the printable width; the label is as long as the page.
    """
    from PIL import Image
    from brother_ql.labels import ALL_LABELS
    from brother_ql.models import ALL_MODELS

    label = next(item for item in ALL_LABELS if item.identifier == size.media)
    width, height = label.dots_printable
    page = page.convert("L")
    if size.endless:
        if page.size[0] > page.size[1]:
            page = page.rotate(90, expand=True)
        length = max(1, round(page.size[1] * width / page.size[0]))
        spec = next(item for item in ALL_MODELS if item.identifier == model)
        shortest, longest = spec.min_max_length_dots
        if length > longest:
            raise JobError("The page is too long for an endless label (%d mm at most)." % (longest * 25.4 / DPI))
        fitted = page.resize((width, length), Image.LANCZOS)
        out = Image.new("L", (width, max(length, shortest)), 255)
        out.paste(fitted, (0, 0))
        return out
    if (page.size[0] > page.size[1]) != (width > height) and page.size[0] != page.size[1] and width != height:
        page = page.rotate(90, expand=True)
    scale = min(width / page.size[0], height / page.size[1])
    fitted = page.resize((max(1, round(page.size[0] * scale)), max(1, round(page.size[1] * scale))), Image.LANCZOS)
    out = Image.new("L", (width, height), 255)
    out.paste(fitted, ((width - fitted.size[0]) // 2, (height - fitted.size[1]) // 2))
    return out


def label_images(pdf_path, work_dir, model, size):
    from PIL import Image

    images = []
    for path in _draw_pages(pdf_path, work_dir):
        with Image.open(path) as page:
            images.append(label_image(page, model, size))
    return images


def raster_job(pdf_path, copies=1, options=None, ppd_text="", work_dir=None):
    """The whole job for the printer, with the label-count line in front."""
    model, size, threshold = job_settings(options or {}, ppd_text)
    with tempfile.TemporaryDirectory(dir=work_dir) as folder:
        images = label_images(pdf_path, folder, model, size)
        jobs = [printer_.build_job(image, model, size.media, threshold=threshold) for image in images]
    copies = max(1, int(copies or 1))
    data = printer_.stack_pages(jobs, copies)
    return _HEADER + str(len(jobs) * copies).encode() + b"\n" + data


def split_job(data):
    """(labels, raster) from the filter's output. A job without the line counts as one label."""
    if data.startswith(_HEADER):
        line, _, rest = data.partition(b"\n")
        try:
            return max(1, int(line[len(_HEADER):])), rest
        except ValueError:
            return 1, rest
    return 1, data


def device_lines():
    """Lines for `lpinfo -v` and the CUPS add-printer page: one per Brother QL on USB."""
    lines = []
    for identifier, model in printer_.find_printers():
        name = model or "QL"
        lines.append(
            'direct brotherql:%s "Brother %s" "Brother %s (brother_ql) %s" "MFG:Brother;MDL:%s;CMD:PT-CBP;" ""'
            % (identifier, name, name, identifier[len("usb://"):], name)
        )
    return lines


def filter_main(argv, stdin, stdout, stderr, env=None):
    """CUPS filter: job-id user title copies options [file]. PDF in, raster out."""
    env = os.environ if env is None else env
    if len(argv) < 6:
        stderr.write("Usage: brother-ql-filter job-id user title copies options [file]\n")
        return 1
    try:
        with tempfile.TemporaryDirectory() as folder:
            pdf_path = argv[6] if len(argv) > 6 else os.path.join(folder, "job.pdf")
            if len(argv) <= 6:
                with open(pdf_path, "wb") as handle:
                    handle.write(stdin.read())
            data = raster_job(pdf_path, argv[4], parse_options(argv[5]), _read_ppd(env.get("PPD")), folder)
    except Exception as exc:
        stderr.write("ERROR: %s\n" % str(exc).strip())
        return 1
    stdout.write(data)
    stdout.flush()
    return 0


def _read_input(argv, stdin):
    if len(argv) > 6:
        with open(argv[6], "rb") as handle:
            return handle.read()
    return stdin.read()


def backend_main(argv, env, stdin, stdout, stderr):
    """CUPS backend. With no arguments, list printers. Otherwise send the job."""
    if len(argv) == 1:
        try:
            for line in device_lines():
                stdout.write(line + "\n")
        except Exception as exc:
            stderr.write("DEBUG: no Brother QL found: %s\n" % exc)
        return CUPS_BACKEND_OK
    if len(argv) < 6:
        stderr.write("Usage: brotherql job-id user title copies options [file]\n")
        return CUPS_BACKEND_FAILED
    uri = env.get("DEVICE_URI") or ""
    target = uri.partition(":")[2]
    count, raster = split_job(_read_input(argv, stdin))
    if target.startswith("file:"):
        path = target[len("file:"):]
        while path.startswith("//"):
            path = path[1:]
        with open(path, "wb") as handle:
            handle.write(raster)
        stderr.write("INFO: wrote %d label(s) to %s\n" % (count, path))
        return CUPS_BACKEND_OK
    name = "printer %s" % env["PRINTER"] if env.get("PRINTER") else "label printer"
    try:
        stderr.write("INFO: Printing %d label(s)\n" % count)
        printer_.send_job(printer_.usb_identifier(target), raster, count)
    except Exception as exc:
        stderr.write("ERROR: %s\n" % printer_.describe_error(exc, name))
        # The job stays queued and CUPS tries it again: load labels or plug the printer in.
        return CUPS_BACKEND_RETRY_CURRENT
    stderr.write("INFO: Printed %d label(s)\n" % count)
    return CUPS_BACKEND_OK
