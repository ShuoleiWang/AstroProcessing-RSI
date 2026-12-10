"""``astro-rsi``: doctor, preflight, gates, run, verify.

Every command prints one conclusion line last, on every exit path.

Exit codes: 0 done (for ``gates`` and ``run``: every value that has a range was measured
and lies inside it); 2 the gates found at least one veto; 3 they found no veto but could
not measure a value that has a range; 1 the command failed (``run``: nothing was
published); 64 the command line was refused (EX_USAGE). ``run`` publishes its folder
with exit codes 0, 2 and 3 alike: the candidate's defects are part of the record.
``verify`` exits 1 when a folder is not as its receipt records.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .contracts import GateResult, Handoff, Range

EXIT_OK, EXIT_FAILED, EXIT_VETOED, EXIT_UNJUDGED, EXIT_USAGE = 0, 1, 2, 3, 64


class UsageError(ValueError):
    """The command line asks for something the command cannot do."""


def _conclude(line: str, code: int) -> int:
    """Print the command's one conclusion line, with no folder of any path in it."""
    from .pi.paths import scrub_paths

    print(scrub_paths(line), flush=True)
    return code


# --------------------------------------------------------------------------
# doctor
# --------------------------------------------------------------------------


def cmd_doctor(args: argparse.Namespace) -> int:
    from .pi.config import ConfigError, load_config
    from .pi.doctor import doctor

    try:
        config = load_config()
    except ConfigError as exc:
        return _conclude(f"doctor FAILED: {exc}", EXIT_FAILED)
    report = doctor(config)
    print(report.to_text())
    return EXIT_OK if report.ok else EXIT_FAILED


# --------------------------------------------------------------------------
# preflight
# --------------------------------------------------------------------------


def parse_channels(values: Sequence[str] | None) -> dict[str, str] | None:
    """``FILE=TOKEN`` pairs for loose masters (file name in the folder -> filter token)."""
    if not values:
        return None
    out: dict[str, str] = {}
    for v in values:
        name, sep, token = v.partition("=")
        if not sep or not name or not token or "/" in name:
            raise UsageError(f"--channel {v!r}: give FILE=TOKEN with a file name in the folder")
        if name in out:
            raise UsageError(f"--channel {name} given twice")
        out[name] = token
    return out


def open_handoff(folder: Path, loose: bool, channels: Sequence[str] | None = None) -> Handoff:
    """The engine's published directory, or with ``loose`` a folder of loose masters."""
    from .handoff import read_handoff, read_loose_masters

    names = parse_channels(channels)
    if names is not None and not loose:
        raise UsageError("--channel names files of loose masters: it needs --loose-masters")
    return read_loose_masters(folder, names) if loose else read_handoff(folder)


def cmd_preflight(args: argparse.Namespace) -> int:
    from .conditions import measure_conditions
    from .preflight import preflight

    handoff = open_handoff(Path(args.masters), args.loose_masters, args.channel)
    report = preflight(handoff, measure_conditions(handoff))
    print(report.to_markdown())
    return _conclude(f"preflight done: {len(report.warnings)} warning(s)", EXIT_OK)


# --------------------------------------------------------------------------
# gates
# --------------------------------------------------------------------------


def load_author_ranges(path: str | None) -> dict[str, Range]:
    """The ranges of ``--ranges``, or the universal ones without it."""
    from .gates import UNIVERSAL_RANGES, RangesError, load_ranges

    try:
        return load_ranges(path) if path else UNIVERSAL_RANGES
    except RangesError as exc:
        raise UsageError(str(exc)) from None


def gates_outcome(results: Sequence[GateResult]) -> tuple[str, int]:
    """What the gates found, as one sentence, and the exit code that stands for it."""
    count = {
        v: sum(r.verdict == v for r in results)
        for v in ("VETO", "NO_VETO", "NO_RANGE", "NOT_MEASURED")
    }
    vetoes = [r.gate for r in results if r.verdict == "VETO"]
    # a value that has a range but could not be measured was not cleared: never exit 0 on it
    unjudged = [r.gate for r in results if r.verdict == "NOT_MEASURED" and r.allowed is not None]
    line = (
        f"{count['VETO']} veto(es) of {count['VETO'] + count['NO_VETO']} judged, "
        f"{count['NO_RANGE']} measured without a range, {count['NOT_MEASURED']} not measured"
    )
    if vetoes:
        line += f" ({', '.join(vetoes)})"
    if unjudged:
        line += f"; has a range but could not be measured: {', '.join(unjudged)}"
    if not vetoes and not unjudged:
        line += "; no veto is not approval"
    return line, EXIT_VETOED if vetoes else EXIT_UNJUDGED if unjudged else EXIT_OK


def cmd_gates(args: argparse.Namespace) -> int:
    from .gates import gate_table, load_display, run_gates

    if not args.pixel_scale > 0:
        raise UsageError("--pixel-scale must be positive")
    ranges = load_author_ranges(args.ranges)
    valid = Path(args.valid) if args.valid else None
    image = load_display(Path(args.image), args.pixel_scale, valid=valid)
    results = run_gates(image, ranges)
    print("\n".join(gate_table(results)))
    line, code = gates_outcome(results)
    return _conclude(f"gates: {line}", code)


# --------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------


def cmd_run(args: argparse.Namespace) -> int:
    from .run import RunRefused, run

    ranges = load_author_ranges(args.ranges)
    handoff = open_handoff(Path(args.masters), args.loose_masters, args.channel)
    try:
        result = run(handoff, Path(args.output), ranges)
    except RunRefused as exc:
        raise UsageError(str(exc)) from None
    line, code = gates_outcome(result.gates)
    receipt = result.receipt_id[:19]
    return _conclude(f"run published {result.output.name} ({receipt}): gates: {line}", code)


# --------------------------------------------------------------------------
# verify
# --------------------------------------------------------------------------


def cmd_verify(args: argparse.Namespace) -> int:
    from .receipt import ReceiptError, verify_folder

    folder = Path(args.folder)
    try:
        receipt = verify_folder(folder)
    except ReceiptError as exc:
        return _conclude(f"verify FAILED: {exc}", EXIT_FAILED)
    files = len(receipt.get("outputs", []))
    return _conclude(
        f"verify OK: {folder.name} is as its receipt records "
        f"({receipt['receiptId'][:19]}, {files} file(s))",
        EXIT_OK,
    )


# --------------------------------------------------------------------------
# the command line
# --------------------------------------------------------------------------


RANGES_HELP = "the ranges the author accepts, by result id"


def _masters_arguments(command: argparse.ArgumentParser) -> None:
    """The arguments that name a set of masters."""
    command.add_argument("masters", help="the folder Ultra-Fast WBPP published")
    command.add_argument(
        "--loose-masters",
        action="store_true",
        help="the folder holds linear masters without an engine receipt (nothing can be verified)",
    )
    command.add_argument(
        "--channel",
        action="append",
        metavar="FILE=TOKEN",
        help="with --loose-masters: read only the files named this way, under these filters "
        "(otherwise each file's FILTER keyword names it)",
    )


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="astro-rsi",
        description=(
            "Astrophotography post-processing: check a machine, measure masters, "
            "score a picture, publish a candidate."
        ),
    )
    p.add_argument("--version", action="version", version=f"astro-rsi {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="what this machine has for the PixInsight steps")

    pf = sub.add_parser(
        "preflight", help="verify a set of masters and report what the data can show"
    )
    _masters_arguments(pf)

    g = sub.add_parser("gates", help="measure the defects of a finished picture")
    g.add_argument("image", help="a 16- or 8-bit TIFF or PNG, or a JPEG")
    g.add_argument(
        "--pixel-scale", type=float, required=True, metavar="ARCSEC", help="arcsec per pixel"
    )
    g.add_argument("--ranges", metavar="JSON", help=RANGES_HELP)
    g.add_argument(
        "--valid",
        metavar="MASK",
        help="validity mask on the image's grid (FITS, .npy or TIFF; non-zero = data)",
    )

    r = sub.add_parser(
        "run", help="publish a candidate picture from a set of masters, scored and recorded"
    )
    _masters_arguments(r)
    r.add_argument("--output", required=True, metavar="FOLDER", help="a new folder to publish")
    r.add_argument("--ranges", metavar="JSON", help=RANGES_HELP)

    v = sub.add_parser("verify", help="check a published folder against its receipt")
    v.add_argument("folder", help="a folder `run` published")
    return p


COMMANDS = {
    "doctor": cmd_doctor,
    "preflight": cmd_preflight,
    "gates": cmd_gates,
    "run": cmd_run,
    "verify": cmd_verify,
}


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = parser().parse_args(argv)
    except SystemExit as exc:  # argparse already printed the help, the version or the error
        if exc.code in (0, None):
            return EXIT_OK
        return _conclude("astro-rsi: usage error", EXIT_USAGE)
    try:
        return COMMANDS[args.command](args)
    except UsageError as exc:
        return _conclude(f"{args.command} refused: {exc}", EXIT_USAGE)
    except (ValueError, OSError, RuntimeError) as exc:
        return _conclude(f"{args.command} FAILED: {exc.__class__.__name__}: {exc}", EXIT_FAILED)
    except Exception as exc:  # last resort: still one conclusion line and a failure code
        return _conclude(
            f"{args.command} FAILED unexpectedly: {exc.__class__.__name__}: {exc}", EXIT_FAILED
        )
    except BaseException as exc:  # an interrupt: still one conclusion line
        return _conclude(f"{args.command} INTERRUPTED ({exc.__class__.__name__})", EXIT_FAILED)


if __name__ == "__main__":
    sys.exit(main())
