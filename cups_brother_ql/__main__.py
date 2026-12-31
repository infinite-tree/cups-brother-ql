"""cups-brother-ql: the CUPS filter and backend, and tools to set up a printer.

    cups-brother-ql models                 printer models brother_ql knows
    cups-brother-ql sizes MODEL            paper sizes for a model
    cups-brother-ql ppd MODEL              print the PPD for a model
    cups-brother-ql ppds DIR               write a PPD for every model into DIR
    cups-brother-ql find                   Brother QL printers on USB
    cups-brother-ql add-printer [options]  add a USB printer to CUPS (run as root)
    cups-brother-ql test-label SIZE OUT    write a test label PDF for a paper size

The installed CUPS filter and backend call `filter` and `backend` with CUPS's
own arguments.
"""

import argparse
import os
import subprocess
import sys

from . import driver, media, printer
from .testlabel import test_label

PPD_DIR = "/usr/share/ppd/cups-brother-ql"


def _ppd_file(model):
    return "brother-%s.ppd" % media.model_name(model).lower()


def write_ppds(folder):
    os.makedirs(folder, exist_ok=True)
    for model in media.model_names():
        path = os.path.join(folder, _ppd_file(model))
        with open(path, "w", encoding="latin-1") as handle:
            handle.write(media.ppd(model))
    return folder


def add_printer(args):
    found = printer.find_printers()
    if args.uri:
        uri = args.uri
        model = args.model
    else:
        if not found:
            print("No Brother QL found on USB. Plug it in, turn it on, and try again.", file=sys.stderr)
            return 1
        identifier, model = found[0]
        uri = "brotherql:" + identifier
        model = args.model or model
        if len(found) > 1:
            print("More than one Brother QL is plugged in; using %s. Pass --uri to pick another." % identifier, file=sys.stderr)
    if not model:
        print("Could not tell the printer's model. Pass --model, e.g. --model QL-800 (see: cups-brother-ql models).", file=sys.stderr)
        return 1
    model = media.model_name(model)
    size = media.find_size(model, args.size or media.default_size(model))
    if size is None:
        print("%s does not take %s. See: cups-brother-ql sizes %s" % (model, args.size, model), file=sys.stderr)
        return 1
    queue = args.queue or model.replace("-", "")
    ppd = os.path.join(args.ppd_dir, _ppd_file(model))
    if not os.path.exists(ppd):
        write_ppds(args.ppd_dir)
    command = [
        "lpadmin", "-p", queue, "-E", "-v", uri, "-P", ppd,
        "-o", "PageSize=" + size.keyword,
        "-o", "printer-is-shared=false",
        "-o", "printer-error-policy=retry-current-job",
    ]
    subprocess.run(command, check=True)
    if args.default:
        subprocess.run(["lpoptions", "-d", queue], check=True, stdout=subprocess.DEVNULL)
    print("Added %s (%s, %s) at %s%s." % (queue, model, size.text, uri, " as the default printer" if args.default else ""))
    print("Test it:  cups-brother-ql test-label %s /tmp/test-label.pdf && lp -d %s /tmp/test-label.pdf" % (size.keyword, queue))
    return 0


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    if len(argv) > 1 and argv[1] in ("filter", "backend"):
        # CUPS's own arguments follow. argv[0] stays the name CUPS called.
        cups_argv = [argv[0]] + argv[2:]
        if argv[1] == "backend":
            return driver.backend_main(cups_argv, os.environ, sys.stdin.buffer, sys.stdout, sys.stderr)
        return driver.filter_main(cups_argv, sys.stdin.buffer, sys.stdout.buffer, sys.stderr)

    parser = argparse.ArgumentParser(prog="cups-brother-ql", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("models")
    p = sub.add_parser("sizes")
    p.add_argument("model")
    p = sub.add_parser("ppd")
    p.add_argument("model")
    p = sub.add_parser("ppds")
    p.add_argument("folder")
    sub.add_parser("find")
    p = sub.add_parser("add-printer")
    p.add_argument("--model", help="e.g. QL-800; found from the printer when left out")
    p.add_argument("--size", help="default paper size, e.g. 62x29 (see: sizes MODEL)")
    p.add_argument("--queue", help="CUPS printer name; the model without the dash when left out")
    p.add_argument("--uri", help="e.g. brotherql:usb://0x04f9:0x209b; the first printer found when left out")
    p.add_argument("--default", action="store_true", help="make it the default printer")
    p.add_argument("--ppd-dir", default=PPD_DIR)
    p = sub.add_parser("test-label")
    p.add_argument("size", help="a paper size, e.g. 102x152 or 62_100mm")
    p.add_argument("out")
    args = parser.parse_args(argv[1:])

    if args.command == "models":
        print("\n".join(media.model_names()))
    elif args.command == "sizes":
        for size in media.paper_sizes(args.model):
            print("%-14s %s" % (size.keyword, size.text))
    elif args.command == "ppd":
        sys.stdout.write(media.ppd(args.model))
    elif args.command == "ppds":
        write_ppds(args.folder)
    elif args.command == "find":
        for identifier, model in printer.find_printers():
            print("brotherql:%s  %s" % (identifier, model or "unknown model"))
    elif args.command == "add-printer":
        return add_printer(args)
    elif args.command == "test-label":
        size = None
        for model in media.model_names():
            size = media.find_size(model, args.size)
            if size:
                break
        if size is None:
            print("Unknown paper size %s. See: cups-brother-ql sizes MODEL" % args.size, file=sys.stderr)
            return 1
        test_label(size, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
