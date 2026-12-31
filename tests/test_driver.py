import io
import os
import shutil
import subprocess

import pytest
from PIL import Image, ImageDraw

from cups_brother_ql import driver, media, printer
from cups_brother_ql.__main__ import main, write_ppds
from cups_brother_ql.testlabel import test_label as make_test_label

needs_pdftoppm = pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="pdftoppm is not installed")


def _pdf(path, sizes):
    """A PDF with one page per (width, height) in points, each with a black box in the top left."""
    pages = []
    for width, height in sizes:
        page = Image.new("L", (round(width * 300 / 72), round(height * 300 / 72)), 255)
        ImageDraw.Draw(page).rectangle([0, 0, 200, 100], fill=0)
        pages.append(page)
    pages[0].save(path, resolution=300, save_all=True, append_images=pages[1:])
    return str(path)


def _ppd(tmp_path, model, **defaults):
    text = media.ppd(model)
    for key, value in defaults.items():
        text = "\n".join(
            "*Default%s: %s" % (key, value) if line.startswith("*Default%s:" % key) else line for line in text.splitlines()
        )
    path = tmp_path / ("%s.ppd" % model)
    path.write_text(text, encoding="latin-1")
    return path


def _labels_in(raster):
    return raster.count(b"\x1b\x69\x7a")


def _images(pdf, tmp_path, model, keyword):
    folder = tmp_path / ("pages-" + keyword)
    os.makedirs(folder)
    return driver.label_images(pdf, str(folder), model, media.find_size(model, keyword))


@needs_pdftoppm
def test_a_4x6_page_on_a_ql1100_is_one_label_brother_ql_would_build(tmp_path):
    pdf = _pdf(tmp_path / "label.pdf", [(288, 432)])
    ppd = _ppd(tmp_path, "QL-1100").read_text(encoding="latin-1")
    count, raster = driver.split_job(driver.raster_job(pdf, 1, {}, ppd))
    assert count == 1
    [image] = _images(pdf, tmp_path, "QL-1100", "102x152")
    assert image.size == (1164, 1660)
    assert raster == printer.build_job(image, "QL-1100", "102x152")


@needs_pdftoppm
def test_the_model_and_paper_size_come_from_the_printer_settings(tmp_path):
    pdf = _pdf(tmp_path / "label.pdf", [(62 * 72 / 25.4, 29 * 72 / 25.4)])
    ppd = _ppd(tmp_path, "QL-800", PageSize="62x29").read_text(encoding="latin-1")
    _, raster = driver.split_job(driver.raster_job(pdf, 1, {}, ppd))
    [image] = _images(pdf, tmp_path, "QL-800", "62x29")
    assert image.size == (696, 271)
    assert raster == printer.build_job(image, "QL-800", "62x29")


@needs_pdftoppm
def test_a_job_can_pick_another_paper_size(tmp_path):
    pdf = _pdf(tmp_path / "label.pdf", [(62 * 72 / 25.4, 100 * 72 / 25.4)])
    ppd = _ppd(tmp_path, "QL-800", PageSize="62x29").read_text(encoding="latin-1")
    _, raster = driver.split_job(driver.raster_job(pdf, 1, {"PageSize": "62x100"}, ppd))
    [image] = _images(pdf, tmp_path, "QL-800", "62x100")
    assert raster == printer.build_job(image, "QL-800", "62x100")


@needs_pdftoppm
def test_a_wide_page_is_turned_to_fit_a_tall_label(tmp_path):
    pdf = _pdf(tmp_path / "wide.pdf", [(432, 288)])
    [image] = _images(pdf, tmp_path, "QL-1100", "102x152")
    assert image.size == (1164, 1660)
    # The black box was top left on the wide page; turned a quarter left it sits bottom left.
    assert image.getpixel((60, 1600)) == 0
    assert image.getpixel((1100, 50)) == 255


@needs_pdftoppm
def test_a_tall_page_is_turned_to_fit_a_wide_label(tmp_path):
    pdf = _pdf(tmp_path / "tall.pdf", [(29 * 72 / 25.4, 62 * 72 / 25.4)])
    [image] = _images(pdf, tmp_path, "QL-800", "62x29")
    assert image.size == (696, 271)


@needs_pdftoppm
def test_an_endless_label_is_as_long_as_the_page(tmp_path):
    pdf = _pdf(tmp_path / "long.pdf", [(62 * 72 / 25.4, 80 * 72 / 25.4)])
    [image] = _images(pdf, tmp_path, "QL-800", "62_100mm")
    assert image.size[0] == 696
    assert abs(image.size[1] - 696 * 80 / 62) <= 2
    _, raster = driver.split_job(driver.raster_job(pdf, 1, {"model": "QL-800", "PageSize": "62_100mm"}))
    assert raster == printer.build_job(image, "QL-800", "62")


@needs_pdftoppm
def test_a_black_and_red_roll_prints_in_two_color_mode(tmp_path):
    pdf = _pdf(tmp_path / "label.pdf", [(62 * 72 / 25.4, 50 * 72 / 25.4)])
    _, raster = driver.split_job(driver.raster_job(pdf, 1, {"model": "QL-800", "PageSize": "62red_50mm"}))
    assert raster == printer.build_job(_images(pdf, tmp_path, "QL-800", "62red_50mm")[0], "QL-800", "62red")
    assert b"\x1b\x69\x4b\x09" in raster or b"\x1b\x69\x4b\x01" in raster  # two-color flag set


@needs_pdftoppm
def test_copies_of_several_pages_are_one_job_that_counts_every_label(tmp_path):
    pdf = _pdf(tmp_path / "two.pdf", [(288, 432), (288, 432)])
    count, raster = driver.split_job(driver.raster_job(pdf, 3, {"model": "QL-1100"}))
    assert count == 6
    assert _labels_in(raster) == 6
    assert raster.count(b"\x1a") == 1
    assert raster.endswith(b"\x1a")


@needs_pdftoppm
def test_the_filter_reads_the_pdf_from_stdin_and_reports_errors_to_cups(tmp_path):
    pdf = _pdf(tmp_path / "label.pdf", [(288, 432)])
    env = {"PPD": str(_ppd(tmp_path, "QL-1100"))}
    out = io.BytesIO()
    with open(pdf, "rb") as handle:
        code = driver.filter_main(["brother-ql-filter", "1", "me", "label", "1", "Threshold=50"], handle, out, io.StringIO(), env)
    assert code == 0
    assert out.getvalue().startswith(b"BROTHER-QL-CUPS labels=1\n")

    err = io.StringIO()
    code = driver.filter_main(["brother-ql-filter", "1", "me", "label", "1", ""], io.BytesIO(b"not a pdf"), io.BytesIO(), err, env)
    assert code == 1
    assert err.getvalue().startswith("ERROR: ")


@needs_pdftoppm
def test_the_printer_darkness_applies_unless_the_job_sets_its_own(tmp_path, monkeypatch):
    pdf = _pdf(tmp_path / "label.pdf", [(288, 432)])
    env = {"PPD": str(_ppd(tmp_path, "QL-1100", Threshold="40"))}
    seen = []
    real = printer.build_job
    monkeypatch.setattr(printer, "build_job", lambda image, model, label, threshold=None: seen.append(threshold) or real(image, model, label, threshold=threshold))
    args = ["brother-ql-filter", "1", "me", "label", "1"]
    with open(pdf, "rb") as handle:
        assert driver.filter_main(args + [""], handle, io.BytesIO(), io.StringIO(), env) == 0
    with open(pdf, "rb") as handle:
        assert driver.filter_main(args + ["Threshold=80"], handle, io.BytesIO(), io.StringIO(), env) == 0
    assert seen == ["40", "80"]


def test_the_backend_writes_a_file_uri_without_the_label_count(tmp_path):
    target = tmp_path / "out.bin"
    code = driver.backend_main(
        ["brotherql", "1", "me", "label", "1", ""],
        {"DEVICE_URI": "brotherql:file:" + str(target)},
        io.BytesIO(b"BROTHER-QL-CUPS labels=2\nraster"),
        io.StringIO(),
        io.StringIO(),
    )
    assert code == 0
    assert target.read_bytes() == b"raster"


def test_the_backend_sends_the_job_and_waits_for_every_label(monkeypatch):
    sent = []
    monkeypatch.setattr(printer, "send_job", lambda identifier, data, count: sent.append((identifier, data, count)))
    code = driver.backend_main(
        ["brotherql", "1", "me", "label", "1", ""],
        {"DEVICE_URI": "brotherql:usb://0x04f9:0x20a7"},
        io.BytesIO(b"BROTHER-QL-CUPS labels=3\nraster"),
        io.StringIO(),
        io.StringIO(),
    )
    assert code == 0
    assert sent == [("usb://0x04f9:0x20a7", b"raster", 3)]


def test_a_missing_or_empty_printer_keeps_the_job_and_says_why(monkeypatch):
    def out_of_paper(identifier, data, count):
        raise printer.PrinterError("End of media")

    monkeypatch.setattr(printer, "send_job", out_of_paper)
    err = io.StringIO()
    code = driver.backend_main(
        ["brotherql", "1", "me", "label", "1", ""],
        {"DEVICE_URI": "brotherql:usb://0x04f9:0x20a7", "PRINTER": "QL1100"},
        io.BytesIO(b"raster"),
        io.StringIO(),
        err,
    )
    assert code == driver.CUPS_BACKEND_RETRY_CURRENT
    assert "ERROR: The printer QL1100 is out of labels." in err.getvalue()


def test_an_unplugged_printer_says_so(monkeypatch):
    def missing(identifier):
        raise ValueError("Device not found")

    monkeypatch.setattr(printer, "open_device", missing)
    with pytest.raises(printer.PrinterError) as error:
        printer.send_job("usb://0x04f9:0x20a7", b"raster", 1)
    assert "not connected" in printer.describe_error(error.value)


def test_the_printer_search_lists_each_brother_ql_with_its_model(monkeypatch):
    class Device:
        product = "QL-1100"

    import brother_ql.backends.pyusb as pyusb

    monkeypatch.setattr(pyusb, "list_available_devices", lambda: [{"identifier": "usb://0x04f9:0x20a7_000G0Z123456", "instance": Device()}])
    out = io.StringIO()
    assert driver.backend_main(["brotherql"], {}, io.BytesIO(), out, io.StringIO()) == 0
    assert out.getvalue().startswith('direct brotherql:usb://0x04f9:0x20a7 "Brother QL-1100"')
    assert "MDL:QL-1100;" in out.getvalue()


def test_each_model_offers_only_the_rolls_it_takes():
    narrow = {size.keyword for size in media.paper_sizes("QL-700")}
    assert "62x29" in narrow and "102x152" not in narrow and "62red_100mm" not in narrow
    assert "62red_100mm" in {size.keyword for size in media.paper_sizes("QL-820NWB")}
    assert "102x152" in {size.keyword for size in media.paper_sizes("QL-1110NWB")}
    assert "103x164" not in {size.keyword for size in media.paper_sizes("QL-1060N")}
    assert media.default_size("QL-1100") == "102x152"
    assert media.default_size("QL-800") == "62x100"


def test_paper_sizes_are_found_by_keyword_label_or_pwg_name():
    assert media.find_size("QL-1100", "na_index-4x6_4x6in").keyword == "102x152"
    assert media.find_size("QL-800", "oe_62x29mm_62x29mm").keyword == "62x29"
    assert media.find_size("QL-800", "62").keyword == "62_100mm"
    assert media.find_size("QL-800", "102x152") is None


def test_every_ppd_passes_cupstestppd_when_cups_is_installed(tmp_path):
    if shutil.which("cupstestppd") is None:
        pytest.skip("cupstestppd is not installed")
    write_ppds(str(tmp_path))
    for name in sorted(os.listdir(tmp_path)):
        # cupstestppd also checks that the filter is installed, which it is not here.
        result = subprocess.run(["cupstestppd", "-W", "filters", str(tmp_path / name)], capture_output=True, text=True)
        assert result.returncode == 0, name + result.stdout + result.stderr


@needs_pdftoppm
def test_the_test_label_fills_its_label(tmp_path):
    out = tmp_path / "test.pdf"
    assert main(["cups-brother-ql", "test-label", "62x29", str(out)]) == 0
    [image] = driver.label_images(str(out), str(tmp_path), "QL-800", media.find_size("QL-800", "62x29"))
    assert image.size == (696, 271)
    make_test_label(media.find_size("QL-800", "d24"), str(tmp_path / "round.pdf"))
