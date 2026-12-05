"""Entry point of ``memoryserves.exe``, the windowed tray app (``memoryserves.app:main``)."""

import sys

from memoryserves.app import main

if __name__ == "__main__":
    sys.exit(main())
