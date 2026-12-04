import json
import os
import platform
import struct
import sys

import pytest

from devdoctor.cli import (
    TOOLS,
    cpu_types,
    diagnose,
    find_all,
    first_line,
    lacks_arm64,
    main,
    path_problems,
    render,
    under_rosetta,
)

X86_64, ARM64 = 0x01000007, 0x0100000C


def make_tool(directory, name, content=b"#!/bin/sh\n"):
    directory.mkdir(exist_ok=True)
    tool = directory / name
    tool.write_bytes(content)
    tool.chmod(0o755)
    return str(tool)


def macho(*cpus):
    """A thin Mach-O header for one CPU type, a universal one for several."""
    if len(cpus) == 1:
        return struct.pack("<III", 0xFEEDFACF, cpus[0], 0) + bytes(20)
    slices = b"".join(struct.pack(">IIIII", cpu, 0, 0, 0, 14) for cpu in cpus)
    return struct.pack(">II", 0xCAFEBABE, len(cpus)) + slices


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


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (macho(ARM64), [ARM64]),
        (macho(X86_64), [X86_64]),
        (macho(X86_64, ARM64), [X86_64, ARM64]),
        (
            struct.pack(">II", 0xCAFEBABF, 2)
            + struct.pack(">IIQQII", X86_64, 3, 0, 0, 14, 0)
            + struct.pack(">IIQQII", ARM64, 2, 0, 0, 14, 0),
            [X86_64, ARM64],
        ),
        (struct.pack(">III", 0xFEEDFACE, 18, 0) + bytes(16), [18]),  # big-endian ppc
        (b"#!/bin/sh\n", []),
        (b"", []),
        (b"\xcf\xfa\xed\xfe", []),  # Mach-O magic and nothing else
        (b"\xca\xfe\xba\xbe\x00\x00\x00\x34" + bytes(32), []),  # Java class file
        (struct.pack(">II", 0xCAFEBABE, 3) + bytes(20), []),  # truncated universal header
    ],
)
def test_cpu_types(header, expected):
    assert cpu_types(header) == expected


def test_lacks_arm64_only_opens_regular_files(tmp_path):
    os.mkfifo(tmp_path / "pipe")
    assert lacks_arm64(str(tmp_path / "pipe")) is False  # opening it would block
    assert lacks_arm64(str(tmp_path / "missing")) is False
    assert lacks_arm64(make_tool(tmp_path, "intel", macho(X86_64))) is True


@pytest.mark.parametrize(
    ("system", "machine", "arm64_hardware", "flagged"),
    [
        ("Darwin", "arm64", None, True),
        ("Darwin", "x86_64", "1", True),  # devdoctor itself under Rosetta: still Apple Silicon
        ("Darwin", "x86_64", "0", False),  # an Intel Mac
        ("Linux", "aarch64", None, False),
    ],
)
def test_tools_without_arm64_code_are_flagged_on_apple_silicon(
    tmp_path, monkeypatch, system, machine, arm64_hardware, flagged
):
    bin_dir = tmp_path / "bin"
    intel = make_tool(bin_dir, "git", macho(X86_64))
    make_tool(bin_dir, "node", macho(X86_64, ARM64))
    make_tool(bin_dir, "uv", macho(ARM64))
    make_tool(bin_dir, "npm")
    make_tool(tmp_path / "later", "uv", macho(X86_64))  # shadowed, so never run
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "machine", lambda: machine)
    calls = []

    def run(*command):
        calls.append(command)
        return arm64_hardware if command[0] == "/usr/sbin/sysctl" else None

    path = os.pathsep.join([str(bin_dir), str(tmp_path / "later")])
    problems = diagnose(path, run=run)["problems"]
    assert [problem for problem in problems if "arm64 code" in problem] == (
        [f"git has no arm64 code and runs under Rosetta: {intel}"] if flagged else []
    )
    # Headers are read directly: the only commands run are version probes and sysctl.
    assert {command[-1] for command in calls} <= {"--version", "hw.optional.arm64"}


def recording_tool(directory, name, output):
    """A stand-in command that saves its arguments next to itself and prints `output`."""
    script = f"#!/bin/sh\necho \"$@\" > '{directory / name}.args'\necho '{output}'\n"
    return make_tool(directory, name, script.encode())


def test_extra_tools_are_checked_after_the_built_in_ones(tmp_path, monkeypatch, capsys):
    bin_dir = tmp_path / "bin"
    terraform = recording_tool(bin_dir, "terraform", "Terraform v1.9.0")
    monkeypatch.setenv("PATH", str(bin_dir))
    assert main(["--json", "--tool", "terraform", "--tool", "git", "--tool", "go"]) == 0
    tools = json.loads(capsys.readouterr().out)["tools"]
    assert [tool["name"] for tool in tools] == [*TOOLS, "terraform", "go"]
    assert tools[-2:] == [
        {"name": "terraform", "path": terraform, "version": "Terraform v1.9.0", "shadowed": []},
        {"name": "go", "path": None, "version": None, "shadowed": []},
    ]
    assert (bin_dir / "terraform.args").read_text() == "--version\n"


@pytest.mark.parametrize("name", ["./terraform", "bin/terraform", "/bin/sh", ""])
def test_tool_names_that_are_paths_are_refused(tmp_path, monkeypatch, name):
    recording_tool(tmp_path, "terraform", "Terraform v1.9.0")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(SystemExit) as exc:
        main(["--tool", name])
    assert exc.value.code == 2
    assert not (tmp_path / "terraform.args").exists()
