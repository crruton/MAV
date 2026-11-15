"""Точка входа для сборки PyInstaller. См. scripts/build-engine.mjs."""

import sys

from mav_engine.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
