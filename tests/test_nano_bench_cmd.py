""" unit tests for the nanoBench command line builder and output parser """

from python_nano_bench.nano_bench import NanoBench


def test_build_cmd_flags():
    """ flags and valued options are passed as whole arguments """
    n = NanoBench().avg().no_mem().n_measurements(10).cpu(2).usr()
    cmd = n._build_cmd("ADD RAX, RBX")  # pylint: disable=protected-access
    assert cmd[:3] == ["bash", "nanoBench.sh", "-asm"]
    for arg in ["-avg", "-no_mem", "-n_measurements=10", "-cpu=2", "-usr=1"]:
        assert arg in cmd
    assert "-end_to_end" not in NanoBench().end_to_end()._build_cmd("nop")  # pylint: disable=protected-access


def test_build_cmd_constraints():
    """ all constraints end up in a separate `-asm_init` argument """
    n = NanoBench(ignore_self_parsed_init=True).constraint(["rax = 4", "rbx = 5"])
    cmd = n._build_cmd("ADD RAX, RBX")  # pylint: disable=protected-access
    init = cmd[cmd.index("-asm_init") + 1]
    assert "rax" in init and "rbx" in init


def test_parse_output():
    """ plain, `-range` and `-verbose` style lines """
    lines = ["Core cycles: 1.00", "UOPS: 2.50 [2.00;3.00]", "Instructions: 0.00",
             "some verbose line"]
    parse = NanoBench._parse_user_nanobench_output  # pylint: disable=protected-access
    assert parse(lines) == {"Core cycles": 1.0, "UOPS": 2.5, "Instructions": 0.0}
    assert "Instructions" not in parse(lines, remove_zeros=True)
