# devdoctor

[![CI](https://github.com/isumitjha/devdoctor/actions/workflows/ci.yml/badge.svg)](https://github.com/isumitjha/devdoctor/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

"Which `python3` am I actually running?" "Why does my PATH have that twice?" "Which of my three `node` installs wins?" `devdoctor` answers those in one command. It is read-only: it inspects your machine and changes nothing.

## Install

Requires Python 3.13+.

```sh
uv tool install git+https://github.com/isumitjha/devdoctor
# or run it once without installing
uvx --from git+https://github.com/isumitjha/devdoctor devdoctor
```

## Usage

```console
$ devdoctor
System   macOS-15.5 (arm64)

Tools
  git      git version 2.49.0  (/opt/homebrew/bin/git)
           also on PATH: /usr/bin/git
  python3  Python 3.13.5  (/opt/homebrew/bin/python3)
           also on PATH: /usr/bin/python3
  node     v22.16.0  (/opt/homebrew/bin/node)
  npm      10.9.2  (/opt/homebrew/bin/npm)
  pnpm     missing
  uv       uv 0.7.12  (/Users/me/.local/bin/uv)
  pixi     missing
  docker   missing

Problems
  ! PATH lists /opt/homebrew/bin more than once
```

For scripts and CI, `--json` prints the same report as JSON:

```sh
devdoctor --json | jq '.problems'
devdoctor --json | jq -r '.tools[] | select(.path == null) | .name'   # missing tools
```

To check more tools, add them with `--tool`, once per tool:

```sh
devdoctor --tool go --tool terraform
```

## What it checks

- **System:** OS version and CPU architecture.
- **Tools:** `git`, `python3`, `node`, `npm`, `pnpm`, `uv`, `pixi`, `docker` and any added with `--tool`: where each one resolves, its version, and any other copies further down `PATH` that it shadows.
- **PATH:** duplicate entries, directories that do not exist, and empty or relative entries such as `.`, which make commands depend on whatever directory you are in. `devdoctor` never runs anything found through them.
- **Rosetta:** whether the Python running devdoctor itself is an x86_64 build on Apple Silicon, which usually means an Intel-era install was migrated.
- **Intel-only tools:** on Apple Silicon, tools whose binary has no arm64 code, so they only run under Rosetta. devdoctor reads the Mach-O header of the copy that wins on `PATH` instead of running anything; scripts such as `npm` are never flagged.

To get a version, `devdoctor` runs `<tool> --version` with a 5-second timeout, only for tools found in absolute `PATH` directories, and with relative entries removed from the `PATH` those tools see. If `--version` fails or prints nothing, the version shows as `?`. On macOS it also reads `hw.optional.arm64` with `/usr/sbin/sysctl`. It runs nothing else and sends nothing over the network.

## Exit codes

| Code | Meaning |
| ---- | ------- |
| 0 | No problems found |
| 1 | At least one problem listed under **Problems** |

A missing tool is reported but is not a problem, because not every machine needs every tool.

## Development

```sh
uv sync
uv run ruff check . && uv run ruff format --check . && uv run ty check
uv run pytest
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Roadmap

- Interactive terminal view

## License

[MIT](LICENSE)
