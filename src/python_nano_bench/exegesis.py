#!/usr/bin/env python3
""" wrapper around the `llvm-exegesis` command """

import csv
import io
import shutil
import subprocess
import tempfile
from typing import Dict, List, Optional, Union

import yaml

# libyaml based loader is ~100x faster on large benchmark files
_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class Exegesis:
    """ thin wrapper around `llvm-exegesis`.

    Benchmark results are returned as a list of dicts, one per measured
    snippet, as found in the YAML output of `llvm-exegesis`, e.g.:
        {"mode": "latency", "key": {"instructions": [...]},
         "measurements": [{"key": "latency", "value": 1.0, ...}], ...}
    """
    BINARY = 'llvm-exegesis'
    MODES = ("latency", "uops", "inverse_throughput")
    FILTERS = ("all", "reg-only", "mem-only")

    def __init__(self, binary: str = BINARY, dummy_counters: bool = False) -> None:
        """
        :param binary: name or path of the `llvm-exegesis` executable
        :param dummy_counters: use `--use-dummy-perf-counters`; snippets are
            assembled and executed, but nothing is measured. Useful for
            testing on machines without access to performance counters.
        """
        self.binary = binary
        self._args: List[str] = []
        if dummy_counters:
            self._args.append("--use-dummy-perf-counters")

    def available(self) -> bool:
        """ :return true if the `llvm-exegesis` binary is in the PATH """
        return shutil.which(self.binary) is not None

    @staticmethod
    def parse(text: str) -> List[Dict]:
        """ parses the YAML benchmark output of `llvm-exegesis`
        :param text: content of a benchmarks file
        :return list of benchmark dicts
        """
        return [d for d in yaml.load_all(text, Loader=_Loader) if d]

    def _run(self, args: List[str]) -> str:
        """ runs `llvm-exegesis` and returns its stdout
        :raises RuntimeError: if the command fails
        """
        cmd = [self.binary] + args + self._args
        p = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if p.returncode != 0:
            raise RuntimeError(f"{' '.join(cmd)} failed:\n{p.stderr.strip()}")
        return p.stdout

    def _benchmark(self, mode: str, args: List[str]) -> List[Dict]:
        """ runs a benchmark in the given mode and parses the results """
        if mode not in Exegesis.MODES:
            raise ValueError(f"mode must be one of {Exegesis.MODES}")
        return Exegesis.parse(self._run([f"--mode={mode}", "--benchmarks-file=-"] + args))

    def opcode(self, name: str, mode: str = "latency") -> List[Dict]:
        """ benchmarks a single LLVM opcode
        :param name: LLVM opcode name, e.g. "ADD64rr"
        :param mode: one of `Exegesis.MODES`
        """
        return self._benchmark(mode, [f"--opcode-name={name}"])

    def all_events(self, mode: Union[str, List[str]]) -> List[Dict]:
        """ benchmarks all opcodes supported on this CPU; this takes a while.
        runs:
            llvm-exegesis --mode=<mode> --opcode-index=-1
        :param mode: one or more of `Exegesis.MODES`
        """
        if isinstance(mode, list):
            return [b for m in mode for b in self.all_events(m)]
        return self._benchmark(mode, ["--opcode-index=-1"])

    @staticmethod
    def generate_snippet(assembly: List[str],
                         registers: Optional[Dict[str, int]] = None,
                         live_in: Optional[str] = None,
                         intel: bool = True) -> str:
        """ generates a snippet file, something like:

        ```
        # LLVM-EXEGESIS-LIVEIN RDI
        # LLVM-EXEGESIS-DEFREG XMM1 42
        vmulps        (%rdi), %xmm1, %xmm2
        vhaddps       %xmm2, %xmm2, %xmm3
        addq $0x10, %rdi
        ```
        :param assembly: list of instructions
        :param registers: initial register values, e.g. {"RAX": 1}
        :param live_in: register holding a pointer to scratch memory
        :param intel: if true, `assembly` uses intel syntax, otherwise AT&T
        """
        lines = [".intel_syntax noprefix"] if intel else []
        if live_in:
            lines.append(f"# LLVM-EXEGESIS-LIVEIN {live_in.upper()}")
        for reg, val in (registers or {}).items():
            lines.append(f"# LLVM-EXEGESIS-DEFREG {reg.upper()} {val:x}")
        return "\n".join(lines + list(assembly)) + "\n"

    def snippet(self, assembly: List[str], mode: str = "latency",
                registers: Optional[Dict[str, int]] = None,
                live_in: Optional[str] = None,
                intel: bool = True) -> List[Dict]:
        """ benchmarks a custom snippet, see `generate_snippet` for the
        parameters.
        :param mode: one of `Exegesis.MODES`
        """
        code = Exegesis.generate_snippet(assembly, registers, live_in, intel)
        with tempfile.NamedTemporaryFile("w", suffix=".s") as f:
            f.write(code)
            f.flush()
            return self._benchmark(mode, [f"--snippets-file={f.name}"])

    def analysis(self, benchmarks_file: str, filt: str = "all") -> List[Dict]:
        """ clusters previously recorded benchmarks by their measurements.
        runs:
            llvm-exegesis --mode=analysis --benchmarks-file=<file>
        :param benchmarks_file: YAML file written by a previous benchmark run
        :param filt: wrapper around `--analysis-filter`:
              all       Keep all benchmarks (default)
              reg-only  Keep only those benchmarks that do *NOT* involve memory
              mem-only  Keep only the benchmarks that *DO* involve memory
        :return one dict per benchmark with the keys `cluster_id`,
            `opcode_name`, `config`, `sched_class` and the measurements
        """
        if filt not in Exegesis.FILTERS:
            raise ValueError(f"filter must be one of {Exegesis.FILTERS}")
        out = self._run(["--mode=analysis", f"--benchmarks-file={benchmarks_file}",
                         "--analysis-clusters-output-file=-", f"--analysis-filter={filt}"])
        # the CSV is followed by a "Parsed N benchmark points" trailer
        return [r for r in csv.DictReader(io.StringIO(out)) if r.get("opcode_name")]
