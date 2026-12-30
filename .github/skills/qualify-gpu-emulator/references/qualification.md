# Qualification Gates

## Prerequisites and commands

Activate the Python environment used to build the native modules. Read
`docs/gpu_emulation.md` for current build options and accepted ROM/state pairs.
Use legally obtained local media; missing references are not permission to
download replacements.

For focused work, select explicit test files or parameterized node IDs. The
following command runs all current GPU tests and therefore requires both
qualified CUDA backends, their local reference ROMs, Torch, SB3 and OpenCV:

```sh
STABLE_RETRO_REQUIRE_CUDA=1 \
STABLE_RETRO_REQUIRE_REFERENCE_ROMS=1 \
STABLE_RETRO_REQUIRE_SB3=1 \
scripts/test-python.sh tests/test_python/test_gpu*.py
```

`test_gpu_images.py` exercises multiple platforms. For a single-backend build,
select the relevant parameterized cases and report the selection; do not
weaken the REQUIRE flags to make a qualification run green. Check that the
intended cases actually ran. All-skipped, empty or collection-only runs do not
qualify a backend. Verify required imports fail rather than call
`pytest.importorskip()` unconditionally.

After C++/CMake/native binding changes, use the in-source native workflow:

```sh
CMAKE_BUILD_PARALLEL_LEVEL=2 scripts/test-cpp.sh
```

After Python/public-runtime changes, also run the required broader regression
boundary and formatting checks:

```sh
scripts/test-python.sh
python -m pre_commit run --files <changed-files>
```

Use a fresh configuration to check GPU-OFF behavior, disabling the current
`BUILD_GPU_*` options. Configuration success is not a native test pass; native
tests resolve cores/ROM fixtures relative to the source tree. Documentation
under `docs/` uses the documented Sphinx build. Skills-only changes instead
need valid metadata, resolvable references and repository checks, not a repeat
of unchanged emulator training.

Do not hard-code exclusions from an old run. Reproduce unrelated failures on
the unchanged baseline and record every explicit deselection. Never waive a
GPU/reference mismatch as an unrelated fixture issue without evidence.

## Correctness matrix

| Boundary | Required evidence |
| --- | --- |
| Core execution | Independent CPU oracle, diagnostics, seeded per-console actions and meaningful gameplay transitions |
| Observations | Exact canonical RAM and raw RGB; explicitly matched crop, palette and byte order |
| Scenarios/actions | Reward/done/info parity, action filtering, signed/endian/BCD values and unsupported-operation rejection |
| Reset/isolation | Different trajectories, sparse reset masks, neighbors unchanged, batch sizes crossing execution boundaries and interleaved ROMs |
| Snapshots | Mid-trace replay, fresh-process reload, cross-ROM/start-state/schema rejection and no mutation on invalid restore |
| Device API | Host/device action parity, delayed producer streams, absent/None stream metadata, alignment/device checks and retained-owner lifetime |
| Image processing | Exact declared preprocessing against its reference, strided input, owned host output, raw render unchanged and reset/terminal frames |
| SB3 | Actual RAM/MLP and image/CNN updates, terminal observation, truncation bootstrapping, frame stacking and selective auto-reset |
| Build/package | GPU-OFF imports/configuration, separate optional targets, incremental dependencies, caller-relative output and source/license completeness |

Select traces long enough to reach the intended event: movement alone does not
cover scoring, damage, death or game over. Cover every newly advertised starting
state. Compare unchanged independent consoles, not only identical actions
repeated across a batch. Do not relax exact comparisons to image similarity or
check only the final screenshot when frame-exact behavior is claimed.

## Training acceptance

- Keep the scenario reward/done definitions explicit. Record any reward
  clipping, action grouping, pause/menu exclusion, frame stacking, action
  repeat and episode limit used by the training wrapper.
- Confirm parameters change through real optimizer updates, losses/metrics
  remain finite, and completed episodes include the expected natural events.
  Time-limit-only runs need explicit qualification.
- Save/reload the model and evaluate across multiple episodes/seeds against a
  random-action baseline. Distinguish stochastic and deterministic policies.
  Record actual progress/wins/levels, not just finite losses or high throughput.
- A long stable run with weak learning qualifies execution, not successful
  training. When needed, replay trained actions on the independent CPU oracle
  to separate emulator faults from algorithm/configuration problems.

## Report

Include source/build/ROM/state identities, hardware and software versions, exact
commands and results, coverage of gameplay/reset events, test skips/exclusions,
training and evaluation evidence, and unsupported features. Keep smoke-test,
accuracy, performance and learning-quality claims distinct. Document any native
snapshot compatibility break and leave untested hardware explicitly unqualified.
