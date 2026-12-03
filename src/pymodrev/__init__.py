"""pyModRev: model revision of Boolean networks."""

import logging as _logging

from pymodrev.api import (
    check,
    model_from_dict,
    model_from_file,
    model_to_file,
    repair,
)
from pymodrev.network.edge import Edge
from pymodrev.network.exceptions import (
    ConfigurationError,
    OutputExistsError,
    ParseError,
    PyModRevError,
    SolverError,
    UnknownNodeError,
    ValidationError,
)
from pymodrev.network.function import Function
from pymodrev.network.model import Model
from pymodrev.network.node import Node
from pymodrev.observations import Observations
from pymodrev.options import Options
from pymodrev.results import (
    AddEdge,
    ConsistencyResult,
    FlipEdge,
    FunctionRepair,
    Inconsistency,
    NodeRepair,
    RemoveEdge,
    RepairResult,
    RepairSolution,
)
from pymodrev.revision import Revision

# The library never configures logging; the application does.
_logging.getLogger(__name__).addHandler(_logging.NullHandler())

__all__ = [
    # building blocks
    "Model", "Observations", "Options", "Revision",
    "model_from_dict", "model_from_file", "model_to_file",
    # one-shot helpers
    "check", "repair",
    # results
    "ConsistencyResult", "Inconsistency", "RepairResult", "RepairSolution",
    "NodeRepair", "FunctionRepair", "FlipEdge", "RemoveEdge", "AddEdge",
    # errors
    "PyModRevError", "ValidationError", "UnknownNodeError", "ParseError",
    "SolverError", "ConfigurationError", "OutputExistsError",
    # model parts
    "Edge", "Function", "Node",
]
