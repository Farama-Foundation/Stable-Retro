import sys
import sysconfig
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace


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
            HERE=root / "src/gpu/nes",
            ROOT=root,
            generate=lambda: None,
        ),
    )
    source = Path(__file__).resolve().parents[2] / "src/gpu/nes/build.py"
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
