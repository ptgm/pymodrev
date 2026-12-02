"""
This module defines enumerations and configuration settings for handling 
inconsistencies and update types in a network analysis system.
"""

from enum import Enum
from dataclasses import dataclass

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
    # evaluate candidate functions with the bit-parallel constraint rows
    # (pymodrev.repair.constraints); set to False to use the legacy
    # per-updater walk (kept for differential testing)
    fast_consistency: bool = True
    # clingo: core-guided optimisation (much faster than branch-and-bound on
    # the repaired-nodes objective); False restores the clingo defaults
    fast_asp: bool = True
    # reachability witnesses handed to the repair search for each optimal set
    # of repaired nodes: 'shortest' (default) or 'all' (every path within the
    # horizon: exponentially many)
    reach_witnesses: str = 'mixed'  # 'shortest' | 'mixed' | 'all'
    # upper bound on the witnesses per optimal set of repaired nodes (0: no limit)
    max_witnesses: int = 0
    # engine of the function repair: 'hasse' (walk the Hasse diagram) or 'asp'
    repair_engine: str = 'asp'
    # asp engine, auto quality: above this number of regulators take the first function
    asp_level_max_regulators: int = 8
    # 'mixed' mode: arbitrary non-shortest witnesses added per node set
    extra_witnesses: int = 20
    check_consistency: bool = False  # Just check the consistency of the model and return
    fixed_nodes = ""  # List of node ids not to repair
    fixed_edges = ""  # List of edge ids not to repair
    input_filename: str = ""  # Input file for the model

    def __getitem__(self, key):
        return getattr(self, key)

    def __setitem__(self, key, value):
        setattr(self, key, value)


config = Configuration()
