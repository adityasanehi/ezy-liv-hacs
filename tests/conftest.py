"""Test setup: load the integration package without importing Home Assistant."""

from __future__ import annotations

import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMPONENT = os.path.join(ROOT, "custom_components", "ezy_liv")

if "ezy_liv" not in sys.modules:
    package = types.ModuleType("ezy_liv")
    package.__path__ = [COMPONENT]
    sys.modules["ezy_liv"] = package
