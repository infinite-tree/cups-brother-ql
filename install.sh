#!/bin/sh
# Install from a checkout: build the Debian package, install it, and add the
# first Brother QL found on USB to CUPS.
#
#   sudo ./install.sh                         model found from the printer
#   sudo ./install.sh --model QL-800 --size 62x29 --queue Labels --default
#
# Arguments go to `cups-brother-ql add-printer` (see --help). Run it again
# after pulling a new version.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)

if [ "$(id -u)" -ne 0 ]; then
  echo "Run as root: sudo $0 $*" >&2
  exit 1
fi

apt-get install -y python3-pip dpkg-dev
OUT=$(mktemp -d)
OUT=$OUT "$HERE/packaging/build-deb.sh"
apt-get install -y "$OUT"/cups-brother-ql_*_all.deb
rm -rf "$OUT"

echo "Unplug the printer and plug it back in once if it was already plugged in."
cups-brother-ql add-printer "$@"
