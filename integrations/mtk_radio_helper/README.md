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
