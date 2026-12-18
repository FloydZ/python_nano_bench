#!/usr/bin/env python3
""" wrapper around the `./nanoBench` command """

import os
import pprint
import re
import subprocess
import sys
from pathlib import Path
from shutil import copyfile
from subprocess import PIPE, STDOUT, Popen
from typing import List, Tuple, Union

from python_nano_bench.constraints import parse_constrains

from .asm import Asm
from .cpuid.cpuid import CPUID, micro_arch
from .elevate import elevate

PFC_START_ASM = '.quad 0xE0B513B1C2813F04'
PFC_STOP_ASM = '.quad 0xF0B513B1C2813F04'

class NanoBench:
    """ wrapper around ./nanoBench """

    # maps `micro_arch()` names to the nanoBench `configs/cfg_<name>_*.txt` files
    march_translation = {
        'ADL-E' : 'AlderLakeE',
        'ADL-P' : 'AlderLakeP',
        'BNL' : 'Bonnell',
        'BDW' : 'Broadwell',
        'CLX' : 'CascadeLakeX',
        'CFL' : 'Skylake',
        'CNL' : 'Skylake',
        'CON' : 'Core',
        'GLM' : 'Goldmont',
        'GLP' : 'GoldmontPlus',
        'HSW' : 'Haswell',
        'ICL' : 'IceLake',
        'IVB' : 'IvyBridge',
        'KBL' : 'Skylake',
        'KNL' : 'KnightsLanding',
        'NHM' : 'Nehalem',
        'SLM' : 'Silvermont',
        'SNB' : 'SandyBridge',
        'SKL' : 'Skylake',
        'SKX' : 'SkylakeX',
        'TGL' : 'TigerLake',
        'TRM' : 'Tremont',
        'WSM' : 'Westmere',
    }

    def __init__(self, ignore_self_parsed_init=False):
        """
        :param ignore_self_parsed_init: If true the class will ignore register initialization code 
        itself detected
        while parsing the assembly. For example while parsing:
            "vpaddb ymm0, ymm1, ymm0; vpaddb ymm1, ymm0, ymmword ptr [rax];"
        this class will detect that `rax` is a memory dependency, hence will make sure that 'rax' 
        points to valid memory. But sometimes this is undesired behaviour.
        """
        # if set to true, all benchmarks will be performed using the kernel
        # mode.
        self.kernel_mode = False

        # self configs
        self._ignore_self_parsed_init = ignore_self_parsed_init

        # nanoBench kernel and user params
        self._verbose = False
        self._remove_empty_events = False
        self._no_mem = False
        self._range = False
        self._min = False
        self._max = False
        self._median = False
        self._avg = False
        self._alignment_offset = 0
        self._initial_warm_up_count = 0
        self._warm_up_count = 0
        self._n_measurements = 0
        self._loop_count = 0
        self._unroll_count = 0
        self._cpu = -1
        self._end_to_end = False
        self._os = False
        self._usr = False
        self._no_normalization = False
        self._df = False
        self._fixed_counters = False
        self._basic_mode = False

        # Attributes previously defined outside __init__
        self.prev_rdpmc = {}
        self.prev_nmi_watchdog = None

        # string
        self._code_one_time_init = False
        self._code_late_init = False
        self._code_init = False
        self._asm_one_time_init = False
        self._asm_late_init = False
        self._asm_init = ""

        # this refers to the `config file` which is used to determine which
        # performance metrics is supported by the cpu
        self._config = None
        self.config(NanoBench._get_current_cpu_generation())

    @staticmethod
    def _get_current_cpu_generation() -> str:
        """
        :return the cpu architecture of the cpu the script is currently run on.
        """
        return micro_arch(CPUID())

    def _get_cpu_configuration_path(self, march: str):
        """
        NOTE: the returned path is relative to ${PATH_OF_THIS_FILE}/deps/nanoBench
        :return the path to the configuration file containing all performance 
            metrics supported by the local cpu.
        """
        try:
            march = NanoBench.march_translation[march]
        except KeyError:
            print("ERROR could not find your arch, fall back to Zen")
            march = "Zen"
        configs = Path(__file__).parent / "deps/nanoBench/configs"
        if (configs / f"cfg_{march}_all_core.txt").exists():
            return f"./configs/cfg_{march}_all_core.txt"
        return f"./configs/cfg_{march}_all.txt"

    @staticmethod
    def _parse_user_nanobench_output(s: List[str],
                                     remove_zeros: bool=False):
        """ parses the `name: value [min;max]` lines printed by nanoBench.
        Lines not matching this format (e.g. additional `-verbose` output)
        are ignored, as is the optional `[min;max]` suffix of `-range`.
        :param s: output lines of nanoBench
        :param remove_zeros: if true, events with a value of 0 are dropped
        :return dict mapping event name to its (aggregated) value
        """
        ret = {}
        for line in s:
            m = re.match(r"^(.+?):\s*(-?\d+(?:\.\d+)?)(?:\s*\[.*\])?\s*$", line)
            if not m:
                continue
            d = float(m.group(2))
            if not remove_zeros or d != 0.0:
                ret[m.group(1)] = d
        return ret

    @staticmethod
    def available():
        """ checks if the following programs are available:
            - as
            - objcopy
            - modprobe
        """
        with Popen(["as", '--version'], stdout=PIPE, stderr=STDOUT) as p:
            p.wait()
            if p.returncode != 0:
                print("`as` is not available")
                return False

        with Popen(["objcopy", '--version'], stdout=PIPE, stderr=STDOUT) as p:
            p.wait()
            if p.returncode != 0:
                print("`objcopy` is not available")
                return False

        with Popen(["modprobe", '--version'], stdout=PIPE, stderr=STDOUT) as p:
            p.wait()
            if p.returncode != 0:
                print("`modprobe` is not available")
                return False

        return True

    @staticmethod
    def write_file(filename: Union[str, Path],
                   content: Union[str, bytes],
                   root: bool=False) -> bool:
        """ simple wrapper to write to a file
        :param filename: full path to the file to write to
        :param content: the content to write to the file
        :param root: if true, temporary root rights are needed to write to the 
            given file. Hence, a special code path is used.
        """
        if root:
            elevate()
        with open(filename, 'w', encoding="utf-8") as f:
            f.write(str(content))
            return True

    @staticmethod
    def read_file(filename: Union[str, Path],
                  root: bool=False) -> str:
        """ simple wrapper to read form a file
        :param filename: the full path to read from
        :param root: if true, temporary root rights are needed to write to the 
            given file. Hence, a special code path is used.
        :return the content of the file as a string
        """
        if root:
            elevate()
        with open(filename, encoding="utf-8") as f:
            return f.read()

    @staticmethod
    def run_command(cmds: List[str],
                    root: bool,
                    cwd: str="") -> Tuple[bool, List[str]]:
        """ helper function, just running a sommand
        :param cmds: list of strings which is a single command
        :param root: if true the command will be executed as root 
        :param cwd: current working dir 
        """
        if root:
            elevate()

        if cwd == "":
            cwd = os.path.dirname(os.path.realpath(__file__))

        pprint.pprint(cmds)
        with Popen(cmds, stdin=PIPE, stdout=PIPE, stderr=STDOUT, cwd=cwd) as p:
            p.wait()
            assert p.stdout
            if p.returncode != 0:
                print("command failed")
                print(str(p.stdout.read()))
                return False, []

            s = p.stdout.readlines()
            s = [str(a.decode().removesuffix("\n")) for a in s]

            # filter a few things
            s = [a for a in s if "Note:" not in a]
            return True, s

    @staticmethod
    def assemble(code: str,
                 obj_file: str,
                 asm_file: str = '/tmp/ramdisk/asm.s'):
        """
        needs `as`

        write `code` into `asm_file` and the  assembles the given `asm_file`
        to `obj_file`.

        :return True: if everything is ok
                False: on error
        """
        try:
            if '|' in code:
                code = code.replace('|15', '.byte 0x66,0x66,0x66,0x66,0x66,'
                    '0x66,0x2e,0x0f,0x1f,0x84,0x00,0x00,0x00,0x00,0x00;')
                code = code.replace('|14', '.byte 0x66,0x66,0x66,0x66,0x66,'
                    '0x2e,0x0f,0x1f,0x84,0x00,0x00,0x00,0x00,0x00;')
                code = code.replace('|13', '.byte 0x66,0x66,0x66,0x66,0x2e,'
                    '0x0f,0x1f,0x84,0x00,0x00,0x00,0x00,0x00;')
                code = code.replace('|12', '.byte 0x66,0x66,0x66,0x2e,0x0f,'
                    '0x1f,0x84,0x00,0x00,0x00,0x00,0x00;')
                code = code.replace('|11', '.byte 0x66,0x66,0x2e,0x0f,0x1f,'
                    '0x84,0x00,0x00,0x00,0x00,0x00;')
                code = code.replace('|10', '.byte 0x66,0x2e,0x0f,0x1f,0x84,'
                    '0x00,0x00,0x00,0x00,0x00;')
                code = code.replace('|9', '.byte 0x66,0x0f,0x1f,0x84,0x00,'
                    '0x00,0x00,0x00,0x00;')
                code = code.replace('|8', '.byte 0x0f,0x1f,0x84,0x00,0x00,'
                    '0x00,0x00,0x00;')
                code = code.replace('|7', '.byte 0x0f,0x1f,0x80,0x00,0x00,'
                    '0x00,0x00;')
                code = code.replace('|6', '.byte 0x66,0x0f,0x1f,0x44,0x00,'
                    '0x00;')
                code = code.replace('|5', '.byte 0x0f,0x1f,0x44,0x00,0x00;')
                code = code.replace('|4', '.byte 0x0f,0x1f,0x40,0x00;')
                code = code.replace('|3', '.byte 0x0f,0x1f,0x00;')
                code = code.replace('|2', '.byte 0x66,0x90;')
                code = code.replace('|1', 'nop;')
                code = re.sub(r'(\d*)\*\|(.*?)\|',
                    lambda m: int(m.group(1)) * (m.group(2) + ';'), code)

            code = '.intel_syntax noprefix;' + code + ';1:;.att_syntax prefix\n'
            with open(asm_file, 'w', encoding="utf-8") as f:
                f.write(code)
            subprocess.check_call(['as', asm_file, '-o', obj_file])
            return True
        except subprocess.CalledProcessError as e:
            sys.stderr.write("Error (assemble): " + str(e))
            sys.stderr.write(code)
            return False

    @staticmethod
    def objcopy(source_file: str,
                target_file: str) -> bool:
        """
        copy the code/text section from `source_file` to `target_file`

        :param source_file:
        :param target_file:
        :return: True/False depending on the return value `objcopy`

        """
        try:
            subprocess.check_call(['objcopy', "-j", ".text", '-O', 'binary',
                                   source_file, target_file])
            return True
        except subprocess.CalledProcessError as e:
            sys.stderr.write("Error (objcopy): " + str(e))
            return False

    @staticmethod
    def create_binary_file(target_file: str, asm: Union[str, None] = None,
                         obj_file: Union[str, None] = None,
                         bin_file: Union[str, None] = None) -> bool:
        """
        :param target_file:
        :param asm:
        :param obj_file:
        :param bin_file
        :return: True/False on success/failure
        """
        if asm:
            obj_file = '/tmp/ramdisk/tmp.o'
            NanoBench.assemble(asm, obj_file)
        if obj_file is not None:
            NanoBench.objcopy(obj_file, target_file)
            return True
        if bin_file is not None:
            copyfile(bin_file, target_file)
            return True

        return False

    @staticmethod
    def get_r14_size() -> int:
        """
        NOTE: only available if the kernel module is loaded.
        :return the size in bytes.
        """
        if not hasattr(NanoBench.get_r14_size, 'r14Size'):
            with open('/sys/nb/r14_size', encoding="utf-8") as f:
                line = f.readline()
                mb = int(line.split()[2])
                NanoBench.get_r14_size.r14Size = mb * 1024 * 1024
        return NanoBench.get_r14_size.r14Size

    @staticmethod
    def get_address(reg) -> str:
        """ Returns the address that is stored in R14, RDI, RSI, RBP, or RSP 
        as a hex string.
        NOTE: only available if the kernel module is loaded
        :param reg: register name
        """
        with open('/sys/nb/addresses', encoding="utf-8") as f:
            for line in f:
                l_reg, addr = line.strip().split(': ')
                if reg.upper() == l_reg:
                    return addr
        raise ValueError('Register/Address not found')

    @staticmethod
    def is_ht_enabled() -> bool:
        """ checks whether hyper threading is enabled
        : returns true/False if HT is enabled or not
        """
        t = NanoBench.read_file("/sys/devices/system/cpu/smt/active", False)
        try:
            t = int(t)
            return t != 0
        except (ValueError, TypeError) as e:
            print("cannot read the SMT state", e)
            return False

    @staticmethod
    def set_ht(state: int) -> bool:
        """ NOTE: Needs root rights
        :param state: either 0 for disable HT
                          or 1 to enable HT
        :return true/false: if it worked or not
        """
        if state not in (0, 1):
            print('either pass 0/1 to disable/enable ht')
            return False

        return NanoBench.write_file("/sys/devices/system/cpu/smt/control",
                                    "on" if state else "off", root=True)

    @staticmethod
    def _rdpmc_files() -> List[str]:
        """ :return the `rdpmc` sysfs files; hybrid CPUs (e.g. Alder Lake)
            expose separate `cpu_core` and `cpu_atom` PMUs instead of `cpu`.
        """
        base = Path("/sys/bus/event_source/devices")
        if (base / "cpu").is_dir():
            return [str(base / "cpu/rdpmc")]
        return [str(base / f"{pmu}/rdpmc") for pmu in ("cpu_core", "cpu_atom")]

    def prefix(self) -> bool:
        """ prepares the system for measurements (like `nanoBench.sh` does):
        allows `rdpmc` from user space, loads the `msr` module, and disables
        the iTCO and NMI watchdogs. The previous state is saved and restored
        by `postfix()`. Needs root.
        :return True
        """
        for f in NanoBench._rdpmc_files():
            self.prev_rdpmc[f] = NanoBench.read_file(f, root=True)
            NanoBench.write_file(f, "2", root=True)

        NanoBench.run_command(["modprobe", "--first-time", "msr"], root=True)

        # (Temporarily) disable watchdogs, see https://github.com/obilaniu/libpfc
        NanoBench.run_command(["modprobe", "--first-time", "-r", "iTCO_wdt"],
                              root=True)
        NanoBench.run_command(["modprobe", "--first-time", "-r",
                               "iTCO_vendor_support"],  root=True)

        self.prev_nmi_watchdog = NanoBench.read_file(
            filename="/proc/sys/kernel/nmi_watchdog", root=True)
        NanoBench.write_file(filename="/proc/sys/kernel/nmi_watchdog",
                             content="0", root=True)
        return True

    def postfix(self):
        """ restores the `rdpmc` and NMI watchdog state saved by `prefix()`.
        Needs root.
        :return True
        """
        if self.prev_nmi_watchdog is not None and self.prev_nmi_watchdog.strip() != "0":
            NanoBench.write_file(filename="/proc/sys/kernel/nmi_watchdog",
                                 content=self.prev_nmi_watchdog, root=True)

        for f, prev in self.prev_rdpmc.items():
            NanoBench.write_file(f, prev, root=True)
        return True

    def _build_cmd(self, asm: str, kernel: bool=False) -> List[str]:
        """ builds the `nanoBench.sh` command line for the given assembly.
        :param asm: valid assembly string, instructions separated by `;`
        :param kernel: if true, also pass flags only supported by the kernel module
        :return the command as a list of arguments
        """
        sasm = asm.split(";")
        sasm, init_asm = Asm.parse(sasm)
        sasm = "; ".join(sasm)

        assert self._config
        cmd = ["bash", "nanoBench.sh", "-asm", sasm, "-config", self._config]

        flags = {
            "-verbose": self._verbose,
            "-remove_empty_events": self._remove_empty_events,
            "-no_mem": self._no_mem,
            "-range": self._range,
            "-max": self._max,
            "-min": self._min,
            "-median": self._median,
            "-avg": self._avg,
            "-no_normalization": self._no_normalization,
            "-df": self._df,
            "-fixed_counters": self._fixed_counters,
            "-basic_mode": self._basic_mode,
            # only supported by the kernel module
            "-end_to_end": self._end_to_end and kernel,
        }
        cmd += [flag for flag, enabled in flags.items() if enabled]

        values = {
            "-alignment_offset": self._alignment_offset,
            "-initial_warm_up_count": self._initial_warm_up_count,
            "-warm_up_count": self._warm_up_count,
            "-n_measurements": self._n_measurements,
            "-loop_count": self._loop_count,
            "-unroll_count": self._unroll_count,
            "-usr": int(self._usr),
            "-os": int(self._os),
        }
        cmd += [f"{opt}={val}" for opt, val in values.items() if val]
        if self._cpu != -1:
            cmd.append(f"-cpu={self._cpu}")

        init = "" if self._ignore_self_parsed_init else init_asm
        init += self._asm_init
        if init:
            cmd += ["-asm_init", init]
        return cmd

    def run(self, asm: str, kernel: bool=False) -> dict:
        """ benchmarks the given assembly with nanoBench. Needs root.
        :param asm: valid assembly string, instructions separated by `;`
        :param kernel: if true, also pass flags only supported by the kernel module
        :return dict mapping each performance event to its measured value,
            empty if the command failed.
        """
        cwd = os.path.join(os.path.dirname(os.path.realpath(__file__)), "deps/nanoBench")
        b, s = NanoBench.run_command(self._build_cmd(asm, kernel), root=True, cwd=cwd)
        if not b:
            return {}

        data = NanoBench._parse_user_nanobench_output(s, self._remove_empty_events)
        pprint.pprint(data)
        return data

    def config(self, march: str):
        """ selects the nanoBench performance-counter config file.
        :param march: a key of `NanoBench.march_translation` (e.g. "SKL");
            unknown values fall back to Zen.
        """
        self._config = self._get_cpu_configuration_path(march)

    def verbose(self) -> 'NanoBench':
        """Outputs the results of all performance counter readings."""
        self._verbose = True
        return self

    def remove_empty_events(self) -> 'NanoBench':
        """Removes events from the output that did not occur."""
        self._remove_empty_events = True
        return self

    def no_mem(self) -> 'NanoBench':
        """The code for reading the perf. ctrs. does not make memory accesses."""
        self._no_mem = True
        return self

    def range(self) -> 'NanoBench':
        """Outputs the range of the measured values (i.e., the minimum and 
        the maximum).
        """
        self._range = True
        return self

    def max(self) -> 'NanoBench':
        """Selects the maximum as the aggregate function."""
        self._max = True
        return self

    def min(self) -> 'NanoBench':
        """Selects the minimum as the aggregate function."""
        self._min = True
        return self

    def median(self) -> 'NanoBench':
        """Selects the median as the aggregate function."""
        self._median = True
        return self

    def avg(self) -> 'NanoBench':
        """Selects the arithmetic mean (excluding the top and bottom 20%% of 
        the values) as the aggregate function.
        """
        self._avg = True
        return self

    def alignment_offset(self, offset: int) -> 'NanoBench':
        """Alignment offset"""
        self._alignment_offset = offset
        return self

    def initial_warm_up_count(self, count: int) -> 'NanoBench':
        """Number of runs before any measurement is performed."""
        self._initial_warm_up_count = count
        return self

    def warm_up_count(self, count: int) -> 'NanoBench':
        """Number of runs before the first measurement gets recorded."""
        self._warm_up_count = count
        return self

    def n_measurements(self, count: int) -> 'NanoBench':
        """Number of times the measurements are repeated."""
        self._n_measurements = count
        return self

    def loop_count(self, count: int) -> 'NanoBench':
        """Number of iterations of the inner loop."""
        self._loop_count = count
        return self

    def unroll_count(self, count: int) -> 'NanoBench':
        """Number of copies of the benchmark code inside the inner loop."""
        self._unroll_count = count
        return self

    def cpu(self, cpu_cnt: int) -> 'NanoBench':
        """ Pins the measurement thread to CPU n."""
        self._cpu = cpu_cnt
        return self

    def end_to_end(self) -> 'NanoBench':
        """Do not try to remove overhead."""
        self._end_to_end = True
        return self

    def usr(self) -> 'NanoBench':
        """If 1, counts events at a privilege level greater than 0. 
        NOTE: only for user
        """
        self._usr = True
        return self

    def os(self) -> 'NanoBench':
        """If 1, counts events at a privilege 0. 
        NOTE: only for user
        """
        self._os = True
        return self

    def no_normalization(self) -> 'NanoBench':
        """The measurement results are not divided by the number of repetitions
        NOTE: only for user
        """
        self._no_normalization = True
        return self

    def df(self) -> 'NanoBench':
        """Drains front-end buffers between executing code_late_init and code.
        NOTE: only for user
        """
        self._df = True
        return self

    def fixed_counters(self) -> 'NanoBench':
        """Reads the fixed-function performance counters.
        NOTE: only for user
        """
        self._fixed_counters = True
        return self

    def basic_mode(self) -> 'NanoBench':
        """enables basic mode
        NOTE: only for user
        """
        self._basic_mode = True
        return self

    def constraint(self, c: Union[str, List[str]]) -> 'NanoBench':
        """
        :param c: one or more constraint of the form:
            "rax = 4",
            "rax < 12",
            "rax <= 13",
            "0 <= rax < 7",
            "0 < rax < 7",
            "7 > rax >= 0",
            "rax = *4",
            "rax = [17]",
            "rax = [0;17]",
            "rax = [0u8;17]",
            "rax = [0u32;17]",
            "ymm0 = [0u64, 1,2,3]",
            "rbx < rax",
        """
        if isinstance(c, str):
            c = [c]

        for constr in c:
            self._asm_init += "".join(parse_constrains(constr))
        return self


def main():
    """ just for testing """
    n = NanoBench()
    s = "ADD RAX, RBX; ADD RBX, RAX"
    n.remove_empty_events().run(s)


if __name__ == "__main__":
    main()
