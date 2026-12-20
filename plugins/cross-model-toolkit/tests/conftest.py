"""Make the plugin scripts importable: the modules under test import each other
by bare name, as they do when run from the scripts directory."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "scripts")))
