"""Generate an explicit-context Genesis machine from the pinned original core.

All generated derivatives retain Genesis Plus GX's non-commercial licenses.
Only the pinned base-Genesis reference cartridge configurations are selected.
"""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

from generate import CORE, ROOT, TREE, without_includes

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"
SHADOW = BUILD / "machine_headers"
UNITS = (
    "m68k/m68kcpu.c",
    "z80/z80.c",
    "genesis.c",
    "mem68k.c",
    "memz80.c",
    "membnk.c",
    "io_ctrl.c",
    "system.c",
    "vdp_ctrl.c",
    "vdp_render.c",
    "sound/sound.c",
    "sound/ym2612.c",
    "sound/psg.c",
    "input_hw/input.c",
    "input_hw/gamepad.c",
    "state.c",
)
FUNCTION = re.compile(
    r"^(?P<return>(?:(?:static|inline)\s+)*[\w\s*]+?)"
    r"(?P<name>\w+)\s*\((?P<args>.*?)\)\s*\{",
    re.S,
)


def source_hashes():
    paths = list((CORE / "core").rglob("*.h"))
    paths += [CORE / "core" / name for name in UNITS]
    paths += [
        CORE / "core/cart_hw/md_cart.c",
        CORE / "core/cart_hw/sram.c",
        CORE / "libretro/osd.h",
        CORE / "LICENSE.txt",
    ]
    return {
        str(path.relative_to(CORE)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(set(paths))
    }


def source(name):
    return (CORE / "core" / name).read_text()


def chunks(text):
    start = depth = 0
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
        elif char in "\"'":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0 and FUNCTION.match(text[start : i + 1].strip()):
                yield text[start : i + 1].strip()
                start = i + 1
        elif char == ";" and depth == 0:
            item = text[start : i + 1].strip()
            if item and item != ";":
                yield item
            start = i + 1
    if text[start:].strip():
        raise ValueError("Unparsed source tail: " + text[start : start + 100])


def extract_function(text, name):
    match = re.search(rf"^[\w *]+\b{name}\([^;]*?\)\s*\{{", text, re.M)
    if match is None:
        raise ValueError(name)
    end = match.end()
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[match.start() : end]


def make_headers():
    SHADOW.mkdir(parents=True, exist_ok=True)
    (SHADOW / "shared.h").write_text(source("shared.h"))
    osd = without_includes((CORE / "libretro/osd.h").read_text())
    (SHADOW / "osd.h").write_text("#define cdStream FILE\n" + osd)
    (SHADOW / "m68kconf.h").write_text(source("m68k/m68kconf.h"))
    types = source("m68k/m68k.h").replace(
        "jmp_buf aerr_trap;",
        "unsigned char aerr_trap[1];",
    )
    (SHADOW / "m68k.h").write_text(types)
    cart = source("cart_hw/md_cart.h").replace("uint8 rom[MAXROMSIZE];", "uint8 *rom;")
    (SHADOW / "md_cart.h").write_text(cart)
    genesis = source("genesis.h").replace("cd_hw_t cd_hw;", "cd_hw_t *cd_hw;")
    (SHADOW / "genesis.h").write_text(genesis)
    scd = source("cd_hw/scd.h").replace("ext.cd_hw", "(*ext.cd_hw)")
    (SHADOW / "scd.h").write_text(scd)


def opcode_dispatch():
    table = re.findall(r"\bm68k_op_\w+", source("m68k/m68ki_instruction_jump_table.h"))
    names = sorted(set(table))
    indices = {name: i for i, name in enumerate(names)}
    return (
        "static const unsigned short opcode_ids[65536]={"
        + ",".join(str(indices[name]) for name in table)
        + "};\nvoid dispatch(unsigned opcode) { switch(opcode_ids[opcode]) {\n"
        + "\n".join(f"case {i}: {name}(); break;" for i, name in enumerate(names))
        + "}}\n"
    )


def render_tables():
    """Evaluate the pinned renderer's immutable lookup tables once at build time."""
    original = source("vdp_render.c")
    helpers = (
        "make_lut_bg",
        "make_lut_bgobj",
        "make_lut_bg_ste",
        "make_lut_obj",
        "make_lut_bgobj_ste",
        "make_lut_bgobj_m4",
        "make_name_lut",
        "make_bp_lut",
    )
    declarations = {
        "lut": "uint8 lut[LUT_MAX][LUT_SIZE]",
        "name_lut": "uint8 name_lut[0x400]",
        "bp_lut": "uint32 bp_lut[0x10000]",
    }
    program = (
        "#include <stdint.h>\n#include <stdio.h>\n"
        "#define LSB_FIRST 1\n#define LUT_MAX 6\n#define LUT_SIZE 0x10000\n"
        "typedef uint8_t uint8; typedef uint16_t uint16; typedef uint32_t uint32;\n"
        + ";\n".join(declarations.values())
        + ";\n"
        + "\n".join(extract_function(original, name) for name in helpers)
        + "\n"
        + extract_function(original, "render_init").replace("palette_init();", "")
        + "\nint main(void) { render_init();\n"
        + "\n".join(
            f"for (size_t i=0;i<sizeof({name})/sizeof({type_});++i) "
            f'printf("%u\\n",(unsigned)(({type_}*){name})[i]);'
            for name, type_ in (
                ("lut", "uint8"),
                ("name_lut", "uint8"),
                ("bp_lut", "uint32"),
            )
        )
        + "\nreturn 0;}\n"
    )
    path = BUILD / "render_tables.c"
    executable = BUILD / "render_tables"
    path.write_text(program)
    subprocess.run(
        ["cc", "-std=c11", "-O0", str(path), "-o", str(executable)],
        check=True,
    )
    output = subprocess.check_output([str(executable)])
    if hashlib.sha256(output).hexdigest() != (
        "1f3e46c024b9db822035b12d615ed92534a98faedeec1b39b5ba60c1fc265964"
    ):
        raise ValueError("Renderer tables differ from the qualified GPU values")
    values = output.decode("ascii").splitlines()
    sizes = {"lut": 6 * 65536, "name_lut": 1024, "bp_lut": 65536}
    if len(values) != sum(sizes.values()):
        raise ValueError("Unexpected renderer lookup-table output")
    result = {}
    offset = 0
    for name, size in sizes.items():
        elements = values[offset : offset + size]
        offset += size
        if name == "lut":
            initializer = ",".join(
                "{" + ",".join(elements[i : i + 65536]) + "}"
                for i in range(0, size, 65536)
            )
        else:
            initializer = ",".join(elements)
        result[name] = "static const " + declarations[name] + "={" + initializer + "};"
    return original, helpers, result


def prepare(name):
    text = source(name)
    if name == "m68k/m68kcpu.c":
        text = without_includes(text)
        text = text.replace(
            "m68ki_instruction_jump_table[REG_IR]();",
            "dispatch(REG_IR);",
        )
        text = text.replace(
            "while (m68k.cycles < cycles)",
            "while (m68k.cycles < cycles && !fault)",
        )
        run = extract_function(text, "m68k_run")
        modified = run.replace(
            "REG_IR = m68ki_read_imm_16();",
            "REG_IR = m68ki_read_imm_16();\n" "if (finish_address_error()) continue;",
        )
        modified = modified.replace(
            "dispatch(REG_IR);",
            "dispatch(REG_IR);\nif (finish_address_error()) continue;",
        )
        text = text.replace(run, modified)
        delay = extract_function(text, "m68k_set_irq_delay")
        text = text.replace(
            delay,
            delay.replace(
                "REG_IR = m68ki_read_imm_16();",
                "REG_IR = m68ki_read_imm_16(); if(address_error_pending) return;",
            ).replace(
                "dispatch(REG_IR);",
                "dispatch(REG_IR); if(address_error_pending) return;",
            ),
        )
        header = source("m68k/m68kcpu.h")
        header = header.replace(
            "longjmp(m68ki_cpu.aerr_trap, 1);",
            "capture_address_error(); return 0;",
        )
        header = re.sub(
            r"#define m68ki_set_address_error_trap\(\).*?(?=\n\s*#define m68ki_check_address_error)",
            "#define m68ki_set_address_error_trap()\n",
            header,
            flags=re.S,
        )
        header = re.sub(
            r"\*\(uint16\s*\*\)\(m68ki_cpu\.memory_map\[\(\(address\)>>16\)&0xff\]\.base \+ \(\(address\) & 0xffff\)\)",
            "native_read16(m68ki_cpu.memory_map[((address)>>16)&0xff].base, (address)&0xffff)",
            header,
        )
        header = (
            header.replace(
                "*(uint16 *)(temp->base + ((address) & 0xffff)) = value >> 16;",
                "native_write16(temp->base, address & 0xffff, value >> 16);",
            )
            .replace(
                "*(uint16 *)(temp->base + ((address + 2) & 0xffff)) = value;",
                "native_write16(temp->base, (address + 2) & 0xffff, value);",
            )
            .replace(
                "*(uint16 *)(temp->base + ((address) & 0xffff)) = value;",
                "native_write16(temp->base, address & 0xffff, value);",
            )
            .replace(
                "*(uint16 *)(temp->base + ((address) & 0xffff))",
                "native_read16(temp->base, address & 0xffff)",
            )
        )
        text = (
            '#include "m68kconf.h"\n#define m68ki_cpu m68k\n#define MUL 7\n'
            + source("m68k/m68ki_cycles.h")
            + header
            + source("m68k/m68kops.h").split("#ifndef BUILD_TABLES")[0]
            + opcode_dispatch()
            + text
        )
    elif name == "z80/z80.c":
        first = text.index("#define PROTOTYPES(")
        last = text.index("PROTOTYPES(Z80xycb,xycb);") + len(
            "PROTOTYPES(Z80xycb,xycb);",
        )
        text = text[:first] + text[last:]
        text = text.replace("(*Z80##prefix[op])()", "dispatch_##prefix(op)")
        text = text.replace(
            "while( Z80.cycles < cycles )",
            "while( Z80.cycles < cycles && !fault )",
        )
        text = text.replace("Z80.daisy = config;", "Z80.daisy = 0;")
        for prefix in ("op", "cb", "dd", "ed", "fd", "xycb"):
            target = prefix + "_final" if prefix in ("dd", "fd") else prefix
            text += f"\nvoid dispatch_{target}(unsigned opcode) {{ switch(opcode) {{\n"
            text += "\n".join(
                f"case {i}: {prefix}_{i:02x}(); break;"
                for i in range(256)
                if not (prefix in ("dd", "fd") and i in (0xDD, 0xFD))
            )
            text += "\n}}\n"
        text += """
void dispatch_index(unsigned opcode,unsigned iy) {
  unsigned prefixes=0;
  while(opcode==0xdd || opcode==0xfd) {
    if(++prefixes>32) {fault=4;return;}
    iy=opcode==0xfd;opcode=ROP();Z80.cycles+=cc[Z80_TABLE_xy][opcode];
    if(fault)return;
  }
  if(iy)dispatch_fd_final(opcode);else dispatch_dd_final(opcode);
}
void dispatch_dd(unsigned opcode) {dispatch_index(opcode,0);}
void dispatch_fd(unsigned opcode) {dispatch_index(opcode,1);}
"""
    elif name == "system.c":
        text = (
            '#include "shared.h"\n'
            + text[text.index("/* Global variables */") : text.index("int audio_init")]
        )
        original = source(name)
        text += "\n" + "\n".join(
            extract_function(original, func)
            for func in ("system_init", "system_reset", "system_frame_gen")
        )
        text = text.replace("static EQSTATE eq;", "")
    elif name == "sound/psg.c":
        text = re.sub(
            r"PSG_MAX_VOLUME \* ([0-9.]+)",
            r"(uint16)(PSG_MAX_VOLUME * \1)",
            text,
        )
    elif name == "sound/ym2612.c":
        text = text.replace("log(2)", "log(2.0)")
    elif name == "vdp_render.c":
        text = text.replace("(uint32)address", "(uintptr_t)address")
        original, helpers, tables = render_tables()
        for helper in helpers:
            text = text.replace(extract_function(original, helper), "")
        text = text.replace(
            extract_function(original, "render_init"),
            "void render_init(void) { palette_init(); }",
        )
        for table, declaration in tables.items():
            text, replacements = re.subn(
                rf"static uint(?:8|32) {table}\[[^;]+;",
                lambda _: declaration,
                text,
                count=1,
            )
            if replacements != 1:
                raise ValueError(f"Missing renderer lookup table: {table}")
        text = text.replace("uint8 *table", "const uint8 *table")
        text = text.replace("uint8 *src, *s, *lb;", "uint8 *src, *lb; const uint8 *s;")
    elif name == "state.c":
        text = text.replace(
            "load_param(&Z80, sizeof(Z80_Regs));",
            "LegacyZ80_Regs old_z80;\n"
            "load_param(&old_z80, sizeof(old_z80));\n"
            "memcpy(&Z80, &old_z80, offsetof(LegacyZ80_Regs, daisy));",
        )
    return text


def preprocess(text):
    includes = [SHADOW, CORE / "core", CORE / "libretro"]
    includes.extend(path for path in (CORE / "core").iterdir() if path.is_dir())
    includes.append(CORE / "core/cart_hw/svp")
    prefix = (
        "#include <stdio.h>\n#include <stdlib.h>\n#include <stdint.h>\n"
        "#include <stddef.h>\n#include <string.h>\n#include <math.h>\n"
        "#include <limits.h>\n#include <setjmp.h>\n"
        "#define INLINE inline\n#define LSB_FIRST 1\n"
        "#define USE_16BPP_RENDERING 1\n#define ALIGN_LONG 1\n#define MAXROMSIZE 10485760\n"
        'GENESIS_HEADER_START\n#include "shared.h"\nGENESIS_BODY_START\n'
    )
    command = ["cc", "-E", "-P", "-x", "c"] + ["-I" + str(p) for p in includes] + ["-"]
    result = subprocess.run(
        command,
        input=prefix + text,
        text=True,
        capture_output=True,
    )
    if result.returncode:
        raise RuntimeError(result.stderr)
    text = result.stdout.split("GENESIS_HEADER_START", 1)[1]
    header, body = text.split("GENESIS_BODY_START", 1)
    return header, body


def strip_arg_name(arg):
    arg = arg.strip()
    if arg == "void" or not arg:
        return ""
    match = re.search(r"(\w+)\s*(?:\[[^\]]*\])?$", arg)
    if match and match.group(1) not in {
        "void",
        "int",
        "char",
        "short",
        "long",
        "float",
        "double",
        "unsigned",
        "signed",
    }:
        candidate = arg[: match.start()].strip()
        if candidate:
            return candidate + ("*" if "[" in arg[match.start() :] else "")
    return arg


def callbacks(text):
    pattern = re.compile(
        r"(?P<ret>(?:(?:unsigned|signed|const)\s+)*(?:\w+)(?:\s*\*)?)\s*"
        r"\(\s*\*\s*(?:const\s+)?(?P<name>\w+)\s*(?P<array>\[[^\]]*\])?\s*\)"
        r"\s*\((?P<args>[^()]*)\)",
    )

    def replace(match):
        args = [strip_arg_name(arg) for arg in match["args"].split(",")]
        args = [arg for arg in args if arg]
        return (
            "Bound<"
            + ", ".join([match["ret"]] + args)
            + "> "
            + match["name"]
            + (match["array"] or "")
        )

    while pattern.search(text):
        text = pattern.sub(replace, text)
    return text


def global_name(item):
    item = item.rstrip(";").split("=", 1)[0].strip()
    if "}" in item:
        item = item.rsplit("}", 1)[1]
    match = re.search(r"(\w+)\s*(?:\[[^\]]*\]\s*)*$", item)
    return match.group(1) if match else None


def split_commas(text):
    depth = 0
    start = 0
    for i, char in enumerate(text):
        if char in "(<[":
            depth += 1
        elif char in ")>]":
            depth -= 1
        elif char == "," and depth == 0:
            yield text[start:i]
            start = i + 1
    yield text[start:]


def declarations(text):
    text = text.rstrip(";").strip()
    if "{" in text:
        end = text.rfind("}") + 1
        base, names = text[:end], text[end:]
    else:
        first = next(split_commas(text))
        name = global_name(first)
        if not name:
            raise ValueError("Unrecognized snapshot declaration: " + text)
        position = re.search(
            rf"\b{re.escape(name)}\b\s*(?:\[[^\]]*\]\s*)*$",
            first,
        ).start()
        base, names = text[:position], text[position:]
    for declaration in split_commas(names):
        name = global_name(declaration)
        if not name:
            raise ValueError("Unrecognized snapshot field: " + declaration)
        yield base.strip(), name, len(re.findall(r"\[[^\]]*\]", declaration))


def snapshot_helpers(types, members, constants, bindings):
    aliases = {}
    for declaration in types:
        if declaration.startswith("typedef "):
            for base, name, dimensions in declarations(
                declaration.removeprefix("typedef "),
            ):
                aliases[name] = (base, dimensions)
    names = []
    for member in members:
        for _, name, _ in declarations(re.sub(r"^alignas\(\d+\)\s*", "", member)):
            names.append(name)
    statements = []
    counter = 0

    def visit(base, path, dimensions=0, seen=()):
        nonlocal counter
        if base in aliases:
            if base in seen:
                raise ValueError("Recursive inline snapshot type: " + base)
            target, extra_dimensions = aliases[base]
            return visit(target, path, dimensions + extra_dimensions, (*seen, base))
        if dimensions:
            counter += 1
            element = f"element{counter}"
            nested = visit(base, element, dimensions - 1, seen)
            return [f"for(auto& {element}: {path}) {{", *nested, "}"] if nested else []
        if base.startswith("Bound<"):
            return [f"codec.bound({path});"]
        if base.startswith("enum "):
            return []
        if "*" in base and "{" not in base:
            return [f"codec.pointer({path});"]
        if "{" in base:
            body = base[base.index("{") + 1 : base.rfind("}")]
            result = []
            for declaration in chunks(body):
                for child, name, dims in declarations(declaration):
                    # The selected machine always uses the MD side of this union.
                    if (
                        base.startswith("union")
                        and "md_cart" in body
                        and name != "md_cart"
                    ):
                        continue
                    result.extend(visit(child, path + "." + name, dims, seen))
            return result
        if not re.fullmatch(
            r"(?:const\s+)?(?:unsigned|signed|int|long|short|char|float|double|UINT\d+|INT\d+|\s)+",
            base,
        ):
            raise ValueError("Snapshot type is not classified: " + base)
        return []

    for declaration in members:
        declaration = re.sub(r"^alignas\(\d+\)\s*", "", declaration)
        for base, name, dims in declarations(declaration):
            statements.extend(visit(base, "value." + name, dims))
    tables = [global_name(item.removeprefix("MACHINE_TABLE ")) for item in constants]
    return (
        "\nstruct SnapshotField { const char* name; size_t offset; size_t size; };\n"
        "static const SnapshotField snapshot_fields[] = {\n"
        + "\n".join(
            f'{{"{name}",offsetof(Machine,{name}),sizeof(((Machine*)0)->{name})}},'
            for name in names
        )
        + "\n};\n"
        "template<class Codec> MACHINE_HD void visit_snapshot_pointers(Machine& value,Codec& codec) {\n"
        + "\n".join(statements)
        + "\n}\n"
        "MACHINE_HD const void* snapshot_table(unsigned id,size_t& size) { switch(id) {\n"
        + "\n".join(
            f"case {i}:size=sizeof({name});return &{name};"
            for i, name in enumerate(tables)
        )
        + "\ndefault:size=0;return nullptr;}}\n"
        f"static constexpr unsigned snapshot_table_count={len(tables)};\n"
        "template<class Callback,class Method> MACHINE_HD unsigned callback_match(Callback,Method,unsigned) {return 0;}\n"
        "template<class Method> MACHINE_HD unsigned callback_match(Method a,Method b,unsigned id) {return a==b?id:0;}\n"
        "template<class Callback,class Method> MACHINE_HD bool callback_assign(Callback&,Method) {return false;}\n"
        "template<class Method> MACHINE_HD bool callback_assign(Method& a,Method b) {a=b;return true;}\n"
        "template<class R,class... A> MACHINE_HD unsigned encode_callback(Bound<R,A...>& value) {\n"
        "if(!value)return 0;unsigned id=0;\n"
        + "\n".join(
            f"id=callback_match(value.function,&Machine::{name},{i + 1});if(id)return id;"
            for i, name in enumerate(sorted(bindings))
        )
        + "\nreturn ~0U;}\n"
        "template<class R,class... A> MACHINE_HD bool decode_callback(Bound<R,A...>& value,unsigned id,Machine* owner) {\n"
        "value.owner=owner;switch(id) {case 0:value={};return true;\n"
        + "\n".join(
            f"case {i + 1}:return callback_assign(value.function,&Machine::{name});"
            for i, name in enumerate(sorted(bindings))
        )
        + "\ndefault:return false;}}\n"
    )


def reference_profiles():
    profiles = json.loads(
        (ROOT / "stable_retro/gpu/genesis_profiles.json").read_text(),
    )
    entries = []
    for profile in profiles.values():
        for state_hash in profile["states"].values():
            entries.append(
                "{"
                + ", ".join(
                    json.dumps(value)
                    for value in (
                        profile["rom_size"],
                        profile["rom_sha256"],
                        state_hash,
                        profile["peripherals"],
                    )
                )
                + "},",
            )
    return (
        "/* Generated from stable_retro/gpu/genesis_profiles.json. */\n"
        "static const ReferenceProfile reference_profiles[] = {\n"
        + "\n".join(entries)
        + "\n};\n"
    )


def generate():
    expected = json.loads((HERE / "machine_source_hashes.json").read_text())
    if source_hashes() != expected:
        raise ValueError(
            "Genesis sources differ from the pinned whole-machine baseline",
        )
    make_headers()
    (BUILD / "reference_profiles.h").write_text(reference_profiles())
    types = {}
    variables = {}
    functions = {}
    prototypes = {}
    externs = {}
    constants = []
    initializers = []
    selected = list(UNITS) + ["standard_cart.c"]
    for unit in selected:
        if unit == "standard_cart.c":
            cart = source("cart_hw/md_cart.c")
            text = '#include "shared.h"\n' + (HERE / "standard_cart.inc").read_text()
            text += "\n".join(
                extract_function(cart, f)
                for f in (
                    "md_cart_reset",
                    "md_cart_context_save",
                    "md_cart_context_load",
                    "mapper_sega_w",
                    "mapper_512k_w",
                    "mapper_64k_multi_w",
                    "default_time_w",
                )
            )
            for f in (
                "sram_read_byte",
                "sram_read_word",
                "sram_write_byte",
                "sram_write_word",
            ):
                text += "\n" + extract_function(source("cart_hw/sram.c"), f)
        else:
            text = prepare(unit)
        header, body = preprocess(text)
        body_chunks = list(chunks(body))
        static_names = {}
        slug = Path(unit).stem
        for item in body_chunks:
            if item.startswith("static "):
                match = FUNCTION.match(item)
                name = match["name"] if match else global_name(item)
                if name:
                    static_names[name] = slug + "_" + name
        renamed_chunks = []
        for item in body_chunks:
            preserved = ""
            if (
                re.match(r"^(?:static\s+)?(?:typedef|struct|union)\b", item)
                and "}" in item
            ):
                position = item.rfind("}") + 1
                preserved, item = item[:position], item[position:]
            for name, new_name in static_names.items():
                item = re.sub(
                    rf"(?<![\w.])(?<!->)\b{re.escape(name)}\b",
                    new_name,
                    item,
                )
            renamed_chunks.append(preserved + item)
        body = "\n".join(renamed_chunks)
        for item in chunks(header + body):
            aligned = "__attribute__" in item and "aligned" in item
            item = re.sub(r"__attribute__\s*\(\(aligned\s*\(\d+\)\)\)", "", item)
            item = callbacks(item).replace("((void *)0)", "nullptr")
            item = item.replace("(void *)0", "nullptr")
            if (
                re.match(r"^(typedef|enum)\b", item)
                or item == "struct blip_t;"
                or (item.startswith(("struct ", "union ")) and item.endswith("};"))
            ):
                types[item] = None
                continue
            match = FUNCTION.match(item)
            if match:
                name = match["name"]
                item = re.sub(r"^(?:(?:static|inline)\s+)+", "", item)
                functions[name] = item
                continue
            proto = re.match(
                r"^(?:extern\s+)?([\w *]+?[\s*])(\w+)\s*\((.*?)\);$",
                item,
                re.S,
            )
            if proto:
                prototypes[proto[2]] = (proto[1], proto[3])
                continue
            name = global_name(item)
            if not name:
                raise ValueError("Unknown declaration " + item[:200])
            if item.startswith("extern "):
                externs[name] = item.removeprefix("extern ")
                continue
            variables[name] = ("alignas(4) " if aligned else "") + re.sub(
                r"^static\s+",
                "",
                item,
            )
    used_code = "\n".join(functions.values()) + "\n".join(variables.values())
    for name, declaration in externs.items():
        if name not in variables and re.search(rf"\b{re.escape(name)}\b", used_code):
            variables[name] = declaration
    # Only host postprocessing is dropped; sound chips themselves remain intact.
    functions["audio_reset"] = "void audio_reset(void) {}"
    # The batch stages controller input before the frame; no cheats are enabled.
    functions["osd_input_update"] = "void osd_input_update(void) {}"
    functions["ROMCheatUpdate"] = "void ROMCheatUpdate(void) {}"
    for name in ("blip_add_delta", "blip_add_delta_fast", "blip_end_frame"):
        ret, args = prototypes[name]
        functions[name] = f"{ret} {name}({args}) {{}}"
    ret, args = prototypes["blip_samples_avail"]
    functions["blip_samples_avail"] = f"{ret} blip_samples_avail({args}) {{return 0;}}"
    unavailable = {}
    for name, (ret, args) in prototypes.items():
        if name not in functions:
            code = 100 + len(unavailable)
            unavailable[code] = name
            functions[name] = (
                f"{ret} {name}({args}) {{ fault = {code}; return"
                + (";" if ret.strip() == "void" else " {};")
                + " }"
            )
    legacy = next(item for item in types if item.endswith("Z80_Regs;"))
    legacy = legacy.replace("Z80_Regs;", "LegacyZ80_Regs;")
    legacy = re.sub(
        r"Bound<int, int>\s+irq_callback;",
        "std::uintptr_t irq_callback;",
        legacy,
    )
    types[legacy] = None
    functions["machine_random"] = (
        "int machine_random() { random_state = random_state * 1664525U + 1013904223U;"
        "return random_state & 0x7fffffff; }"
    )
    functions["machine_memcmp"] = (
        "int machine_memcmp(const void* a,const void* b,size_t n) {"
        "const unsigned char* x=(const unsigned char*)a;"
        "const unsigned char* y=(const unsigned char*)b;"
        "for(size_t i=0;i<n;++i) if(x[i]!=y[i]) return int(x[i])-int(y[i]);return 0;}"
    )
    functions["machine_strncpy"] = (
        "char* machine_strncpy(char* a,const char* b,size_t n) {"
        "size_t i=0;for(;i<n && b[i];++i)a[i]=b[i];for(;i<n;++i)a[i]=0;return a;}"
    )
    functions["capture_address_error"] = (
        "void capture_address_error() {"
        "memcpy(address_error_state, &m68k.poll, sizeof(address_error_state));"
        "address_error_pending = 1; ++address_error_count;}"
    )
    functions["native_read16"] = (
        "unsigned native_read16(const unsigned char* base,unsigned offset) {"
        "unsigned high=(base==work_ram && offset==65535)?boot_rom[0]:base[offset+1];"
        "return base[offset]|(high<<8);}"
    )
    functions["native_write16"] = (
        "void native_write16(unsigned char* base,unsigned offset,unsigned value) {"
        "base[offset]=value;"
        "if(base==work_ram && offset==65535)boot_rom[0]=value>>8;"
        "else base[offset+1]=value>>8;}"
    )
    functions["finish_address_error"] = (
        "int finish_address_error() {"
        "int handled=address_error_pending;"
        "while (address_error_pending) {"
        "memcpy(&m68k.poll,address_error_state,sizeof(address_error_state));"
        "address_error_pending=0; m68ki_exception_address_error();"
        "} if(handled)memset(address_error_state,0,sizeof(address_error_state));return handled;}"
    )
    for name in (
        "m68ki_read_8",
        "m68ki_read_16",
        "m68ki_read_32",
        "m68ki_read_imm_8",
        "m68ki_read_imm_16",
        "m68ki_read_imm_32",
        "m68ki_write_8",
        "m68ki_write_16",
        "m68ki_write_32",
    ):
        if name not in functions:
            continue
        code = functions[name]
        void = FUNCTION.match(code)["return"].strip() == "void"
        if void:
            code = code.replace(
                "capture_address_error(); return 0;",
                "capture_address_error(); return;",
            )
        code = code.replace(
            "{",
            "{ if(address_error_pending) return" + (";" if void else " 0;"),
            1,
        )
        functions[name] = code
    for name, code in list(functions.items()):
        code = re.sub(r"\brand\(", "machine_random(", code)
        code = re.sub(r"\bmemcmp\(", "machine_memcmp(", code)
        code = re.sub(r"\bstrncpy\(", "machine_strncpy(", code)
        functions[name] = code
    names = set(functions)
    bindings = set()

    def bind_references(text):
        token = re.compile(
            r"(?<![\w.])(?<!->)\b("
            + "|".join(sorted(names, key=len, reverse=True))
            + r")\b(?!\s*\()",
        )

        def replace(match):
            bindings.add(match[1])
            return "bind(&Machine::" + match[1] + ")"

        return token.sub(replace, text)

    members = [
        "unsigned fault;",
        "unsigned random_state;",
        "unsigned address_error_pending;",
        "unsigned address_error_count;",
        "unsigned char address_error_state[sizeof(m68ki_cpu_core)-offsetof(m68ki_cpu_core,poll)];",
        "unsigned char backup_ram[65536];",
    ]
    for name, declaration in variables.items():
        declaration = bind_references(declaration)
        if "=" in declaration:
            left, initializer = declaration.rstrip(";").split("=", 1)
            if declaration.startswith("const ") and "Bound<" not in declaration:
                constants.append("MACHINE_TABLE " + declaration.removeprefix("const "))
                continue
            left = re.sub(r"\bconst\s+", "", left)
            members.append(left + ";")
            if "[" in left:
                local = re.sub(rf"\b{re.escape(name)}\b", "values", left)
                initializers.append(
                    "{ "
                    + local
                    + "="
                    + initializer
                    + "; memcpy("
                    + name
                    + ", values, sizeof("
                    + name
                    + ")); }",
                )
            else:
                initializers.append(name + "=" + initializer + ";")
        else:
            members.append(declaration)
    result = (
        '#pragma once\n#include "../machine_support.h"\n'
        "#ifdef __CUDA_ARCH__\n#define MACHINE_TABLE static __device__ const\n"
        "#else\n#define MACHINE_TABLE static const\n#endif\n"
        "namespace genesis_machine {\n"
        + "\n".join(types)
        + "\n"
        + "\n".join(constants)
        + "\nstruct Machine {\n"
        "template<typename R, typename... A> MACHINE_HD Bound<R,A...> bind(R (Machine::*fn)(A...)) { return {this,fn}; }\n"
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
    result += snapshot_helpers(types, members, constants, bindings)
    result += "\n}\n#undef MACHINE_TABLE\n"
    schema = hashlib.sha256(result.encode()).hexdigest()
    result += f'\nstatic const char genesis_snapshot_schema[] = "{schema}";\n'
    notices = (CORE / "LICENSE.txt").read_text()
    for name in expected:
        text = (CORE / name).read_text().lstrip()
        preamble = []
        while text.startswith("/*"):
            end = text.index("*/") + 2
            preamble.append(text[:end])
            text = text[end:].lstrip()
        if preamble:
            notices += "\n\n" + name + "\n" + "\n".join(preamble)
    result = (
        "/* Modified explicit-context CUDA derivative of Genesis Plus GX.\n"
        f" * Upstream tree: {TREE}\n"
        " * Reproduce with generate_machine.py; original files remain unchanged.\n"
        " * Non-commercial license and notices: machine_license.h / LICENSE.txt.\n */\n"
        + result
    )
    (BUILD / "machine_generated.h").write_text(result)
    (BUILD / "machine_license.h").write_text(
        'static const char genesis_machine_license[] = R"MACHINELICENSE('
        + notices
        + ')MACHINELICENSE";\n',
    )
    (BUILD / "machine_inventory.json").write_text(
        json.dumps(
            {
                "units": selected,
                "functions": len(functions),
                "variables": len(variables),
                "unavailable": unavailable,
            },
            indent=2,
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record-source-hashes", action="store_true")
    args = parser.parse_args()
    if args.record_source_hashes:
        (HERE / "machine_source_hashes.json").write_text(
            json.dumps(source_hashes(), indent=2, sort_keys=True) + "\n",
        )
    else:
        generate()
