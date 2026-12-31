#!/bin/sh
# Build the Debian package: dist/cups-brother-ql_VERSION_all.deb
#
# brother_ql (from the brother-ql-next project) and packbits are not packaged
# by Debian, so they are bundled in /usr/lib/cups-brother-ql/vendor. Pillow,
# pyusb and attrs come from Debian. Needs python3, python3-pip and dpkg-deb.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(dirname "$HERE")
VERSION=${VERSION:-$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$REPO/cups_brother_ql/__init__.py")}
BUNDLED="brother-ql-next==0.12.0 packbits==0.6"
OUT=${OUT:-$REPO/dist}
ROOT=$(mktemp -d)
trap 'rm -rf "$ROOT"' EXIT

LIB=$ROOT/usr/lib/cups-brother-ql
mkdir -p "$LIB" "$ROOT/usr/bin" "$ROOT/usr/lib/cups/filter" "$ROOT/usr/lib/cups/backend" \
  "$ROOT/usr/share/ppd/cups-brother-ql" "$ROOT/usr/lib/udev/rules.d" \
  "$ROOT/usr/share/doc/cups-brother-ql" "$ROOT/DEBIAN"

cp -r "$REPO/cups_brother_ql" "$LIB/"
find "$LIB" -name __pycache__ -prune -exec rm -rf {} +
cp "$HERE/run.py" "$LIB/run.py"
# shellcheck disable=SC2086
python3 -m pip install --quiet --no-deps --no-compile --target "$LIB/vendor" $BUNDLED
rm -rf "$LIB/vendor/bin" "$LIB"/vendor/*.dist-info/RECORD

write_wrapper() {
  cat > "$1" <<SCRIPT
#!/bin/sh
exec /usr/bin/python3 -I /usr/lib/cups-brother-ql/run.py $2 "\$@"
SCRIPT
  chmod 0755 "$1"
}
write_wrapper "$ROOT/usr/bin/cups-brother-ql" ""
write_wrapper "$ROOT/usr/lib/cups/filter/brother-ql-filter" filter
# 0755, not 0700: CUPS runs the backend as the lp user, which the udev rule lets open the printer.
write_wrapper "$ROOT/usr/lib/cups/backend/brotherql" backend

python3 -I -B "$LIB/run.py" ppds "$ROOT/usr/share/ppd/cups-brother-ql"
cp "$REPO/udev/60-brother-ql-cups.rules" "$ROOT/usr/lib/udev/rules.d/"

cat > "$ROOT/usr/share/doc/cups-brother-ql/copyright" <<COPYRIGHT
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: cups-brother-ql
Source: https://github.com/infinite-tree/cups-brother-ql

Files: *
Copyright: Infinite Tree
License: GPL-3.0-only

Files: usr/lib/cups-brother-ql/vendor/brother_ql/*
Copyright: Philipp Klaus, LunarEclipse and contributors
License: GPL-3.0-only

Files: usr/lib/cups-brother-ql/vendor/packbits.py
Copyright: Mikhail Korobov
License: MIT

License: GPL-3.0-only
 On Debian systems, the full text of the GNU General Public License
 version 3 is in /usr/share/common-licenses/GPL-3.
COPYRIGHT

cp "$HERE/postinst" "$HERE/postrm" "$ROOT/DEBIAN/"
chmod 0755 "$ROOT/DEBIAN/postinst" "$ROOT/DEBIAN/postrm"
SIZE=$(du -sk "$ROOT/usr" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<CONTROL
Package: cups-brother-ql
Version: $VERSION
Architecture: all
Maintainer: Infinite Tree <https://github.com/infinite-tree/cups-brother-ql>
Installed-Size: $SIZE
Depends: python3 (>= 3.9), python3-pil, python3-usb, python3-attr, cups, poppler-utils, libusb-1.0-0
Section: misc
Priority: optional
Homepage: https://github.com/infinite-tree/cups-brother-ql
Description: CUPS driver for Brother QL label printers
 Prints PDFs from any program to Brother QL label printers (QL-500 to
 QL-1115NWB) over USB through CUPS, using the brother_ql library. Each page is
 fitted to the label chosen in the printer's paper size. Includes a PPD for
 every model brother_ql knows, a CUPS backend that waits until every label is
 out and keeps the job queued when the printer is out of labels, and the
 cups-brother-ql command to add a printer.
CONTROL

mkdir -p "$OUT"
dpkg-deb --root-owner-group --build "$ROOT" "$OUT/cups-brother-ql_${VERSION}_all.deb"
