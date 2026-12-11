/* SPDX-License-Identifier: GPL-2.0-only */
#pragma once
#include "PugNRingStorage.h"
#include "PugNStopMmio.h"

/* Compile-only WDF device shell. Intentionally no DriverEntry or INF.
 * No queues, no user interface, no firmware download or radio start.
 * Do not link/bind to physical hardware until PnP/PCI isolation review. */
_IRQL_requires_(PASSIVE_LEVEL)
NTSTATUS PugNCreateBenchDevice(_Inout_ PWDFDEVICE_INIT DeviceInit);
