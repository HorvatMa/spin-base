#!/usr/bin/env python3
"""Start spinview_base without installing it:  python run.py [--sim] [...]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from spinview_base.app import main  # noqa: E402

sys.exit(main())
