# CLAUDE.md

Python wrapper around nanoBench (`src/python_nano_bench/nano_bench.py`, CLI in `cli.py`)
and llvm-exegesis (`exegesis.py`). Commands for tests/lint: see README "Development".

## Environment gotchas
- `nix-shell` sets `PYTHONPATH` (incl. `.venv` site-packages with an editable install).
  To test another checkout, prepend instead of override: `PYTHONPATH="src:$PYTHONPATH"`.
- `ruff` may pick up a global config; rules are pinned in `pyproject.toml`.
- The dev machine is a hybrid Alder Lake: real `llvm-exegesis` runs fail
  (`unhalted_core_cycles`); use `Exegesis(dummy_counters=True)`.

## nanoBench
- Needs root. `elevate()` (used by `run_command`/`read_file`/`write_file` with `root=True`)
  `exec`s sudo and *replaces the current process* - never call it from tests unless
  already root. Such tests carry the `hardware` marker (skipped by `tests/conftest.py`).
- `deps/nanoBench` is a git submodule; local changes go in `deps/nanoBench.patch`,
  applied by `build.sh` (run from `setup.py` on install).
- `nanoBench.sh` args: `-asm <code>` / `-asm_init <code>` take a separate argument;
  everything else is `getopt_long_only` (`-n_measurements=10`). `-usr`/`-os` need a value,
  `-end_to_end` is kernel-only, `-remove_empty_events` is handled by the script itself.
  Ground truth: `deps/nanoBench/user/nanoBench_main.c`.
- Configs are `configs/cfg_<Arch>_all_core.txt` for most archs, `_all.txt` for a few
  (AlderLake, Core, Bonnell, Zen). Hybrid CPUs use `cpu_core`/`cpu_atom` sysfs PMUs.
- `NanoBench._build_cmd()` is pure and unit-tested; `run()` returns a dict of results.

## llvm-exegesis
- Output is multi-document YAML; use the libyaml `CSafeLoader` (pure Python takes ~13s for 5MB).
- The `tests/exegesis/alderlake.*` fixtures were recorded with an older LLVM; analysis mode
  rejects them. Tests use the small `latency_small.yaml`.
- Analysis CSV output ends with a `Parsed N benchmark points` line on stdout.

## Known issues (not fixed)
- Constraint arrays are filled byte-wise regardless of the type suffix (`constraints.py`).
- `elevate/posix_loop.py` executes any received command as root on localhost:6000,
  protected only by the public auth key in `elevate/secrets.py`.
- Labels/loops and rip-relative operands in benchmarked code fail (xfail tests).
