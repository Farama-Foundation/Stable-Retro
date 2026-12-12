"""CUDA feasibility tests, NOT evidence of whole-machine Genesis support.

The oracle compiles the original, unmodified Genesis Plus GX CPU sources.
All programs below are newly authored instruction sequences, not game ROMs.
"""

import ctypes
import os
from importlib import import_module
from pathlib import Path

import numpy as np
import pytest

REQUIRE_CUDA = os.environ.get("STABLE_RETRO_REQUIRE_CUDA") == "1"
gpu = (
    import_module("stable_retro._genesis_cuda")
    if REQUIRE_CUDA
    else pytest.importorskip("stable_retro._genesis_cuda")
)
ROOT = Path(__file__).resolve().parents[2]
ORACLE = ROOT / "cores/gpu/genesis/build/cpu_reference.so"


@pytest.fixture(scope="module")
def oracle():
    if not ORACLE.exists():
        if REQUIRE_CUDA:
            pytest.fail("Build the Genesis CPU diagnostic oracle")
        pytest.skip("Build the optional Genesis CPU diagnostic oracle")
    lib = ctypes.CDLL(str(ORACLE))
    byte_pointer = ctypes.POINTER(ctypes.c_uint8)
    word_pointer = ctypes.POINTER(ctypes.c_uint32)
    lib.reference_m68k.argtypes = [
        byte_pointer,
        ctypes.c_size_t,
        byte_pointer,
        word_pointer,
        ctypes.c_uint,
        ctypes.c_uint,
        word_pointer,
    ]
    lib.reference_m68k.restype = ctypes.c_int
    lib.reference_z80.argtypes = [
        byte_pointer,
        word_pointer,
        ctypes.c_uint,
        word_pointer,
    ]
    lib.reference_z80.restype = None
    return lib


@pytest.fixture(scope="module", autouse=True)
def cuda_device():
    try:
        gpu.device_info()
    except RuntimeError as error:
        if REQUIRE_CUDA:
            pytest.fail(f"CUDA device unavailable: {error}")
        pytest.skip(f"CUDA device unavailable: {error}")


def pointer(array, kind=ctypes.c_uint8):
    return array.ctypes.data_as(ctypes.POINTER(kind))


def m68k_registers(count):
    rng = np.random.default_rng(68380)
    registers = rng.integers(0, 2**32, (count, 22), dtype=np.uint32)
    registers[:, 2] = np.arange(count) + 1
    registers[:, 8:16] = 0xFF0200
    registers[:, 15] = 0xFFFFFC
    registers[:, 16] = 0
    registers[:, 17] = 0x2700
    registers[:, 18:21] = 0xFFFFFC
    registers[:, 21] = 0
    return registers


def words(*values):
    return np.asarray(values, dtype=">u2").tobytes()


def assert_results_equal(first, second):
    assert first.keys() == second.keys()
    for name in first:
        np.testing.assert_array_equal(first[name], second[name], err_msg=name)


@pytest.mark.parametrize("count", [1, 33, 65])
@pytest.mark.parametrize("budget", [1, 3420, 897000])
def test_m68k_original_host_cuda_parity(oracle, count, budget):
    rom = words(
        0xD280,  # ADD.L D0,D1
        0xB380,  # EOR.L D1,D0
        0xC0C1,  # MULU.W D1,D0
        0x80C2,  # DIVU.W D2,D0
        0xE388,  # LSL.L #1,D0
        0x23C0,
        0x00FF,
        0x0100,  # MOVE.L D0,($ff0100).L
        0x5280,  # ADDQ.L #1,D0
        0x60EC,  # BRA to first instruction
    )
    registers = m68k_registers(count)
    ram = np.zeros((count, 65536), dtype=np.uint8)
    host = gpu.probe_m68k(rom, ram, registers, budget, "host")
    device = gpu.probe_m68k(rom, ram, registers, budget)
    assert_results_equal(host, device)
    assert not device["faults"].any()
    rom_array = np.frombuffer(rom, dtype=np.uint8)
    for i in range(count):
        expected_ram = ram[i].copy()
        expected_registers = registers[i].copy()
        expected_cycles = ctypes.c_uint32()
        assert oracle.reference_m68k(
            pointer(rom_array),
            len(rom),
            pointer(expected_ram),
            pointer(expected_registers, ctypes.c_uint32),
            budget,
            0,
            ctypes.byref(expected_cycles),
        )
        np.testing.assert_array_equal(device["ram"][i], expected_ram)
        np.testing.assert_array_equal(device["registers"][i], expected_registers)
        assert device["cycles"][i] == expected_cycles.value
    # Input buffers must not be borrowed as mutable emulation storage.
    assert not ram.any()


def test_m68k_interrupt_and_addressing(oracle):
    rom = bytearray(1024)
    rom[30 * 4 : 31 * 4] = (0x100).to_bytes(4, "big")
    rom[0x100:0x104] = words(0x5683, 0x4E73)  # ADDQ.L #3,D3; RTE
    rom[0x200:0x208] = words(0x2080, 0x2010, 0x1018, 0x60FE)
    registers = m68k_registers(4)
    registers[:, 16] = 0x200
    registers[:, 17] = 0x2000
    ram = np.zeros((4, 65536), dtype=np.uint8)
    result = gpu.probe_m68k(bytes(rom), ram, registers, 3420, irq_level=6)
    assert not result["faults"].any()
    rom_array = np.frombuffer(rom, dtype=np.uint8)
    for i in range(4):
        expected_ram, expected_registers = ram[i].copy(), registers[i].copy()
        cycles = ctypes.c_uint32()
        assert oracle.reference_m68k(
            pointer(rom_array),
            len(rom),
            pointer(expected_ram),
            pointer(expected_registers, ctypes.c_uint32),
            3420,
            6,
            ctypes.byref(cycles),
        )
        np.testing.assert_array_equal(result["ram"][i], expected_ram)
        np.testing.assert_array_equal(result["registers"][i], expected_registers)
        assert result["cycles"][i] == cycles.value


@pytest.mark.parametrize("count", [1, 33, 65])
@pytest.mark.parametrize("budget", [1, 3420, 897000])
def test_z80_original_host_cuda_parity(oracle, count, budget):
    program = bytes.fromhex(
        "210010"  # LD HL,$1000
        "0617"  # LD B,23
        "77802310fb"  # LD (HL),A; ADD A,B; INC HL; DJNZ
        "dd210011dd360005ddcb0006"  # IX and indexed CB-prefixed rotate
        "ed44"  # NEG
        "ddfdddfd210012fd360107fdcb0146"  # chained prefixes, IY, indexed BIT
        "cbaf"  # RES 5,A
        "011000210010110011edb0"  # LDIR sixteen bytes
        "c30000",  # JP $0000
    )
    ram = np.zeros((count, 8192), dtype=np.uint8)
    ram[:, : len(program)] = list(program)
    registers = np.zeros((count, 24), dtype=np.uint32)
    registers[:, 1] = 0x1FFE
    registers[:, 2] = (np.arange(count, dtype=np.uint32) * 3) << 8
    device = assert_z80_parity(oracle, ram, registers, budget)
    if budget > 3420 and count > 1:
        assert not np.array_equal(device["ram"][0], device["ram"][1])


def assert_z80_parity(oracle, ram, registers, budget):
    host = gpu.probe_z80(ram, registers, budget, "host")
    device = gpu.probe_z80(ram, registers, budget)
    assert_results_equal(host, device)
    assert not device["faults"].any()
    for i in range(len(ram)):
        expected_ram, expected_registers = ram[i].copy(), registers[i].copy()
        expected_cycles = ctypes.c_uint32()
        oracle.reference_z80(
            pointer(expected_ram),
            pointer(expected_registers, ctypes.c_uint32),
            budget,
            ctypes.byref(expected_cycles),
        )
        np.testing.assert_array_equal(device["ram"][i], expected_ram)
        np.testing.assert_array_equal(device["registers"][i], expected_registers)
        assert device["cycles"][i] == expected_cycles.value
    return device


def test_z80_irq_vectors(oracle):
    ram = np.zeros((3, 8192), dtype=np.uint8)
    ram[:, 0x1FF:0x201] = [0x45, 0x03]  # IM2 vector at (I << 8) | 0xff
    registers = np.zeros((3, 24), dtype=np.uint32)
    registers[:, 1] = 0x1FFE
    registers[:, 15:17] = 1  # IFF1 and IFF2
    registers[:, 18] = [0, 1, 2]  # interrupt modes
    registers[:, 19] = 1  # I
    registers[:, 20] = 1  # asserted IRQ
    # Stop immediately after interrupt entry, before executing the handler.
    device = assert_z80_parity(oracle, ram, registers, budget=1)
    np.testing.assert_array_equal(device["registers"][:, 0], [0x38, 0x38, 0x345])


def test_z80_irq_ei_shadow(oracle):
    ram = np.zeros((4, 8192), dtype=np.uint8)
    ram[:, :3] = [0xFB, 0x00, 0x76]  # EI; NOP; HALT
    ram[:, 0x38:0x3C] = [0x3C, 0xED, 0x4D, 0x00]  # INC A; RETI
    registers = np.zeros((4, 24), dtype=np.uint32)
    registers[:, 1] = 0x1FFE
    registers[:, 2] = np.arange(4, dtype=np.uint32) << 8
    registers[:, 18] = 1  # IM1
    registers[:, 20] = 1  # asserted IRQ
    assert_z80_parity(oracle, ram, registers, budget=3420)


def test_faults_are_per_instance_and_not_silent():
    registers = m68k_registers(3)
    registers[:, 8] = [0xFF0100, 0xFF0101, 0xC00004]
    ram = np.zeros((3, 65536), dtype=np.uint8)
    rom = words(0x3010, 0x60FE)  # MOVE.W (A0),D0; BRA *
    result = gpu.probe_m68k(rom, ram, registers, 3420)
    np.testing.assert_array_equal(result["faults"], [0, 2, 1])
    np.testing.assert_array_equal(result["fault_addresses"], [0, 0xFF0101, 0xC00004])
    assert_results_equal(result, gpu.probe_m68k(rom, ram, registers, 3420, "host"))


def test_z80_unported_sound_and_prefix_limit_faults():
    ram = np.zeros((3, 8192), dtype=np.uint8)
    ram[0, :3] = [0x3A, 0x00, 0x40]  # LD A,($4000): YM2612 not ported
    ram[1, :2] = [0xDB, 0x40]  # IN A,($40): ports not ported
    ram[2, :40] = 0xDD  # prevent unbounded recursive prefix dispatch
    registers = np.zeros((3, 24), dtype=np.uint32)
    registers[:, 1] = 0x1FFE
    result = gpu.probe_z80(ram, registers, 3420)
    np.testing.assert_array_equal(result["faults"], [1, 3, 4])
    assert_results_equal(result, gpu.probe_z80(ram, registers, 3420, "host"))


def test_probe_rejects_invalid_inputs():
    ram = np.zeros((1, 65536), dtype=np.uint8)
    registers = m68k_registers(1)
    for budget in (0, 1000001):
        with pytest.raises(ValueError, match="master_cycles"):
            gpu.probe_m68k(words(0x4E71), ram, registers, budget)
    with pytest.raises(ValueError, match="backend"):
        gpu.probe_m68k(words(0x4E71), ram, registers, 10, "hip")
    with pytest.raises(ValueError, match="RAM"):
        gpu.probe_m68k(words(0x4E71), ram[:, :-1].copy(), registers, 10)
    with pytest.raises(TypeError):
        gpu.probe_m68k(words(0x4E71), ram.astype(np.int8), registers, 10)
