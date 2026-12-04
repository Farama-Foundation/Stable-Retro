# GPU Porting Contract

## Find the current implementation

Read only the files needed for the changed boundary:

| Boundary | Repository sources |
| --- | --- |
| Factory and capability checks | `stable_retro/gpu/__init__.py` |
| Batch semantics and observations | `stable_retro/gpu/batch.py`, `stable_retro/gpu/genesis.py` |
| Actions and declarative scenarios | `stable_retro/gpu/actions.py`, `stable_retro/gpu/scenario.py`, `src/gpu/scenario.h`, `src/gpu/scenario_cuda.cu` |
| Stock SB3 compatibility | `stable_retro/gpu/sb3.py` |
| Per-platform adaptation | `cores/gpu/nes/`, `cores/gpu/genesis/`, their READMEs and source-hash manifests |
| Shared generator tooling | `cores/gpu/common/codegen.py`; no dependency from one platform's generator on another |
| Launch and image processing | `src/gpu/execution_cuda.h`, `src/gpu/image_cuda.h` |
| Optional builds and packaging | `CMakeLists.txt`, `src/gpu/CMakeLists.txt`, `setup.py`, `MANIFEST.in` |
| Independent reference | Unmodified `cores/<platform>/` and the existing CPU environment |

These are navigation pointers, not frozen compatibility claims. Re-read the
current code and capability matrix before extending them.

## Provenance and isolation

- Record the upstream revision, actual vendored tree, selected source hashes,
  licenses and corresponding-source obligations. A generated GPU derivative
  keeps the source core's license; Stable Retro's license does not replace it.
- Keep CPU source unchanged unless the task specifically requires otherwise.
  Fail generation when pinned inputs change; do not simply refresh hashes to
  silence the check. Document transformations and removed host-only facilities.
- Existing Genesis profiles have one source of truth:
  `stable_retro/gpu/genesis_profiles.json`. Python reads it and the native build
  generates its allowlist from it. Profile changes require a native rebuild.
- For future systems, inspect the actual core first. Atari 2600 is not every
  Atari system, and DMG Game Boy is not Game Boy Advance. NVIDIA CuLE may inform
  architecture experiments, but is not an implicit source dependency or a
  replacement for Stable Retro's scenarios and reset semantics.

## Machine and public API invariants

- Make mutable globals, function-static state, callbacks, RAM, VRAM, decoded
  pattern caches, palettes and line buffers per-console. Classify data by where
  it is written, not its name. Prove shared tables immutable and validate their
  contents against the original implementation.
- Do not copy host pointers, vtables or function addresses to the device.
  Use checked offsets/regions and explicit callback identifiers where needed.
- Preserve CPU-visible audio registers, DMA/IRQ behavior, bus scheduling and
  raster effects. Omitting PCM output is not permission to stop sound timing
  or skip rendering effects that affect emulated hardware.
- Keep one raw step equal to one frame and raw batches explicitly reset.
  Action repeat must be opt-in, accumulate rewards and stop at termination;
  never introduce it just to improve reported throughput.
- Preserve controller bit order, action restrictions, JSON reward/done/info
  behavior and reset's initial-frame boundary. Reject unsupported scripts,
  hardware and scenario operations before execution; never silently fall back.
- Keep public RAM layout explicit. Genesis GPU RAM uses canonical big-endian
  bytes; CPU `get_ram()` needs word-pair swapping on little-endian hosts for
  byte comparisons. Typed CPU info values already apply the platform overlay.
- Stock SB3 retains NumPy actions/host rollout storage. Terminal observations
  must be copied before auto-reset; preserve truncation and time-limit
  bootstrapping. Scalar Gym wrappers are not automatically vector-compatible.

## Device boundary review

- Validate shape, dtype, strides, non-null pointer, dtype alignment, device
  memory ownership and current device before any typed device dereference.
  A contiguous view can still start at an unaligned byte offset.
- Honor the producer stream before consuming external arrays. Legacy CUDA
  interfaces, including Torch interfaces without stream metadata, need a safe
  conservative fallback. Synchronizing after the consumer kernel cannot fix
  stale inputs. Retain the fast path for explicitly known native streams.
- Test delayed non-default producers, both absent and `None` stream metadata,
  strided crops, invalid pointers, and views held after batch closure.
- Borrowed views retain their allocation owner but are overwritten by the next
  step/reset. Owned NumPy results must remain unchanged after later operations.
- On constructor failure and close, release resources on the owning device.
  Do not remove fault checks or synchronization solely to inflate benchmarks.

## Snapshots and build boundaries

- Version snapshots and bind them to the ROM, starting state, scenario, action
  configuration, backend and batch size. Encode pointers portably within the
  declared schema, not as live addresses.
- Validate the entire machine/scenario container before mutation. Test rejected
  restores leave the machine unchanged, plus fresh-process replay. A layout
  change may require a new schema; say which old GPU snapshots must be recreated.
  Do not imply CPU states or model checkpoints are also incompatible.
- Keep GPU targets opt-in, the existing C++14/Python support boundaries intact,
  and normal imports independent of CUDA/HIP/Torch/SB3. A stub is not support.
- Track generator inputs, shared headers and profile manifests as build
  dependencies. Resolve helper output directories relative to the caller
  before changing working directories; publish outputs atomically.
- Check package source completeness and CPU-only configuration. Never commit
  generated headers, shared libraries, version stamps, ROMs or training models.
