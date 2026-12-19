---
name: qualify-gpu-emulator
description: "Validate, review, benchmark or optimize Stable Retro GPU emulation and its SB3 path. Use for CPU/GPU parity, reset/snapshot/device contracts, real training qualification, and measured performance comparisons. Not a substitute for implementing a new port."
---

# Qualify a GPU Emulator

Use the maintained tests/build scripts rather than creating another test runner.
Read [qualification gates](references/qualification.md) for correctness work
and [benchmarking](references/benchmarking.md) before performance or training
claims. For implementation, use
[port-gpu-emulator](../port-gpu-emulator/SKILL.md).

## Choose the validation boundary

1. Identify the changed runtime/API/build boundary and the claim being tested.
   Record the source/build identity, hardware, local ROM/state hashes and
   relevant scenario/controller configuration.
2. Run the smallest relevant regression first. Missing required CUDA, reference
   ROMs or training dependencies must fail, not silently produce a green run
   through skips. Inspect collected/skipped cases and the actual test results.
3. For emulation changes, compare exact RAM, raw RGB, rewards, termination and
   info against an independent CPU reference using divergent legal actions.
   Include observable gameplay events, masked resets and snapshot replay.
4. For device/API changes, exercise ownership, streams, alignment, invalid
   inputs, terminal observations and checkpoint compatibility. Reproduce the
   reported failure before fixing it when feasible.
5. For a new playable backend or a training-readiness claim, progress from an
   actual SB3 rollout/update smoke test to a bounded real training run with
   completed episodes, checkpoint reload and policy evaluation. Smoke tests
   alone do not qualify long training.
6. For optimization, preserve a baseline and compare identical workloads.
   Reject candidates that regress correctness. Keep native collection,
   preprocessing and full PPO timings separate; include a CPU comparison
   before claiming a CPU speedup.
7. Run the repository checks required by the changed boundary and report exact
   commands, outcomes, exclusions and remaining limitations.

## Control cost and claims

- Do not run million-step training merely because a skill, documentation or
  reporting file changed. Set the workload and stopping criteria before costly
  experiments; reuse valid prior evidence for unchanged behavior.
- Do not run competing benchmark jobs, kill other users' processes, install
  missing toolchains speculatively, or silently change rollout size/action repeat.
- Record untested hosts/backends honestly. CUDA success does not qualify HIP,
  and a faster emulator does not prove a stronger policy or faster learning.
- Keep traces, reports and model artifacts outside tracked source unless a
  focused, redistributable test fixture is explicitly needed.
