# PugN 3.0 — milestone A: verified compute research

This is a standalone experiment, NOT an installer, emulator replacement, RNG predictor, or shiny hunter. RC10 remains unchanged on feature/2.6.0-unbound. No live profile or save is ever opened by this executable. No Pokémon ROM, BIOS, metadata or save is included.

## Windows test (NVIDIA, AMD, Intel)
Extract the CI artifact into its own folder, open PowerShell in that folder:
    .\pugn_compute_bench.exe
The tool enumerates hardware adapters and chooses the one with the most dedicated VRAM; override with --adapter N (printed DXGI index). It uses Direct3D 11 compute shader model 5.0, no CUDA Toolkit required. CPU-only test: --cpu-only. Software correctness test: --warp (not GPU). To compare smaller batches: --lanes 4096 --steps 512. Larger: --lanes 262144 --steps 512. Save output with 2>&1 | Tee-Object -FilePath result.txt. Report the selected adapter, CPU and GPU measurements, and final PASS.

What it does: real encoded ARMv4T Thumb register/ALU operations (MOV/CMP/ADD/SUB immediate, register and 3-bit immediate add/sub, immediate shifts, selected logical instructions). Each lane has independent registers/NZCV and fault state. Program is shared and straight-line. Unsupported instructions stop the lane, not silently NOP. CPU and GPU use the same integer semantic source, verify every result, including unsupported-op faults and non-multiple-of-128 batches. A separate Linux test compares all supported encodings and 32 starting states each against the pinned mGBA instruction table. No PC, ARM mode, RAM, bus, timing, DMA, interrupts, timers, PPU, audio, BIOS, flash, save state, or game execution. Synthetic throughput is not emulator FPS or encounter throughput. The common-program workload is especially favorable to SIMT and not representative of diverging games. Windows WARP validates shader execution but not hardware performance.

## Current installed-core baseline
Optional: use the Python environment that launches your installed PokéBot, run baseline_mgba.py with your local ROM and --app-dir pointing to the installed app directory. Example:
    python baseline_mgba.py "C:\Games\FireRed.gba" --app-dir "C:\Path\To\PokeBot" --workers 1 2 4 8
The script uses temporary ROM copies, never loads a profile or saved game, reports boot-frame throughput (not actual encounters), and writes a new local JSON report. Use a new --output name if repeating. It does not upload anything. Do not compare its frame counts to synthetic instructions/s.

## Source build
    cmake -S engine3 -B build-engine3
    cmake --build build-engine3 --config Release
    ctest --test-dir build-engine3 -C Release --output-on-failure
On Linux, add -DCMAKE_BUILD_TYPE=Release. Optional mGBA differential test: clone https://github.com/mgba-emu/mgba and check out exactly 26b7884bc25a5933960f3cdcd98bac1ae14d42e2 (0.10.5). Configure -DMGBA_SOURCE=/path/to/checkout; build and run tests. Upstream MPL-2.0 applies to mGBA; no upstream code vendored or changed in this commit. Current installed Python binding may differ from this reference; pin and validate its exact version before state compatibility work.

## Roadmap and acceptance gates
A: native CPU/compute prototype and differential semantics; collect real adapter results.
B: native mGBA batching in C/C++ with per-frame hooks, independent saves, immutable shared ROM research, baseline against RC10 real eligible encounters/minute; no runtime switch until parity.
C: ARM mode, Thumb remainder, banked registers, per-lane PC/branching, memory and cycle accounting; differential tests against mGBA, then DMA/interrupts/timers/flash and reproducible whole-core traces on legal synthetic programs. Add CUDA backend if measurements justify it. DirectCompute first for cross-vendor Windows access.
D: disposable ROM sessions, deterministic input and same state digests on repeated runs; compare encounter identities/RNG/IVs, no game memory manipulation or fabricated encounters. GPU hits must be independently verified by replay on the CPU from an authenticated checkpoint before user-facing recovery.
E: safe profile handoff, hybrid tuning, real eligible unique encounters per minute, memory/power/thermal bounds, fail-closed on divergence, opt-in experimental engine. Release only after actual hardware and game-by-game acceptance. Preserve CPU fallback; no assumption a GPU is faster for a serial emulator.

Current gate: no full GBA emulation or hunt integration yet. Do not install over RC10. A full mGBA fork is not created yet; pinned unmodified source is used for reference first.

### A1 shader compiler correction
Windows build #3 compiled the native executable and passed CPU reference tests, but FXC failed with X3531 at the runtime compute loop. Register access now uses explicit constant-index cases rather than dynamically indexing the local register array. Runtime loop bounds, fault handling, state ABI and comparison gates are unchanged. Revalidate both Windows shader execution (WARP) and mGBA reference before distributing a benchmark.

## A2: independent branch execution
A1 physical hardware acceptance: the supplied RTX 5060 Laptop GPU run reported 65,536 matching states, 536.654 million synthetic Thumb instructions/s on parallel CPU and 13,223.4 million on hardware GPU (24.6405x, GPU best of three vs one CPU trial). These are user-reported synthetic results, not complete emulator performance. A2 preserves the A1 straight-line test and adds a separate per-lane halfword PC, fourteen Thumb branch conditions, unconditional branch offsets and bounds faults. It compares a divergent looping workload on CPU and GPU, including all returned PCs and sticky faults. Branch GPU timing is the median of three end-to-end trials. This remains a small synthetic program with no memory bus or cycle timing. The original pinned mGBA ALU test remains mandatory; branch checks use independent truth tables and known traces, not a full upstream branch-timing differential. No changes to installed RC10 or save handling.

## A3: private RAM compute
A2 user-reported physical RTX 5060 Laptop results: 65,536 matching states, straight-line 9.94111x (885.376 vs 8801.62 million instructions/s), divergent 4.47938x (1321.05 vs 5917.47 million instructions/s). No full-game performance conclusion. A3 adds independent 256-byte scratch RAM at 0x02000000 per lane, little-endian aligned Thumb immediate word/halfword/byte loads and stores, bounds and alignment faults, and a looping memory workload. GPU shader uses a separate entry point to retain the earlier benchmarks. Every RAM word is read back and compared along with all registers and PC; includes transfer/alloc/readback time, not CPU input-vector copying. A3 tests are synthetic CPU/GPU parity plus independent known RAM traces, not full mGBA memory differential tests. No mirroring, unaligned ARM7 behavior, bus timing, other memory regions or actual ROM execution yet. At default 65,536 lanes the private scratch allocation is 16 MiB, not full GBA RAM. The lane-major layout is a starting point, not an optimized final memory architecture. RC10 unaffected.

## A4: GPU-resident state and RAM
A3 user-reported RTX 5060 Laptop results at 65,536 lanes: straight-line 6.64337x, branching 3.23405x, memory 1.33403x; all registers and RAM matched. A4 retains those tests and compares identical multi-chunk workloads with three GPU paths: full re-upload/readback per chunk, persistent lane-major buffers, and persistent tiled word-major buffers. The latter stores a 128-lane group's same-address words contiguously, with guarded padding. State ping-pongs between two buffers across ordered D3D11 dispatches, with RAM and program resident until final readback. All outputs (including padding) are checked against the CPU reference, with odd/even dispatch and sticky-fault tests. The A4 measurements use medians of three for CPU and GPU, include allocation, GPU transfers and any CPU layout conversion, and exclude the common initial host RAM copy. Default four chunks (bounded by 134,217,728 total synthetic instructions). Timings cannot independently isolate GPU memory latency, and the test remains 256 bytes/lane, not a real GBA memory map or hunt. No native mGBA integration or RC10 changes.
