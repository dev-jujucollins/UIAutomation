"""Command-line tools for the UIAutomation framework."""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from dataclasses import asdict, dataclass
from pathlib import Path

from uiautomation.dashboard import write_dashboard
from uiautomation.utils.doctor import diagnose_environment, format_report
from uiautomation.utils.local_runner import SUITES, filtered_preset, run_suite
from uiautomation.utils.run_compare import compare_runtimes, format_comparison, has_regressions
from uiautomation.utils.run_history import (
    failed_tests,
    flaky_tests,
    format_history,
    latest_run,
    rerun_options,
    summarize_history,
)
from uiautomation.utils.selection import APPS, split_python_targets, swift_targets
from uiautomation.utils.simulator_control import (
    APPEARANCES,
    CONTENT_SIZES,
    SimulatorDevice,
    list_available_simulators,
    select_simulator,
    version_key,
)
from uiautomation.utils.simulator_health import (
    POLL_SECONDS,
    simulator_version,
    wait_for_simulators,
)
from uiautomation.utils.swift_runner import run_swift

# Help groups, in the order --help shows them.
CHOOSE = "Choose tests"
TARGET = "Device"
OPT_IN = "Opt-in tests"
SIMULATOR = "Simulator"
OUTPUT = "Output and reports"


@dataclass(frozen=True)
class _Option:
    """A test-run option and the pytest option it becomes."""

    flag: str
    pytest: str
    help: str
    group: str | None  # None: accepted, but not shown in --help
    aliases: tuple[str, ...] = ()  # older spellings, accepted but not shown
    metavar: str | None = None  # None: a switch that takes no value
    choices: tuple[str, ...] | None = None

    @property
    def dest(self) -> str:
        return self.pytest.lstrip("-").replace("-", "_")


_OPTIONS: tuple[_Option, ...] = (
    _Option(
        "--device",
        "--device-name",
        'Simulator or device name, e.g. "iPhone 18 Pro" (default: see `uiautomation devices`)',
        TARGET,
        ("--device-name",),
        "NAME",
    ),
    _Option(
        "--os",
        "--platform-version",
        "iOS version, e.g. 27.3 (default: latest matching simulator)",
        TARGET,
        ("--platform-version",),
        "VERSION",
    ),
    _Option(
        "--udid",
        "--udid",
        "Run on this physical device instead of a simulator (needs --team-id)",
        TARGET,
        metavar="UDID",
    ),
    _Option(
        "--team-id",
        "--team-id",
        "Apple Developer team that signs WebDriverAgent for --udid",
        TARGET,
        metavar="TEAM",
    ),
    _Option(
        "--appium-server",
        "--appium-server",
        "Appium server URL (default: http://localhost:4723, started if needed)",
        TARGET,
        metavar="URL",
    ),
    _Option(
        "--timeout",
        "--timeout",
        "Time limit per test, in seconds (default: 120)",
        OUTPUT,
        metavar="SECONDS",
    ),
    _Option(
        "--appearance",
        "--appearance",
        "Run in light or dark mode; the original is restored afterwards",
        SIMULATOR,
        choices=APPEARANCES,
    ),
    _Option(
        "--content-size",
        "--content-size",
        "Run at this text size, e.g. accessibility-extra-extra-extra-large; "
        "the original is restored afterwards",
        SIMULATOR,
        metavar="SIZE",
        choices=CONTENT_SIZES,
    ),
    _Option(
        "--headless-simulator",
        "--headless-simulator",
        "Don't open Device Hub (the Simulator window)",
        SIMULATOR,
    ),
    _Option(
        "--restart-simulator",
        "--restart-simulator",
        "Restart the simulator first, to recover a stuck one",
        SIMULATOR,
    ),
    _Option(
        "--no-reset",
        "--no-reset",
        "Keep app data, permissions and simulator state between sessions",
        SIMULATOR,
    ),
    _Option(
        "--skip-simulator-state-reset",
        "--skip-simulator-state-reset",
        "Don't close apps and reset privacy prompts before the run",
        SIMULATOR,
    ),
    _Option(
        "--lifecycle",
        "--run-lifecycle",
        "Include tests that create and delete their own data "
        "(use a disposable simulator, named with --device)",
        OPT_IN,
        ("--run-lifecycle",),
    ),
    _Option(
        "--maps-navigation",
        "--run-maps-navigation",
        "Include Maps turn-by-turn guidance (name the simulator with --device)",
        OPT_IN,
        ("--run-maps-navigation",),
    ),
    _Option(
        "--diagnostics",
        "--run-diagnostics",
        "Include locator, accessibility-label and snapshot diagnostics",
        OPT_IN,
        ("--run-diagnostics",),
    ),
    # Device presets set it already; kept for scripts that pass it.
    _Option("--run-integration", "--run-integration", "", None),
)

_TARGETS_HELP = (
    f"Apps to test ({', '.join(APPS)}) or pytest test IDs, e.g. "
    "tests/integration/test_maps.py::test_search (default: the whole suite)"
)


def _groups(parser: argparse.ArgumentParser, *titles: str) -> dict[str, argparse._ArgumentGroup]:
    return {title: parser.add_argument_group(title) for title in titles}


def _add_reporting(group: argparse._ArgumentGroup) -> None:
    group.add_argument(
        "--artifacts-dir",
        type=Path,
        default=Path("artifacts"),
        metavar="DIR",
        help="Where each run's folder goes (default: artifacts)",
    )
    delivery = group.add_mutually_exclusive_group()
    delivery.add_argument(
        "--email", action="store_true", help="Email the summary and HTML report afterwards"
    )
    delivery.add_argument(
        "--email-preview",
        action="store_true",
        help="Write the email and report without sending them",
    )
    group.add_argument(
        "--email-config",
        type=Path,
        default=Path("email.local"),
        metavar="FILE",
        help="SMTP settings for --email (default: email.local; see docs/reporting.md)",
    )


def _add_run_options(parser: argparse.ArgumentParser, *, apps_only: bool = False) -> None:
    """Options shared by every pytest command, grouped the way --help shows them."""
    groups = _groups(parser, CHOOSE, TARGET, OPT_IN, SIMULATOR, OUTPUT)
    groups[CHOOSE].add_argument(
        "targets",
        nargs="*",
        metavar="APP" if apps_only else "APP_OR_TEST",
        help=f"Only these apps' failures ({', '.join(APPS)})" if apps_only else _TARGETS_HELP,
    )
    groups[CHOOSE].add_argument(
        "-k", dest="keyword", metavar="EXPR", help="Only tests whose names match (pytest -k)"
    )
    groups[CHOOSE].add_argument(
        "-m", dest="markexpr", metavar="EXPR", help="Only tests with these markers (pytest -m)"
    )
    for option in _OPTIONS:
        target = groups[option.group] if option.group else parser
        settings: dict = {"dest": option.dest}
        if option.metavar is None and option.choices is None:
            settings["action"] = "store_true"
        else:
            settings.update(metavar=option.metavar, choices=option.choices)
        target.add_argument(
            option.flag, help=option.help if option.group else argparse.SUPPRESS, **settings
        )
        for alias in option.aliases:
            parser.add_argument(alias, help=argparse.SUPPRESS, **settings)
    groups[SIMULATOR].add_argument(
        "-n",
        dest="workers",
        metavar="N",
        help="Run on N simulators at once; each worker gets its own copy",
    )
    groups[OUTPUT].add_argument("-v", action="count", default=0, help="More output (repeatable)")
    groups[OUTPUT].add_argument("-q", action="count", default=0, help="Less output (repeatable)")
    _add_reporting(groups[OUTPUT])


def _forward_options(args: argparse.Namespace) -> list[str]:
    """Translate options to pytest's, keeping pass-through options last so they win."""
    forwarded = []
    for option in _OPTIONS:
        value = getattr(args, option.dest)
        if option.metavar is None and option.choices is None:
            if value:
                forwarded.append(option.pytest)
        elif value is not None:
            forwarded.extend([option.pytest, value])
    for option, value in (("-n", args.workers), ("-m", args.markexpr), ("-k", args.keyword)):
        if value is not None:
            forwarded.extend([option, value])
    forwarded.extend(["-v"] * args.v)
    forwarded.extend(["-q"] * args.q)
    for app in getattr(args, "apps", []):
        forwarded.extend(["--app", app])
    return forwarded + args.passthrough


def _suite_flags(suite: str) -> list[str]:
    """A preset's switches without its paths and markers, for running named tests."""
    flags: list[str] = []
    parts = iter(SUITES[suite])
    for part in parts:
        if part == "-m":
            next(parts, None)
        elif part.startswith("-"):
            flags.append(part)
    return flags


def _rerun(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Re-run the latest run's failures with its device and opt-in flags."""
    if not args.artifacts_dir.is_dir():
        parser.error("--artifacts-dir must be an existing directory")
    run = latest_run(args.artifacts_dir)
    if run is None:
        print(f"No finished run found under {args.artifacts_dir}.", file=sys.stderr)
        return 1
    failed = failed_tests(run)
    if not failed:
        print(f"Latest run {run.get('run_id')} had no failures; nothing to rerun.")
        return 0
    explicit = _forward_options(args)
    if (run.get("target") or {}).get("kind") == "physical" and "--udid" not in explicit:
        parser.error("The latest run used a physical device; pass --udid and --team-id again")
    # Options given now win over the recorded ones.
    recorded = rerun_options(run, skip=set(explicit))
    print(f"Rerunning {len(failed)} failed test(s) from run {run.get('run_id')}:")
    for nodeid in failed:
        print(f"  {nodeid}")
    return run_suite(
        "rerun",
        recorded + explicit,
        args.artifacts_dir,
        args.email,
        args.email_preview,
        args.email_config,
        selection=failed,
    )


def format_devices(
    devices: list[SimulatorDevice], target: SimulatorDevice | None, reason: str
) -> str:
    """List available simulators by runtime, newest first, marking the run target."""
    lines = []
    if target is not None:
        lines += [
            f"Default target: {target.name} (iOS {target.platform_version}) {target.udid}",
            f"  Why: {reason}",
            "  Override with --device-name and/or --platform-version.",
        ]
    else:
        lines.append(f"No target: {reason}")
    runtime = None
    # Newest runtime first, names alphabetical within each runtime.
    ordered = sorted(devices, key=lambda device: device.name)
    ordered.sort(key=version_key, reverse=True)
    for device in ordered:
        if device.platform_version != runtime:
            runtime = device.platform_version
            lines += ["", f"iOS {runtime}"]
        marker = "→" if device == target else " "
        lines.append(f"  {marker} {device.name:<28} {device.state:<9} {device.udid}")
    return "\n".join(lines)


# Every command, by section, as the overview in `uiautomation --help` lists them.
_SECTIONS: dict[str, dict[str, str]] = {
    "Run tests": {
        "smoke": "Quick check of each app",
        "integration": "Every regular device test",
        "journey": "Multi-screen navigation journeys",
        "unit": "Device-free unit tests",
        "all": "Unit and integration tests",
        "swift": "The Swift (XCUITest) suite, recorded and reported the same way",
        "rerun": "Rerun the latest run's failed tests on the same device",
    },
    "After an iOS update": {
        "locators": "Find page locators that no longer match anything",
        "accessibility": "Find visible controls without accessibility labels",
        "snapshots": "Save each app's main screen for `compare`",
        "compare": "Compare test results and screens between two iOS versions",
    },
    "Results and setup": {
        "dashboard": "Build an offline HTML dashboard of iOS runs",
        "history": "Pass/fail history of recent runs (--flaky for flaky tests)",
        "devices": "List simulators and show which one a run would use",
        "doctor": "Check that this Mac is ready to run tests",
        "wait-for-simulators": "Wait for macOS to finish preparing simulators (after an update)",
    },
}
_EXAMPLES = """\
examples:
  uiautomation smoke                          quick check on the default simulator
  uiautomation smoke calendar maps --os 27.3  just Calendar and Maps, on iOS 27.3
  uiautomation swift calendar --email         the Swift Calendar tests, emailed
  uiautomation compare --from 27.2 --to 27.3  what changed between two iOS versions
  uiautomation <command> -h                   one command's options"""
_SUITE_EXAMPLES = {
    "smoke": "uiautomation smoke\n  uiautomation smoke calendar --os 27.3",
    "integration": "uiautomation integration maps reminders\n"
    "  uiautomation integration --lifecycle --device 'UIAutomation Lifecycle'",
    "journey": "uiautomation journey safari",
    "unit": "uiautomation unit\n  uiautomation unit -k snapshot",
    "all": "uiautomation all --email",
    "locators": "uiautomation locators --os 27.3",
    "accessibility": "uiautomation accessibility messages",
    "snapshots": "uiautomation snapshots --os 27.2 && uiautomation snapshots --os 27.3\n"
    "  uiautomation compare --from 27.2 --to 27.3",
}
_PASSTHROUGH = "Anything after -- goes to {tool} unchanged, e.g. -- {example}"


def _overview() -> str:
    width = max(len(name) for commands in _SECTIONS.values() for name in commands) + 2
    lines = []
    for title, commands in _SECTIONS.items():
        lines.append(f"{title}:")
        lines += [f"  {name:<{width}}{summary}" for name, summary in commands.items()]
        lines.append("")
    return "\n".join(lines).rstrip()


def _command(commands, name: str, usage: str, epilog: str = "", description: str = ""):
    summary = next(s[name] for s in _SECTIONS.values() if name in s)
    return commands.add_parser(
        name,
        usage=f"uiautomation {name} {usage}",
        description=textwrap.fill(f"{summary}. {description}".strip(), 80),
        epilog=epilog or None,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )


def build_parser() -> argparse.ArgumentParser:
    """The command-line parser, with a sectioned overview and grouped options."""
    parser = argparse.ArgumentParser(
        prog="uiautomation",
        usage="uiautomation <command> [apps or tests] [options]",
        description=_overview(),
        epilog=_EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    commands = parser.add_subparsers(
        dest="command", required=True, metavar="<command>", help=argparse.SUPPRESS
    )
    pytest_passthrough = _PASSTHROUGH.format(tool="pytest", example="--maxfail=1")
    for suite in SUITES:
        direct = _command(
            commands,
            suite,
            "[APP_OR_TEST ...] [options] [-- PYTEST_ARGS]",
            f"examples:\n  {_SUITE_EXAMPLES[suite]}\n\n{pytest_passthrough}",
        )
        direct.set_defaults(suite=suite)
        _add_run_options(direct)
    # Older spelling of the suite commands, kept for scripts: run --suite NAME.
    run = commands.add_parser("run", allow_abbrev=False)
    run.add_argument(
        "--suite",
        choices=tuple(SUITES),
        default="unit",
        help="Suite to run; same as `uiautomation SUITE` (default: unit)",
    )
    _add_run_options(run)
    rerun = _command(
        commands,
        "rerun",
        "[APP ...] [options] [-- PYTEST_ARGS]",
        "examples:\n  uiautomation rerun\n  uiautomation rerun calendar --timeout 300",
        "Uses the latest run's device and opt-ins; options given here win.",
    )
    _add_run_options(rerun, apps_only=True)
    _add_swift(commands)
    _add_tools(commands)
    return parser


def _add_swift(commands) -> None:
    swift = _command(
        commands,
        "swift",
        "[APP_OR_TEST ...] [options] [-- XCODEBUILD_ARGS]",
        "examples:\n  uiautomation swift --plan Smoke\n"
        "  uiautomation swift calendar maps --os 27.3\n"
        "  uiautomation swift CalendarTests/testTapToday\n\n"
        + _PASSTHROUGH.format(tool="xcodebuild", example="-parallel-testing-enabled NO"),
    )
    groups = _groups(swift, CHOOSE, TARGET, OPT_IN, OUTPUT)
    groups[CHOOSE].add_argument(
        "tests",
        nargs="*",
        metavar="APP_OR_TEST",
        help=f"Apps ({', '.join(APPS)}), test classes such as CalendarTests, or "
        "Class/testMethod names (default: the plan)",
    )
    groups[CHOOSE].add_argument(
        "--plan",
        type=str.capitalize,
        choices=("All", "Smoke", "Journey"),
        help="Test plan to run when no apps or tests are named (default: All)",
    )
    groups[TARGET].add_argument(
        "--device",
        metavar="NAME",
        help="Simulator name (default: see `uiautomation devices`)",
    )
    swift.add_argument("--device-name", dest="device", help=argparse.SUPPRESS)
    groups[TARGET].add_argument(
        "--os",
        dest="os_version",
        metavar="VERSION",
        help="iOS version (default: latest matching simulator)",
    )
    swift.add_argument("--platform-version", dest="os_version", help=argparse.SUPPRESS)
    groups[TARGET].add_argument(
        "--udid", metavar="UDID", help="Exact simulator, instead of --device and --os"
    )
    for flag, help_text in (
        (
            "--lifecycle",
            "Include tests that create and delete their own data (use a disposable simulator)",
        ),
        ("--maps-navigation", "Include Maps turn-by-turn guidance"),
        ("--diagnostics", "Include locator-health and accessibility-label diagnostics"),
    ):
        dest = flag[2:].replace("-", "_")
        groups[OPT_IN].add_argument(flag, dest=dest, action="store_true", help=help_text)
        swift.add_argument(
            f"--run-{flag[2:]}", dest=dest, action="store_true", help=argparse.SUPPRESS
        )
    groups[OUTPUT].add_argument(
        "--verbose",
        action="store_true",
        help="Show xcodebuild's own output instead of one line per test",
    )
    _add_reporting(groups[OUTPUT])


def _add_target(parser: argparse.ArgumentParser, device_help: str, os_help: str) -> None:
    """--device and --os, accepting the older --device-name and --platform-version."""
    parser.add_argument("--device", dest="device_name", metavar="NAME", help=device_help)
    parser.add_argument("--device-name", dest="device_name", help=argparse.SUPPRESS)
    parser.add_argument("--os", dest="platform_version", metavar="VERSION", help=os_help)
    parser.add_argument("--platform-version", dest="platform_version", help=argparse.SUPPRESS)


def _add_tools(commands) -> None:
    artifacts = {
        "type": Path,
        "default": Path("artifacts"),
        "metavar": "DIR",
        "help": "Folder holding the runs (default: artifacts)",
    }
    as_json = {"action": "store_true", "help": "Print JSON instead of text"}

    compare = _command(
        commands,
        "compare",
        "--from VERSION --to VERSION [options]",
        "examples:\n  uiautomation snapshots --os 27.2 && uiautomation snapshots --os 27.3\n"
        "  uiautomation compare --from 27.2 --to 27.3 --device 'iPhone 18 Pro'",
        "Uses the newest result of each test and snapshot of each screen on each version. "
        "Exits 1 when a test that passed on --from fails on --to.",
    )
    compare.add_argument(
        "--from",
        dest="before",
        required=True,
        metavar="VERSION",
        help="Earlier iOS version, e.g. 27.2",
    )
    compare.add_argument(
        "--to", dest="after", required=True, metavar="VERSION", help="Later iOS version, e.g. 27.3"
    )
    compare.add_argument("--device", metavar="NAME", help="Only runs on this simulator")
    compare.add_argument("--device-name", dest="device", help=argparse.SUPPRESS)
    compare.add_argument("--artifacts-dir", **artifacts)
    compare.add_argument(
        "--limit", type=int, default=25, metavar="N", help="Most lines per section (default: 25)"
    )
    compare.add_argument("--json", **as_json)

    dashboard = _command(
        commands,
        "dashboard",
        "[options]",
        "examples:\n  uiautomation dashboard\n  uiautomation dashboard --runs 50 --output reports/recent.html",
    )
    dashboard.add_argument("--artifacts-dir", **artifacts)
    dashboard.add_argument(
        "--output",
        type=Path,
        default=Path("reports/dashboard.html"),
        metavar="FILE",
        help="HTML file to generate (default: reports/dashboard.html)",
    )
    dashboard.add_argument(
        "--runs", type=int, metavar="N", help="Most recent N completed iOS runs (default: all)"
    )

    history = _command(
        commands,
        "history",
        "[options]",
        "examples:\n  uiautomation history\n  uiautomation history --flaky --runs 20",
    )
    history.add_argument(
        "--flaky", action="store_true", help="Only tests that both passed and failed"
    )
    history.add_argument(
        "--runs", type=int, metavar="N", help="Only the most recent N completed runs (default: all)"
    )
    history.add_argument(
        "--limit", type=int, default=10, metavar="N", help="Most tests to list (default: 10)"
    )
    history.add_argument("--artifacts-dir", **artifacts)
    history.add_argument("--json", **as_json)

    devices = _command(
        commands,
        "devices",
        "[options]",
        "examples:\n  uiautomation devices\n  uiautomation devices --os 27.3",
    )
    _add_target(devices, "Resolve this simulator name", "Resolve this iOS version")
    output = devices.add_mutually_exclusive_group()
    output.add_argument("--json", **as_json)
    output.add_argument(
        "--udid-only", action="store_true", help="Print only the selected simulator ID"
    )

    doctor = _command(
        commands,
        "doctor",
        "[options]",
        "examples:\n  uiautomation doctor\n  uiautomation doctor --os 27.3 --headless-simulator",
        "Inspects Xcode, simulators, runtimes and Appium without changing anything.",
    )
    _add_target(
        doctor, "Check this simulator (default: the one a run would use)", "Check this iOS version"
    )
    doctor.add_argument(
        "--appium-server",
        default="http://localhost:4723",
        metavar="URL",
        help="Appium server URL (default: http://localhost:4723)",
    )
    doctor.add_argument(
        "--headless-simulator",
        action="store_true",
        help="Don't require Device Hub (the Simulator window)",
    )
    doctor.add_argument(
        "--require-server", action="store_true", help="Fail when Appium is not already running"
    )
    doctor.add_argument(
        "--run-driver-doctor",
        action="store_true",
        help="Also run Appium's XCUITest doctor (may apply fixes; one-minute limit)",
    )
    doctor.add_argument("--json", **as_json)

    settle = _command(
        commands,
        "wait-for-simulators",
        "[--os VERSION | --udid UDID] [--timeout SECONDS]",
        "examples:\n  uiautomation wait-for-simulators --os 27.2",
        "Test runs do this themselves before starting.",
    )
    target = settle.add_mutually_exclusive_group()
    target.add_argument(
        "--os",
        dest="platform_version",
        metavar="VERSION",
        help="iOS version to wait for (default: any)",
    )
    target.add_argument("--udid", metavar="UDID", help="Simulator whose iOS version to wait for")
    settle.add_argument("--platform-version", dest="platform_version", help=argparse.SUPPRESS)
    settle.add_argument(
        "--timeout",
        type=float,
        metavar="SECONDS",
        help="Longest wait (default: $UIAUTOMATION_SIMULATOR_WAIT or 600)",
    )


def main(argv: list[str] | None = None) -> int:
    """Run a framework command and return its process exit code."""
    parser = build_parser()
    arguments = list(sys.argv[1:] if argv is None else argv)
    # Everything after "--" goes to pytest or xcodebuild; split it off before parsing so
    # it can't be mistaken for app names or options.
    passthrough: list[str] = []
    if "--" in arguments:
        split = arguments.index("--")
        arguments, passthrough = arguments[:split], arguments[split + 1 :]
    args = parser.parse_args(arguments)
    args.passthrough = passthrough
    if passthrough and args.command not in (*SUITES, "run", "rerun", "swift"):
        parser.error(f"{args.command} takes no arguments after --")
    if args.command == "run" or args.command in SUITES or args.command == "rerun":
        try:
            args.apps, tests = split_python_targets(args.targets)
        except ValueError as error:
            parser.error(str(error))
        if tests and args.command == "rerun":
            parser.error("rerun takes app names; it reruns the latest run's failures")
    if args.command == "run" or args.command in SUITES:
        selection = {}
        if tests:
            # Named tests replace the preset's paths and markers but keep its switches.
            selection["selection"] = [*tests, *_suite_flags(args.suite)]
        elif args.markexpr is not None and "-m" in SUITES[args.suite]:
            selection["selection"] = filtered_preset(args.suite, args.markexpr)
            args.markexpr = None
        forwarded = _forward_options(args)
        if any(arg == "--artifacts-dir" or arg.startswith("--artifacts-dir=") for arg in forwarded):
            parser.error("Set --artifacts-dir before -- so the runner owns its report directory")
        return run_suite(
            args.suite,
            forwarded,
            args.artifacts_dir,
            args.email,
            args.email_preview,
            args.email_config,
            **selection,
        )
    if args.command == "rerun":
        return _rerun(args, parser)
    if args.command == "swift":
        if (args.lifecycle or args.maps_navigation) and not any(
            value and value.strip() for value in (args.device, args.udid)
        ):
            parser.error(
                "Swift lifecycle and navigation require an explicit simulator (--device or --udid)"
            )
        return run_swift(
            swift_targets(args.tests),
            args.artifacts_dir,
            plan=args.plan,
            device=args.device,
            os_version=args.os_version,
            udid=args.udid,
            lifecycle=args.lifecycle,
            maps_navigation=args.maps_navigation,
            diagnostics=args.diagnostics,
            email=args.email,
            preview=args.email_preview,
            email_config=args.email_config,
            extra=passthrough,
            verbose=args.verbose,
        )
    if args.command == "dashboard":
        if not args.artifacts_dir.is_dir():
            parser.error("--artifacts-dir must be an existing directory")
        try:
            count = write_dashboard(args.artifacts_dir, args.output, args.runs)
        except (OSError, ValueError) as error:
            parser.error(str(error))
        print(f"Dashboard for {count} iOS runs: {args.output.resolve()}")
        return 0
    if args.command == "history":
        if args.limit < 1:
            parser.error("--limit must be positive")
        if args.runs is not None and args.runs < 1:
            parser.error("--runs must be positive")
        if not args.artifacts_dir.is_dir():
            parser.error("--artifacts-dir must be an existing directory")
        history_report = summarize_history(args.artifacts_dir, args.runs)
        if args.json and args.flaky:
            history_report["tests"] = flaky_tests(history_report)
        print(
            json.dumps(history_report, indent=2)
            if args.json
            else format_history(history_report, args.limit, args.flaky)
        )
        return 0
    if args.command == "wait-for-simulators":
        try:
            version = simulator_version(args.udid) if args.udid else args.platform_version
            waited = wait_for_simulators(version, timeout=args.timeout)
        except RuntimeError as error:
            print(error, file=sys.stderr)
            return 1
        if waited < POLL_SECONDS:  # a longer wait already reported "ready after ..."
            print("Simulators are ready.")
        return 0
    if args.command == "compare":
        if args.limit < 1:
            parser.error("--limit must be positive")
        if not args.artifacts_dir.is_dir():
            parser.error("--artifacts-dir must be an existing directory")
        comparison = compare_runtimes(args.artifacts_dir, args.before, args.after, args.device)
        print(
            json.dumps(comparison, indent=2, ensure_ascii=False)
            if args.json
            else format_comparison(comparison, args.limit)
        )
        return 1 if has_regressions(comparison) else 0
    if args.command == "devices":
        available = [device for device in list_available_simulators() if device.is_available]
        target: SimulatorDevice | None = None
        try:
            target, reason = select_simulator(available, args.device_name, args.platform_version)
        except RuntimeError as error:
            reason = str(error)
        if args.udid_only:
            if target is None:
                print(reason, file=sys.stderr)
                return 1
            print(target.udid)
            return 0
        if args.json:
            print(
                json.dumps(
                    {
                        "target": asdict(target) if target else None,
                        "reason": reason,
                        "devices": [asdict(device) for device in available],
                    },
                    indent=2,
                )
            )
        else:
            print(format_devices(available, target, reason))
        if target is None:
            if args.json:
                print(reason, file=sys.stderr)
            return 1
        return 0
    report = diagnose_environment(
        device_name=args.device_name,
        platform_version=args.platform_version,
        server_url=args.appium_server,
        headless=args.headless_simulator,
        require_server=args.require_server,
        run_driver_doctor=args.run_driver_doctor,
    )
    print(json.dumps(report.to_dict(), indent=2) if args.json else format_report(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
