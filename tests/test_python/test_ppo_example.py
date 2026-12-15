import pytest

from stable_retro.examples.ppo import parse_args


def test_ppo_defaults():
    args = parse_args([])
    assert args.game == "Airstriker-Genesis-v0"
    assert args.num_envs == 8
    assert args.timesteps == 100_000_000


def test_ppo_training_options():
    args = parse_args(
        [
            "--game",
            "Airstriker-Genesis-v0",
            "--num-envs",
            "16",
            "--timesteps",
            "1000000",
        ],
    )
    assert args.num_envs == 16
    assert args.timesteps == 1_000_000


@pytest.mark.parametrize("option", ["--num-envs", "--timesteps"])
@pytest.mark.parametrize("value", ["0", "-1", "1.5"])
def test_ppo_requires_positive_integers(option, value, capsys):
    with pytest.raises(SystemExit) as exc:
        parse_args([option, value])
    assert exc.value.code == 2
    assert option in capsys.readouterr().err
