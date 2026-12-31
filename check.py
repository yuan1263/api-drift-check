#!/usr/bin/env python3
"""Entry point: python check.py --base-url ... --key ... --model ..."""

from __future__ import annotations

import sys

from apidrift.cli import main

if __name__ == "__main__":
    sys.exit(main())
