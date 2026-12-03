"""
The :class:`Observations` container: the experimental data a model is revised
against, built without any module-level state.
"""

from __future__ import annotations

import copy
import os
from typing import Iterator, List, Mapping, Optional, Set, Union

from pymodrev.network.exceptions import ParseError, ValidationError
from pymodrev.network.observation import Observation
from pymodrev.network.observation_set import ObservationSet
from pymodrev.updaters.factory import get_updater, is_valid_updater_type

__all__ = ["Observations"]

Value = Union[int, bool, str, None]

_NO_VALUE = ("", "na", "n/a", "nan", "*", "-")
_TRUE = ("1", "true", "t", "yes", "y")
_FALSE = ("0", "false", "f", "no", "n")
_NAMED_TIMES = ("init", "final")


def _coerce_value(obs_id: str, node_id: str, value: Value) -> Optional[int]:
    """0, 1, or None when the value means "no restriction on this node"."""
    if value is None:
        return None
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in _NO_VALUE:
            return None
        if normalized in _TRUE:
            return 1
        if normalized in _FALSE:
            return 0
        raise ValidationError(
            f"Observation '{obs_id}': node '{node_id}' has the non-binary value {value!r}")
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int) and value in (0, 1):
        return value
    raise ValidationError(
        f"Observation '{obs_id}': node '{node_id}' has the non-binary value {value!r}")


def _check_name(kind: str, name: object) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValidationError(f"{kind} must be a non-empty string, got {name!r}")
    return name


class Observations:
    """
    A collection of named observations.

    Every method adds one named observation (an *experiment profile*); the
    names must be unique inside the collection. Values are 0/1 (or ``True``/
    ``False``, or strings such as ``"1"``/``"yes"``); ``None``, ``""``,
    ``"NA"``, ``"*"`` and ``"-"`` mean "no restriction on this node".

    The collection is a plain value: nothing is shared between instances, and
    a :class:`~pymodrev.Revision` takes a snapshot of it when it is created.
    """

    def __init__(self) -> None:
        self._set = ObservationSet()

    # ----------------------------------------------------------------- query
    @property
    def ids(self) -> List[str]:
        """The names of the observations, in insertion order."""
        return list(self._set.observations_dictionary)

    def __len__(self) -> int:
        return len(self._set.observations_dictionary)

    def __contains__(self, obs_id: object) -> bool:
        return obs_id in self._set.observations_dictionary

    def __iter__(self) -> Iterator[str]:
        return iter(self.ids)

    def __repr__(self) -> str:
        return f"Observations({self.ids})"

    def nodes(self) -> Set[str]:
        """Every node mentioned by any observation."""
        out: Set[str] = set()
        for observation in self._set.observations_dictionary.values():
            out |= observation.get_nodes()
        return out

    def copy(self) -> "Observations":
        """An independent copy."""
        other = Observations()
        other._set = copy.deepcopy(self._set)
        return other

    def _snapshot(self) -> ObservationSet:
        """A private deep copy of the underlying set (for a Revision)."""
        return copy.deepcopy(self._set)

    # ------------------------------------------------------------------- add
    def _register(self, obs_id: str, observation: Observation) -> None:
        if not observation.experiments:
            raise ValidationError(f"Observation '{obs_id}' has no data")
        if obs_id in self._set.observations_dictionary:
            raise ValidationError(f"Duplicated observation id '{obs_id}'")
        try:
            self._set.add_observation(observation)
        except ParseError as exc:   # same id inside a file: a duplicate profile
            raise ValidationError(str(exc)) from exc

    def _single_state(self, obs_id: str, state: Mapping[str, Value],
                      updater_type: str) -> None:
        _check_name("Observation id", obs_id)
        if not isinstance(state, Mapping):
            raise ValidationError(
                f"Observation '{obs_id}': expected a mapping node -> value, got {type(state).__name__}")
        observation = Observation(get_updater(updater_type))
        for node_id, value in state.items():
            _check_name(f"Observation '{obs_id}': node name", node_id)
            coerced = _coerce_value(obs_id, node_id, value)
            if coerced is not None:
                observation.add_data(obs_id, None, node_id, coerced)
        self._register(obs_id, observation)

    def _timed(self, obs_id: str, data: Mapping[Union[int, str], Mapping[str, Value]],
               updater_type: str) -> None:
        _check_name("Observation id", obs_id)
        if not isinstance(data, Mapping) or not all(
                isinstance(v, Mapping) for v in data.values()):
            raise ValidationError(
                f"Observation '{obs_id}': expected a mapping time -> (node -> value)")
        observation = Observation(get_updater(updater_type))
        for time, values in data.items():
            valid_int = isinstance(time, int) and not isinstance(time, bool) and time >= 0
            if not valid_int and time not in _NAMED_TIMES:
                raise ValidationError(
                    f"Observation '{obs_id}': invalid time {time!r} "
                    f"(a non-negative integer, 'init' or 'final')")
            for node_id, value in values.items():
                _check_name(f"Observation '{obs_id}': node name", node_id)
                coerced = _coerce_value(obs_id, node_id, value)
                if coerced is not None:
                    observation.add_data(obs_id, time, node_id, coerced)
        self._register(obs_id, observation)

    def steady(self, obs_id: str, state: Mapping[str, Value]) -> "Observations":
        """A steady state: the listed nodes keep these values forever."""
        self._single_state(obs_id, state, "steady")
        return self

    def notsteady(self, obs_id: str, state: Mapping[str, Value]) -> "Observations":
        """A state that is *not* steady (the network must move away from it)."""
        self._single_state(obs_id, state, "notsteady")
        return self

    def sync_ts(self, obs_id: str,
                data: Mapping[Union[int, str], Mapping[str, Value]]) -> "Observations":
        """A synchronous time series: ``{time: {node: value}}``."""
        self._timed(obs_id, data, "sync")
        return self

    def async_ts(self, obs_id: str,
                 data: Mapping[Union[int, str], Mapping[str, Value]]) -> "Observations":
        """An asynchronous time series: ``{time: {node: value}}``."""
        self._timed(obs_id, data, "async")
        return self

    def sync_reach(self, obs_id: str, init: Mapping[str, Value],
                   final: Mapping[str, Value]) -> "Observations":
        """The ``final`` state is reachable from ``init`` (synchronous update)."""
        self._timed(obs_id, {"init": init, "final": final}, "reachsync")
        return self

    def async_reach(self, obs_id: str, init: Mapping[str, Value],
                    final: Mapping[str, Value]) -> "Observations":
        """The ``final`` state is reachable from ``init`` (asynchronous update)."""
        self._timed(obs_id, {"init": init, "final": final}, "reachasync")
        return self

    def from_file(self, path: "os.PathLike[str] | str", updater: str) -> "Observations":
        """
        Adds the observations of a file (``.lp``, ``.csv``, ``.xlsx``) read
        with the given updater type (``sync``, ``async``, ``complete``,
        ``steady``, ``notsteady``, ``reachsync``, ``reachasync``).
        """
        from pymodrev.parsers.parser_observation import get_observation_parser

        if not is_valid_updater_type(updater):
            raise ValidationError(f"Updater '{updater}' not found")
        filename = os.fspath(path)
        try:
            observation = get_observation_parser(filename).read(
                filename, get_updater(updater))
        except ValidationError:
            raise
        except Exception as exc:
            raise ParseError(f"Cannot read observation file '{filename}': {exc}") from exc
        for exp in observation.experiments:
            if exp in self._set.observations_dictionary:
                raise ValidationError(f"Duplicated observation id '{exp}'")
        self._register(next(iter(sorted(observation.experiments)), filename), observation)
        return self
