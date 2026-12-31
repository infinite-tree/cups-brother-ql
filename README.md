# cups-brother-ql

A CUPS driver for Brother QL label printers, built on
[brother_ql](https://github.com/LunarEclipse363/brother_ql_next). Once it is
installed, a QL printer is an ordinary printer on a Linux computer: a browser,
a PDF viewer or `lp` can print labels to it.

- **Filter** (`brother-ql-filter`): draws each page of the PDF at 300 dpi,
  fits it to the label chosen as the paper size, and has brother_ql turn it
  into the printer's raster. All pages and copies go out as one job, so the
  printer never holds back the last label.
- **Backend** (`brotherql`): sends the job over USB and waits until every label
  is out. When the printer is out of labels or unplugged, the job stays queued
  with the reason on the printer's status, and prints once the printer is
  ready.
- **PPDs**: one per printer model, offering only the label rolls that model
  takes.

## Printers

Every model brother_ql knows: QL-500, 550, 560, 570, 580N, 600, 650TD, 700,
710W, 720NW, 800, 810W, 820NWB, 1050, 1060N, 1100, 1100NWB, 1110NWB and
1115NWB, over USB.

So far it has only been used on a real **QL-1100** with 4 x 6 in labels
(DK-1241) and, through the same printing code, a **QL-800**. The other models
are set up from brother_ql's model and label tables and tested without a
printer. Reports from other models are welcome.

Not supported yet: printing over the network (the Wi-Fi and Ethernet models
work over USB), printing in red on black and red rolls (they print black), and
two printers of the same model on one computer.

## Labels

Run `cups-brother-ql sizes QL-800` for the paper sizes of a model. Each size
is a label roll:

- **Die-cut and round labels** are one size each, such as `62x29`, `102x152`
  (4 x 6 in) or `d24`.
- **Endless rolls** are offered as `62_50mm`, `62_100mm` and `62_150mm`. The
  label is cut to the length of each page, so any length prints; the paper size
  only tells programs what shape to lay out.

Each page is scaled to fit the label's printable area without stretching and
centered. A page whose shape does not match the label (landscape on a portrait
label) is turned a quarter first. Keep text about 3 mm from the edges: the
printer cannot print right up to the edge of a label.

## Install

On Debian or Ubuntu, download the `.deb` from the
[latest release](https://github.com/infinite-tree/cups-brother-ql/releases)
and install it:

```bash
sudo apt install ./cups-brother-ql_*_all.deb
```

Then plug in the printer, turn it on, and add it:

```bash
sudo cups-brother-ql add-printer --default
```

It finds the printer on USB, works out its model, and adds it to CUPS with the
model's usual labels (4 x 6 in on a 102 mm printer, 62 x 100 mm on the others).
To pick them yourself:

```bash
sudo cups-brother-ql add-printer --model QL-800 --size 62x29 --queue Labels
```

If the printer was plugged in before the install, unplug it and plug it back
in once, so CUPS gets permission to open it. The printer also shows up in the
CUPS web page (http://localhost:631) and the desktop's printer settings, with a
driver named "Brother QL-800, brother_ql".

Print a test label:

```bash
cups-brother-ql test-label 62x29 /tmp/test-label.pdf
lp -d Labels /tmp/test-label.pdf
```

### From a checkout

```bash
git clone https://github.com/infinite-tree/cups-brother-ql.git
sudo cups-brother-ql/install.sh --default
```

This builds the package, installs it, and adds the printer. Arguments go to
`cups-brother-ql add-printer`. Run it again after pulling a new version.

### Printing from Chrome without the print dialog

Start Chrome with `--kiosk-printing` and it prints straight to the default
printer. Set the page size in the page's CSS (`@page { size: 4in 6in; margin: 0 }`).

## When something is wrong

- `lpstat -p Labels` shows why the last job is waiting, for example out of
  labels.
- `cancel -a Labels` drops every waiting job.
- `cups-brother-ql find` lists the Brother printers it can see. Nothing listed:
  the printer is off, unplugged, or the USB permission has not taken hold
  (unplug it and plug it back in).
- Too light or too heavy: `lpadmin -p Labels -o Threshold=60` (40 to 90, normal
  70). Lower prints less black. It is also under Darkness in the printer's
  options.
- `lpadmin -p Labels -v brotherql:file:/tmp/label.bin` writes jobs to a file
  in place of the printer, to check the pipeline. Put the USB address back
  afterwards (`cups-brother-ql find` shows it).

## Remove

```bash
sudo lpadmin -x Labels
sudo apt remove cups-brother-ql
```

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[test]"
.venv/bin/pytest
```

The tests need `pdftoppm` (poppler-utils), and use `cupstestppd` when CUPS is
installed. `packaging/build-deb.sh` builds the package into `dist/`. The
GitHub Action builds it on every push, installs it, and prints a test label
through CUPS to a file. Pushing a tag such as `v0.1.0` attaches the package to
a release.

The package bundles brother_ql and packbits, which Debian does not package,
and uses Debian's Pillow, pyusb and attrs.

## License

GPL-3.0, the same as brother_ql, which this driver is built on. See
[LICENSE](LICENSE).
