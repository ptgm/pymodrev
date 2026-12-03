"""
High-level API of pyModRev.

The main entry point is :class:`~pymodrev.Revision`; the functions here build
its inputs and give one-shot shortcuts. Nothing is kept between calls::

    import pymodrev as mrev

    model = mrev.model_from_dict({"A": "B", "B": "A && !C", "C": "!A"})
    obs = mrev.Observations()
    obs.steady("o1", {"A": 1, "B": 1, "C": 0})

    revision = mrev.Revision(model, obs, mrev.Options(solutions=1))
    check = revision.check()
    if not check.consistent:
        result = revision.repair(check)
        for repaired in result.models():
            mrev.model_to_file(repaired, "repaired.bnet")
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping, Optional

from pymodrev.network.exceptions import ParseError, ValidationError
from pymodrev.network.model import Model
from pymodrev.observations import Observations
from pymodrev.options import Options
from pymodrev.parsers.boolean_expression import (
    add_positive_autoregulation, parse_and_minimise_expression)
from pymodrev.parsers.parser_factory import get_parser
from pymodrev.results import ConsistencyResult, RepairResult
from pymodrev.revision import Revision

__all__ = ["model_from_dict", "model_from_file", "model_to_file", "check", "repair"]


def _coerce_expression(expression) -> str:
    if isinstance(expression, (bool, int)):
        return "1" if expression else "0"
    return expression if isinstance(expression, str) else str(expression)


def model_from_dict(model_definition: Mapping[str, object]) -> Model:
    """
    Builds a model from a mapping node -> Boolean expression, such as
    ``{"A": "B && !C", "B": "A", "C": 1}``. The expressions are parsed and
    simplified to get the edges, their signs and the functions.
    """
    if not isinstance(model_definition, Mapping) or not model_definition:
        raise ValidationError("A model definition must be a non-empty mapping node -> expression")
    network = Model()

    for node_id in model_definition:
        if not isinstance(node_id, str) or not node_id.strip():
            raise ValidationError(f"Invalid node name {node_id!r}")
        network.add_node(node_id)

    for node_id, expression in model_definition.items():
        target_node = network.get_node(node_id)
        expression_text = _coerce_expression(expression).strip()
        if expression_text in ("0", "1"):
            if expression_text == "1":
                add_positive_autoregulation(network, target_node, node_id)
            continue
        try:
            status = parse_and_minimise_expression(
                network, target_node, node_id, expression_text)
        except Exception as exc:
            raise ParseError(
                f"Invalid expression for node '{node_id}': {expression_text!r} ({exc})") from exc
        if status is not None and status < 0:
            raise ParseError(
                f"Invalid expression for node '{node_id}': {expression_text!r} "
                f"(cannot be parsed, or is not a monotone function; see the log)")

    return network


def model_from_file(filepath: "os.PathLike[str] | str") -> Model:
    """Loads a model from a file (``.bnet``, ``.zginml``, ``.ginml`` or ``.lp``)."""
    filename = os.fspath(filepath)
    network = Model()
    try:
        status = get_parser(filename).read(network, filename)
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"Cannot read model file '{filename}': {exc}") from exc
    if status is not None and status < 1:
        raise ParseError(
            f"Model file '{filename}' has errors (see the log for details)")
    return network


def model_to_file(model: Model, filepath: "os.PathLike[str] | str", *,
                  overwrite: bool = False) -> None:
    """
    Writes a model to a file; the format is given by the extension. An existing
    file is only replaced with ``overwrite=True`` (otherwise ``FileExistsError``).
    """
    path = Path(filepath)
    if path.exists() and not overwrite:
        raise FileExistsError(f"'{path}' already exists (use overwrite=True)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    get_parser(str(path)).write(model, str(path))


def check(model: Model, observations: Observations, *,
          options: Optional[Options] = None, **option_values) -> ConsistencyResult:
    """
    One-shot :meth:`Revision.check`. Settings can be given as an
    :class:`Options` or as keywords (``check(model, obs, solutions=2)``).
    """
    return Revision(model, observations, _options(options, option_values)).check()


def repair(model: Model, observations: Observations, *,
           options: Optional[Options] = None, **option_values) -> RepairResult:
    """
    One-shot :meth:`Revision.repair` (it checks the consistency first).
    Settings can be given as an :class:`Options` or as keywords
    (``repair(model, obs, solutions=3, engine="nearest")``).
    """
    return Revision(model, observations, _options(options, option_values)).repair()


def _options(options: Optional[Options], values: dict) -> Options:
    if options is not None and values:
        raise ValidationError("Give either options or option keywords, not both")
    if options is not None:
        return options
    try:
        return Options(**values)
    except TypeError as exc:
        raise ValidationError(str(exc)) from exc
