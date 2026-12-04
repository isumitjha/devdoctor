"""Inspect a developer machine and report common environment problems."""

import argparse
import json
import os
import platform
import shutil
import subprocess
from collections.abc import Callable
from importlib.metadata import version

TOOLS = ("git", "python3", "node", "npm", "pnpm", "uv", "pixi", "docker")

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


def diagnose(path: str, run: Runner = first_line) -> dict:
    system, machine = platform.system(), platform.machine()
    problems = path_problems(path)
    if under_rosetta(system, machine, run):
        problems.append("devdoctor's Python is an x86_64 build running under Rosetta")
    tools = []
    for name in TOOLS:
        hits = find_all(name, path)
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
    args = parser.parse_args(argv)
    report = diagnose(os.environ.get("PATH", ""))
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
