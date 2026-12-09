# 3.0 release readiness (B76 baseline)

The B76 preset/queue build at 942d047fe96625da38c3dd749a8cc7984a4c6f40 passed GitHub CI and the maintainer reported that it works. B75 also passed CI and physical testing. This is staging only, not B80 completion.

- B77–B79 have been implemented in the B79 development branch, but require successful CI and physical multi-instance/team validation. Do not advertise unverified features as shipped. Managed windows use independent local profiles and fixed screening-worker caps; team builder queues acquisition, not evolution, moves or EV training.
- Staging installer adds the two allowlisted native executables, their license notices, and SHA-256 manifest, runs native identity/self-tests, full Python regression tests, and Windows installation/provisioning tests. Existing metadata exclusion and private-distribution warning remain in force.
- Public publication requires documented third-party distribution review (including game-derived constants, compatible metadata retrieval, branding, source/notice obligations for upstream and mGBA). See app/THIRD_PARTY_REVIEW.md. A public repository does not establish those permissions.
- Clean PC first launch and migration from v2.5.91 need physical verification. Keep backups and compare saved collection before and after. Confirm ordinary update check and actual signed installer migration; do not publish an untested feed.
- The offline publisher signing key must stay on the maintainer's computer. Staging intentionally emits no latest.json or unsigned feed. Once clearance and release scope are established, prepare and validate a dedicated publishable package and sign its exact manifest offline; do not disable verification or replace the existing stable feed with an unsigned package.
- No public release/tag or stable-branch change is made by this staging workflow.
