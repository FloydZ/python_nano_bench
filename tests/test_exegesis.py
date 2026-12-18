""" tests for the llvm-exegesis wrapper """

from pathlib import Path

import pytest

from python_nano_bench.exegesis import Exegesis

DATA = Path(__file__).parent / "exegesis"
needs_exegesis = pytest.mark.skipif(not Exegesis().available(),
                                    reason="llvm-exegesis not installed")


def test_parse():
    """ parse recorded benchmark output """
    b = Exegesis.parse((DATA / "latency_small.yaml").read_text(encoding="utf-8"))
    assert len(b) == 3
    assert b[0]["key"]["instructions"] == ["ADC16i16 i_0x1"]
    assert b[0]["measurements"][0]["value"] == pytest.approx(2.0228)


def test_generate_snippet():
    """ register and memory annotations are emitted as headers """
    s = Exegesis.generate_snippet(["add rax, rbx"], registers={"rax": 0x42}, live_in="rdi")
    assert s.splitlines() == [".intel_syntax noprefix", "# LLVM-EXEGESIS-LIVEIN RDI",
                              "# LLVM-EXEGESIS-DEFREG RAX 42", "add rax, rbx"]


def test_invalid_args():
    """ invalid modes and filters are rejected before running anything """
    with pytest.raises(ValueError):
        Exegesis().opcode("ADD64rr", mode="foo")
    with pytest.raises(ValueError):
        Exegesis().analysis("x", filt="foo")


@needs_exegesis
def test_snippet_and_opcode():
    """ run llvm-exegesis without real perf counters """
    e = Exegesis(dummy_counters=True)
    b = e.snippet(["add rax, rax"], registers={"rax": 1})
    assert b[0]["key"]["instructions"] == ["ADD64rr RAX RAX RAX"]
    assert e.opcode("ADD64rr", mode="inverse_throughput")[0]["mode"] == "inverse_throughput"


@needs_exegesis
def test_analysis():
    """ cluster recorded benchmarks """
    rows = Exegesis().analysis(str(DATA / "latency_small.yaml"))
    assert len(rows) == 3
    assert {"cluster_id", "opcode_name", "latency"} <= rows[0].keys()
