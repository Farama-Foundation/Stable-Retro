# Benchmarking and Optimization

## Freeze a comparable workload

Before changing the code, preserve the baseline source/build identity and a
way to rerun it. When behavior is generated, record generator inputs and native
module identities as well. Keep benchmark artifacts out of committed source.

Match or explicitly disclose differences in:

- ROM, source core, region, starting state and scenario semantics;
- controller restrictions, independent action traces and random seeds;
- raw rendering, cropping, preprocessing algorithm/rounding and frame stacking;
- one-frame stepping versus action repeat, reward clipping and episode limits;
- environment count, rollout length, minibatch size, optimization epochs,
  policy architecture, schedules and inference device;
- CPU worker affinity, available cores, Torch/OpenCV threads, GPU contention,
  warm-up, reset frequency and timed region.

Run comparable experiments sequentially without competing heavy work. In a
shared environment, record interference or postpone the measurement; never
terminate unrelated jobs. Do not change semantics to obtain a better number.

## Separate the measurements

| Measurement | State what is included |
| --- | --- |
| Native emulation | Rendering, extraction, synchronization and fault checks |
| Public collection | Action encoding, scenarios, info, transfers and preprocessing |
| Reset-heavy execution | Reset fraction/frequency and reset-frame semantics |
| Full PPO | Collection, preprocessing, resets, inference, rollout storage and updates |
| Learning quality | Evaluation policy/seed, return/progress baseline and time to target |

Report aggregate environment steps/s, frames per action, batch latency and
per-console rate where useful. Exclude setup/warm-up/evaluation only when
explicitly stated. Short opening-screen rates do not predict the entire game.
Use repeats and report variability rather than presenting a single noisy
sample as a universal speedup.

For CPU/GPU comparisons, report `n_envs * n_steps` and update cadence. Different
worker counts with the same `n_steps` produce different rollout sizes; those
runs do not establish matched learning speed. Report CPU results even when
they remain competitive or faster.

## Measure before changing architecture

Profile emulation, rendering, scenarios, resets, transfers, Python work, policy
inference and optimizer work. Use available CUDA events/profilers and record
their limits; do not invent occupancy/divergence explanations without evidence.

Candidate experiments, not fixed prescriptions:

1. Move declared grayscale/resize preprocessing to the GPU while preserving
   raw RGB and exact reference rounding. Reuse device/pinned staging without
   turning owned host observations into overwritten buffers.
2. Reduce redundant synchronization only where stream ordering is proved.
   Unknown/legacy producer streams still need a safe fallback.
3. Sweep execution widths and batch sizes on the actual device. Small blocks
   can help interpreter divergence, but neither a fixed warp width nor one
   thread per block is universally optimal.
4. Measure compiler/ptxas settings. Higher optimization levels can be slower;
   reject regressions instead of assuming a compiler flag must help.
5. Share proven immutable tables and measure reset/memory effects separately.
   Keep mutable pattern caches, VRAM and rendering state per-console.
6. Consider hot-state layouts, rendering parallelism or tensor-native training
   only when profiling justifies the extra implementation and validation.

NVIDIA CuLE is a useful architectural reference for experiments, not evidence
that Stable Retro will match its throughput. Its game logic, frame repeat,
training stack, hardware and source licenses must not be silently inherited.
Do not introduce fast math, skipped hardware effects or hidden action repeat
as an emulator optimization.

## Accept and report

Re-run relevant exact comparisons after each coherent change. Check realistic
divergent inputs and sparse resets, not only synchronized no-op batches.
Reject unexplained state or pixel differences before training benchmarks.

For behavior-preserving paired training, keep initialization and learning
settings identical and compare episode histories, checkpoint reloads and
trained parameters where determinism permits. Exclude only elapsed-time
fields when comparing trajectories. Investigate differences; do not assume
every training stack is bitwise deterministic.

Report the exact budget, environment count, before/after rates and gain, memory
scope and limitations. Distinguish emulator state from total VRAM, Torch
allocations and host rollout storage. A percentage reduction in one component
is not the same reduction in total training memory.

The measurements in `docs/gpu_emulation.md` are historical qualified examples,
not universal launch settings, minimum performance targets or evidence for new
platforms. State which proposed optimizations were implemented, rejected or
deferred. Do not label a smoke test as a million-step run, a collection rate as
PPO throughput, or stable execution as a successfully learned policy.
