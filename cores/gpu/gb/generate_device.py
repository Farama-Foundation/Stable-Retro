"""Lower the frame entry point of a pinned wasm2c module to CUDA C++.

The guest's virtual calls and PPU state transitions keep their original table
indices. Only frame-time callbacks are emitted. Host-only callbacks fault.
"""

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


def generate(source, destination):
    code = source.read_text()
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
    callbacks = {
        index: (ft, name)
        for index, (ft, name) in enumerate(table, 1)
        if frame_callback(name)
    }
    reachable = set()
    pending = ["frame", *(name for _, name in callbacks.values())]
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
        inline = "__noinline__ " if len(body) > 1400 else ""
        signatures[name] = f"__device__ {inline}{ret} w2c_gb_{name}({params})"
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
        if name == "gambatte0x3A0x3APSG0x3A0x3AfillBuffer0x280x29":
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
        output.append(
            f"__device__ __noinline__ {ret} indirect{ft}(w2c_gb* instance, u32 index{params}) {{\nswitch (index) {{",
        )
        for index, (entry_type, name) in callbacks.items():
            if entry_type == ft:
                output.append(f"case {index}: return w2c_gb_{name}(instance{args});")
        fallback = "return;" if ret == "void" else "return 0;"
        output.append("default: instance->fail(2); " + fallback + "\n}\n}")
    destination.write_text("\n".join(output + bodies))


if __name__ == "__main__":
    import sys

    generate(Path(sys.argv[1]), Path(sys.argv[2]))
