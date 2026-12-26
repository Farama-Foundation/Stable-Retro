"""Exercise the vendored translation scripts without Java, network or credentials."""

import runpy
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

INTL = Path(__file__).resolve().parents[2] / "cores" / "flycast" / "intl"


@pytest.fixture
def crowdin(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(INTL))
    import crowdin_common

    directory = tmp_path / "intl"
    directory.mkdir()
    template = (INTL / "crowdin.yaml").read_bytes()
    (directory / "crowdin.yaml").write_bytes(template)
    monkeypatch.setattr(crowdin_common, "INTL", directory)
    monkeypatch.setattr(time, "sleep", lambda seconds: None)

    def download(url, path):
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("cli/lib/crowdin-cli.jar", b"stub")

    monkeypatch.setattr(crowdin_common.t.req, "urlretrieve", download)
    yield directory
    assert (directory / "crowdin.yaml").read_bytes() == template
    assert not list(tmp_path.glob("*.yaml"))


@pytest.mark.parametrize(
    "script, expected",
    [
        ("initial_sync", ["upload sources", "upload translations", "download"]),
        ("crowdin_source_upload", ["upload sources"]),
        ("crowdin_translation_download", ["download"]),
        ("upload_workflow", ["upload sources"]),
        ("download_workflow", ["download"]),
    ],
)
@pytest.mark.parametrize("legacy", [False, True])
def test_crowdin_token_stays_out_of_files_and_child_arguments(
    crowdin,
    monkeypatch,
    script,
    expected,
    legacy,
):
    token = "dummy-token-for-tests"
    argv = [script, "flycast"]
    if script.endswith("_workflow"):
        argv.append("core/libretro")
    monkeypatch.delenv("CROWDIN_API_KEY", raising=False)
    if legacy:
        argv.insert(1, token)
    else:
        monkeypatch.setenv("CROWDIN_API_KEY", token)
    monkeypatch.setattr(sys, "argv", argv)
    commands = []

    def run(command, *, check, env=None):
        assert check
        assert token not in " ".join(command)
        if command[0] != "java":
            return
        assert Path(command[2]).read_bytes() == b"stub"
        assert env["CROWDIN_API_KEY"] == token
        config = Path(command[-1])
        assert config.parent == crowdin.parent
        text = config.read_text(encoding="utf-8")
        assert '"api_token_env": "CROWDIN_API_KEY"' in text
        assert '"api_token":' not in text
        assert token not in text
        assert "_core_name_" not in text
        assert "/intl/flycast/_us.json" in text
        commands.append(" ".join(command[3:-2]))

    monkeypatch.setattr(subprocess, "run", run)
    runpy.run_path(str(INTL / f"{script}.py"), run_name="__main__")
    assert commands == expected


def test_crowdin_failure_stops_sync_and_cleans_up(crowdin, monkeypatch):
    monkeypatch.setenv("CROWDIN_API_KEY", "dummy-token-for-tests")
    monkeypatch.setattr(sys, "argv", ["initial_sync", "flycast"])

    def fail(command, *, check, env):
        assert check and command[3:5] == ["upload", "sources"]
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        runpy.run_path(str(INTL / "initial_sync.py"), run_name="__main__")


def test_missing_token_stops_before_downloading_client(crowdin, monkeypatch):
    monkeypatch.delenv("CROWDIN_API_KEY", raising=False)
    monkeypatch.setattr(sys, "argv", ["initial_sync", "flycast"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(INTL / "initial_sync.py"), run_name="__main__")
    assert exc.value.code != 0
    assert not (crowdin / "crowdin-cli.jar").exists()
