"""Build the optional FCEUmm host reference or CUDA batch module."""

import argparse
import os
import subprocess
import sysconfig
from pathlib import Path

from generate_machine import BUILD, HERE, ROOT, generate


def build(host_only=False, nvcc=None, architecture="89", output_dir=None):
    generate()
    if not architecture.isdecimal():
        raise ValueError("CUDA architecture must be numeric")
    destination = (
        Path(output_dir)
        if output_dir
        else BUILD if host_only else ROOT / "stable_retro"
    ).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    name = "_nes_fceumm_host" if host_only else "_nes_cuda"
    target = destination / (name + sysconfig.get_config_var("EXT_SUFFIX"))
    artifact = target.with_name(f".{target.name}.{os.getpid()}.new")
    command = [
        "c++" if host_only else str(nvcc),
        "-std=c++14",
        "-O2",
        "-shared",
        *(
            ["-fPIC"]
            if host_only
            else [
                f"-arch=sm_{architecture}",
                "-Xcompiler=-fPIC",
                "-Xptxas=-O1",
                "-diag-error=20011,20014",
            ]
        ),
        "-I" + str(ROOT / "src"),
        "-I" + str(ROOT / "third-party/pybind11/include"),
        "-I" + sysconfig.get_path("include"),
        str(HERE / ("host.cpp" if host_only else "machine.cu")),
        "-o",
        str(artifact),
    ]
    environment = os.environ.copy()
    environment["TMPDIR"] = str(BUILD)
    try:
        subprocess.run(command, check=True, cwd=ROOT, env=environment)
        os.replace(artifact, target)
    finally:
        artifact.unlink(missing_ok=True)
    print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host-only", action="store_true")
    parser.add_argument("--nvcc", default=os.environ.get("CUDACXX", "nvcc"))
    parser.add_argument("--arch", default="89")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    build(args.host_only, args.nvcc, args.arch, args.output_dir)
