# MT7922 ownership prototype — compile only

This separate GPL-2.0-only extension targets NekoDrop source commit
b8173a9ac5766c9a1c46d295ccb93404c7dcbef2
(https://github.com/zheznanohana/nekodrop).
It is not linked into the PokeBot Python application. The CI job copies the
extension into the upstream service project and compiles it. No executable is
published, installed or run. The upstream project and extension are GPL-2.0-only;
any future binary distribution must include corresponding source, notices and
license, plus review of the radio/driver/firmware distribution terms.

The prototype reuses the upstream device takeover and original-driver restore
functions, launches only the MT7922 daemon, verifies its pipe owner and HELLO,
requests graceful shutdown, then verifies driver and WLAN connection. It does
not start AirDrop or provide Nintendo LDN or any transmit commands.

Before a hardware entrypoint is enabled: verify signed driver and executable
hashes, secure and verify backup path, use an independently supervised
LocalSystem lease with cancellation and durable recovery ownership, review
partial launch failures and pending bind handling, isolate installed service
configuration and privileges, test crash and off-bus recovery, and verify
radio behavior on authorized private hardware. The helper method is currently
not invoked by Program.cs. No manual driver changes are requested.

The radio daemon now receives its own upstream --run-for 15 deadline, in addition to the graceful quit request. This is a best-effort in-daemon timer, not a hard watchdog or crash recovery guarantee. Process ownership is retained before launch and output capture. A launch exception is treated as uncertain; no forced termination or unconfirmed rebind. Added standalone offline policy tests for exact manifest membership and fail-closed recovery decisions. The policy tests do not yet verify actual Windows package signatures or provision a trusted manifest. A hardware entrypoint remains disabled.

Optional standalone read-only Verify-AllyRadioBackup.ps1 compares the existing backup with a fresh export of the exact active Windows-reported signed MediaTek driver. It reports missing, changed, or additional files and removes the temporary export. This does not authenticate the helper or its radio binaries, secure a privileged staging directory, prove firmware rollback, or authorize hardware launch. CI checks PowerShell syntax only; hardware execution is not yet verified.

The prototype records an admin-protected local recovery journal with transaction stages, owner PID, radio PID when known, and the original INF basename. It clears the journal only after verified driver restoration and WLAN reconnection. Journal records are historical evidence, not proof that a process has exited or DMA has stopped; an interrupted session remains blocked pending review. No recovery automation or live entrypoint is enabled.

Independent recovery observation guard is now compiled and exercised with real harmless subprocess fixtures. It retains the worker process handle, distinguishes timeout, failed exit, and independently confirmed clean exit; malformed or residual recovery journals block success. The guard deliberately has no hardware recovery callback or driver-changing action. No hardware launch or automatic crash recovery is enabled.

Read-only exact-adapter restoration verifier captures the original adapter identity before acquisition and checks the same OEM INF, provider, service, healthy vendor binding, local pending-bind state, radio process absence and adapter WLAN connectivity after recovery. These checks supplement, not replace, positive firmware shutdown evidence. The recovery journal remains on any verification failure. Exhaustive Boolean evidence tests run in CI. No physical entrypoint is enabled.

Runtime package trust: independent RSA-PSS/SHA-256 manifest signature verification with a separately provisioned public key, exact file membership/hash checks, pinned upstream revision, bounded metadata and reparse-point refusal. CI uses only ephemeral fixture keys and harmless files. No publisher key is provisioned and the verifier is not yet wired to a physical launch entrypoint. A valid manifest is not proof of Windows driver signing or safe ACLs; protected staging and catalog checks remain necessary. Compile-only workflow now isolates ServiceConfig.Folder under ProgramData/PugN-MT7922-Bench. Other upstream hard-coded paths still need review before live execution.
