"""
Command line interface of pyModRev.

Analyzes a model against observations and, if it is inconsistent, computes the
repair operations that make it consistent (see :class:`pymodrev.Revision`).

Exit codes: 0 for every normal outcome (consistent, inconsistent, repaired, no
repair possible), 1 for errors (unreadable or invalid input, an observation of
a node that is not in the model, an output file that exists and ``--overwrite``
was not given), 2 for command line usage errors.
"""

import argparse
import logging
import os
import sys
from typing import List, Optional

from pymodrev.configuration import config
from pymodrev.network.exceptions import ParseError, PyModRevError
from pymodrev.network.model import Model
from pymodrev.observations import Observations
from pymodrev.options import Options
from pymodrev.parsers.parser_factory import get_parser
from pymodrev.revision import Revision
from pymodrev.updaters.factory import is_valid_updater_type

logger = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_ERROR = 1


def build_parser() -> argparse.ArgumentParser:
    """The command line parser."""
    arg_parser = argparse.ArgumentParser(
        prog="pymodrev",
        description="""pyModRev - Python tool for model revision of Boolean networks.
Given a model and a set of observations, it determines if the model is consistent.
If not, it computes all the minimum number of repair operations in order to render it consistent.""",
        formatter_class=argparse.RawTextHelpFormatter,
        epilog=f"Version: {config.version}"
    )

    arg_parser.add_argument("--version", action="version",
                            version=f"%(prog)s {config.version}")
    arg_parser.add_argument("-m", "--model",
                            required=True, help="Input model file")
    arg_parser.add_argument("-obs", "--observations", nargs='+', action='extend',
                            required=True, metavar=('OBS', 'UPDATER'),
                            help="""List of observation files and updater pairs.
Each observation *must* be followed by its updater type.
Example: -obs obs1.csv async obs2.xls sync
Or: -obs obs1.csv async -obs obs2.xls sync""")
    arg_parser.add_argument('-t', '--task', choices=['c', 'r', 'm'], required=True,
                            help="""Specify the task to perform:
    c - check for consistency
    r - get repairs
    m - get repaired models (written next to the input model as model_N.ext)""")
    arg_parser.add_argument("--exhaustive-search", action="store_true",
                            help="""Force exhaustive search of function repair operations (default=false).
Only used by the legacy hasse engine; ignored by the nearest engine.""")
    arg_parser.add_argument("-s", "--solutions", type=int, choices=[1, 2, 3, 4], default=1,
                            help="""All solutions are optimal w.r.t. number of nodes needing repairs.
But a solution may be sub-optimal w.r.t. number of repair operations.
    1 - Show only the first ASP optimal solution, which may be
        sup-optimal in terms of repairs (fastest & default)
    2 - Show only the first ASP&repairs optimal solution
    3 - Show all optimal solutions
    4 - Show all optimal solutions, including sub-optimal repairs (slowest)
    """)
    arg_parser.add_argument("--repair-engine", choices=['nearest', 'hasse'], default='nearest',
                            help="""Engine used to repair a regulatory function (default=nearest):
    nearest - computes directly the consistent function closest to the original one
    hasse   - legacy breadth-first walk of the Hasse diagram (slow on nodes with many regulators)
    """)
    arg_parser.add_argument("-f", "--format", type=str, choices=['c', 'j', 'h'], default='h',
                            help="""Specify output format (default=h):
    c - compact format
    j - json format
    h - human-readable format""")
    arg_parser.add_argument("--fixed-nodes", nargs='+', action='extend',
                            help="""List of nodes ids not to repair.
Example: --fixed-nodes A B C""")
    arg_parser.add_argument("--fixed-edges", nargs='+', action='extend',
                            help="""List of edges ids not to repair.
Example: --fixed-edges A,B C;D E:F""")
    arg_parser.add_argument("--overwrite", action="store_true",
                            help="""With -t m: overwrite the repaired model files if they already exist.
Without it, existing files are listed and nothing is written.""")
    arg_parser.add_argument("-d", "--debug", action="store_true", help="Enable debug mode")
    return arg_parser


def _read_observations(arg_parser: argparse.ArgumentParser,
                       obs_args: List[str]) -> Observations:
    if len(obs_args) % 2 != 0:
        arg_parser.error("Expected an even number of arguments for -obs (pairs of obs_file and updater_name)")
    observations = Observations()
    for i in range(0, len(obs_args), 2):
        obs_path, updater_name = obs_args[i], obs_args[i + 1]
        if not is_valid_updater_type(updater_name):
            arg_parser.error(f"Updater '{updater_name}' not found in updaters directory")
        observations.from_file(obs_path, updater_name)
    return observations


def _write_models(result, parser, model_file: str, overwrite: bool) -> int:
    total = result.n_models
    if total == 0:
        logger.info("No repaired models to generate.")
        return EXIT_OK
    padding = len(str(total))
    prefix, ext = os.path.splitext(model_file)
    filenames = [f"{prefix}_{str(i + 1).zfill(padding)}{ext}" for i in range(total)]
    existing = [name for name in filenames if os.path.exists(name)]
    if existing and not overwrite:
        logger.error("Not writing any repaired model, these files already exist "
                     "(use --overwrite to replace them):\n  " + "\n  ".join(existing))
        return EXIT_ERROR
    for filename, model in zip(filenames, result.models()):
        parser.write(model, filename)
        print(f"Repaired model: {filename}")
    return EXIT_OK


def _run(args: argparse.Namespace, arg_parser: argparse.ArgumentParser) -> int:
    observations = _read_observations(arg_parser, args.observations)

    network = Model()
    parser = get_parser(args.model)
    try:
        status = parser.read(network, args.model)
    except (ValueError, OSError, PyModRevError) as exc:    # the parsers raise ValueError
        raise ParseError(str(exc)) from exc
    if status < 1 and not config.ignore_warnings:
        logger.error('Model definition with errors. Check documentation for input definition details.')
        return EXIT_ERROR

    options = Options(
        solutions=args.solutions,
        engine=args.repair_engine,
        exhaustive_search=args.exhaustive_search,
        fixed_nodes=args.fixed_nodes or (),
        fixed_edges=args.fixed_edges or (),
        debug=args.debug,
    )
    revision = Revision(network, observations, options)

    check = revision.check()
    if args.task == 'c' or check.consistent:
        print(check.render(args.format))
        return EXIT_OK

    result = revision.repair(check)
    if args.task == 'r':
        print(result.render(args.format))
        return EXIT_OK
    return _write_models(result, parser, args.model, args.overwrite)


def main(argv: Optional[List[str]] = None) -> int:
    """
    Runs the command line (``argv`` defaults to ``sys.argv[1:]``) and returns
    the exit code; it does not raise ``SystemExit``.
    """
    arg_parser = build_parser()
    try:
        args = arg_parser.parse_args(argv)
        # only the pymodrev loggers are configured, and only while running
        package_logger = logging.getLogger("pymodrev")
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter(
            '%(name)s - %(levelname)s: %(message)s' if args.debug else '%(message)s'))
        previous_level = package_logger.level
        package_logger.addHandler(handler)
        package_logger.setLevel(logging.DEBUG if args.debug else logging.WARNING)
        try:
            return _run(args, arg_parser)
        except PyModRevError as exc:
            logger.error(str(exc))
            return EXIT_ERROR
        finally:
            package_logger.removeHandler(handler)
            package_logger.setLevel(previous_level)
    except SystemExit as exc:        # argparse: usage errors (2), --help/--version (0)
        code = exc.code
        return code if isinstance(code, int) else (EXIT_OK if code is None else EXIT_ERROR)


if __name__ == '__main__':
    sys.exit(main())
