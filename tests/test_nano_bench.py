#!/usr/bin/env python3
"""
tests checking the main python interface
"""

from pathlib import Path

import pytest

from python_nano_bench.nano_bench import NanoBench

pytestmark = pytest.mark.hardware

IS_AMD = "AuthenticAMD" in Path("/proc/cpuinfo").read_text(encoding="utf-8")


def test_simple():
    """
    if this test fails, something really strange is off 
    """
    n = NanoBench()
    t2 = "ADD RAX, RBX; ADD RBX, RAX"
    d = n.remove_empty_events().run(t2)
    assert d


@pytest.mark.xfail(reason="rip-relative memory operands are not supported yet")
def test_rip_relative():
    """ rip-relative loads (as emitted by compilers) """
    t = "vpaddb ymm0, ymm1, ymm0; vpaddb ymm1, ymm0, ymmword ptr [rip + .LCPI0_0];"
    assert NanoBench().remove_empty_events().run(t)


@pytest.mark.xfail(reason="labels/jumps are not supported yet; nanoBench uses r15 as loop counter")
def test_label_loop():
    """ code containing its own loop """
    t = """loop:
    add rax, [rsi];
    adc rax, [rsi+rbx];
    dec r15;
    jnz loop;"""
    assert NanoBench().remove_empty_events().run(t)


def test_loop():
    """ multi-line code without labels """
    t = """shld rcx, rcx, 1;
    shld rcx, rdx, 2;
    dec r15;"""
    n = NanoBench()
    d = n.remove_empty_events().run(t)
    assert d

    t2 = "ADD RAX, RBX; ADD RBX, RAX"
    d = n.remove_empty_events().run(t2)
    assert d


@pytest.mark.skipif(IS_AMD, reason="fails on Zen")
def test_flags():
    """ tests all possible flags """
    ts = [
        "ADD RAX, RBX; ADD RBX, RAX",
        #"vpaddb ymm0, ymm1, ymm0; vpaddb ymm1, ymm0, ymmword ptr [rax];"
    ]

    n = NanoBench()
    for t in ts:
        d = n.remove_empty_events().no_mem().run(t)
        assert d
        d = n.remove_empty_events().range().run(t)
        assert d
        d = n.remove_empty_events().max().run(t)
        assert d
        d = n.remove_empty_events().min().run(t)
        assert d
        d = n.remove_empty_events().median().run(t)
        assert d
        d = n.remove_empty_events().avg().run(t)
        assert d
        d = n.remove_empty_events().end_to_end().run(t)
        assert d
        d = n.remove_empty_events().usr().run(t)
        assert d
        d = n.remove_empty_events().os().run(t)
        assert d
        d = n.remove_empty_events().no_normalization().run(t)
        assert d
        d = n.remove_empty_events().df().run(t)
        assert d
        d = n.remove_empty_events().fixed_counters().run(t)
        assert d
        d = n.remove_empty_events().basic_mode().run(t)
        assert d

        d = n.remove_empty_events().alignment_offset(32).run(t)
        assert d
        d = n.remove_empty_events().initial_warm_up_count(32).run(t)
        assert d
        d = n.remove_empty_events().warm_up_count(32).run(t)
        assert d
        d = n.remove_empty_events().n_measurements(32).run(t)
        assert d
        d = n.remove_empty_events().loop_count(32).run(t)
        assert d
        d = n.remove_empty_events().unroll_count(32).run(t)
        assert d
        d = n.remove_empty_events().cpu(1).run(t)
        assert d

def test_constraint():
    """ tests register constraints """
    ts = [
        "vpaddb ymm0, ymm1, ymm0; vpaddb ymm1, ymm0, [rax];"
    ]

    n = NanoBench(ignore_self_parsed_init=True)
    for t in ts:
        d = n.remove_empty_events().constraint('rax = [32]').run(t)
        assert d


if __name__ == "__main__":
    test_simple()
    test_flags()
