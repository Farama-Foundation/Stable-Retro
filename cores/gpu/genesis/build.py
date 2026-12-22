"""Build the optional Genesis CUDA machine and independent CPU diagnostics."""

import argparse
import os
import shlex
import shutil
import subprocess
import sysconfig
from pathlib import Path

from generate import CORE, ROOT, generate


def build_reference(directory, environment):
    target = directory / "build/cpu_reference.so"
    artifact = directory / "build/cpu_reference.new.so"
    includes = [
        CORE / "core",
        CORE / "libretro",
        CORE / "libretro/libretro-common/include",
    ] + [path for path in (CORE / "core").iterdir() if path.is_dir()]
    includes.append(CORE / "core/cart_hw/svp")
    command = [
        "cc",
        "-std=gnu11",
        "-O3",
        "-fPIC",
        "-fcommon",
        "-DLSB_FIRST",
        "-shared",
        *["-I" + str(path) for path in includes],
        str(directory / "cpu_reference.c"),
        str(CORE / "core/m68k/m68kcpu.c"),
        str(CORE / "core/z80/z80.c"),
        "-o",
        str(artifact),
    ]
    subprocess.run(command, check=True, cwd=ROOT, env=environment)
    os.replace(artifact, target)


def build(nvcc, architecture, cpu_only=False, output_dir=None):
    if not architecture.isdecimal():
        raise ValueError("architecture must be a numeric CUDA SM, for example 89")
    directory = Path(__file__).resolve().parent
    output = directory / "build"
    destination = (
        ROOT / "stable_retro"
        if output_dir is None
        else Path(output_dir).expanduser().resolve()
    )
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / ("_genesis_cuda" + sysconfig.get_config_var("EXT_SUFFIX"))
    # Stage beside the destination so publication stays atomic across filesystems.
    artifact = target.with_name(f".{target.name}.{os.getpid()}.new")
    generate(output)
    if not cpu_only:
        from generate_machine import generate as generate_machine

        generate_machine()
    environment = os.environ.copy()
    # nvcc's intermediate files must stay inside this checkout.
    environment["TMPDIR"] = str(output)
    build_reference(directory, environment)
    command = [
        str(nvcc),
        "-std=c++14",
        "-O3",
        "-Xptxas=-O1",
        f"-arch=sm_{architecture}",
        "--shared",
        "--compiler-options=-fPIC",
        "-I" + str(ROOT / "src"),
        "-I" + str(ROOT / "third-party" / "pybind11" / "include"),
        "-I" + sysconfig.get_path("include"),
        "--resource-usage",
        str(directory / "probe.cu"),
        *(
            []
            if cpu_only
            else ["-DGENESIS_WHOLE_MACHINE", str(directory / "machine.cu")]
        ),
        "-o",
        str(artifact),
    ]
    print(shlex.join(command), flush=True)
    try:
        subprocess.run(command, check=True, cwd=ROOT, env=environment)
        os.replace(artifact, target)
    finally:
        artifact.unlink(missing_ok=True)
    print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--nvcc",
        default=os.environ.get("CUDACXX", shutil.which("nvcc")),
    )
    parser.add_argument("--arch", default="89")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "stable_retro",
        help="Publish the extension in this package directory (default: %(default)s)",
    )
    parser.add_argument(
        "--cpu-only",
        action="store_true",
        help="Build only instruction diagnostics",
    )
    args = parser.parse_args()
    if not args.nvcc:
        parser.error("Pass --nvcc or set CUDACXX to an installed CUDA compiler")
    build(Path(args.nvcc).resolve(), args.arch, args.cpu_only, args.output_dir)
