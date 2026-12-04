"""Inspect a developer machine and report common environment problems."""

import argparse
import json
import os
import platform
import shutil
import struct
import subprocess
from collections.abc import Callable, Sequence
from importlib.metadata import version

TOOLS = ("git", "python3", "node", "npm", "pnpm", "uv", "pixi", "docker")
CPU_TYPE_ARM64 = 0x0100000C  # <mach/machine.h>; arm64e binaries use it too

Runner = Callable[..., str | None]


def absolute_path() -> str:
    """PATH without relative entries, so nothing is ever run from the current directory."""
    entries = os.environ.get("PATH", "").split(os.pathsep)
    return os.pathsep.join(entry for entry in entries if os.path.isabs(entry))


def first_line(*command: str) -> str | None:
    """Run a short, read-only command and return the first line it prints."""
    # Scripts like npm find their interpreter through PATH, so they get the safe PATH too.
    env = {**os.environ, "PATH": absolute_path()}
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=5,
            check=False,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    output = (result.stdout or result.stderr).strip()
    return output.splitlines()[0] if result.returncode == 0 and output else None


def find_all(tool: str, path: str) -> list[str]:
    """Every distinct executable named `tool` on `path`, in lookup order."""
    found, seen = [], set()
    for entry in path.split(os.pathsep):
        if not os.path.isabs(entry):
            continue  # relative entries resolve against the current directory: never run them
        hit = shutil.which(tool, path=entry)
        if hit and (real := os.path.realpath(hit)) not in seen:
            seen.add(real)
            found.append(hit)
    return found


def tool_name(value: str) -> str:
    # A name with a slash is a path, which shutil.which resolves against the current directory.
    if not value or "/" in value:
        raise argparse.ArgumentTypeError("must be a command name, not a path")
    return value


def path_problems(path: str) -> list[str]:
    problems, seen = [], set()
    for entry in path.split(os.pathsep):
        if not entry:
            problems.append("PATH has an empty entry, which means the current directory")
        elif not os.path.isabs(entry):
            problems.append(f"PATH entry is relative to the current directory: {entry}")
        elif entry in seen:
            problems.append(f"PATH lists {entry} more than once")
        elif not os.path.isdir(entry):
            problems.append(f"PATH entry does not exist: {entry}")
        seen.add(entry)
    return problems


def under_rosetta(system: str, machine: str, run: Runner) -> bool:
    """True when the Python running devdoctor is an x86_64 build on Apple Silicon."""
    return (
        system == "Darwin"
        and machine == "x86_64"
        and run("/usr/sbin/sysctl", "-n", "hw.optional.arm64") == "1"
    )


def cpu_types(header: bytes) -> list[int]:
    """CPU types in a thin or universal Mach-O header; empty for scripts and anything else."""
    if header[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf") and len(header) >= 8:
        (count,) = struct.unpack_from(">I", header, 4)
        size = 20 if header[3] == 0xBE else 32  # fat_arch or fat_arch_64
        # Java class files share this magic; their "count" is a class file version >= 45.
        if count >= 20 or len(header) < 8 + count * size:
            return []
        return [struct.unpack_from(">I", header, 8 + i * size)[0] for i in range(count)]
    for order in "<>":
        if len(header) >= 8 and struct.unpack_from(order + "I", header)[0] in (
            0xFEEDFACE,
            0xFEEDFACF,
        ):
            return [struct.unpack_from(order + "I", header, 4)[0]]
    return []


def lacks_arm64(path: str) -> bool:
    """True when `path` is a Mach-O binary with no arm64 code, read from its header."""
    if not os.path.isfile(path):
        return False  # opening a FIFO would block
    try:
        with open(path, "rb") as binary:
            cpus = cpu_types(binary.read(4096))
    except OSError:
        return False
    return bool(cpus) and CPU_TYPE_ARM64 not in cpus


def diagnose(path: str, run: Runner = first_line, names: Sequence[str] = TOOLS) -> dict:
    system, machine = platform.system(), platform.machine()
    problems = path_problems(path)
    rosetta = under_rosetta(system, machine, run)
    if rosetta:
        problems.append("devdoctor's Python is an x86_64 build running under Rosetta")
    apple_silicon = system == "Darwin" and (machine == "arm64" or rosetta)
    tools = []
    for name in names:
        hits = find_all(name, path)
        if apple_silicon and hits and lacks_arm64(hits[0]):
            problems.append(f"{name} has no arm64 code and runs under Rosetta: {hits[0]}")
        tools.append(
            {
                "name": name,
                "path": hits[0] if hits else None,
                "version": run(hits[0], "--version") if hits else None,
                "shadowed": hits[1:],
            }
        )
    return {
        "system": {"platform": platform.platform(terse=True), "machine": machine},
        "tools": tools,
        "problems": problems,
    }


def render(report: dict) -> str:
    system = report["system"]
    lines = [f"System   {system['platform']} ({system['machine']})", "", "Tools"]
    width = max(len(tool["name"]) for tool in report["tools"])
    for tool in report["tools"]:
        if not tool["path"]:
            lines.append(f"  {tool['name']:<{width}}  missing")
            continue
        lines.append(f"  {tool['name']:<{width}}  {tool['version'] or '?'}  ({tool['path']})")
        lines.extend(f"  {'':<{width}}  also on PATH: {other}" for other in tool["shadowed"])
    lines += ["", "Problems"] + [f"  ! {problem}" for problem in report["problems"]]
    if not report["problems"]:
        lines.append("  none found")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="devdoctor",
        description="Inspect your development environment. Read-only: nothing is changed.",
    )
    parser.add_argument("--version", action="version", version=version("isumitjha-devdoctor"))
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument(
        "--tool",
        action="append",
        default=[],
        type=tool_name,
        metavar="NAME",
        help="also check this command; repeat for more",
    )
    args = parser.parse_args(argv)
    names = list(dict.fromkeys([*TOOLS, *args.tool]))
    report = diagnose(os.environ.get("PATH", ""), names=names)
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
