"""Direct suite commands share selection and reporting with legacy invocation."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from uiautomation import cli


@pytest.mark.parametrize(
    "suite", ["unit", "integration", "all", "smoke", "journey", "locators", "accessibility"]
)
def test_direct_and_legacy_commands_have_identical_behavior(monkeypatch, suite):
    runner = MagicMock(return_value=1)
    monkeypatch.setattr(cli, "run_suite", runner)
    options = ["--email", "--device-name", "Test Simulator", "--platform-version", "27.0"]
    assert cli.main([suite, *options]) == 1
    direct = runner.call_args
    assert cli.main(["run", "--suite", suite, *options]) == 1
    assert runner.call_args == direct
    assert direct.args[0] == suite
    assert direct.args[1] == ["--device-name", "Test Simulator", "--platform-version", "27.0"]
    assert direct.args[3] is True


def test_common_options_forward_without_separator(monkeypatch):
    runner = MagicMock(return_value=0)
    monkeypatch.setattr(cli, "run_suite", runner)
    options = [
        "--timeout",
        "600",
        "--appium-server",
        "http://localhost:4723",
        "--udid",
        "physical-device",
        "--team-id",
        "team",
        "--headless-simulator",
        "--restart-simulator",
        "--no-reset",
        "--skip-simulator-state-reset",
        "--run-diagnostics",
        "--run-lifecycle",
        "--run-maps-navigation",
        "-m",
        "maps and journey",
        "-k",
        "round_trip",
        "-vv",
    ]
    assert cli.main(["integration", *options]) == 0
    forwarded = runner.call_args.args[1]
    for option in ("--timeout", "--appium-server", "--udid", "--team-id", "-m", "-k"):
        assert forwarded[forwarded.index(option) + 1] == options[options.index(option) + 1]
    switches = [o.pytest for o in cli._OPTIONS if o.metavar is None and o.choices is None]
    for option in switches:
        assert (option in forwarded) == (option in options)
    assert forwarded.count("-v") == 2
    assert runner.call_args.args[3] is False


def test_pytest_passthrough_preserves_order_and_later_overrides(monkeypatch):
    runner = MagicMock(return_value=0)
    monkeypatch.setattr(cli, "run_suite", runner)
    extras = ["--timeout=600", "--maxfail=1", "-n", "0", "-o", "log_cli=true"]
    assert cli.main(["all", "--timeout", "300", "--", *extras]) == 0
    assert runner.call_args.args[1] == ["--timeout", "300", *extras]


def test_preview_and_reporting_paths_remain_runner_options(monkeypatch):
    runner = MagicMock(return_value=0)
    monkeypatch.setattr(cli, "run_suite", runner)
    assert (
        cli.main(
            [
                "unit",
                "--email-preview",
                "--artifacts-dir",
                "custom-artifacts",
                "--email-config",
                "custom.local",
                "-q",
            ]
        )
        == 0
    )
    assert runner.call_args.args == (
        "unit",
        ["-q"],
        Path("custom-artifacts"),
        False,
        True,
        Path("custom.local"),
    )


@pytest.mark.parametrize(
    "options",
    [
        ["--email", "--email-preview"],
        ["--device-nam", "Test Simulator"],
        ["--device-name"],
        ["--", "--artifacts-dir=other"],
    ],
)
def test_invalid_options_fail_before_starting_tests(monkeypatch, options):
    runner = MagicMock()
    monkeypatch.setattr(cli, "run_suite", runner)
    with pytest.raises(SystemExit) as error:
        cli.main(["smoke", *options])
    assert error.value.code == 2
    runner.assert_not_called()


def test_workers_option_forwards_to_pytest(monkeypatch):
    runner = MagicMock(return_value=0)
    monkeypatch.setattr(cli, "run_suite", runner)
    assert cli.main(["integration", "-n", "3", "-m", "smoke"]) == 0
    assert runner.call_args.args[1] == ["-n", "3", "-m", "smoke"]


def test_new_option_names_forward_as_pytest_options(monkeypatch):
    runner = MagicMock(return_value=0)
    monkeypatch.setattr(cli, "run_suite", runner)
    new = ["--device", "iPhone 18 Pro", "--os", "27.3", "--lifecycle", "--diagnostics"]
    assert cli.main(["integration", *new]) == 0
    assert runner.call_args.args[1] == [
        "--device-name",
        "iPhone 18 Pro",
        "--platform-version",
        "27.3",
        "--run-lifecycle",
        "--run-diagnostics",
    ]


def test_app_names_select_tests_and_ids_replace_the_suite_paths(monkeypatch):
    runner = MagicMock(return_value=0)
    monkeypatch.setattr(cli, "run_suite", runner)
    assert cli.main(["smoke", "Calendar", "maps", "--os", "27.3"]) == 0
    assert runner.call_args.args[1] == [
        "--platform-version",
        "27.3",
        "--app",
        "calendar",
        "--app",
        "maps",
    ]
    assert "selection" not in runner.call_args.kwargs
    test = "tests/integration/test_maps.py::test_search"
    assert cli.main(["locators", test]) == 0
    assert runner.call_args.kwargs["selection"] == [test, "--run-integration", "--run-diagnostics"]


@pytest.mark.parametrize(
    "words", [["calender"], ["rerun", "tests/integration/test_maps.py"], ["devices", "--", "-x"]]
)
def test_unknown_apps_and_misplaced_tests_are_rejected(monkeypatch, capsys, words):
    runner = MagicMock()
    monkeypatch.setattr(cli, "run_suite", runner)
    command = words if words[0] in ("rerun", "devices") else ["smoke", *words]
    with pytest.raises(SystemExit) as error:
        cli.main(command)
    assert error.value.code == 2
    runner.assert_not_called()
    if words == ["calender"]:
        assert "'calender' is not an app (settings, calendar" in capsys.readouterr().err


def test_overview_groups_commands_and_every_option_is_explained(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    overview = capsys.readouterr().out
    for section in ("Run tests:", "After an iOS update:", "Results and setup:", "examples:"):
        assert section in overview
    parser = cli.build_parser()
    (commands,) = [a for a in parser._actions if isinstance(a, cli.argparse._SubParsersAction)]
    listed = {name for section in cli._SECTIONS.values() for name in section}
    assert listed == set(commands.choices) - {"run"}
    for name, command in commands.choices.items():
        for action in command._actions:
            assert action.help, f"{name} {action.option_strings or action.dest} has no help"
