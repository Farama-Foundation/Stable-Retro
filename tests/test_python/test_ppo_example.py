import os
import subprocess
import sys
import zipfile
from importlib.util import find_spec
from pathlib import Path

import pytest

from stable_retro.examples.ppo import parse_args


def test_ppo_defaults():
    args = parse_args([])
    assert args.game == "Airstriker-Genesis-v0"
    assert args.num_envs == 8
    assert args.timesteps == 100_000_000
    assert args.save_path is None
    assert args.eval_episodes == 5
    assert not args.play


def test_ppo_training_options():
    args = parse_args(
        [
            "--game",
            "Airstriker-Genesis-v0",
            "--num-envs",
            "16",
            "--timesteps",
            "1000000",
            "--save-path",
            "airstriker",
            "--eval-episodes",
            "10",
            "--play",
        ],
    )
    assert args.num_envs == 16
    assert args.timesteps == 1_000_000
    assert args.save_path == Path("airstriker.zip")
    assert args.eval_episodes == 10
    assert args.play


@pytest.mark.parametrize("option", ["--num-envs", "--timesteps", "--eval-episodes"])
@pytest.mark.parametrize("value", ["0", "-1", "1.5"])
def test_ppo_requires_positive_integers(option, value, capsys):
    with pytest.raises(SystemExit) as exc:
        parse_args([option, value])
    assert exc.value.code == 2
    assert option in capsys.readouterr().err


def test_ppo_rejects_directory_as_model_file(tmp_path, capsys):
    with pytest.raises(SystemExit):
        parse_args(["--save-path", str(tmp_path)])
    assert "--save-path must include a filename" in capsys.readouterr().err


@pytest.mark.skipif(
    find_spec("stable_baselines3") is None or find_spec("cv2") is None,
    reason="the PPO example requires Stable-Baselines3 and OpenCV",
)
def test_ppo_headless_training_and_evaluation(tmp_path):
    path = tmp_path / "model.zip"
    env = dict(os.environ, CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS="1")
    env.pop("DISPLAY", None)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "stable_retro.examples.ppo",
            "--num-envs",
            "1",
            "--timesteps",
            "128",
            "--eval-episodes",
            "1",
            "--save-path",
            str(path),
        ],
        env=env,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        timeout=120,
    )
    assert zipfile.is_zipfile(path)
    assert f"Saved model to {path}" in result.stdout
    assert "Evaluation results for 1 episode" in result.stdout
    assert "Mean return" in result.stdout
