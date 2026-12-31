"""Starts cups-brother-ql from the Debian package, with its bundled brother_ql."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "vendor")]

from cups_brother_ql.__main__ import main  # noqa: E402

sys.exit(main())
