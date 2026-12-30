#!/usr/bin/env python
import argparse
import csv
import json
import os
import signal
import socket
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor as Executor

import numpy as np

import stable_retro as retro


def _movie_inputs(movie, num_buttons, min_frames):
    """Yield recorded inputs followed by any neutral, video-only padding."""
    count = 0
    while movie.step():
        keys = [
            movie.get_key(i, p)
            for p in range(movie.players)
            for i in range(num_buttons)
        ]
        yield keys, movie.is_frame_advance
        count += 1
    for _ in range(count, min_frames):
        yield None, True


def playback_movie(
    emulator,
    movie,
    monitor_csv=None,
    video_file=None,
    info_file=None,
    npy_file=None,
    viewer=None,
    video_delay=0,
    lossless=None,
    record_audio=True,
):
    ffmpeg_proc = None
    viewer_proc = None
    info_steps = []
    frame_advances = []
    actions = np.empty(shape=(0, emulator.num_buttons * movie.players), dtype=bool)
    if viewer or video_file:
        video = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        video.bind(("127.0.0.1", 0))
        vr = video.getsockname()[1]
        input_vformat = [
            "-r",
            str(emulator.em.get_screen_rate()),
            "-s",
            "%dx%d" % emulator.observation_space.shape[1::-1],
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-probesize",
            "32",
            "-thread_queue_size",
            "10000",
            "-i",
            "tcp://127.0.0.1:%i?listen" % vr,
        ]
        if record_audio:
            audio = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            audio.bind(("127.0.0.1", 0))
            ar = audio.getsockname()[1]
            input_aformat = [
                "-ar",
                "%i" % emulator.em.get_audio_rate(),
                "-ac",
                "2",
                "-f",
                "s16le",
                "-probesize",
                "32",
                "-thread_queue_size",
                "60",
                "-i",
                "tcp://127.0.0.1:%i?listen" % ar,
            ]
        else:
            audio = None
            ar = None
            input_aformat = ["-an"]
        stdout = None
        output = []
        if video_file:
            if not lossless:
                output = [
                    "-c:a",
                    "aac",
                    "-b:a",
                    "128k",
                    "-strict",
                    "-2",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "slow",
                    "-crf",
                    "17",
                    "-f",
                    "mp4",
                    "-pix_fmt",
                    "yuv420p",
                    video_file,
                ]
            elif lossless == "mp4":
                output = [
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-strict",
                    "-2",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryslow",
                    "-crf",
                    "0",
                    "-f",
                    "mp4",
                    "-pix_fmt",
                    "yuv444p",
                    video_file,
                ]
            elif lossless == "mp4rgb":
                output = [
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-strict",
                    "-2",
                    "-c:v",
                    "libx264rgb",
                    "-preset",
                    "veryslow",
                    "-crf",
                    "0",
                    "-f",
                    "mp4",
                    "-pix_fmt",
                    "rgb24",
                    video_file,
                ]
            elif lossless == "png":
                output = [
                    "-c:a",
                    "flac",
                    "-c:v",
                    "png",
                    "-pix_fmt",
                    "rgb24",
                    "-f",
                    "matroska",
                    video_file,
                ]
            elif lossless == "ffv1":
                output = [
                    "-c:a",
                    "flac",
                    "-c:v",
                    "ffv1",
                    "-pix_fmt",
                    "bgr0",
                    "-f",
                    "matroska",
                    video_file,
                ]
        if viewer:
            stdout = subprocess.PIPE
            output = ["-c", "copy", "-f", "nut", "pipe:1"]
        ffmpeg_proc = subprocess.Popen(
            [
                "ffmpeg",
                "-y",
                *input_vformat,  # Input params (video)
                *input_aformat,  # Input params (audio)
                *output,
            ],  # Output params
            stdout=stdout,
        )
        video.close()
        video = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if audio:
            audio.close()
            audio = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        audio_connected = False

        time.sleep(0.3)
        try:
            video.connect(("127.0.0.1", vr))
        except ConnectionRefusedError:
            video.close()
            if audio:
                audio.close()
            ffmpeg_proc.terminate()
            raise
        if viewer:
            viewer_proc = subprocess.Popen([viewer, "-"], stdin=ffmpeg_proc.stdout)
    episode_frames = 0
    steps = 0
    score = [0] * movie.players
    reward_fields = (
        ["r"] if movie.players == 1 else ["r%d" % i for i in range(movie.players)]
    )
    wasDone = False

    def killprocs(*args, **kwargs):
        ffmpeg_proc.terminate()
        if viewer:
            viewer_proc.terminate()
            viewer_proc.wait()
        raise BrokenPipeError

    def waitprocs():
        if ffmpeg_proc:
            video.close()
            if audio:
                audio.close()
            if not viewer_proc or viewer_proc.poll() is None:
                ffmpeg_proc.wait()

    inputs = _movie_inputs(movie, emulator.num_buttons, min_frames=-video_delay)
    for video_frame, (keys, advance) in enumerate(inputs, start=1):
        if keys is not None:
            episode_frames += 1
            if npy_file:
                actions = np.vstack((actions, (keys,)))
                frame_advances.append(advance)
        if advance:
            display = emulator.advance_frames(action=keys)
            if info_file and keys is not None:
                info_steps.append(emulator.data.lookup_all())
        else:
            display, reward, terminated, truncated, info = emulator.step(keys)
            steps += 1
            if info_file:
                info_steps.append(info)
            if movie.players > 1:
                for p in range(movie.players):
                    score[p] += emulator.data.current_reward(p)
            else:
                score[0] += reward
        try:
            if hasattr(signal, "SIGCHLD"):
                signal.signal(signal.SIGCHLD, killprocs)
            if viewer_proc and viewer_proc.poll() is not None:
                break
            if ffmpeg_proc and video_frame > video_delay:
                video.sendall(bytes(display))
                if audio:
                    sound = emulator.em.get_audio()
                    if not audio_connected:
                        time.sleep(0.2)
                        audio.connect(("127.0.0.1", ar))
                        audio_connected = True
                    if len(sound):
                        audio.sendall(bytes(sound))
        except BrokenPipeError:
            waitprocs()
            raise
        finally:
            if hasattr(signal, "SIGCHLD"):
                signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        if advance:
            continue
        if (terminated or truncated) and not wasDone:
            if monitor_csv:
                monitor_csv.writerow(
                    {
                        **dict(zip(reward_fields, score)),
                        "l": steps,
                        "t": episode_frames / 60.0,
                    },
                )
            episode_frames = 0
            steps = 0
            score = [0] * movie.players
        wasDone = terminated or truncated
    if hasattr(signal, "SIGCHLD"):
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    if monitor_csv and steps:
        monitor_csv.writerow(
            {**dict(zip(reward_fields, score)), "l": steps, "t": episode_frames / 60.0},
        )
    if npy_file:
        kwargs = {
            "actions": actions,
            "frame_advance": np.asarray(frame_advances, dtype=bool),
        }
        if info_file:
            kwargs["info"] = info_steps
        try:
            np.savez_compressed(npy_file, **kwargs)
        except OSError:
            pass
    elif info_file:
        try:
            with open(info_file, "w") as f:
                json.dump(info_steps, f)
        except OSError:
            pass
    waitprocs()


def load_movie(movie_file):
    """Return the environment, movie at its first gameplay input, and duration."""
    movie = retro.Movie(movie_file)
    duration = 0
    skip_reset = False
    try:
        while movie.step():
            if duration == 0:
                # Before explicit start modes, a marked first input was
                # still always gameplay, never the neutral reset frame.
                skip_reset = movie.starts_with_reset and not movie.is_frame_advance
            duration += 1
    finally:
        movie.close()
    movie = retro.Movie(movie_file)
    if skip_reset:
        movie.step()
        duration -= 1
    emulator = retro.make(
        game=movie.get_game(),
        state=retro.State.NONE,
        use_restricted_actions=retro.Actions.ALL,
        players=movie.players,
        render_mode="rgb_array",
    )
    emulator.initial_state = movie.get_state()
    if movie.starts_with_reset:
        emulator.reset()
    else:
        # Core.bin is already immediately before the first logged input.
        if not emulator.em.set_state(emulator.initial_state):
            emulator.close()
            raise RuntimeError("Could not restore movie snapshot")
        emulator.data.reset()
        emulator.data.update_ram(update_scenario=False)
        emulator._update_obs()
    return emulator, movie, duration


def _play(movie, args, monitor_csv):
    video_file = None
    info_file = None
    npy_file = None
    if args.lossless in ("png", "ffv1"):
        ext = ".mkv"
    else:
        ext = ".mp4"

    basename = os.path.splitext(movie)[0]
    if not args.no_video:
        video_file = basename + ext
    if args.info_dict:
        info_file = basename + ".json"
    if args.npy_actions:
        npy_file = basename + ".npz"
    # Set here: spawned worker processes do not inherit changes made in main().
    retro.data.add_integrations(retro.data.Integrations.ALL)
    while True:
        emulator = None
        try:
            emulator, m, duration = load_movie(movie)
            if args.ending is not None:
                if args.ending < 0:
                    delay = max(0, duration + args.ending)
                else:
                    delay = -(duration + args.ending)
            else:
                delay = 0
            playback_movie(
                emulator,
                m,
                monitor_csv,
                video_file,
                info_file,
                npy_file,
                args.viewer,
                delay,
                args.lossless,
                not args.no_audio,
            )
            break
        except ConnectionRefusedError:
            pass
        except RuntimeError:
            if not os.path.exists(movie):
                raise FileNotFoundError(movie)
            raise
        finally:
            del emulator


def main(argv=sys.argv[1:]):
    parser = argparse.ArgumentParser()
    parser.add_argument("movies", type=str, nargs="+")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--jobs", "-j", type=int, default=1)
    group.add_argument("--csv-out", "-c", type=str)
    parser.add_argument("--ending", "-e", type=int)
    parser.add_argument("--viewer", "-v", type=str)
    parser.add_argument("--no-audio", "-A", action="store_true")
    parser.add_argument("--no-video", "-V", action="store_true")
    parser.add_argument("--info-dict", "-i", action="store_true")
    parser.add_argument("--npy-actions", "-a", action="store_true")
    parser.add_argument(
        "--lossless",
        "-L",
        type=str,
        choices=["mp4", "mp4rgb", "png", "ffv1"],
    )
    args = parser.parse_args(argv)
    if args.csv_out:
        m0 = retro.Movie(args.movies[0])
        game = m0.get_game()
        reward_fields = (
            ["r"] if m0.players == 1 else ["r%d" % i for i in range(m0.players)]
        )
        m0.close()
        # --csv-out excludes --jobs. Keep the writer in the current process.
        with open(args.csv_out, "w", newline="") as monitor_file:
            monitor_file.write(
                '#{"t_start": 0.0, "gym_version": "gym_retro", "env_id": "%s"}\n'
                % game,
            )
            monitor_csv = csv.DictWriter(
                monitor_file,
                fieldnames=reward_fields + ["l", "t"],
            )
            monitor_csv.writeheader()
            for movie in args.movies:
                _play(movie, args, monitor_csv)
        return

    with Executor(args.jobs or None) as pool:
        list(
            pool.map(
                _play,
                *zip(*[(movie, args, None) for movie in args.movies]),
            ),
        )


if __name__ == "__main__":
    main()
