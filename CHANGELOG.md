# Changelog

All notable changes to SmartPangolin are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); versioning is semantic.

## 3.2.1

### Added
- `plugins/smartpangolin`: a Claude plugin with the skill, built by `scripts/build_plugin.py` from the package, and
  `.claude-plugin/marketplace.json`, so it can be installed from this repository.

### Fixed
- `--demo` from an installed package said `CLEAN (0 findings)`: the demo files were not in the wheel and a missing
  folder counted as clean. The wheel now holds them, and `scan()` raises `FileNotFoundError` for a missing folder.
- The public skill now also accepts keys you added with `trust` or `setup-signing` on the same computer.

## 3.2.0

### Added
- `share`: packs a project with `--pii`, scans the finished zip again and signs the result. `attest` does the last
  two steps for a zip you already have.
- `setup-signing`: makes an ed25519 signing key with `ssh-keygen` and writes your own copy of the skill, which trusts it.
  `trust` adds another person's public key.
- `intake`: checks an upload in quarantine and prints which file to use. A zip with a valid signature from a trusted
  key and the same rules is accepted without a scan; anything else is scanned, and cleaned when something is found.
- `check`: scan only, for files about to be sent.
- `skill`: writes `smartpangolin-first.skill` from the installed code. Releases attach the public one, without keys.
- `intake`, `check` and `attest` also find SmartTasks licence keys, NetBird tokens, encrypted private keys, bearer
  headers and unquoted `NAME_TOKEN=value` lines. `pack` rules are unchanged.
- [docs/signing.md](docs/signing.md): signing, step by step.

### Fixed
- `--exclude-paths` and `.pangolin.json` `exclude_paths` now also leave out single files. In a folder walk they only
  worked for folders, so a file named there was still packed.

## 3.1.0

### Added
- `--format txt`: the merged parts as plain `.txt` files in a folder, with `SHA256SUMS`, `MANIFEST.json` and
  `SHARE_REPORT.md`, and no zip, for models that do not take a zip. `--format both` gives the zip and the
  parts (`--keep-txt` does the same). The zip stays the default.
- `--max-bytes N`: most UTF-8 bytes in one part.
- `--max-files N`: most parts. When the share needs more, nothing is written and the error names the smallest
  `--max-chars`/`--max-bytes` that fits.
- `sf-smartpangolin verify FOLDER` checks a txt folder: every part against `MANIFEST.json` and `SHA256SUMS`, and
  no unlisted `.txt` file.
- `.pangolin.json` keys `format`, `max_bytes`, `max_files`; the MCP tool `pangolin_pack` takes the same options.
- Every part starts with `=== part X of N: <name> ===`.

### Changed
- `--max-chars` is now a hard limit. A file larger than one part used to become a part of its own, at full size
  (a 20,000-character limit could give a 270,000-character part); it is now split at line boundaries, and each
  piece's header names its lines. A single line longer than a part is refused with the limit that would hold it.
- The manifest records `format`, `max_bytes`, `max_files` and each part's size in bytes.

### CI
- Python 3.8 is no longer tested on `ubuntu-latest` (Ubuntu 26.04 has no Python 3.8 for `setup-python`); it is
  still tested on Windows and macOS.

### Documentation
- README "Install": `pip install sf-smartpangolin` now that the first release is on PyPI, with how to check its provenance;
  "Status" says where it is published. `names.json` marks `sf-smartpangolin` as registered.
- `publish/server.json` (the MCP registry manifest) is back under its normal name; it is not submitted to the registry yet.
- `site/playground.html`: each tool's install line now names its `sf-` package on PyPI; the README family table also lists SmartDelegate, SmartFabric, SmartLLMCost and SmartPolicyTranslator.
- Release check: the wheel installed in a clean environment now runs the README's demo command from an empty folder, not only `--version`.
- CI examples, kits, the GitHub Action comment, `docs/` and the Flowise node install `sf-smartpangolin` from PyPI
  (pinned to the current version in the CI examples) instead of from a clone or a git tag.

## 3.0.0 — first PyPI release as `sf-smartpangolin` (2026-10-09)

Published to PyPI on 2026-10-09 from tag `v3.0.0` by `.github/workflows/release.yml`, with provenance attestations. The version number is the same as the 3.0.0 entry below; these are the changes made before that first upload.

### Security
- Install instructions no longer name packages the maintainers have not
  published. Until the first release, install from a clone (README, "Install").
- New `SECURITY.md` (private vulnerability reporting), `names.json` (the only
  official package names) and a CI check that fails when a document names any
  other package.
- Releases are built and published only by `.github/workflows/release.yml`
  through PyPI trusted publishing, with provenance attestations.

### Changed
- **Renamed (breaking), `sf-` = Smart Family:** repository `SmartTasksOrg/sf-smartpangolin`, PyPI package `sf-smartpangolin`, command `sf-smartpangolin`, import package `sf_smartpangolin`, MCP server `io.github.smarttasksorg/sf-smartpangolin`. The unprefixed names are not used any more, so nobody can be sent to a look-alike.
- README: "Install" and "Status" sections (Status: experimental, no "production" claim); MCP marker is the bare server name.
- `pyproject.toml`: "3 - Alpha" classifier (was "5 - Production/Stable"), licence files incl. NOTICE, URLs point at `master`.
- Token uploads removed: `make publish`, `make publish-test` and `scripts/publish.sh` no longer upload; `PUBLISHING.md` rewritten.
- Docs refer to tag `v3.0.0` (the first release) instead of `v1.0.0`/`v1`, which do not exist.
- Node port package `sf-smartpangolin-check` (unpublished); Go module path `github.com/SmartTasksOrg/sf-smartpangolin/ports/go`.
- `MARKETING.md` moved out of the public repository.

## [3.0.0] — 2026-08-04

Aligned to the **Smart\* family v3.0.0** release. The full packager (`pango`
`pack`/`verify`/`triage`, engine, PII, ports, kits, adapters, docs) is unchanged
and intact. Additions for family integration:

- Family quick-scan API — `smartpangolin.core.scan()` and `smartpangolin.models`
  (`ScanResult`, `Finding`) — with **base64/hex-decode-aware** secret detection and
  a **deterministic, real SHA-256** `policy_hash`.
- Bundled `demo/repo`, IAIso mapping (`spec/iaiso-map.json`), `.smart.json` family
  metadata, and a `smartpangolin` console alias (the `pango` command is unchanged).
- `pango`/`smartpangolin` (no args) and `--demo` now run a safe demo instead of
  packing the current directory.

## [1.0.0] — 2026-08-02

First public release. Extracted and hardened from the SmartTasks internal
`get_folder_structure.py -> get_source.py -> get_share_zip.py` pipeline.

### Added
- `pango` CLI (`pack`, `verify`, `triage`, `tree`, `purge`, `policy`, `init`) and
  a Python API `smartpangolin.pack()` returning a structured `PackResult`.
- Rule families with stable, greppable IDs recorded in `EXCLUSIONS.json`:
  `SEC-PATH-*` (dangerous filenames), `SEC-CONT-*` (~20 in-content secret
  patterns), `LOC-*` (local-infrastructure leaks), `OPS-*` (operational).
- `.gitignore` honouring (`OPS-GITIGNORE`) — nested files, negation, anchored and
  directory patterns, `**`; on by default, overridable and auditable.
- `public` / `private` share modes (local-infrastructure disclosure toggle).
- The `.secret/` folder standard (`SEC-DIR-SECRET`) and per-repo `.pangolin.json`
  overrides that fold into an auditable `policy_sha256`; deterministic
  `content_sha256` and byte-reproducible archives.
- Native, dependency-free ports for **Node, Go, Java, and PHP**, each conformance-
  tested to produce the same rule IDs as the Python reference on every rule and
  both share modes (`ports/conformance/run.sh`).
- Integration kits: a zero-dependency **MCP server** (`smartpangolin-mcp`) for AI
  coding tools, plus LangChain / LlamaIndex / function-calling adapters and
  CI / pre-commit templates.
- Editor secret-search patterns for VS Code and ripgrep, and a one-command
  bootstrap for the standardized secret locations.
- Hardening: secrets embedded in binary-safe assets (images, fonts) and in
  oversize files are now scanned and withheld, and zero-width / invisible
  characters are stripped before matching (so a key split by a hidden character
  is still caught) — across Python and all four ports.

