"""
This module defines enumerations and configuration settings for handling 
inconsistencies and update types in a network analysis system.
"""

import threading
from contextlib import contextmanager
from dataclasses import dataclass, fields
from enum import Enum
from typing import Iterator

class Inconsistencies(Enum):
    """
    Enumeration representing different levels of inconsistencies in the system.

    Attributes:
        CONSISTENT (int): No inconsistency detected.
        SINGLE_INC_GEN (int): A general single inconsistency.
        SINGLE_INC_PART (int): A partial single inconsistency.
        DOUBLE_INC (int): A double inconsistency.
    """
    CONSISTENT = (0, "No inconsistency detected")
    SINGLE_INC_GEN = (1, "General single inconsistency")
    SINGLE_INC_PART = (2, "Partial single inconsistency")
    DOUBLE_INC = (3, "Double inconsistency")

    def __init__(self, int_val, description):
        self._value_ = int_val
        self.description = description
    def __str__(self):
        return f"{self.name} ({self.value}): {self.description}"


import importlib.metadata

try:
    _package_version = importlib.metadata.version('pymodrev')
except Exception:
    _package_version = '1.0.0-dev'

@dataclass
class Configuration:
    """Class representing the configuration settings for the system"""
    name: str = 'pyModRev'
    version: str = _package_version
    task: str = 'r' # default is show the repairs
    format: str = 'h' # default is human-readable format
    debug: bool = False
    function_asp: bool = True # Use ASP function program
    solutions: int = 3 # Number/Type of solutions presented (default=3)
    labelling: bool = False
    multiple_profiles: bool = True
    compare_level_function: bool = True
    exact_middle_function_determination: bool = True
    ignore_warnings: bool = False
    force_optimum: bool = False
    repair_engine: str = 'nearest'  # 'nearest' (default) or 'hasse' (legacy)
    check_consistency: bool = False  # Just check the consistency of the model and return
    fixed_nodes = ""  # List of node ids not to repair
    fixed_edges = ""  # List of edge ids not to repair
    input_filename: str = ""  # Input file for the model

    def __getitem__(self, key):
        return getattr(self, key)

    def __setitem__(self, key, value):
        setattr(self, key, value)


config = Configuration()

# The search code reads the settings from the global ``config``. A revision
# sets them for the duration of one call and restores them afterwards; the
# lock makes concurrent calls (threads) take turns instead of overwriting each
# other's settings.
_run_lock = threading.RLock()
_SETTINGS = tuple(f.name for f in fields(Configuration)) + ("fixed_nodes", "fixed_edges")


@contextmanager
def configured(**settings) -> Iterator[Configuration]:
    """
    Temporarily sets fields of the global ``config`` (``solutions=3``, ...).
    The previous values are restored on exit, also when an exception is
    raised, and only one thread at a time can be inside.
    """
    unknown = [name for name in settings if name not in _SETTINGS]
    if unknown:
        raise AttributeError(f"Unknown configuration setting(s): {', '.join(unknown)}")
    with _run_lock:
        saved = {name: getattr(config, name) for name in _SETTINGS}
        try:
            for name, value in settings.items():
                setattr(config, name, value)
            yield config
        finally:
            for name, value in saved.items():
                setattr(config, name, value)
