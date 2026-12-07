# Changelog

Notable changes to this project. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.0]

### Added

- `--json` prints the full report as JSON for scripts and CI.
- On Apple Silicon, tools whose binary has no arm64 code are listed as problems. The Mach-O header is read directly; nothing extra is run.
- `--tool NAME` adds a command to the tools that are checked; repeat it for more.

## [0.1.0]

### Added

- Report the OS version and CPU architecture.
- Resolve common developer tools, with their versions and any copies they shadow on `PATH`.
- Flag duplicate, missing, empty and relative `PATH` entries; never run tools found through relative entries.
- Flag when devdoctor's own Python is an x86_64 build running under Rosetta.
