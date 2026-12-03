"""
The :class:`Revision` session: a model and its observations, ready to be
checked and repaired.
"""

from __future__ import annotations

import copy
import logging
from typing import Optional

from pymodrev.configuration import configured
from pymodrev.network.exceptions import (
    EdgeNotFoundError, UnknownNodeError, ValidationError)
from pymodrev.network.model import Model
from pymodrev.observations import Observations
from pymodrev.options import Options
from pymodrev.repair.consistency import check_consistency
from pymodrev.repair.engine import search_repairs
from pymodrev.results import (
    ConsistencyResult, RepairResult, consistency_result, repair_result)

__all__ = ["Revision"]

logger = logging.getLogger(__name__)


class Revision:
    """
    Checks a Boolean network against observations and repairs it.

    >>> revision = Revision(model, observations, Options(solutions=1))
    >>> check = revision.check()          # ConsistencyResult
    >>> result = revision.repair(check)   # RepairResult

    The revision works on *snapshots*: it copies the model and the
    observations when it is created, so changing them afterwards has no effect
    on it, and it never modifies the ones it was given (each search runs on a
    private copy, also when it fails). The results it returns belong to it:
    another revision refuses them. Calls from several threads are safe; they
    take turns.
    """

    def __init__(self, model: Model, observations: Observations,
                 options: Optional[Options] = None) -> None:
        if not isinstance(model, Model):
            raise ValidationError(f"model must be a Model, got {type(model).__name__}")
        if not isinstance(observations, Observations):
            raise ValidationError(
                f"observations must be an Observations, got {type(observations).__name__}")
        if options is None:
            options = Options()
        elif not isinstance(options, Options):
            raise ValidationError(f"options must be an Options, got {type(options).__name__}")
        if len(observations) == 0:
            raise ValidationError("At least one observation is needed")

        missing = sorted(observations.nodes() - set(model.nodes))
        if missing:
            raise UnknownNodeError(
                f"Observations mention node(s) that are not in the model: {', '.join(missing)}")

        self._options = options
        self._model = copy.deepcopy(model)
        self._observations = observations._snapshot()
        self._apply_fixed(options)

    def _apply_fixed(self, options: Options) -> None:
        for node_id in options.fixed_nodes:
            node = self._model.get_node(node_id)
            if node is None:
                raise UnknownNodeError(f"Node {node_id} not found in the network.")
            node.is_fixed = True
        for source, target in options.fixed_edges:
            try:
                self._model.get_edge(source, target).is_fixed = True
            except EdgeNotFoundError as exc:
                raise ValidationError(str(exc)) from exc

    # ------------------------------------------------------------- accessors
    @property
    def options(self) -> Options:
        return self._options

    @property
    def model(self) -> Model:
        """A copy of the model this revision works on."""
        return copy.deepcopy(self._model)

    @property
    def observation_ids(self) -> list:
        return list(self._observations.observations_dictionary)

    def _settings(self, **extra):
        o = self._options
        return configured(solutions=o.solutions, repair_engine=o.engine,
                          force_optimum=o.exhaustive_search, debug=o.debug,
                          **extra)

    # ----------------------------------------------------------------- check
    def check(self) -> ConsistencyResult:
        """Is the model consistent with the observations?"""
        with self._settings(task="c"):
            raw, optimization = check_consistency(self._model, self._observations)
        return consistency_result(raw, optimization, owner=self)

    # ---------------------------------------------------------------- repair
    def repair(self, check: Optional[ConsistencyResult] = None) -> RepairResult:
        """
        Searches the repairs of the model. ``check`` is the result of
        :meth:`check` of this same revision; it is computed when omitted.
        """
        if check is None:
            check = self.check()
        elif not isinstance(check, ConsistencyResult) or check._owner is not self:
            raise ValidationError(
                "The consistency result belongs to another revision "
                "(use revision.check() of this one)")
        if check.consistent:
            return RepairResult(consistent=True, repairable=True, _owner=self)

        work = copy.deepcopy(self._model)
        raw = copy.deepcopy(check._raw)           # the search fills them in
        with self._settings(task="r"):
            pairs = search_repairs(work, self._observations, raw, check._optimization)
        return repair_result(pairs, work, owner=self)
