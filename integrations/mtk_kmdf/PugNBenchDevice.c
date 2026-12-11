/* SPDX-License-Identifier: GPL-2.0-only
 * Isolated KMDF power/PnP shell. NO device binding entrypoint.
 * BAR mapping uses a raw/translated resource pair corresponding to PCI
 * BAR0, not the largest memory resource or caller-provided address.
 */
#include "PugNBenchDevice.h"
#include <devpkey.h> /* device-scoped DMA remapping policy */
#include <wdmguid.h> /* GUID_BUS_INTERFACE_STANDARD */

typedef struct _PUGN_BENCH_CONTEXT {
    PUGN_RING_STORAGE Storage;
    PUGN_STOP_MMIO Mmio;
    WDFWAITLOCK Lock;
    BOOLEAN PreparedOnce;
} PUGN_BENCH_CONTEXT;
WDF_DECLARE_CONTEXT_TYPE_WITH_NAME(PUGN_BENCH_CONTEXT,PugNGetBench)
static EVT_WDF_DEVICE_PREPARE_HARDWARE PugNPrepareHardware;
static EVT_WDF_DEVICE_RELEASE_HARDWARE PugNReleaseHardware;
static EVT_WDF_DEVICE_D0_ENTRY PugND0Entry;
static EVT_WDF_DEVICE_D0_EXIT PugND0Exit;
static EVT_WDF_DEVICE_SURPRISE_REMOVAL PugNSurpriseRemoval;

/* Query PCI bus interface instead of hard-coded physical address mapping.
 * The interface is released after reading the first 32 config bytes.
 * This is compile-only: PCI resource pairing still needs actual validation. */
static NTSTATUS mapBar0(WDFDEVICE device,WDFCMRESLIST raw,WDFCMRESLIST translated,
                        PUGN_STOP_MMIO *m)
{
    BUS_INTERFACE_STANDARD bus;
    UCHAR config[32];
    ULONG count,i,low,high=0,got;
    ULONGLONG base;
    PCM_PARTIAL_RESOURCE_DESCRIPTOR a,b,selected=NULL;
    NTSTATUS status;
    RtlZeroMemory(&bus,sizeof(bus));
    status=WdfFdoQueryForInterface(device,&GUID_BUS_INTERFACE_STANDARD,
        (PINTERFACE)&bus,sizeof(bus),1,NULL);
    if (!NT_SUCCESS(status)) return status;
    if (!bus.GetBusData || !bus.InterfaceDereference) {
        if (bus.InterfaceDereference) bus.InterfaceDereference(bus.Context);
        return STATUS_DEVICE_CONFIGURATION_ERROR;
    }
    got=bus.GetBusData(bus.Context,PCI_WHICHSPACE_CONFIG,config,0,sizeof(config));
    bus.InterfaceDereference(bus.Context);
    if (got!=sizeof(config) || config[0]!=0xc3 || config[1]!=0x14 ||
        config[2]!=0x16 || config[3]!=0x06 || (config[14]&0x7fu)!=0)
        return STATUS_DEVICE_CONFIGURATION_ERROR;
    RtlCopyMemory(&low,config+0x10,sizeof(low));
    if (low&1u) return STATUS_DEVICE_CONFIGURATION_ERROR;
    if ((low&6u)==4u) RtlCopyMemory(&high,config+0x14,sizeof(high));
    else if ((low&6u)!=0) return STATUS_DEVICE_CONFIGURATION_ERROR;
    base=((ULONGLONG)high<<32)|(low&0xfffffff0u);
    if (!base || base==0xfffffffffffffff0ULL || (base&0xfffffu))
        return STATUS_DEVICE_CONFIGURATION_ERROR;
    count=WdfCmResourceListGetCount(raw);
    if (count!=WdfCmResourceListGetCount(translated))
        return STATUS_DEVICE_CONFIGURATION_ERROR;
    for (i=0;i<count;++i) {
        a=WdfCmResourceListGetDescriptor(raw,i);
        b=WdfCmResourceListGetDescriptor(translated,i);
        if (!a || !b) return STATUS_DEVICE_CONFIGURATION_ERROR;
        if (a->Type==CmResourceTypeMemory &&
            (ULONGLONG)a->u.Memory.Start.QuadPart==base) {
            if (selected || b->Type!=CmResourceTypeMemory ||
                a->u.Memory.Length!=0x100000u || b->u.Memory.Length!=0x100000u)
                return STATUS_DEVICE_CONFIGURATION_ERROR;
            selected=b;
        }
    }
    if (!selected) return STATUS_DEVICE_CONFIGURATION_ERROR;
    m->Bar0=(PUCHAR)MmMapIoSpaceEx(selected->u.Memory.Start,
                                  selected->u.Memory.Length,PAGE_READWRITE|PAGE_NOCACHE);
    if (!m->Bar0) return STATUS_INSUFFICIENT_RESOURCES;
    m->BarLength=selected->u.Memory.Length;
    m->ExactPciIdentity=TRUE;
    return STATUS_SUCCESS;
}
static NTSTATUS PugNPrepareHardware(WDFDEVICE device,WDFCMRESLIST raw,WDFCMRESLIST translated)
{
    PUGN_BENCH_CONTEXT *c=PugNGetBench(device);
    NTSTATUS status;
    WdfWaitLockAcquire(c->Lock,NULL);
    if (c->PreparedOnce || c->Mmio.Bar0 ||
        InterlockedCompareExchange(&c->Mmio.Removed,0,0)!=0) {
        WdfWaitLockRelease(c->Lock); return STATUS_INVALID_DEVICE_STATE;
    }
    c->PreparedOnce=TRUE;
    status=mapBar0(device,raw,translated,&c->Mmio);
    /* No register access, firmware upload or DMA ring programming. */
    WdfWaitLockRelease(c->Lock);
    return status;
}
/* Policy capability is one necessary condition, never proof of isolation.
 * Query the current device stack, not a user-supplied value or global
 * Kernel DMA Protection status. Do not write the device property. */
/* Microsoft documents this system property as
 * {83da6326-97a6-4088-9453-a1923f573b29}, PID 18:
 * https://learn.microsoft.com/windows-hardware/drivers/pci/enabling-dma-remapping-for-device-drivers
 * Local constant avoids depending on SDKs that omit the named declaration.
 */
static const DEVPROPKEY PugNDmaRemappingPolicyKey = {
    {0x83da6326,0x97a6,0x4088,{0x94,0x53,0xa1,0x92,0x3f,0x57,0x3b,0x29}},
    18
};
static NTSTATUS requireRemappingPolicy(WDFDEVICE device)
{
    WDF_DEVICE_PROPERTY_DATA property;
    DEVPROPTYPE type=0;
    ULONG required=0;
    LONG value=0;
    NTSTATUS status;
    WDF_DEVICE_PROPERTY_DATA_INIT(&property,&PugNDmaRemappingPolicyKey);
    status=WdfDeviceQueryPropertyEx(device,&property,sizeof(value),&value,&required,&type);
    if (!NT_SUCCESS(status)) return status;
    if (required!=sizeof(value) || type!=DEVPROP_TYPE_INT32 || value!=2)
        return STATUS_NOT_SUPPORTED;
    return STATUS_SUCCESS;
}
static NTSTATUS PugND0Entry(WDFDEVICE device,WDF_POWER_DEVICE_STATE previous)
{
    PUGN_BENCH_CONTEXT *c=PugNGetBench(device);
    NTSTATUS status=STATUS_INVALID_DEVICE_STATE;
    UNREFERENCED_PARAMETER(previous);
    WdfWaitLockAcquire(c->Lock,NULL);
    if (c->Mmio.Bar0 && c->Mmio.ExactPciIdentity &&
        !c->Mmio.InD0 && c->Storage.Lifecycle.phase==PugnEmpty &&
        InterlockedCompareExchange(&c->Mmio.Removed,0,0)==0) {
        status=requireRemappingPolicy(device);
        if (!NT_SUCCESS(status)) {
            c->Storage.Lifecycle.phase=PugnFault;
            WdfWaitLockRelease(c->Lock);
            return status;
        }
        c->Mmio.InD0=TRUE;
        c->Mmio.PollOnly=TRUE;
        c->Mmio.SubmissionsClosed=TRUE;
        /* Device-owned buffers only, no DMA publication. */
        status=PugNPrepareRingStorage(device,&c->Storage);
        if (!NT_SUCCESS(status)) c->Mmio.InD0=FALSE;
    }
    WdfWaitLockRelease(c->Lock);
    return status;
}
static NTSTATUS PugND0Exit(WDFDEVICE device,WDF_POWER_DEVICE_STATE target)
{
    PUGN_BENCH_CONTEXT *c=PugNGetBench(device);
    NTSTATUS status=STATUS_SUCCESS;
    UNREFERENCED_PARAMETER(target);
    WdfWaitLockAcquire(c->Lock,NULL);
    c->Mmio.SubmissionsClosed=TRUE;
    /* Active/Publishing cannot be reached by this shell. Connect the
     * eventual stop path, but do not mistake returning an error for a
     * guarantee that WDF will keep DMA resources pinned during removal. */
    if (c->Storage.Lifecycle.phase==PugnActive ||
        c->Storage.Lifecycle.phase==PugnPublishing) {
        if (!PugNStopMappedRadio(&c->Storage.Lifecycle,&c->Mmio,PugnPowerDown))
            status=STATUS_DEVICE_HARDWARE_ERROR;
    } else {
        /* No radio was started: no hardware stop evidence to claim. */
        c->Storage.Lifecycle.phase=PugnFault;
    }
    c->Mmio.InD0=FALSE;
    WdfWaitLockRelease(c->Lock);
    return status;
}
static VOID PugNSurpriseRemoval(WDFDEVICE device)
{
    PUGN_BENCH_CONTEXT *c=PugNGetBench(device);
    InterlockedExchange(&c->Mmio.Removed,1);
    WdfWaitLockAcquire(c->Lock,NULL);
    c->Mmio.SubmissionsClosed=TRUE;
    c->Mmio.InD0=FALSE;
    (void)PugNBeginStop(&c->Storage.Lifecycle,PugnRemoved);
    WdfWaitLockRelease(c->Lock);
    /* No registers accessed after removal notification. PCI-level DMA
     * isolation and forced teardown safety are still unresolved. */
}
static NTSTATUS PugNReleaseHardware(WDFDEVICE device,WDFCMRESLIST translated)
{
    PUGN_BENCH_CONTEXT *c=PugNGetBench(device);
    UNREFERENCED_PARAMETER(translated);
    WdfWaitLockAcquire(c->Lock,NULL);
    c->Mmio.SubmissionsClosed=TRUE;
    c->Mmio.InD0=FALSE;
    c->Mmio.ExactPciIdentity=FALSE;
    (void)PugNBeginStop(&c->Storage.Lifecycle,PugnRemoved);
    if (c->Mmio.Bar0) {
        MmUnmapIoSpace(c->Mmio.Bar0,c->Mmio.BarLength);
        c->Mmio.Bar0=NULL;
        c->Mmio.BarLength=0;
    }
    WdfWaitLockRelease(c->Lock);
    return STATUS_SUCCESS;
}
NTSTATUS PugNCreateBenchDevice(PWDFDEVICE_INIT init)
{
    WDFDEVICE device;
    WDF_PNPPOWER_EVENT_CALLBACKS pnp;
    WDF_OBJECT_ATTRIBUTES attributes,lockAttributes;
    PUGN_BENCH_CONTEXT *c;
    NTSTATUS status;
    WDF_PNPPOWER_EVENT_CALLBACKS_INIT(&pnp);
    pnp.EvtDevicePrepareHardware=PugNPrepareHardware;
    pnp.EvtDeviceReleaseHardware=PugNReleaseHardware;
    pnp.EvtDeviceD0Entry=PugND0Entry;
    pnp.EvtDeviceD0Exit=PugND0Exit;
    pnp.EvtDeviceSurpriseRemoval=PugNSurpriseRemoval;
    WdfDeviceInitSetPnpPowerEventCallbacks(init,&pnp);
    WDF_OBJECT_ATTRIBUTES_INIT_CONTEXT_TYPE(&attributes,PUGN_BENCH_CONTEXT);
    attributes.ExecutionLevel=WdfExecutionLevelPassive;
    attributes.SynchronizationScope=WdfSynchronizationScopeNone;
    status=WdfDeviceCreate(&init,&attributes,&device);
    if (!NT_SUCCESS(status)) return status;
    c=PugNGetBench(device);
    WDF_OBJECT_ATTRIBUTES_INIT(&lockAttributes);
    lockAttributes.ParentObject=device;
    status=WdfWaitLockCreate(&lockAttributes,&c->Lock);
    return status;
}
