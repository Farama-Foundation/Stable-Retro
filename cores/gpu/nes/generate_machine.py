"""Generate an explicit-context CUDA FCEUmm NROM machine from pinned CPU sources."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CORE = ROOT / "cores/nes"
BUILD = HERE / "build"
TREE = "3aaa3a62b80bbb3c3d5056aaac252c92724295bc"

sys.path.insert(0, str(ROOT))
from cores.gpu.common.codegen import (  # noqa: E402
    FUNCTION,
    callbacks,
    chunks,
    extract_function,
    global_name,
    snapshot_helpers,
)

UNITS = (
    "x6502.c",
    "ppu.c",
    "sound.c",
    "cart.c",
    "fceu.c",
    "input.c",
    "input/pads.c",
    "boards/datalatch.c",
    "state.c",
    "palette.c",
)
HEADERS = (
    "fceu.h",
    "x6502.h",
    "ppu.h",
    "sound.h",
    "filter.h",
    "cart.h",
    "state.h",
    "input.h",
    "video.h",
    "ppuview.h",
    "palette.h",
    "general.h",
    "vsuni.h",
    "nsf.h",
    "input/share.h",
)


def source(name):
    return (CORE / "src" / name).read_text()


def source_hashes():
    paths = list((CORE / "src").rglob("*.h"))
    paths += [CORE / "src" / name for name in UNITS]
    paths += [CORE / "src/drivers/libretro/libretro.c", CORE / "Copying"]
    return {
        str(path.relative_to(CORE)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(set(paths))
    }


def without_includes(text):
    return re.sub(r'^\s*#\s*include\s+[<"].*?[>"].*$', "", text, flags=re.M)


def extract_core_function(text, name):
    text = re.sub(r"\bFASTAPASS\(\d+\)", "", text)
    text = re.sub(r"\bDECLFR\((\w+)\)", r"uint8 \1(uint32 A)", text)
    text = re.sub(r"\bDECLFW\((\w+)\)", r"void \1(uint32 A, uint8 V)", text)
    return extract_function(text, name)


def prepare(name):
    text = source(name)
    if name == "x6502.c":
        text = text.replace('#include "ops.h"', source("ops.h"))
        text = text.replace(
            "while (_count > 0) {",
            "while (_count > 0) {\n"
            "if(fault) return;\n"
            "if(++instructions > instruction_budget) {fault=1; return;}\n",
        )
    elif name == "ppu.c":
        text = text.replace('#include "pputile.h"', source("pputile.h"))
    elif name == "fceu.c":
        prefix = text[: text.index("int AllocGenieRW")]
        text = prefix + "\n".join(
            extract_core_function(text, function)
            for function in (
                "SetReadHandler",
                "SetWriteHandler",
                "GetReadHandler",
                "GetWriteHandler",
                "BRAML",
                "ARAML",
                "BRAMH",
                "ARAMH",
                "FCEU_MemoryRand",
                "PowerNES",
                "ResetNES",
                "FCEU_ResetVidSys",
                "FCEUI_Emulate",
            )
        )
    elif name == "input.c":
        text = text[: text.index("void FCEUI_SetInputFC")]
    elif name == "boards/datalatch.c":
        text = (
            "static uint8 *WRAM;\nstatic uint32 WRAMSIZE;\n"
            + extract_function(text, "NROMPower")
            + "\n"
            + extract_function(text, "NROM_Init")
            + "\nvoid LatchClose(void) {}\n"
        )
        text = text.replace("(uint8*)FCEU_gmalloc(WRAMSIZE)", "cartridge_ram")
    elif name == "state.c":
        text = (
            "#define RLSB FCEUSTATE_RLSB\n"
            + text[text.index("SFORMAT SFCPU[]") : text.index("static int SubWrite")]
        )
    elif name == "cart.c":
        text = text[: text.index("static uint8 *GENIEROM")]
    elif name == "palette.c":
        palettes = source("palettes/palettes.h")
        tables = "\n".join(
            re.search(rf"pal {name}\[[^;]+;", palettes, re.S)[0]
            for name in ("palette", "unvpalette")
        )
        text = (
            tables
            + "\nstatic pal *palo = palette;\nstatic uint8 lastd;\n"
            + extract_function(text, "SetNESDeemph")
            + "\n"
            + extract_function(text, "WritePalette")
        )
        text = re.sub(
            r"32768\s*\*\s*(\.\d+|\d+(?:\.\d+)?)",
            r"(uint16)(32768 * \1)",
            text,
        )
    text = without_includes(text)
    text = text.replace(
        "void (*GameHBIRQHook)(void), (*GameHBIRQHook2)(void);",
        "void (*GameHBIRQHook)(void); void (*GameHBIRQHook2)(void);",
    )
    return text


def preprocess(text):
    prefix = (
        "#include <stdint.h>\n#include <stddef.h>\n#include <stdio.h>\n"
        "#include <stdlib.h>\n#include <string.h>\n#include <math.h>\n"
        "#include <limits.h>\nFCEUMM_HEADER_START\n"
        + "\n".join(f'#include "{name}"' for name in HEADERS)
        + "\nFCEUMM_BODY_START\n"
    )
    command = [
        "cc",
        "-E",
        "-P",
        "-x",
        "c",
        "-D__LIBRETRO__",
        "-DSOUND_QUALITY=0",
        "-DPSS_STYLE=1",
        "-DFCEU_VERSION_NUMERIC=9813",
        "-DLSB_FIRST",
        "-I" + str(CORE / "src"),
        "-I" + str(CORE / "src/input"),
        "-I" + str(CORE / "src/boards"),
        "-",
    ]
    result = subprocess.run(
        command,
        input=prefix + text,
        text=True,
        capture_output=True,
    )
    if result.returncode:
        raise RuntimeError(result.stderr)
    header, body = result.stdout.split("FCEUMM_HEADER_START", 1)[1].split(
        "FCEUMM_BODY_START",
        1,
    )
    header = header.replace(
        "extern void (*GameHBIRQHook)(void), (*GameHBIRQHook2)(void);",
        "extern void (*GameHBIRQHook)(void); extern void (*GameHBIRQHook2)(void);",
    )
    return header, body


def split_outer(text):
    depth = 0
    quote = None
    start = 0
    for index, char in enumerate(text):
        if quote:
            if char == quote and (index == 0 or text[index - 1] != "\\"):
                quote = None
        elif char in "\"'":
            quote = char
        elif char in "([{<":
            depth += 1
        elif char in ")]}>":
            depth -= 1
        elif char == "," and depth == 0:
            yield text[start:index].strip()
            start = index + 1
    yield text[start:].strip()


def variable_declarations(text):
    parts = list(split_outer(text.rstrip(";")))
    first = parts[0].split("=", 1)[0].rstrip()
    name = global_name(first)
    if not name:
        raise ValueError("Unknown variable: " + text[:200])
    position = re.search(rf"\b{re.escape(name)}\b", first).start()
    prefix = first[:position]
    base = prefix.rstrip(" *")
    parts[0] = prefix[len(base) :] + parts[0][position:]
    for part in parts:
        yield base + " " + part + ";"


def rename_identifiers(text, renames):
    pattern = (
        r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|(?<![\w.])(?<!->)\b[A-Za-z_]\w*\b"""
    )
    return re.sub(pattern, lambda match: renames.get(match[0], match[0]), text)


def generate():
    expected = json.loads((HERE / "source_hashes.json").read_text())
    if source_hashes() != expected:
        raise ValueError("FCEUmm sources differ from the pinned baseline")
    BUILD.mkdir(parents=True, exist_ok=True)
    types = {
        f"typedef {base} {name};": None
        for name, base in (
            ("uint8_t", "unsigned char"),
            ("int8_t", "signed char"),
            ("uint16_t", "unsigned short"),
            ("int16_t", "short"),
            ("uint32_t", "unsigned int"),
            ("int32_t", "int"),
            ("uint64_t", "unsigned long"),
            ("int64_t", "long"),
            ("size_t", "unsigned long"),
        )
    }
    variables, externs, functions, prototypes = {}, {}, {}, {}
    for unit in UNITS:
        header, body = preprocess(prepare(unit))
        items = list(chunks(body))
        renames = {}
        for item in items:
            if item.startswith("static "):
                match = FUNCTION.match(item)
                if match:
                    renames[match["name"]] = Path(unit).stem + "_" + match["name"]
                elif re.match(r"static[\w *]+\b(\w+)\s*\([^{}]*\);$", item, re.S):
                    continue
                else:
                    for declaration in variable_declarations(
                        callbacks(item.removeprefix("static ")),
                    ):
                        name = global_name(declaration)
                        renames[name] = Path(unit).stem + "_" + name
        body = rename_identifiers(body, renames)
        for item in chunks(header + body):
            item = callbacks(item).replace("((void *)0)", "nullptr")
            item = item.replace("(void *)0", "nullptr")
            if item.startswith(("typedef ", "enum ", "struct ")) and item.endswith(";"):
                types[item] = None
                continue
            match = FUNCTION.match(item)
            if match:
                item = re.sub(r"^(?:(?:static|inline)\s+)+", "", item)
                functions[match["name"]] = item
                continue
            proto = re.match(
                r"^(?:(?:extern|static|inline)\s+)*([\w *]+?[\s*])(\w+)\s*\((.*?)\);$",
                item,
                re.S,
            )
            if proto:
                prototypes[proto[2]] = (proto[1], proto[3])
                continue
            target = externs if item.startswith("extern ") else variables
            item = re.sub(r"^(?:static|extern)\s+", "", item)
            for declaration in variable_declarations(item):
                target[global_name(declaration)] = declaration
    for name, declaration in externs.items():
        if name not in variables:
            if "[]" in declaration:
                continue
            variables[name] = declaration
    for name, text in list(functions.items()):

        def hoist(match):
            declarations = list(variable_declarations(match[1]))
            replacements = []
            for declaration in declarations:
                old = global_name(declaration)
                new = name + "_local_" + old
                variables[new] = re.sub(rf"\b{old}\b", new, declaration)
                replacements.append((old, new))
            return replacements

        locals_ = []

        def remove_local(match):
            locals_.extend(hoist(match))
            return ""

        text = re.sub(r"\bstatic\s+([^;]+;)", remove_local, text)

        def remove_extern(match):
            for declaration in variable_declarations(match[1]):
                variables.setdefault(global_name(declaration), declaration)
            return ""

        text = re.sub(r"\bextern\s+([^;]+;)", remove_extern, text)
        text = rename_identifiers(text, dict(locals_))
        text = text.replace("FCEU_InitFami4()", "FCEU_InitFami4(0)")
        functions[name] = text
    overrides = (HERE / "machine.inc").read_text()
    _, extra = preprocess(overrides)
    for item in chunks(callbacks(extra)):
        match = FUNCTION.match(item)
        if match:
            functions[match["name"]] = item
        else:
            for declaration in variable_declarations(item):
                variables[global_name(declaration)] = declaration
    unavailable = {}
    for name, (ret, args) in prototypes.items():
        if name in functions or "..." in args:
            continue
        fault = len(unavailable) + 100
        unavailable[fault] = name
        functions[name] = (
            f"{ret} {name}({args}) {{fault={fault};"
            + ("return;" if ret.strip() == "void" else "return {};")
            + "}"
        )
    for name in ("FCEU_printf", "FCEU_PrintError", "FCEU_DispMessage"):
        functions.pop(name, None)
    for name, text in list(functions.items()):
        text = re.sub(
            r"\b(?:FCEU_printf|FCEU_PrintError|FCEU_DispMessage)\([^;]*;",
            "fault=2;",
            text,
        )
        text = text.replace("memcmp(", "compare_bytes(").replace(
            "memmove(",
            "move_bytes(",
        )
        functions[name] = text
    names = set(functions)
    bindings = set()
    token = re.compile(
        r"(?<![\w.])(?<!->)\b("
        + "|".join(sorted(names, key=len, reverse=True))
        + r")\b(?!\s*\()",
    )

    def bind_references(text):
        def replace(match):
            bindings.add(match[1])
            return "bind(&Machine::" + match[1] + ")"

        return token.sub(replace, text)

    members, constants, initializers = [], [], []
    for name, declaration in variables.items():
        if declaration.startswith("const ") and "*" not in declaration.split("=", 1)[0]:
            constants.append("MACHINE_TABLE " + declaration.removeprefix("const "))
        elif "=" in declaration:
            declaration, initial = declaration.rstrip(";").split("=", 1)
            initial = bind_references(initial.strip())
            if "[]" in declaration:
                length = sum(bool(part) for part in split_outer(initial[1:-1]))
                declaration = declaration.replace("[]", f"[{length}]", 1)
            members.append("alignas(8) " + declaration.strip() + ";")
            if "[" in declaration:
                type_ = declaration[: declaration.index(name)]
                dims = declaration[declaration.index(name) + len(name) :]
                initializers.append(
                    "{" + type_ + " values" + dims + "=" + initial + ";"
                    "memcpy(" + name + ",values,sizeof(" + name + "));}",
                )
            else:
                initializers.append(name + "=" + initial + ";")
        else:
            members.append("alignas(8) " + declaration)
    result = (
        '#pragma once\n#include "../machine_support.h"\n'
        "#ifdef __CUDA_ARCH__\n#define MACHINE_TABLE static __device__ const\n"
        "#else\n#define MACHINE_TABLE static const\n#endif\n"
        "namespace fceumm_machine {\n"
        + "\n".join(types)
        + "\n"
        + "\n".join(constants)
        + "\nstruct Machine {\n"
        "template<class R,class... A> MACHINE_HD Bound<R,A...> bind(R(Machine::*fn)(A...)) {return {this,fn};}\n"
        + "\n".join(members)
        + "\nMACHINE_HD void initialize_defaults() {\n"
        + "\n".join(initializers)
        + "\n}\n"
        + "\n".join(
            "MACHINE_HD MACHINE_NOINLINE " + bind_references(text)
            for text in functions.values()
        )
        + "\n};\n"
    )
    result += (
        snapshot_helpers(types, members, constants, bindings)
        + "\n}\n#undef MACHINE_TABLE\n"
    )
    schema = hashlib.sha256(result.encode()).hexdigest()
    # NROMPower maps every upper-half CPU read to CartBR. Read the same mapped
    # page directly and update the data-bus latch. Keep the canonical core's
    # snapshot fingerprint since this only bypasses the callback dispatch.
    read = functions["x6502_RdMemNorm"]
    result = result.replace(
        read,
        read.replace(
            "{",
            "{\n if (A >= 0x8000 && A <= 0xffff) return X.DB = Page[A >> 11][A];",
            1,
        ),
        1,
    )
    result += f'\nstatic const char fceumm_snapshot_schema[] = "{schema}";\n'
    (BUILD / "machine_generated.h").write_text(
        f"/* Modified FCEUmm CUDA derivative; source tree {TREE}.\n"
        " * GPL-2.0-or-later; see machine_license.h and cores/nes/Copying. */\n"
        + result,
    )
    notices = (CORE / "Copying").read_text()
    for name in expected:
        text = (CORE / name).read_text().lstrip()
        if text.startswith("/*"):
            notices += "\n\n" + name + "\n" + text[: text.index("*/") + 2]
    (BUILD / "machine_license.h").write_text(
        'static const char fceumm_license[] = R"FCEUMMLICENSE('
        + notices
        + ')FCEUMMLICENSE";\n',
    )
    (BUILD / "machine_inventory.json").write_text(
        json.dumps(
            {
                "units": UNITS,
                "functions": len(functions),
                "variables": len(variables),
                "unavailable": unavailable,
            },
            indent=2,
        )
        + "\n",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record-source-hashes", action="store_true")
    args = parser.parse_args()
    if args.record_source_hashes:
        (HERE / "source_hashes.json").write_text(
            json.dumps(source_hashes(), indent=2) + "\n",
        )
    else:
        generate()
