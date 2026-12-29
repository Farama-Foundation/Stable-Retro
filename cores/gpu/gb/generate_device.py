"""Lower the pinned Gambatte wasm32 routines for CPU setup and CUDA gameplay."""

import hashlib
import re
from pathlib import Path


def frame_callback(name):
    name = re.sub(r"0x([0-9A-F]{2})", lambda m: chr(int(m[1], 16)), name)
    return any(
        marker in name
        for marker in (
            "MinKeeper<",
            "gambatte::PPUPriv",
            "Mbc0::romWrite(",
            "Mbc1::romWrite(",
            "::event()",
            "::resetCounters(",
            "::operator()(",
        )
    )


def host_initializers(code):
    """Keep the module's initial globals and data segments in their wasm32 layout."""
    bodies = dict(
        re.findall(
            r"^static void init_(globals|memories)\(w2c_gb\* instance\) \{\n(.*?)^\}",
            code,
            re.M | re.S,
        ),
    )
    globals_ = re.findall(r"^  instance->(\w+) = (\d+u);$", bodies["globals"], re.M)
    if len(globals_) != len(bodies["globals"].splitlines()):
        raise ValueError("Unexpected Gambatte global initializers")
    output = [
        "struct HostGlobals {",
        *(f"u32 {name} = {value};" for name, value in globals_),
        "};",
    ]

    allocation, *loads = bodies["memories"].strip().splitlines()
    if allocation != "wasm_rt_allocate_memory(&instance->w2c_memory, 16, 16, 0);":
        raise ValueError("Gambatte host and CUDA require a fixed 1 MiB arena")
    segments = {
        match[1]: match[0]
        for match in re.finditer(
            r"^static const u8 (data_segment_\w+)\[\] = \{.*?^\};",
            code,
            re.M | re.S,
        )
    }
    output.extend(segments.values())
    output.append("void initializeData(Memory& memory) {")
    for load in loads:
        match = re.fullmatch(
            r"  LOAD_DATA\(instance->w2c_memory, (\d+u), (\w+), (\d+)\);",
            load,
        )
        if not match or match[2] not in segments:
            raise ValueError(f"Unexpected Gambatte data initializer: {load}")
        offset, name, size = match.groups()
        output.extend(
            [
                f'static_assert(sizeof({name}) == {size}, "Gambatte data segment size");',
                f"memcpy(memory.checked({offset}, {size}), {name}, {size});",
            ],
        )
    return "\n".join([*output, "}"])


def generate(code, destination, *, host_exports=()):
    functions = {
        name: (ret, params, body)
        for ret, name, params, body in re.findall(
            r"^(void|u32|u64|f64) w2c_gb_(\w+)\((w2c_gb\* instance[^)]*)\) \{\n(.*?)^\}",
            code,
            re.M | re.S,
        )
    }
    table = re.findall(
        r"\{RefFunc, w2c_gb_t(\d+), \(wasm_rt_function_ptr_t\)w2c_gb_(\w+),",
        code,
    )
    if f", {len(table)}, 1u, 0, {len(table)}, instance);" not in code:
        raise ValueError("Unexpected Gambatte indirect-call table layout")
    host = bool(host_exports)
    qualifier = "" if host else "__device__ "
    callbacks = {
        index: (ft, name)
        for index, (ft, name) in enumerate(table, 1)
        if host or frame_callback(name)
    }
    reachable = set()
    exports = [*host_exports, "0x5Finitialize"] if host else ["frame"]
    pending = [*exports, *(name for _, name in callbacks.values())]
    while pending:
        name = pending.pop()
        if name in reachable:
            continue
        reachable.add(name)
        pending.extend(re.findall(r"\bw2c_gb_(\w+)\(instance", functions[name][2]))
    output = []
    signatures = {}
    for name in sorted(reachable):
        ret, params, body = functions[name]
        inline = "__noinline__ " if not host and len(body) > 1400 else ""
        signatures[name] = f"{qualifier}{inline}{ret} w2c_gb_{name}({params})"
        output.append(signatures[name] + ";")
    indirect = {}
    bodies = []
    for name in sorted(reachable):
        _, _, body = functions[name]

        def dispatch(match):
            ret, arg_types, ft, index, args = match.groups()
            arg_types = arg_types.removeprefix(", ").split(", ") if arg_types else []
            indirect[ft] = (ret, arg_types)
            return f"indirect{ft}(instance, {index}{args})"

        body = re.sub(
            r"CALL_INDIRECT\(instance->w2c_T0, (\w+) \(\*\)\(void\*([^)]*)\), w2c_gb_t(\d+), (\w+), instance->w2c_T0.data\[\4\].module_instance([^)]*)\)",
            dispatch,
            body,
        )
        if "CALL_INDIRECT" in body:
            raise ValueError(f"Unexpected indirect call in {name}")
        if not host and name == "gambatte0x3A0x3APSG0x3A0x3AfillBuffer0x280x29":
            # The optional reduction uses the offsets in this pinned wasm32
            # lowering of PSG::fillBuffer. Reject a layout or body change.
            if (
                hashlib.sha256(body.encode()).hexdigest()
                != "bd9e12db8018a9d6961d3fa1724809b9e1638d5be0e62e6a8544976a0bb94702"
            ):
                raise ValueError("Unexpected Gambatte PSG::fillBuffer lowering")
            body = (
                "  if (!instance->mix_audio)\n"
                "    return discard_audio_output(instance, var_p0);\n" + body
            )
        bodies.append(signatures[name] + " {\n" + body + "}\n")
    for ft, (ret, types) in sorted(indirect.items()):
        params = "".join(f", {kind} a{i}" for i, kind in enumerate(types))
        args = "".join(f", a{i}" for i in range(len(types)))
        prefix = "" if host else "__device__ __noinline__ "
        output.append(
            f"{prefix}{ret} indirect{ft}(w2c_gb* instance, u32 index{params}) {{\nswitch (index) {{",
        )
        for index, (entry_type, name) in callbacks.items():
            if entry_type == ft:
                output.append(f"case {index}: return w2c_gb_{name}(instance{args});")
        fallback = "return;" if ret == "void" else "return 0;"
        output.append("default: instance->fail(2); " + fallback + "\n}\n}")
    destination.write_text("\n".join(output + bodies))


if __name__ == "__main__":
    import sys

    generate(Path(sys.argv[1]).read_text(), Path(sys.argv[2]))
