# Physical activation gate (not cleared)

Baseline: successful build 48892946653. Windows 3.1.0 release is unchanged.

The current bench is intentionally non-installable. Never activate its DMA
rings or send firmware just because WDK compilation or simulated tests pass.

## Evidence required before a first physical DMA-active session

1. Device-scoped DMA remapping verified on the *actual* RC72LA / 14c3:0616
   host, not inferred from the global Kernel DMA Protection indicator, a
   Windows configuration checkbox, or WDF common-buffer success. A supported
   Windows driver model, DMA-remapping compatibility and signed packaging are
   needed. Consult Microsoft's DMA remapping guidance and validate the actual
   platform. No disablement of HVCI, Secure Boot or IOMMU.
2. Kernel owner must drain and synchronize all work before power-down,
   stop DMA and confirm readbacks while hardware access is still valid.
   Review framework DMA callbacks and self-managed I/O sequencing; D0Exit
   alone is insufficient. Surprise removal may force resource destruction
   even if prior stop evidence is absent. Need reviewed platform isolation
   or a supported bus-level mechanism that proves stale DMA cannot target
   released memory, including a lost device and forced teardown.
3. Firmware files must be the exact approved MT7922 ROM patch
   WIFI_MT7922_patch_mcu_1_1_hdr.bin and RAM WIFI_RAM_CODE_MT7922_1.bin from
   a lawful known source. Pin exact SHA-256 and chip/revision compatibility
   in a trusted, independently reviewed package. Do not allow a user to
   provide arbitrary firmware or MCU addresses. No approved hashes or
   firmware bytes are supplied in this commit; parser success is structural
   only. Test against authentic images before approving the format assumptions.
4. Implement a bounded kernel-owned MCU and firmware transport (descriptor
   publication, queue ownership, matching MCU responses, patch semaphore
   release, download completions and ROM-init checks). Enforce the approved
   device address policy and independent response validation. The current
   startup transition policy does not send commands or establish these facts.
5. Review passive US 2.4 GHz / 20 MHz channel 1–11 regulatory configuration,
   calibration and MAC initialization. No transmission or automatic
   selection until separate real-hardware protocol and regulatory validation.
6. Recovery test plan: dedicated host, verified OEM driver backup, independent
   connectivity, no concurrent radio owner, documented reboot recovery.
   Obtain physical normal stop/restore evidence before any reviewed failure
   injection. No force-rebind after ambiguous DMA stop.

References:
- https://learn.microsoft.com/en-us/windows-hardware/drivers/pci/enabling-dma-remapping-for-device-drivers
- https://learn.microsoft.com/en-us/windows-hardware/drivers/wdf/supporting-power-management-for-dma-devices
- https://learn.microsoft.com/en-us/windows-hardware/drivers/wdf/surprise-removal-sequence
- https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/wdfdevice/nc-wdfdevice-evt_wdf_device_d0_exit

No activation authorization or physical test instruction is issued here.
If platform isolation cannot be established using supported mechanisms,
keep ESP32 as the stable Windows backend rather than force experimental
hardware acquisition.

## Target platform evidence and mandatory policy query

User-observed target RC72LA with MT7922 PCI 14c3:0616: Windows 11 build 26300, UEFI, Secure Boot on, Kernel DMA Protection on, VBS running and hypervisor-enforced code integrity enabled. The OEM Wi-Fi device was healthy but DEVPKEY_Device_DmaRemappingPolicy returned Empty. This establishes system-level capability, not device-specific enforcement. No personal identifiers or device instance path retained. Microsoft documents the per-device INF opt-in for Windows 11 24H2 and later; future reviewed packaging must use the appropriate supported mechanism, not a registry modification to the OEM driver. The current unbindable shell now queries the actual stack with WdfDeviceQueryPropertyEx and refuses allocation unless the property is exactly INT32 value 2. A successful query establishes only reported compatibility, not isolation at teardown; the full physical activation gate remains closed. No INF, installation or activation is provided.

References: https://learn.microsoft.com/en-us/windows-hardware/drivers/install/devpkey-device-dmaremappingpolicy ; https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/wdfdevice/nf-wdfdevice-wdfdevicequerypropertyex ; https://learn.microsoft.com/en-us/windows-hardware/drivers/pci/enabling-dma-remapping-for-device-drivers .

## Resume review (3.1.1 released)

Host-only run 48900995778 passed including WDK object compilation. Microsoft DMA remapping documentation confirms GUID {83da6326-97a6-4088-9453-a1923f573b29}, PID 18, and INT32 policy 2 means driver compatibility, not proof of teardown isolation. The target OEM stack previously reported an empty property; no hardware activation is authorized.

Pinned NekoDrop mtk_dev.cpp lines 858–1030 match responses on packet type/flag and sequence and read semaphore status at offset 32. Linux mt7921/mcu.c at 858fd168a95c5b9669aac8db6c14a9aeab446375 uses the special byte for PATCH_SEM_CONTROL and PATCH_FINISH_REQ, but its general legacy response path does not establish a command echo or a generic status field. Consequently a generic raw reply decoder cannot safely fabricate PugNMcuReply.command/status. Keep the exchange adapter unimplemented until authentic ROM reply schemas, packet lengths, status semantics and queue completion are independently established. Reference: https://kernel.googlesource.com/pub/scm/linux/kernel/git/torvalds/linux/+/858fd168a95c5b9669aac8db6c14a9aeab446375/drivers/net/wireless/mediatek/mt76/mt7921/mcu.c .

The portable transaction coordinator now also rejects callbacks returning success at or beyond their own deadline, backward clocks and cancellation during every operation. This is defense in depth, not a mechanism to interrupt a blocked kernel callback. No radio traffic, DMA publication, driver binding or stable release changes.

## Host-only receipt accounting

Run 48912842977 passed the earlier coordinator tests and WDK compilation. PugNReceipt is a separate, serialized, one-pending-operation bookkeeping reference for an eventual kernel owner. A command requires independently established TX completion and a schema-verified response; scatter requires exact completed length. Either completion order is supported. Duplicate, stale, malformed or unverified evidence, overlapping requests, ticket overflow and close while pending are terminal. It does not establish actual descriptor completion, packet provenance, response format, DMA isolation, or quiescence. No callbacks are connected to the live device shell or the existing firmware coordinator yet; software tickets cannot distinguish delayed physical responses without an independently reviewed receive path. No driver is installable. Tests use synthetic receipts only. Stable 3.1.1 remains unchanged.

## Integrated synthetic completion evidence (next batch)

Run 48913627995 passed the separate receipt ledger and WDK objects. The firmware coordinator now creates one ledger entry before each command or scatter, requires matching software receipt, exact completed byte count and independently verified TX evidence; command retirement also requires independently verified response schema and matching sequence/command. On timeout, malformed evidence or other failure, the ledger closes without clearing an uncertain operation. The callback evidence is explicitly synthetic in the fixtures and cannot authorize any physical operation. A future implementation cannot infer a command echo/status from the request or claim a software ticket proves hardware completion. Authentic response evidence remains absent, as does device-specific teardown isolation. Expanded read-only OEM inventory reports property type and OEM signing status without displaying device IDs or touching the installed driver. No new hardware path, no binding, no radio traffic, and no stable 3.1.1 changes.

## Authentic reference-file structural inspection

Run 48914856659 passed the integrated synthetic transaction tests and WDK compile. The new isolated Ubuntu CI job downloads the two MediaTek-submitted MT7922 Wi-Fi reference images at linux-firmware revision 2452612955cd7fd31f4cca30f129b9b9959c8da5 (2026-10-30 author date). Their published Git blob identities and lengths are pinned in inspect_reference_firmware.py. It rejects mismatches, reports SHA-256 for review and executes only our host structural parser against the files. Temporary files are deleted and no binary artifact is uploaded. A parser rejection is an explicit failed compatibility check, not permission to weaken bounds. The snapshot is selected for reproducible comparison, not a recommendation to flash the newest or a Windows-qualified image. Reference: https://kernel.googlesource.com/pub/scm/linux/kernel/git/firmware/linux-firmware/+/2452612955cd7fd31f4cca30f129b9b9959c8da5 . This is not authenticity attestation by a device, revision compatibility, approval for Windows use or firmware distribution, a trusted activation allowlist, nor response-schema evidence. No hardware activation, device access, driver signing or changes to stable 3.1.1. Device-specific remapping, forced teardown, firmware approval and physical command semantics remain mandatory blockers.

## Reference inspection finding

Run 48915341171: portable and WDK jobs passed; both reference files matched their pinned blob identity and size. The 137632-byte patch passed structural preflight (one region); the 1233748-byte RAM image was rejected. This is a real compatibility finding, not an acquisition or compilation failure. Pin the SHA-256 values observed in that run for research reproducibility only and report bounded trailer/region metadata and failed structural conditions without exposing addresses or payload contents. The Linux mt76 reference (https://kernel.googlesource.com/pub/scm/linux/kernel/git/torvalds/linux/+/aa5e9884a2d63aa20fc3396d369382c1ecd16109/drivers/net/wireless/mediatek/mt76/mt76_connac_mcu.h) confirms the 36-byte trailer and 40-byte region layout; exact rejection cause requires the actual metadata. Do not weaken structural checks or mark the failed test as passing. No runtime or physical activation change.

## RAM release-info compatibility correction

Run 48915808113: all six RAM regions passed individual bounds and feature checks (five downloadable); the sum of region lengths was 1,233,328 bytes, with the region table at 1,233,472, leaving 144 bytes. The Linux mt792x release-info reader documents a 16-byte prefix followed by a four-byte little-endian record envelope and length/padding-bounded nested records. Reference: https://lkml.iu.edu/2610.2/09231.html and https://github.com/openwrt/mt76/blob/master/mt792x_core.c . Extend the structural parser for format version 2 / flag 1 only: require the outer length to exactly match the bounded nonempty gap (at most 4096 bytes) and every nested header, payload and padding to stay within it. Treat record bodies as opaque metadata, never as downloadable bytes or permission to enable a feature. This strict envelope assumption still needs confirmation against the pinned image; CI reports only record sizes/tags and rejects unknown structure. Add synthetic positive and negative cases. No hardware, transport, DMA, activation, signing or stable release changes.

## Bounded release-info suffix correction

Run 48921501161: WDK and portable tests passed; authentic RAM remained rejected because its 144-byte metadata area contains a 16-byte prefix, 4-byte envelope header, 108 bytes of well-bounded records (tag 1 length 82 pad 2; tag 4 length 16 pad 0), and a final 16-byte opaque suffix. Linux mt792x_get_offload_capability bounds declared record length by the available space, rather than requiring equality (https://kernel.googlesource.com/pub/scm/linux/kernel/git/ath/ath/+/dbd94b9831bc52a1efb7ff3de841ffc3457428ce/drivers/net/wireless/mediatek/mt76/mt792x_core.c). Our conservative research parser now permits only no suffix or the observed 16-byte suffix, with nested records still bounded by their declared envelope. No interpretation of suffix semantics is asserted; all metadata is excluded from download plans. Synthetic tests reproduce the reported lengths and reject unknown suffix sizes and record overruns. CI must still confirm the real reference image. No approval of firmware execution, physical radio access, or DMA isolation follows from this structural check. Stable 3.1.1 unchanged.

## Reference image transfer rehearsal

Run 48921801864 passed all three jobs: both pinned reference images passed structural preflight; the RAM plan has five downloadable regions and one non-download region. The new host-only rehearsal uses the same verified temporary files and compares coordinator output with the observed region lengths/offsets: one patch and five RAM regions, 892880 downloadable bytes, 220 chunks, ten commands, one simulated ready operation. Test every one of the 231 operation failure positions, refuse retries, and check every scatter byte against the expected source slice. All command responses and transfer-completion evidence are synthetic. This proves neither actual command wire semantics nor timing, authenticity, physical address policy, DMA ownership or device-specific teardown isolation. The host rehearsal is not included in the WDK objects or shipped. No driver binding, hardware activation or stable release changes.

## Hardware-evidence handoff after successful reference rehearsal

Run 48922316920 passed all three jobs, including the pinned-image host rehearsal (220 chunks, 10 commands, 231 injected failures) and WDK compilation. This exhausts the current hardware-independent evidence for the coordinator. The actual Windows device-specific isolation and ROM response schemas are still not established. Microsoft documents that an unavailable DMA Remapping Policy property means the current driver does not support remapping (https://learn.microsoft.com/en-us/windows/security/information-protection/kernel-dma-protection-for-thunderbolt). The previously observed OEM Empty property is not grounds to override the OEM INF or presume replacement-driver compatibility. The documented per-device opt-in on Windows 11 24H2+ (https://learn.microsoft.com/en-us/windows-hardware/drivers/pci/enabling-dma-remapping-for-device-drivers) is a future packaging prerequisite, not physical proof. No installable test driver is authorized.

Collect-LinuxReferenceEvidence.sh is a nonprivileged, read-only inventory for the already tested disposable Ubuntu live environment. It reports stock mt7921e presence, kernel and PCI revision, firmware-version line if available, hashes of uncompressed contents of standard on-disk firmware files, and available MT76 tracepoint names if readable. It never enables tracing, loads/unloads a driver, mounts filesystems, changes Wi-Fi or reads keys, packet contents, SSIDs, addresses or Windows partitions. Disk hashes are not a measurement of the firmware loaded into the device. Tracepoint availability is not proof of command response semantics. The next step is to compare these facts with the CI reference and assess whether the stock driver supports a bounded observation method. If it does not, separately review a suitable reference instrumentation design and hardware lab before any native Windows DMA-active trial. No change to the stable 3.1.1 release or hardware activation status.

## Windows-only readiness and fallback hardening

Run 48922796024 passed; the live Linux inventory can be deferred until the user has their USB media. Read-only Windows PnP inventory now reports typed OEM DMA policy evidence for exact PCI 14C3:0616. A healthy single RC72LA target is a candidate only, even when the OEM policy reports compatibility. Explicit gates distinguish device isolation, forced teardown safety, approved firmware and physical response schemas from later RF and trade verification. The UI displays the reported policy and continues using the existing ESP32 route. Remove the speculative native route selected by a caller-controlled readiness boolean: no native provider is registered, so no inventory or flag can enable it. Normalize and validate candidate COM names without opening ports. Host policy tests cover missing/malformed policy, duplicate devices, unsupported ID, and forged readiness. Microsoft reference https://learn.microsoft.com/en-us/windows-hardware/drivers/install/devpkey-device-dmaremappingpolicy . No release build, installer, driver activation or change to published 3.1.1. The research branch is not a maintenance release branch; later integration must be applied to the then-current stable code and tested. No physical Windows evidence is inferred from CI.
