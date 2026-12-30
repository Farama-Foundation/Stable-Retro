"""Record an unmodified CPU reference, not a GPU qualification or ROM export."""

import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

import stable_retro as retro

GAME = "Airstriker-Genesis-v0"
BUTTONS = ["B", "A", "MODE", "START", "UP", "DOWN", "LEFT", "RIGHT", "C", "Y", "X", "Z"]


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def frame_record(env, frame, action, reward=0.0, terminated=False, truncated=False):
    backing = env.get_ram()
    if backing.shape != (65536,) or set(env.data.memory.blocks) != {0xFF0000}:
        raise RuntimeError("Unexpected reference work-RAM mapping")
    # The manifest's ['=', '>', 2] overlay converts native uint16 backing.
    canonical = backing.reshape(-1, 2)
    if sys.byteorder == "little":
        canonical = canonical[:, ::-1]
    canonical = canonical.copy().reshape(-1)
    screen = env.em.get_screen()
    if screen.shape != (224, 320, 3) or screen.dtype != np.uint8:
        raise RuntimeError("Unexpected reference raw RGB dimensions")
    return {
        "frame": frame,
        "action": action,
        "ram_sha256": sha256(canonical.tobytes()),
        "raw_rgb_sha256": sha256(screen.tobytes()),
        "score": int.from_bytes(canonical[0x24E:0x252].tobytes(), "big"),
        "lives": int.from_bytes(canonical[0x25A:0x25C].tobytes(), "big"),
        "gameover": int.from_bytes(canonical[0x266:0x268].tobytes(), "big"),
        "reward": reward,
        "terminated": bool(terminated),
        "truncated": bool(truncated),
    }


def record(frames):
    actions = [
        1 | (1 << (4 + (frame // 60) % 4)) if frame % 7 else 0
        for frame in range(frames)
    ]
    with retro.make(
        GAME,
        state="Level1",
        use_restricted_actions=retro.Actions.ALL,
        render_mode="rgb_array",
    ) as env:
        if env.buttons != BUTTONS:
            raise RuntimeError("Reference controller mapping changed")
        runs = []
        for _ in range(2):
            env.reset()
            run = [frame_record(env, 0, 0)]
            for frame, mask in enumerate(actions, 1):
                action = np.asarray([(mask >> bit) & 1 for bit in range(12)], np.uint8)
                _, reward, terminated, truncated, info = env.step(action)
                item = frame_record(env, frame, mask, reward, terminated, truncated)
                if any(
                    item[name] != info[name] for name in ("score", "lives", "gameover")
                ):
                    raise AssertionError(
                        "Canonical work RAM does not match scenario info",
                    )
                run.append(item)
            runs.append(run)
    if runs[0] != runs[1]:
        raise AssertionError("CPU reset/replay reference is not deterministic")
    directory = Path(retro.data.get_file_path(GAME, "Level1.state")).parent
    rom = (directory / "rom.md").read_bytes()
    compressed_state = (directory / "Level1.state").read_bytes()
    return {
        "kind": "CPU_REFERENCE_ONLY_NOT_GPU_PARITY",
        "game": GAME,
        "state": "Level1",
        "source_tree": "f62e1f72959a56555c62c368872e39b628d577b0",
        "rom_sha256": sha256(rom),
        "state_gzip_sha256": sha256(compressed_state),
        "state_raw_sha256": sha256(gzip.decompress(compressed_state)),
        "buttons": BUTTONS,
        "reset_boundary": "RetroEnv.reset loads Level1 then advances one no-input frame",
        "ram": "Canonical big-endian work RAM at 0xff0000, 65536 bytes",
        "pixels": "Uncropped unmodified env.em.get_screen(), uint8 RGB 224x320",
        "deterministic_reset_replay": True,
        "trace": runs[0],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=int, default=501)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("cores/gpu/genesis/build/airstriker_cpu_reference.json"),
    )
    args = parser.parse_args()
    if not 1 <= args.frames <= 100000:
        parser.error("--frames must be between 1 and 100000")
    result = record(args.frames)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(
        f"CPU-only reference: {len(result['trace'])} observations, "
        f"exact reset/replay, final={result['trace'][-1]}, output={args.output}",
    )
