// SPDX-License-Identifier: GPL-2.0-only
// Actual Windows byte-stream transport for the isolated MT7922 daemon.
// Internal only; no launcher, driver binding, or production registration.
using System.Buffers.Binary;
using System.Diagnostics;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

namespace NekoDrop.Service;

internal sealed class PugNRawPipe : IDisposable
{
    const int MaximumPayload = 16384;
    readonly NamedPipeClientStream pipe;
    readonly Process owner; // retained by supervisor, not acquired from an untrusted PID
    readonly SemaphoreSlim readGate = new(1,1), writeGate = new(1,1);
    int ended;
    internal byte InitialChannel { get; private set; }
    internal sealed record Frame(ushort Kind, byte[] Payload);

    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe, out uint pid);

    PugNRawPipe(NamedPipeClientStream stream, Process expected)
    {
        pipe=stream; owner=expected;
    }

    internal static Task<PugNRawPipe> ConnectAsync(Process expected, CancellationToken cancel)
        => ConnectCore(expected,"pugn-mtk-ldn-reference",cancel);

    static async Task<PugNRawPipe> ConnectCore(Process expected,string name,CancellationToken cancel)
    {
        // Force a retained native process handle before connecting. A stale PID
        // alone cannot identify the supervised executable.
        _ = expected.Handle;
        if(expected.HasExited) throw new IOException("Radio process already exited");
        var stream=new NamedPipeClientStream(".",name,PipeDirection.InOut,PipeOptions.Asynchronous);
        var link=new PugNRawPipe(stream,expected);
        try
        {
            using var deadline=CancellationTokenSource.CreateLinkedTokenSource(cancel);
            deadline.CancelAfter(TimeSpan.FromSeconds(10));
            await stream.ConnectAsync(deadline.Token).ConfigureAwait(false);
            link.CheckOwner();
            var hello=await link.ReadCore(deadline.Token).ConfigureAwait(false);
            var p=hello.Payload;
            if(hello.Kind!=1 || p.Length!=8 || BinaryPrimitives.ReadUInt32LittleEndian(p)!=3 ||
               p[4]<1 || p[4]>11 || p[5]!=20 || p[6]!=0 || p[7]!=0x4c)
                throw new IOException("Unexpected isolated radio HELLO");
            link.InitialChannel=p[4];
            return link;
        }
        catch { link.Dispose(); throw; }
    }

    void CheckOwner()
    {
        if(Volatile.Read(ref ended)!=0 || owner.HasExited ||
           !GetNamedPipeServerProcessId(pipe.SafePipeHandle,out var pid) || pid!=(uint)owner.Id)
            throw new IOException("Radio pipe owner unavailable or changed");
    }

    async Task<Frame> ReadCore(CancellationToken cancel)
    {
        var header=new byte[8];
        await pipe.ReadExactlyAsync(header.AsMemory(),cancel).ConfigureAwait(false);
        ushort kind=BinaryPrimitives.ReadUInt16LittleEndian(header);
        ushort reserved=BinaryPrimitives.ReadUInt16LittleEndian(header.AsSpan(2));
        uint length=BinaryPrimitives.ReadUInt32LittleEndian(header.AsSpan(4));
        if(reserved!=0 || length>MaximumPayload ||
            !((kind==1 && length==8) || (kind==2 && length>=10) ||
              (kind==0x104 && length==4) || (kind==0x105 && length==6)))
            throw new IOException("Malformed radio frame");
        var payload=new byte[(int)length];
        await pipe.ReadExactlyAsync(payload.AsMemory(),cancel).ConfigureAwait(false);
        return new(kind,payload);
    }

    internal async Task<Frame> ReceiveAsync(CancellationToken cancel)
    {
        await readGate.WaitAsync(cancel).ConfigureAwait(false);
        try
        {
            CheckOwner();
            using var deadline=CancellationTokenSource.CreateLinkedTokenSource(cancel);
            // Long enough for idle scan; a timeout invalidates the stream rather
            // than reusing an unknown partial header/body.
            deadline.CancelAfter(TimeSpan.FromSeconds(15));
            var f=await ReadCore(deadline.Token).ConfigureAwait(false);
            if(f.Kind==1) throw new IOException("Duplicate HELLO");
            CheckOwner();
            return f;
        }
        catch { Dispose(); throw; }
        finally { readGate.Release(); }
    }

    internal async Task SendAsync(ushort kind,byte[] payload,CancellationToken cancel)
    {
        if(payload.Length>MaximumPayload ||
           !((kind==4 && payload.Length==1 && payload[0]>=1 && payload[0]<=11) ||
             (kind==6 && payload.Length==6 && (payload[0]&3)==2) ||
             (kind==3 && payload.Length>=32)))
            throw new ArgumentException("Unsupported raw reference command");
        await writeGate.WaitAsync(cancel).ConfigureAwait(false);
        try
        {
            CheckOwner();
            using var deadline=CancellationTokenSource.CreateLinkedTokenSource(cancel);
            deadline.CancelAfter(TimeSpan.FromSeconds(2));
            var packet=new byte[8+payload.Length];
            BinaryPrimitives.WriteUInt16LittleEndian(packet,kind);
            BinaryPrimitives.WriteUInt32LittleEndian(packet.AsSpan(4),(uint)payload.Length);
            payload.CopyTo(packet,8);
            await pipe.WriteAsync(packet.AsMemory(),deadline.Token).ConfigureAwait(false);
            CheckOwner();
        }
        catch { Dispose(); throw; }
        finally { writeGate.Release(); }
    }

    // Called by the sole bench consumer before any TX. RX is discarded while
    // waiting for the driver's channel confirmation; never infer RF delivery.
    internal async Task ConfirmChannelAsync(byte channel,CancellationToken cancel)
    {
        using var deadline=CancellationTokenSource.CreateLinkedTokenSource(cancel);
        deadline.CancelAfter(TimeSpan.FromSeconds(3));
        try
        {
            await SendAsync(4,new byte[]{channel},deadline.Token).ConfigureAwait(false);
            while(true)
            {
                var frame=await ReceiveAsync(deadline.Token).ConfigureAwait(false);
                if(frame.Kind==2) continue;
                if(frame.Kind!=0x104 || !frame.Payload.SequenceEqual(new byte[]{channel,channel,20,1}))
                    throw new IOException("Channel confirmation failed");
                return;
            }
        }
        catch { Dispose(); throw; }
    }

    public void Dispose()
    {
        if(Interlocked.Exchange(ref ended,1)==0) pipe.Dispose();
        // Closing the pipe does not prove that DMA stopped or Wi-Fi restored.
        // The independently supervised owner remains responsible for recovery.
    }

    // Real Windows named-pipe I/O, harmless local endpoint, no hardware.
    internal static void SelfTest()
        => SelfTestAsync().GetAwaiter().GetResult();

    static async Task SelfTestAsync()
    {
        var name="pugn-raw-pipe-test-"+Guid.NewGuid().ToString("N");
        // Match the production daemon's buffered duplex pipe. Also post
        // peer reads before writes: Windows can block a write until the
        // peer consumes it, especially with a zero-sized pipe quota.
        using var server=new NamedPipeServerStream(name,PipeDirection.InOut,1,
            PipeTransmissionMode.Byte,PipeOptions.Asynchronous,65536,65536);
        using var owner=Process.GetCurrentProcess();
        using var limit=new CancellationTokenSource(TimeSpan.FromSeconds(10));
        var clientTask=ConnectCore(owner,name,limit.Token);
        await server.WaitForConnectionAsync(limit.Token).ConfigureAwait(false);
        byte[] hello={1,0,0,0,8,0,0,0,3,0,0,0,6,20,0,0x4c};
        await server.WriteAsync(hello.AsMemory(0,5),limit.Token).ConfigureAwait(false);
        await server.WriteAsync(hello.AsMemory(5),limit.Token).ConfigureAwait(false);
        using var link=await clientTask.ConfigureAwait(false);
        var command=new byte[9];
        var readCommand=server.ReadExactlyAsync(command.AsMemory(),limit.Token).AsTask();
        await link.SendAsync(4,new byte[]{6},limit.Token).ConfigureAwait(false);
        await readCommand.ConfigureAwait(false);
        if(!command.SequenceEqual(new byte[]{4,0,0,0,1,0,0,0,6}))
            throw new Exception("Raw pipe command mismatch");
        byte[] response={4,1,0,0,4,0,0,0,6,6,20,1};
        var receive=link.ReceiveAsync(limit.Token);
        await server.WriteAsync(response.AsMemory(),limit.Token).ConfigureAwait(false);
        var frame=await receive.ConfigureAwait(false);
        if(frame.Kind!=0x104 || !frame.Payload.SequenceEqual(new byte[]{6,6,20,1}))
            throw new Exception("Raw pipe response mismatch");
        Console.WriteLine("PugN Windows raw pipe transport selftest passed");
    }
}
