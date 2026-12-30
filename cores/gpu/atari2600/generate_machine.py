"""Generate a pointer-free Stella machine from the pinned CPU interpreter and TIA."""

import argparse
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CORE = ROOT / "cores/atari2600/stella/src/emucore"


def clean(source):
    return re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)


def body(source, signature):
    match = re.search(signature + r"\s*\{", source, re.M)
    if not match:
        raise ValueError(signature)
    start = match.end()
    depth = 1
    for i in range(start, len(source)):
        depth += (source[i] == "{") - (source[i] == "}")
        if not depth:
            return source[start:i]
    raise ValueError("Unclosed " + signature)


def method(source, cls, name):
    return body(source, rf"\b{cls}::{name}\([^)]*\)(?: const)?")


def generate(output):
    hashes = json.loads((HERE / "source_hashes.json").read_text())
    sources = {}
    for name, expected in hashes.items():
        data = (CORE / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Stella source changed: {name}")
        sources[name] = clean(data.decode())

    def source(name):
        return sources[name]

    output.mkdir(parents=True, exist_ok=True)
    header = (
        "// Generated from vendored Stella. Copyright (c) 1995-2014 Bradford W. Mott,\n"
        "// Stephen Anthony and the Stella Team. See cores/atari2600/stella/license.txt.\n"
    )

    def emit(name, content):
        (output / name).write_text(header + content)

    profiles = json.loads(
        (ROOT / "stable_retro/gpu/atari2600_profiles.json").read_text(),
    )
    cartridges = []
    for profile in profiles.values():
        size = profile["rom_size"]
        tag = {2048: "Cartridge2K", 4096: "Cartridge4K"}[size]
        controller = profile["controller"]
        if controller not in ("Joystick", "Paddles"):
            raise ValueError(f"Unknown Stella controller {controller!r}")
        cartridges.append(
            f'    {{"{profile["rom_sha1"]}", "{profile["states"]["Start"]}", '
            f'"{tag}", {size}, Controller::{controller}}},',
        )
    schema_inputs = [
        HERE / name
        for name in (
            "source_hashes.json",
            "generate_machine.py",
            "machine.h",
            "legacy_state.h",
        )
    ]
    schema = hashlib.sha256(
        b"".join(path.read_bytes() for path in schema_inputs),
    ).hexdigest()
    emit(
        "profile.inc",
        "constexpr Cartridge cartridges[] = {\n"
        + "\n".join(cartridges)
        + "\n};\n"
        + f'constexpr char snapshotSchema[] = "{schema}";\n'
        + 'constexpr char license[] = R"STELLALICENSE('
        + "Stella. Copyright (c) 1995–2014 Bradford W. Mott, Stephen Anthony and the Stella Team.\n\n"
        + (CORE.parents[1] / "license.txt").read_text()
        + ')STELLALICENSE";\n',
    )

    tia, cpu, riot = (source(n + ".cxx") for n in ("TIA", "M6502", "M6532"))
    tables = source("TIATables.cxx")
    enums = (
        source("TIATables.hxx").split("enum TIABit", 1)[1].split("class TIATables")[0]
    )
    emit("tia_enums.inc", "enum TIABit" + enums)
    # Keep serializable scalar/array declarations from the three devices.
    # Host pointers become indices into each console's buffers or shared tables.
    fields = []
    for text, start, end in (
        (source("M6502.hxx"), "uInt8 A;", "#ifdef DEBUGGER_SUPPORT"),
        (source("M6532.hxx"), "uInt8 myRAM", "private:"),
        (source("TIA.hxx"), "uInt32 myFramePointerOffset", "private:"),
    ):
        text = start + text.split(start, 1)[1].split(end, 1)[0]
        for decl in re.findall(
            r"(?:^|\n)\s*((?:u?Int(?:8|16|32)|bool|float|int)\s+\w+[^;{}()]*;)",
            text,
        ):
            if not any(
                x in decl
                for x in (
                    "ourInstructionCycleTable",
                    "myInstructionSystemCycleTable",
                    "myPriorityEncoder",
                )
            ):
                fields.append(decl.strip())
    emit("state_fields.inc", "\n".join(fields))
    bool_fields = [
        name.strip()
        for decl in fields
        if decl.startswith("bool ")
        for name in decl[5:-1].split(",")
    ]
    emit(
        "validate_bools.inc",
        "\n".join(f"if (!validBool(s.{name})) return false;" for name in bool_fields),
    )
    # Build immutable TIA decoding tables and the NTSC palette once per batch.
    table_fields = re.findall(
        r"^(u?Int(?:8|16|32)) TIATables::(\w+\[.*?\]);",
        tables,
        re.M,
    )
    table_decls = [f"{kind} {decl};" for kind, decl in table_fields]
    for kind, decl, initial in re.findall(
        r"^const (bool|Int16) TIATables::(\w+\[.*?\]) = (\{.*?\});",
        tables,
        re.M | re.S,
    ):
        table_decls.append(f"{kind} {decl} = {initial};")
    palette = re.search(
        r"Console::ourNTSCPalette\[256\] = (\{.*?\});",
        source("Console.cxx"),
        re.S,
    )
    table_decls.extend(
        [f"uInt32 palette[256] = {palette[1]};", "uInt8 priority[2][256];"],
    )
    for name in re.findall(r"^void TIATables::(\w+)\(", tables, re.M):
        table_decls.append(
            f"void {name}() {{" + method(tables, "TIATables", name) + "}",
        )
    priority = (
        method(tia, "TIA", "toggleFixedColors")
        .split("for(uInt16 x", 1)[1]
        .split("return on;")[0]
    )
    table_decls.append(
        "void buildPriority() { constexpr bool on = false; for(uInt16 x"
        + priority.replace("myPriorityEncoder", "priority")
        + "}",
    )
    emit("tables.inc", "\n".join(table_decls))

    field_names = set()
    for decl in fields:
        for field in decl.split(maxsplit=1)[1].rstrip(";").split(","):
            field_names.add(field.strip().split("[")[0])
    field_pattern = re.compile(
        r"\b(" + "|".join(map(re.escape, sorted(field_names))) + r")\b",
    )

    def bind_fields(text):
        return field_pattern.sub(r"s.\1", text)

    def adapt(text):
        for before, after in {
            "myClockWhenFrameStarted = -1 * clocks;": "myClockWhenFrameStarted = -Int32(clocks);",
            "mySystem->cycles()": "s.cycles",
            "mySystem->resetCycles()": "resetCycles()",
            "mySystem->incrementCycles(": "incrementCycles(",
            "mySystem->m6502().stop()": "stop()",
            "mySystem->m6502().lastAccessWasRead()": "myLastAccessWasRead",
            "myConsole.switches().read()": "s.switches",
            "mySystem->getDataBusState(0xFF)": "s.bus",
            "mySystem->getDataBusState()": "s.bus",
            "mySystem->m6502().execute(25000)": "executeFrame()",
            "myConsole.setFramerate(myFramerate)": "(void)0",
            "mySound.adjustCycleCounter(-1 * cycles)": "s.soundCycle -= cycles",
            "mySound.set(addr, value, s.cycles)": "s.soundCycle = s.cycles",
            "myPriorityEncoder": "t.priority",
            "myColorPtr": "myColor",
            "Controller::minimumResistance": "0",
            "Controller::maximumResistance": "0x7fffffff",
            "TIATables::": "t.",
            "static uInt32 d[4]": "const uInt32 d[4]",
            "static const uInt8 shift[]": "const uInt8 shift[]",
        }.items():
            text = text.replace(before, after)
        for port, i in (("Left", 0), ("Right", 1)):
            prefix = f"myConsole.controller(Controller::{port}).read"
            for pin, j in (("Nine", 0), ("Five", 1)):
                text = text.replace(
                    f"{prefix}(Controller::{pin})",
                    f"s.resistance[{i}][{j}]",
                )
            text = text.replace(f"{prefix}(Controller::Six)", f"s.fireHigh[{i}]")
            text = text.replace(f"{prefix}()", f"s.pins[{i}]")
        text = text.replace(
            "myPFMask = t.PFMask[myCTRLPF & 0x01]",
            "s.reflect = myCTRLPF & 1",
        )
        text = text.replace("myPFMask[hpos]", "t.PFMask[s.reflect][hpos]")
        text = re.sub(
            r"uInt8\* tmp = myCurrentFrameBuffer;\s*myCurrentFrameBuffer = myPreviousFrameBuffer;\s*myPreviousFrameBuffer = tmp;",
            "s.front ^= 1;",
            text,
        )
        text = text.replace("myFramePointer = myCurrentFrameBuffer;", "")
        text = text.replace(
            "uInt8* oldFramePointer = myFramePointer;",
            "uInt8* myFramePointer = s.pixels[s.front] + myFramePointerClocks;\n    uInt8* oldFramePointer = myFramePointer;",
        )
        text = text.replace("myCurrentFrameBuffer", "s.pixels[s.front]").replace(
            "myPreviousFrameBuffer",
            "s.pixels[s.front ^ 1]",
        )
        text = text.replace(
            "myP0Mask = &",
            "const uInt8 *myM0Mask, *myM1Mask;\n        const uInt8 *myP0Mask = &",
        )
        for name in ("myP1Mask", "myBLMask"):
            text = text.replace(f"{name} = &", f"const uInt8 *{name} = &")
        if "uInt8* oldFramePointer" in text:
            text = (
                text.replace(
                    "memset(myFramePointer, 0, clocksToUpdate);",
                    "if (raster) memset(myFramePointer, 0, clocksToUpdate);",
                )
                .replace(
                    "else\n      {\n        \n        const uInt8 *myM0Mask",
                    "else if (raster ||\n"
                    "               (t.CollisionMask[myEnabledObjects & myDisabledObjects & 63] & ~myCollision))\n"
                    "      {\n        const uInt8 *myM0Mask",
                )
                .replace(
                    "*myFramePointer = myColor[",
                    "if (raster) *myFramePointer = myColor[",
                )
                .replace(
                    "memset(oldFramePointer, myColor[HBLANKColor], blanks);",
                    "if (raster) memset(oldFramePointer, myColor[HBLANKColor], blanks);",
                )
            )
        return bind_fields(text)

    methods = []

    def add(sig, text):
        methods.append("ATARI_FN " + sig + " {" + adapt(text) + "\n}")

    for name in (
        "update",
        "startFrame",
        "endFrame",
        "updateFrame",
        "waitHorizontalSync",
        "waitHorizontalRSync",
        "dumpedInputPort",
        "peek",
        "poke",
        "pokeHMP0",
        "pokeHMP1",
        "pokeHMM0",
        "pokeHMM1",
        "pokeHMBL",
        "applyActiveHMOVEMotion",
        "applyPreviousHMOVEMotion",
        "systemCyclesReset",
    ):
        sig = re.search(r"^(?:inline )?(\w+) TIA::" + name + r"(\([^)]*\))", tia, re.M)
        public = {
            "peek": "tiaPeek",
            "poke": "tiaPoke",
            "systemCyclesReset": "tiaCyclesReset",
        }.get(name, name)
        add(sig[1] + " " + public + sig[2], method(tia, "TIA", name))
    for name, target in (
        ("peek", "riotPeek"),
        ("poke", "riotPoke"),
        ("setTimerRegister", "setTimerRegister"),
    ):
        sig = re.search(r"^(\w+) M6532::" + name + r"(\([^)]*\))", riot, re.M)
        text = re.sub(r"setPinState\((true|false)\);", "", method(riot, "M6532", name))
        add(sig[1] + " " + target + sig[2], text)
    for args in (r"\(\) const", r"\(uInt8 ps\)"):
        add(
            "uInt8 PS() const" if "const" in args else "void PS(uInt8 ps)",
            body(source("M6502.hxx"), r"\bPS" + args),
        )
    instructions = source("M6502.ins")
    emit("opcodes.inc", bind_fields(instructions))
    emit("execution.inc", "\n".join(methods))
    # Preserve read order and types from the original Stella serializers.
    loads = []
    for cls, text in (("M6502", cpu), ("M6532", riot), ("TIA", tia)):
        statements = re.findall(
            r"^\s*(\w+\s*=\s*(?:\(\w+\)\s*)?in\.get\w+\(\);|in\.getByteArray\(\w+, \d+\);)",
            method(text, cls, "load"),
            re.M,
        )
        loads.append(f'in.tag("{cls}");\n' + bind_fields("\n".join(statements)))
    emit("legacy_fields.inc", "\n".join(loads))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    generate(parser.parse_args().output)
