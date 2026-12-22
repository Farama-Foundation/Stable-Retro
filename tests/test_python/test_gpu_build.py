import os
import shutil
import subprocess
import sys
import sysconfig
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace

import pytest

from cores.gpu.common.codegen import snapshot_helpers

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(sys.platform != "linux", reason="CUDA extensions target Linux")
def test_gpu_off_removes_staged_extensions_for_current_python(tmp_path):
    package = tmp_path / "stable_retro"
    package.mkdir()
    abi = sysconfig.get_config_var("SOABI")
    suffix = sysconfig.get_config_var("EXT_SUFFIX")
    disabled = [
        package / (module + ending)
        for module in ("_gb_cuda", "_nes_cuda", "_genesis_cuda", "_gpu_cuda")
        for ending in (".so", suffix)
    ]
    keep = [package / "_gpu_cuda.other-abi.so", package / ("_retro" + suffix)]
    for path in disabled + keep:
        path.touch()
    subprocess.run(
        [
            "cmake",
            "-DCMAKE_SYSTEM_NAME=Linux",
            "-DBUILD_GPU_GB=OFF",
            "-DBUILD_GPU_NES=OFF",
            "-DBUILD_GPU_GENESIS=OFF",
            "-DBUILD_GPU_GENESIS_PROBE=OFF",
            f"-DPYLIB_DIRECTORY={tmp_path}",
            "-DPYEXT_SUFFIX=.so",
            f"-DPython_SOABI={abi}",
            "-P",
            str(ROOT / "src/gpu/CMakeLists.txt"),
        ],
        check=True,
    )
    assert set(package.iterdir()) == set(keep)


@pytest.mark.parametrize("platform", ["nes", "genesis"])
@pytest.mark.parametrize("entry_point", ["generate_machine.py", "build.py"])
def test_gpu_tools_import_without_the_other_platform(tmp_path, platform, entry_point):
    root = tmp_path / "isolated checkout"
    port = root / "cores/gpu" / platform
    port.mkdir(parents=True)
    names = ["generate_machine.py", "build.py"]
    if platform == "genesis":
        names.append("generate.py")
    for name in names:
        shutil.copyfile(ROOT / "cores/gpu" / platform / name, port / name)
    common = root / "cores/gpu/common"
    common.mkdir(parents=True)
    shutil.copyfile(ROOT / "cores/gpu/common/codegen.py", common / "codegen.py")
    result = subprocess.run(
        [sys.executable, "-B", str(port / entry_point), "--help"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": ""},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout


@pytest.mark.parametrize("selected", [None, "md_cart", "other"])
def test_snapshot_union_selection_is_supplied_by_the_platform(selected):
    generated = snapshot_helpers(
        ["typedef union { unsigned char *md_cart; unsigned char *other; } External;"],
        ["External ext;"],
        [],
        [],
        union_members=None if selected is None else {"value.ext": selected},
    )
    for name in ("md_cart", "other"):
        assert (f"codec.pointer(value.ext.{name});" in generated) == (
            selected is None or selected == name
        )


def test_nes_build_relative_output_is_resolved_from_callers_directory(
    tmp_path,
    monkeypatch,
):
    root = tmp_path / "checkout"
    caller = tmp_path / "caller"
    root.mkdir()
    caller.mkdir()
    monkeypatch.setitem(
        sys.modules,
        "generate_machine",
        SimpleNamespace(
            BUILD=root / "generated",
            HERE=root / "cores/gpu/nes",
            ROOT=root,
            generate=lambda: None,
        ),
    )
    source = ROOT / "cores/gpu/nes/build.py"
    spec = spec_from_file_location("nes_build_output_test", source)
    builder = module_from_spec(spec)
    spec.loader.exec_module(builder)

    def compile_module(command, *, check, cwd, env):
        artifact = Path(command[command.index("-o") + 1])
        if not artifact.is_absolute():
            artifact = cwd / artifact
        artifact.write_bytes(b"compiled-module")

    monkeypatch.setattr(builder.subprocess, "run", compile_module)
    monkeypatch.chdir(caller)
    builder.build(host_only=True, output_dir=Path("out"))
    target = (
        caller / "out" / ("_nes_fceumm_host" + sysconfig.get_config_var("EXT_SUFFIX"))
    )
    assert target.read_bytes() == b"compiled-module"
    assert not (root / "out").exists()
