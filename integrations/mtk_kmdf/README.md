# MT7922 adapter-free Windows research — device-owned DMA

## Baseline and decision

Stable PokeBot Turbo v3.1.0 is published at d5ad5f2d5db5674237a0f5c51955d8140926e0e2. This separate research branch must not alter the stable installer or update feed. Existing ESP32 trading remains the production path.

The pinned NekoDrop b8173a9ac5766c9a1c46d295ccb93404c7dcbef2 implementation is useful for protocol/radio reference, but not a safe crash-recovery foundation for this product.

- mtkradio/src/mtk_dma.cpp allocates user-process AWE physical pages and programs their physical addresses into MT7922 rings. Normal destruction returns those pages. Windows also reclaims process resources on termination. Keeping a process handle, journal or cooperative stdin shutdown does not preserve those pages after a crash.
- driver/regproxy/regproxy.c RpEvtFileCleanup replays register operations without verified idle/reset status. It is a UMDF register proxy, not a kernel DMA owner. A process crash or forced device removal must not be treated as clean DMA shutdown.
- mtkradio/src/mtk_dev.cpp MtkDevice::close waits for DMA idle and WFSYS reset on the normal path. Its current ring allocation also programs hardware incrementally; that must be split into an allocation-only phase and a later publication phase. Do not equate log lines or driver reappearance with verified DMA quiescence.
- kdriver/kdma.cpp shows a WDF common-buffer approach, but kdriver/nekodrop-wlan.inf supports Intel, not our MediaTek device. Do not bind the Intel driver to MT7922 or claim its DMA/power lifecycle transfers unchanged.

Microsoft references:
- https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-virtualfree (process resource cleanup)
- https://learn.microsoft.com/en-us/windows-hardware/drivers/wdf/using-common-buffers
- https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/wdfdmaenabler/ne-wdfdmaenabler-_wdf_dma_profile
- https://learn.microsoft.com/en-us/windows-hardware/drivers/wdf/supporting-power-management-for-dma-devices

## Implemented in this revision

PugNDmaArena.c/.h: initial internal KMDF allocation component using a device-parented 32-bit DMA enabler and WDF common buffers. It validates the entire device logical address span, page alignment, length, total allocation and count; zeroes buffers; and provides a one-way seal. No arbitrary user-supplied physical address, direct user mapping or free-after-publication method. It does not program registers. The cap of 16 MiB, 64 KiB per buffer, 4096 objects is a conservative initial design choice pending actual ring-layout accounting and physical validation. This is new uncompiled source, not a signed driver or a working replacement for the existing user-mode allocator.

## Next integrated engineering milestones

1. Build the KMDF component with a matching supported WDK; use compiler warnings/static analysis and review framework object lifetime. No installation or INF yet. Audit each MT7922 ring and allocation call; preallocate complete bounded layout without writing BAR/ring registers. Keep firmware/control plane in a kernel-owned lifecycle or narrowly scoped broker, never expose arbitrary DMA/MMIO to an untrusted client.
2. Implement an actual kernel ownership controller with explicit prepared/active/stopping/quiesced/fault states, serialized control and power/PnP callbacks. Stop scheduling and queue submissions before shutdown, then confirm chipset DMA idle and firmware/reset completion. Define normal stop, service crash, suspend, restart, surprise removal and bus-off behavior. WDF buffer lifetime by itself is not proof that a device cannot DMA on removal; require reviewed bus-level isolation and proper PnP teardown. If uncertain, refuse handback or retry; do not force-kill/rebind or disable HVCI/IOMMU.
3. Build a narrowly scoped, authenticated service interface for raw receive and station/control operations. No generic BAR/PFN interface. Independent recovery evidence must originate from the owner, not the client. Keep physical acquisition disabled until reviewed signed driver package, recovery path and rollback are available.
4. On a dedicated test host with backed-up original driver and independent connectivity, validate passive discovery, repeated normal restores, power transitions and reviewed fault injection; only after those pass validate selected-peer association, LDN auth, CCMP/replay, real FRLG trade and normal Wi-Fi restoration. No automatic device selection before successful hardware verification.

## Current boundary

No WDK compilation, kernel signing, driver installation, physical bench execution or native Windows trading has been completed in this revision. The earlier raw reference remains useful for protocol compilation but is not an authorized physical backend. PugNDmaArena alone is not crash recovery. The public stable release and ESP32 backend are unchanged.

## Ring preallocation and lifecycle core

The exact full ring counts are TX data 256, TX MCU 64, TX FWDL 64, RX MCU 16, RX MCU WA 128 and RX data 512. The new allocation-only component prepares six descriptor arrays (16-byte descriptors), 1,040 packet pages, a 16 KiB aligned TX metadata slab (256 x 64 bytes), and 256 reserve pages. That is 1,303 WDF common-buffer objects and 1,307 4 KiB pages (5,353,472 bytes), under the arena cap. These are allocation costs only, not a throughput estimate. All allocation must succeed before sealing. No descriptors are populated or registers written yet; future kernel owner must initialize them and explicitly publish the rings. No BA is enabled by allocating reserve pages.

PugNLifecycle.h is the shared one-shot transition policy, not a live driver or independent evidence collector. Marks publication as potentially active before any register write, stops submissions on stop, faults on failed evidence or removal, and never reactivates a stopped/faulted context. Actual serialization, queue drain, register readback, timeouts, bus safety and WDF PnP callbacks must still be implemented. The five stop facts cannot be accepted from a client. Quiesced is one prerequisite for handback, not permission for teardown.

The isolated host-only workflow compiles the shared portable C headers with strict warnings and tests every allocation failure position plus 160 shutdown evidence/reason combinations and removal during stop. It neither compiles the WDF source against WDK nor signs, binds or runs a driver. No release artifact is generated.

## WDK object compilation gate

The host-only run 48810748040 passed all 1,303 allocation failure positions and 160 stop cases. Add a second job that restores the pinned official Microsoft.Windows.WDK.x64 10.0.26100.6584 package, requires matching 26100 SDK headers on a Windows 2025 runner, and compiles PugNDmaArena.c and PugNRingStorage.c as x64 kernel C objects with warnings as errors. The compile script must fail if the real headers or object outputs are missing; no stub headers, user-mode substitute, driver link, INF, driver signing, install, or artifact publication. The WDK toolchain path is not yet verified by an actual run. Also invalidate a previously clean stop on removal, preventing stale evidence from surviving a PnP removal notification. No new hardware I/O has been implemented.

## Bounded MT7922 shutdown sequence

Run 48887663193 passed actual WDK x64 object compilation of the allocator and ring storage with KMDF 1.35, as well as the portable tests. The new PugNStop.c sequences the reference chipset's interrupt masking, DMA disable and idle checks, WFDMA reset, WFSYS reset and ROM-init confirmation, with fresh post-reset checks. A failed callback, missing/invalid readback, busy timeout, stalled clock or DMA re-enable faults the lifecycle. The loop iteration limit is independent of the monotonic clock. Normal stop is not proof of safe surprise removal. Callbacks are internal trusted contracts only, not an implemented register adapter: the real kernel owner must supply bounded queue/interrupt drain, serialized register mapping, power and removal synchronization, and timing primitives. The sequence has not been executed on hardware; hardware-specific register readback behavior, post-reset defaults and PCIe isolation still need validation. No driver is linked, installed or published. The WDK job now compiles this source as an object and the portable job runs simulated register fault fixtures.

## Hardware stop adapter and unbindable WDF power/PnP shell

The preceding run 48890544843 passed both WDK compilation and the host fixtures. This batch introduces PugNStopMmio.c, which connects the stop sequencer to actual kernel register access primitives, fixed MT7922 register mappings, verified L1 remap, firmware ownership refusal, 7922 chip ID confirmation, precise interrupt-time clock and passive-level delays. The callback owner closes submissions and only accepts a poll-only context with no outstanding work. This is not a complete future datapath drain. A failed readback or remap invalidates the result. No radio activation or arbitrary external register operations exist.

PugNBenchDevice.c creates an internal KMDF context and registers PrepareHardware/ReleaseHardware/D0Entry/D0Exit/SurpriseRemoval callbacks. It checks PCI 14c3:0616 and exact 1 MiB BAR0 raw/translated resource pairing, maps only that resource, prepares device-owned DMA on first D0 entry, and initializes TX/RX descriptor memory before seal. A wait lock serializes the callbacks, and surprise-removal sets a refusal latch before taking the lock. The shell has no DriverEntry, INF, registered queues, interrupt handlers, firmware upload, device interface, publication path, or radio-start path. It is intentionally not linkable/installable as a driver package. Its active-state shutdown branch is unreachable until a future reviewed activation implementation. PnP removal can still force teardown; a lock, refusal latch or D0Exit return code cannot establish PCI bus-level DMA isolation. Do not make an installable package until that design is reviewed. The first D0 exit is terminal; no wake/restart support yet.

Compile the two new kernel objects with the same pinned WDK. The exact hardware register behavior, config/BAR resource assumptions, and real PnP behavior are unverified. No live hardware access is performed by CI. The stable 3.1.0 branch and release feed remain unchanged.

## Firmware preflight and startup ordering

Build 48892946653 passed all WDK objects and existing host fixtures. This batch adds a structurally bounded parser for the pinned reference's MT7922 ROM patch (96-byte header, 64-byte BE sections) and RAM image (36-byte trailer, 40-byte LE regions). It validates offsets, sizes, metadata boundaries and overflow, and refuses unsupported flags and multiple override addresses. Strict parsing may reject legitimate variant images; test actual reviewed firmware before finalizing. The plan does not authenticate firmware or permit device writes. No firmware binaries or hashes are bundled.

PugNBootPlan.h provides one-way staged startup policy and requires all seven owner facts, including isolation and recovery review. It is not wired to the live bench; no actual startup callbacks or MCU transport are implemented. The new host fixture covers malformed/truncated synthetic images, all 128 precondition combinations, ordering and each startup failure. WDK compiles the firmware parser alongside the previous objects. See PHYSICAL-ACTIVATION-GATE.md for the unresolved mandatory hardware conditions. No driver entrypoint, INF or hardware activation has been added.

## Firmware transport coordinator and host evidence

Build 48894344623 passed. The new firmware-only coordinator builds legacy MCU command frames, revalidates both complete plans, sequences ROM patch semaphore/region transfer/finish/release and RAM region transfer/start/ready, bounds individual operations and overall session, and faults on mismatched normalized replies or uncertain completion. A conservative no-sequence-reuse policy limits the first epoch to 15 MCU commands and rejects larger plans before transmission. This may reject genuine images and must be revisited with authentic approved firmware and response semantics. The exchange/scatter/ready callbacks remain unimplemented at the real hardware layer; fixtures do not establish real RX parsing, DMA completion or firmware authenticity. No active radio path or driver entrypoint is added. The owner must establish actual digest and address policy, isolation and ring readiness before any call; no such owner is present. The initial transport is compile-only and synthetic.

Check-OemRadioPolicy.ps1 performs read-only Windows OEM radio inventory, including Microsoft DEVPKEY_Device_DmaRemappingPolicy. A value 2 denotes remapping capability of the currently installed driver stack, not proof of safe replacement-driver teardown. Missing/0 or 1 does not establish enforced remapping. The report never authorizes acquisition. See https://learn.microsoft.com/en-us/windows-hardware/drivers/install/devpkey-device-dmaremappingpolicy . Host evidence is the next meaningful dependency; avoid more speculative hardware builds until it is reviewed.

The bench D0 entry now refuses DMA allocation if the actual device's read-only remapping capability property is missing, malformed or not INT32 value 2. This is a necessary prerequisite only, not activation authorization. See PHYSICAL-ACTIVATION-GATE.md. No installable driver has been added.
