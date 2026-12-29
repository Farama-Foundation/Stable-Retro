"""Compile the vendored DMG core to a relocatable machine and a CUDA frame routine."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

from generate_device import generate, host_initializers

PORT = Path(__file__).resolve().parent
GB = PORT.parents[1] / "gb"
CORE = GB / "libgambatte"
EXPORTS = "frame loadLegacy loadCartridge legacySize video ramBlock batterySize resetConsole malloc free".split()


def sources():
    names = re.findall(
        r"\$\(CORE_DIR\)/([\w/-]+\.cpp)",
        (GB / "Makefile.common").read_text(),
    )
    return [CORE / "src" / name for name in names if not name.startswith("..")]


def source_digest():
    headers = []
    for directory in [GB / "common", CORE / "src", CORE / "include"]:
        headers.extend(directory.rglob("*.h"))
    digest = hashlib.sha256()
    for path in sorted(
        [
            *headers,
            *sources(),
            CORE / "libretro/libretro.h",
            GB / "Makefile.common",
            GB / "COPYING",
        ],
    ):
        digest.update(
            path.relative_to(GB).as_posix().encode()
            + b"\0"
            + hashlib.sha256(path.read_bytes()).digest(),
        )
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("sdk", type=Path)
    parser.add_argument("wasm2c", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    sdk = args.sdk.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if (
        source_digest()
        != "9543b8b68cb39de4e24f16f8ab5a4abacff3a02e13e6dec8dd9cf9ccf19fdba6"
    ):
        raise ValueError(
            "Gambatte source changed. Review and qualify the adapter before updating the pin.",
        )
    if (sdk / "VERSION").read_text().splitlines()[0] != "25.0":
        raise ValueError("Use WASI SDK 25.0 for the Gambatte build")
    if (
        subprocess.check_output([args.wasm2c, "--version"], text=True).strip()
        != "1.0.34"
    ):
        raise ValueError("Use WABT wasm2c 1.0.34 for the Gambatte build")
    wasm = output / "gb.wasm"
    subprocess.run(
        [
            sdk / "bin/clang++",
            f"--sysroot={sdk / 'share/wasi-sysroot'}",
            "-mexec-model=reactor",
            "-std=c++14",
            "-O2",
            "-fno-exceptions",
            "-fno-rtti",
            "-fwrapv",
            "-ffunction-sections",
            "-fdata-sections",
            "-D__LIBRETRO__",
            "-DHAVE_STDINT_H",
            "-DHAVE_INTTYPES_H",
            "-DVIDEO_RGB565",
            "-DNDEBUG",
            "-mno-bulk-memory",
            "-Wno-c++11-narrowing",
            "-Wno-deprecated-declarations",
            "-Wl,--initial-memory=1048576,--max-memory=1048576,-z,stack-size=65536",
            *[
                f"-I{p}"
                for p in (
                    CORE / "src",
                    CORE / "include",
                    GB / "common",
                    CORE / "libretro",
                )
            ],
            *[f"-Wl,--export={name}" for name in EXPORTS],
            *sources(),
            PORT / "frontend.cpp",
            "-o",
            wasm,
        ],
        check=True,
    )
    translated = output / "core.c"
    subprocess.run([args.wasm2c, "-n", "gb", wasm, "-o", translated], check=True)
    code = translated.read_text()
    generate(code, output / "frame.inc")
    generate(code, output / "host.inc", host_exports=EXPORTS)
    (output / "host_initial.inc").write_text(host_initializers(code))
    stack = int(
        re.search(
            r"instance->w2c_0x5F_stack_pointer = (\d+)u;",
            code,
        )[1],
    )
    # Omit the debug names from the embedded module after generating CUDA.
    subprocess.run([sdk / "bin/llvm-strip", "--strip-debug", wasm], check=True)
    raw = wasm.read_bytes()
    rows = [",".join(str(v) for v in raw[i : i + 32]) for i in range(0, len(raw), 32)]
    (output / "module.inc").write_text(
        f"constexpr unsigned initialStack = {stack};\n"
        + 'constexpr char moduleSha[] = "'
        + hashlib.sha256(raw).hexdigest()
        + '";\n'
        + "constexpr char machineLicense[] = "
        + json.dumps((GB / "COPYING").read_text())
        + ";\n"
        + "constexpr unsigned char moduleBytes[] = {\n"
        + ",\n".join(rows)
        + "\n};\n",
    )


if __name__ == "__main__":
    main()
