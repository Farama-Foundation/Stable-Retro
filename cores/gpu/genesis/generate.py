"""Reproduce the experimental CUDA CPU derivative from pinned Genesis Plus GX.

The generated sources retain the original non-commercial licenses. This is a
CPU feasibility tool, not a Genesis implementation: MMIO and 68000 address
errors fault instead of being silently approximated.
"""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CORE = ROOT / "cores" / "genesis"
TREE = "f62e1f72959a56555c62c368872e39b628d577b0"
SOURCES = (
    "LICENSE.txt",
    "core/macros.h",
    "core/m68k/m68k.h",
    "core/m68k/m68kconf.h",
    "core/m68k/m68kcpu.h",
    "core/m68k/m68kcpu.c",
    "core/m68k/m68kops.h",
    "core/m68k/m68ki_cycles.h",
    "core/m68k/m68ki_instruction_jump_table.h",
    "core/z80/osd_cpu.h",
    "core/z80/z80.h",
    "core/z80/z80.c",
)


def read(name):
    return (CORE / name).read_text()


def without_includes(text):
    return re.sub(r"^\s*#\s*include[^\n]*", "", text, flags=re.MULTILINE)


def replace_function(text, name, replacement):
    match = re.search(
        rf"^(?:static |INLINE )?(?:unsigned int|unsigned char|void|uint|int)"
        rf"\s+{name}\([^;]*?\)\s*\{{",
        text,
        flags=re.MULTILINE,
    )
    if not match:
        raise ValueError(f"Missing pinned function {name}")
    end = match.end()
    depth = 1
    while depth:
        if text[end] == "{":
            depth += 1
        elif text[end] == "}":
            depth -= 1
        end += 1
    return text[: match.start()] + replacement + text[end:]


def preprocess(text):
    result = subprocess.run(
        ["c++", "-E", "-P", "-x", "c++", "-"],
        input="#define LSB_FIRST 1\n#define UINT_MAX 4294967295U\n"
        "#define INLINE inline\n" + text,
        text=True,
        capture_output=True,
        check=True,
    )
    return result.stdout


def declarations(text):
    """Split preprocessed, comment-free C declarations without rewriting bodies."""
    depth = 0
    start = 0
    quote = None
    escaped = False
    for i, char in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in "\"'":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            prefix = text[start:i].lstrip()
            if depth == 0 and "(" in prefix.split("{", 1)[0]:
                yield text[start : i + 1].strip()
                start = i + 1
        elif char == ";" and depth == 0:
            item = text[start : i + 1].strip()
            if item:
                yield item
            start = i + 1
    if text[start:].strip():
        raise ValueError("Unparsed declaration tail")


def wrap(text, name, extra_members="", shared_names=()):
    types, constants, members = [], [], []
    shared = []
    for item in declarations(preprocess(text)):
        if item.startswith(("typedef ", "enum ")):
            types.append(item)
        elif item.startswith("extern "):
            continue
        elif re.match(r"static const (?:unsigned |signed )?\w+ \w+\[", item):
            constants.append(re.sub(r"^static const", "GENESIS_TABLE", item))
        elif "(" in item.split("{", 1)[0] and item.endswith("}"):
            item = re.sub(r"^(?:static |inline )+", "", item)
            members.append("GENESIS_HD " + item)
        elif "(" in item and item.endswith(";"):
            # All forward declarations are unnecessary inside the complete class.
            continue
        elif item != ";":
            item = re.sub(r"^static ", "", item)
            if any(re.search(rf"\b{key}\[", item) for key in shared_names):
                shared.append(item)
            else:
                members.append(item)
    header = (
        "#pragma once\n"
        '#include "../cpu_bus.h"\n'
        "#ifdef __CUDA_ARCH__\n"
        "#define GENESIS_TABLE static __device__ const\n"
        "#else\n#define GENESIS_TABLE static const\n#endif\n"
        f"namespace genesis_probe_{name.lower()} {{\n"
        + "\n".join(types + constants)
        + "\n"
    )
    if shared:
        header += "struct Tables {\n" + "\n".join(shared) + "\n};\n"
        extra_members += "\nTables* tables;\n"
    header += (
        f"struct {name} : CpuBus {{\n"
        + extra_members
        + "\n"
        + "\n".join(members)
        + "\n};\n}\n#undef GENESIS_TABLE\n"
    )
    return header


def m68k():
    config = read("core/m68k/m68kconf.h").replace(
        "#define M68K_EMULATE_ADDRESS_ERROR  OPT_ON",
        "#define M68K_EMULATE_ADDRESS_ERROR  OPT_OFF",
    )
    types = without_includes(read("core/m68k/m68k.h")).replace(
        "jmp_buf aerr_trap;",
        "unsigned char aerr_trap[1];",
    )
    types = types.replace("cpu_memory_map memory_map[256];", "")
    helpers = without_includes(read("core/m68k/m68kcpu.h"))
    helpers = re.sub(
        r"^#define m68k_read_immediate_16\(address\).*",
        "#define m68k_read_immediate_16(address) read16(address)",
        helpers,
        flags=re.MULTILINE,
    )
    helpers = re.sub(
        r"^#define m68k_read_pcrelative_8\(address\).*",
        "#define m68k_read_pcrelative_8(address) read8(address)",
        helpers,
        flags=re.MULTILINE,
    )
    for bits in (8, 16, 32):
        helpers = replace_function(
            helpers,
            f"m68ki_read_{bits}",
            f"INLINE uint m68ki_read_{bits}(uint address)"
            f" {{ return read{bits}(address); }}",
        )
        helpers = replace_function(
            helpers,
            f"m68ki_write_{bits}",
            f"INLINE void m68ki_write_{bits}(uint address, uint value)"
            f" {{ write{bits}(address, value); }}",
        )
    handlers = read("core/m68k/m68kops.h").split("#ifndef BUILD_TABLES")[0]
    table = re.findall(
        r"\bm68k_op_\w+",
        read("core/m68k/m68ki_instruction_jump_table.h"),
    )
    if len(table) != 65536:
        raise ValueError("Unexpected opcode table")
    names = sorted(set(table))
    indices = {name: i for i, name in enumerate(names)}
    dispatch = (
        "static const unsigned short opcode_ids[65536] = {"
        + ",".join(str(indices[name]) for name in table)
        + "};\nvoid dispatch(unsigned int opcode) { switch(opcode_ids[opcode]) {\n"
        + "\n".join(f"case {i}: {name}(); break;" for i, name in enumerate(names))
        + "}}\n"
    )
    main = without_includes(read("core/m68k/m68kcpu.c"))
    main = main.replace("m68ki_instruction_jump_table[REG_IR]();", "dispatch(REG_IR);")
    main = main.replace(
        "while (m68k.cycles < cycles)",
        "while (m68k.cycles < cycles && !fault)",
    )
    text = (
        config
        + "\n#define m68ki_cpu m68k\n#define MUL 7\n"
        + without_includes(read("core/macros.h"))
        + types
        + helpers
        + handlers
        + read("core/m68k/m68ki_cycles.h")
        + dispatch
        + main
        + "\nint vdp_68k_irq_ack(int level) { "
        "m68k.int_level = 0; return 0xffffffff; }\n"
    )
    return wrap(text, "M68k")


def z80():
    types = without_includes(read("core/z80/z80.h"))
    main = without_includes(read("core/z80/z80.c"))
    main = main.replace("unsigned char *z80_readmap[64];", "")
    main = main.replace("unsigned char *z80_writemap[64];", "")
    start = main.index("#define PROTOTYPES(")
    end = main.index("PROTOTYPES(Z80xycb,xycb);") + len("PROTOTYPES(Z80xycb,xycb);")
    main = main[:start] + main[end:]
    main = re.sub(
        r"^#define cpu_readop(?:_arg)?\(a\).*",
        "#define cpu_readop(a) read_z80(a)\n" "#define cpu_readop_arg(a) read_z80(a)",
        main,
        count=1,
        flags=re.MULTILINE,
    )
    # The first replacement supplied both macros.
    main = main.replace(
        "#define cpu_readop_arg(a) z80_readmap[(a) >> 10][(a) & 0x03FF]",
        "",
    )
    main = main.replace("(*Z80.irq_callback)(0)", "this->irq_vector")
    main = main.replace("Z80.daisy = config;", "Z80.daisy = 0;")
    main = main.replace("Z80.irq_callback = irqcallback;", "Z80.irq_callback = 0;")
    main = main.replace(
        "while( Z80.cycles < cycles )",
        "while( Z80.cycles < cycles && !fault )",
    )
    # Prefix dispatch uses the same 256 handlers, with no global function pointers.
    main = main.replace("(*Z80##prefix[op])()", "dispatch_##prefix(op)")
    shared = ("SZ", "SZ_BIT", "SZP", "SZHV_inc", "SZHV_dec", "SZHVC_add", "SZHVC_sub")
    for name in shared:
        main = re.sub(rf"\b{name}\b", f"tables->{name}", main)
        main = main.replace(f"static UINT8 tables->{name}", f"static UINT8 {name}")
    dispatch = ""
    for prefix in ("op", "cb", "dd", "ed", "fd", "xycb"):
        name = f"{prefix}_final" if prefix in ("dd", "fd") else prefix
        dispatch += (
            f"\nvoid dispatch_{name}(unsigned int opcode) {{\n" "switch(opcode) {\n"
        )
        dispatch += "\n".join(
            f"case 0x{i:02x}: {prefix}_{i:02x}(); break;"
            for i in range(256)
            if not (prefix in ("dd", "fd") and i in (0xDD, 0xFD))
        )
        dispatch += "\n} }\n"
    # The original DD/FD chain recurses without incrementing R. Keep its exact
    # cycle accounting, but consume repeated index prefixes without GPU recursion.
    dispatch += """
void dispatch_index(unsigned int opcode, unsigned int iy) {
  unsigned int prefixes = 0;
  while (opcode == 0xdd || opcode == 0xfd) {
    if (++prefixes > 32) {
      fault = 4;
      fault_address = Z80.pc.w.l;
      return;
    }
    iy = opcode == 0xfd;
    opcode = ROP();
    Z80.cycles += cc[Z80_TABLE_xy][opcode];
    if (fault) return;
  }
  if (iy) dispatch_fd_final(opcode);
  else dispatch_dd_final(opcode);
}
void dispatch_dd(unsigned int opcode) { dispatch_index(opcode, 0); }
void dispatch_fd(unsigned int opcode) { dispatch_index(opcode, 1); }
"""
    if "dispatch_##prefix" not in main:
        raise ValueError("Pinned Z80 dispatch macro changed")
    main += (
        "\nvoid configure_tables(void) {\n"
        + "\n".join(
            f"cc[Z80_TABLE_{name}] = cc_{name};"
            for name in ("op", "cb", "ed", "xy", "xycb", "ex")
        )
        + "\n}\n"
        "\nunsigned char z80_readmem(unsigned int a) { return read_z80(a); }\n"
        "void z80_writemem(unsigned int a, unsigned char d) { write_z80(a,d); }\n"
        "unsigned char z80_readport(unsigned int a) { fault = 3; "
        "fault_address = a; return 0xff; }\n"
        "void z80_writeport(unsigned int a, unsigned char d) { fault = 3; "
        "fault_address = a; }\n"
    )
    text = without_includes(read("core/z80/osd_cpu.h")) + types + main + dispatch
    return wrap(text, "Z80Cpu", "int irq_vector;\n", shared)


def generate(output):
    output.mkdir(parents=True, exist_ok=True)
    expected = json.loads((Path(__file__).parent / "source_hashes.json").read_text())
    actual = {
        name: hashlib.sha256((CORE / name).read_bytes()).hexdigest() for name in SOURCES
    }
    if actual != expected:
        raise ValueError("Genesis Plus GX source differs from the pinned CPU baseline")
    for name, code, source in (
        ("m68k", m68k(), "core/m68k/m68k.h"),
        ("z80", z80(), "core/z80/z80.c"),
    ):
        header = (
            "/* Modified for the Stable Retro CUDA CPU feasibility probe.\n"
            " * Reproduced by cores/gpu/genesis/generate.py; see README.md.\n"
            f" * Upstream tree: {TREE}\n */\n"
        )
        if name == "m68k":
            original = read(source)
            start = original.index("/*\n *                                  MUSASHI")
            notice = original[start : original.index(" */", start) + 3]
        else:
            notice = read(source).split('#include "shared.h"')[0]
        (output / f"{name}_generated.h").write_text(header + notice + "\n" + code)
    (output / "LICENSE.genesis.txt").write_text(read("LICENSE.txt"))
    notices = (
        read("LICENSE.txt")
        + "\n"
        + read("core/m68k/m68k.h").split("/* Modified by Eke-Eke")[0]
        + "\n"
        + read("core/z80/z80.c").split('#include "shared.h"')[0]
    )
    (output / "license.h").write_text(
        'static const char genesis_license[] = R"GENLICENSE('
        + notices
        + ')GENLICENSE";\n',
    )
    (output / "license_reference.h").write_text(
        "const char genesis_reference_license[] = " + json.dumps(notices) + ";\n",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "build")
    generate(parser.parse_args().output)
