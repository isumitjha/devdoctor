import json
import os
import sys

import pytest

from devdoctor.cli import (
    diagnose,
    find_all,
    first_line,
    main,
    path_problems,
    render,
    under_rosetta,
)


def make_tool(directory, name):
    directory.mkdir(exist_ok=True)
    tool = directory / name
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    return str(tool)


def fake_run(*command):
    return f"{os.path.basename(command[0])} 1.0" if command[-1] == "--version" else None


def test_find_all_reports_shadowed_tools_in_path_order(tmp_path):
    first = make_tool(tmp_path / "a", "git")
    second = make_tool(tmp_path / "b", "git")
    path = os.pathsep.join([str(tmp_path / "a"), str(tmp_path / "b")])
    assert find_all("git", path) == [first, second]


def test_find_all_ignores_symlinks_to_the_same_binary(tmp_path):
    real = make_tool(tmp_path / "a", "git")
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "git").symlink_to(real)
    assert find_all("git", os.pathsep.join([str(tmp_path / "a"), str(tmp_path / "b")])) == [real]


def test_version_probes_never_see_relative_path_entries(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", os.path.dirname(sys.executable)]))
    seen = first_line(sys.executable, "-c", "import os; print(os.environ['PATH'])")
    assert seen == os.path.dirname(sys.executable)


def test_find_all_never_uses_relative_path_entries(tmp_path, monkeypatch):
    make_tool(tmp_path / "bin", "git")
    monkeypatch.chdir(tmp_path)
    assert find_all("git", os.pathsep.join(["bin", ""])) == []


def test_path_problems(tmp_path):
    existing = str(tmp_path)
    path = os.pathsep.join([existing, "", existing, str(tmp_path / "missing"), "."])
    problems = path_problems(path)
    assert len(problems) == 4
    assert "empty entry" in problems[0]
    assert "more than once" in problems[1]
    assert "does not exist" in problems[2]
    assert "relative" in problems[3]
    assert path_problems(existing) == []


@pytest.mark.parametrize(
    ("system", "machine", "arm64_hardware", "expected"),
    [
        ("Darwin", "x86_64", "1", True),
        ("Darwin", "x86_64", "0", False),
        ("Darwin", "x86_64", None, False),
        ("Darwin", "arm64", "1", False),
        ("Linux", "x86_64", "1", False),
    ],
)
def test_under_rosetta(system, machine, arm64_hardware, expected):
    calls = []

    def run(*command):
        calls.append(command[0])
        return arm64_hardware

    assert under_rosetta(system, machine, run) is expected
    assert set(calls) <= {"/usr/sbin/sysctl"}


def test_diagnose_reports_versions_and_missing_tools(tmp_path):
    git = make_tool(tmp_path / "bin", "git")
    report = diagnose(str(tmp_path / "bin"), run=fake_run)
    tools = {tool["name"]: tool for tool in report["tools"]}
    assert tools["git"] == {"name": "git", "path": git, "version": "git 1.0", "shadowed": []}
    assert tools["node"]["path"] is None
    assert report["problems"] == []
    assert "git 1.0" in render(report)
    assert "none found" in render(report)


def test_main_exit_code_reflects_problems(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert main([]) == 0
    monkeypatch.setenv("PATH", os.pathsep.join([str(tmp_path), str(tmp_path)]))
    assert main([]) == 1
    assert "more than once" in capsys.readouterr().out


def test_first_line_runs_commands_safely(tmp_path):
    assert first_line(sys.executable, "-c", "print('tool 1.2\\nmore')") == "tool 1.2"
    assert first_line(sys.executable, "-c", "import sys; sys.stderr.write('v9')") == "v9"
    assert first_line(sys.executable, "-c", "import sys; print('x'); sys.exit(3)") is None
    assert (
        first_line(sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'v\\xff')")
        == "v\ufffd"
    )
    assert first_line(str(tmp_path / "missing")) is None


def test_json_output_is_the_full_report(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", os.pathsep.join([str(tmp_path), str(tmp_path / "missing")]))
    assert main(["--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert set(report) == {"system", "tools", "problems"}
    assert report["problems"] == [f"PATH entry does not exist: {tmp_path / 'missing'}"]
    assert {tool["name"] for tool in report["tools"]} >= {"git", "python3", "uv"}
