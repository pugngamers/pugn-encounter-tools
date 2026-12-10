// SPDX-License-Identifier: GPL-2.0-only
// PugN experimental extension to NekoDrop 2.9.5 (2026-12-10).
// Compiled against the pinned upstream Supervisor. Not wired into Program.cs;
// no command, installer, privileged service or binary is distributed yet.
using System.Diagnostics;
using System.Buffers.Binary;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.Principal;
using Microsoft.Win32;

namespace NekoDrop.Service;

public sealed partial class Supervisor
{
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetNamedPipeServerProcessId(Microsoft.Win32.SafeHandles.SafePipeHandle pipe, out uint pid);

    internal sealed record PugNBenchResult(bool Hello, bool CleanShutdown, bool DriverRestored, bool WifiConnected);

    static bool PugNIsMtk(string id) =>
        System.Text.RegularExpressions.Regex.IsMatch(id, @"^PCI\\VEN_14C3&DEV_(0616|7922)(?:&|\\|$)", System.Text.RegularExpressions.RegexOptions.IgnoreCase);

    // A separate helper process must own the complete call and supervise
    // failures independently. This prototype is intentionally not callable
    // by the stock service or production PokeBot. No Supervisor.Dispose after
    // an ambiguous shutdown: it could attempt another driver bind.
    internal PugNBenchResult PugNBench(string expectedInf, string verifiedBackupFolder)
    {
        if (!WindowsIdentity.GetCurrent().IsSystem)
            throw new InvalidOperationException("Dedicated LocalSystem helper required");
        using var mutex = new Mutex(false, @"Global\PugN.MT7922.Bench");
        if (!mutex.WaitOne(0)) throw new InvalidOperationException("Radio lease already held");
        try
        {
            return PugNBenchLocked(expectedInf, verifiedBackupFolder);
        }
        finally { mutex.ReleaseMutex(); }
    }

    PugNBenchResult PugNBenchLocked(string expectedInf, string verifiedBackupFolder)
    {
        using var bios = Registry.LocalMachine.OpenSubKey(@"HARDWARE\DESCRIPTION\System\BIOS");
        var maker = bios?.GetValue("SystemManufacturer") as string ?? "";
        var model = bios?.GetValue("SystemProductName") as string ?? "";
        if (!maker.Contains("ASUS", StringComparison.OrdinalIgnoreCase) ||
            !model.Contains("RC72LA", StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Only original RC72LA Ally X supported");
        using var service = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\NekoDropService");
        if (service?.GetValue("Start") is not int start || start != 4 ||
            Process.GetProcessesByName("NekoDropService").Length != 0 ||
            Process.GetProcessesByName("nekodrop-radio-mtk").Length != 0 ||
            Process.GetProcessesByName("awdld").Length != 0)
            throw new InvalidOperationException("Competing service or radio not excluded");
        if (Card.Candidates().Count(c => PugNIsMtk(c.HardwareId)) != 1 ||
            Card.Find() is not { } card || !PugNIsMtk(card.InstanceId) ||
            !Card.VendorDriverStarted(card, card.InstanceId, expectedInf) ||
            !card.Provider.Contains("MediaTek", StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Expected original MT7922 driver not bound");
        // This checks backup presence only. A signed-package/hash verification
        // and secured backup path are mandatory in the future entrypoint.
        if (!Directory.Exists(verifiedBackupFolder) ||
            !Directory.EnumerateFiles(verifiedBackupFolder, "*.inf", SearchOption.AllDirectories).Any() ||
            !Directory.EnumerateFiles(verifiedBackupFolder, "*.cat", SearchOption.AllDirectories).Any() ||
            !Directory.EnumerateFiles(verifiedBackupFolder, "*.sys", SearchOption.AllDirectories).Any())
            throw new InvalidOperationException("Original driver backup incomplete");
        if (card.NetworkInterfaceId is not Guid wifi || Wlan.Current(out _, readKey: false, interfaceId: wifi) is null)
            throw new InvalidOperationException("Start with connected Windows Wi-Fi");
        var baseline = PugNRestorationVerifier.Capture(card);
        var radio = Path.Combine(_root, "radio", "nekodrop-radio-mtk.exe");
        var firmware = Path.Combine(_root, "radio", "firmware");
        if (!File.Exists(radio) || !Directory.Exists(firmware))
            throw new InvalidOperationException("Pinned radio files absent");
        // A durable latch is written before acquisition. It is intentionally
        // left behind on any ambiguous outcome; no automatic retry.
        var latch = Path.Combine(ServiceConfig.Folder, "pugn-mt7922-recovery-required");
        ServiceConfig.RejectReparsePoint(latch);
        if (File.Exists(latch)) throw new InvalidOperationException("Previous radio lease requires review");
        var session = Guid.NewGuid();
        void Record(string stage, int? radioPid = null)
        {
            var entry = new
            {
                schema = 1, session, stage,
                timeUtc = DateTimeOffset.UtcNow,
                ownerPid = Environment.ProcessId,
                expectedInf = Path.GetFileName(expectedInf),
                radioPid
            };
            ServiceConfig.WriteSecureAtomic(latch, System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(entry));
        }
        Record("acquisition_pending");
        bool hello = false, clean = true, restored = false, connected = false;
        bool launchAttempted = false;
        int offBusSeen = 0;
        void BenchRadioLine(string line)
        {
            // Preserve the upstream off-bus guard even without its AWDL supervisor.
            if (OffBus(line)) Interlocked.Exchange(ref offBusSeen, 1);
            Say("PugN bench radio: " + line);
        }
        Process? child = null;
        try
        {
            _wanted = true;
            _cfg.Mode = NetMode.OnDemand;
            TakeCard(); // Upstream saves original INF/WLAN state before binding.
            if (Card.Find(card.InstanceId) is not { Started: true } taken || !Card.TakenByProxy(taken))
                throw new InvalidOperationException("Register proxy did not start");
            Record("proxy_bound");
            // No AWDL process or concurrent station is started. This is the
            // physical HELLO prototype, not a Nintendo frame transmitter.
            // Register the Process object before starting it, so an exception
            // in redirect setup cannot lose ownership of a spawned process.
            var startInfo = new ProcessStartInfo(radio)
            {
                UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardInput = true, RedirectStandardOutput = true,
                RedirectStandardError = true, WorkingDirectory = Path.GetDirectoryName(radio)!
            };
            foreach (var arg in new[] { "6", "--width", "20", "--country", "US",
                "--firmware", firmware, "--no-block-ack", "--run-for", "15" })
                startInfo.ArgumentList.Add(arg);
            child = _radio = new Process { StartInfo = startInfo };
            Record("launch_pending");
            launchAttempted = true;
            if (!child.Start()) throw new InvalidOperationException("Radio launch not confirmed");
            Record("radio_started", child.Id);
            child.OutputDataReceived += (_, e) => { if (e.Data is not null) BenchRadioLine(e.Data); };
            child.ErrorDataReceived += (_, e) => { if (e.Data is not null) BenchRadioLine(e.Data); };
            child.BeginOutputReadLine();
            child.BeginErrorReadLine();
            hello = PugNReadHello(child);
            if (hello) Record("hello_verified", child.Id);
        }
        finally
        {
            _wanted = false;
            if (launchAttempted)
            {
                clean = false;
                try
                {
                    if (child is null) throw new InvalidOperationException("Missing radio process reference");
                    if (!child.HasExited)
                    {
                        child.StandardInput.WriteLine("quit");
                        child.StandardInput.Flush();
                        child.StandardInput.Close();
                    }
                    clean = child.WaitForExit(12000) && child.ExitCode == 0;
                    if (clean) child.WaitForExit(); // Drain async output before evaluating off-bus evidence.
                }
                catch (Exception e) { Say("PugN bench shutdown not confirmed: " + e.Message); }
            }
            // Never force kill an MT7922 radio or rebind while DMA shutdown is uncertain.
            if (Volatile.Read(ref offBusSeen) != 0)
            {
                _cfg.CardOffBus = true;
                _cfg.Save();
                clean = false;
            }
            if (PugNBenchPolicy.MayRestore(launchAttempted, clean,
                Card.PendingBind(card.HardwareId) is not null, _cfg.CardOffBus, true))
            {
                Record("restore_pending");
                _radio = null;
                restored = EnsureVendorDriver(reconnect: true, resetCard: false) &&
                    Card.VendorDriverStarted(Card.Find(card.InstanceId), card.InstanceId, expectedInf);
                if (restored) Record("driver_restored");
                var timer = Stopwatch.StartNew();
                while (restored && timer.Elapsed < TimeSpan.FromSeconds(30))
                {
                    if (Card.Find(card.InstanceId)?.NetworkInterfaceId is Guid restoredWifi &&
                        Wlan.Current(out _, readKey: false, interfaceId: restoredWifi) is not null)
                    { connected = true; break; }
                    Thread.Sleep(250);
                }
            }
            if (clean && restored && connected && PugNRestorationVerifier.Verify(baseline))
            {
                Record("wifi_restored");
                File.Delete(latch);
            }
            else { connected = false; }
            // On uncertain launch or exit leave the durable marker; do not invoke
            // upstream Dispose or a recovery command automatically.
            FlushLogs();
        }
        return new PugNBenchResult(hello, clean, restored, connected);
    }

    static bool PugNReadHello(Process child)
    {
        using var pipe = new NamedPipeClientStream(".", "winawdl-radio", PipeDirection.In, PipeOptions.Asynchronous);
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        pipe.ConnectAsync(timeout.Token).GetAwaiter().GetResult();
        if (!GetNamedPipeServerProcessId(pipe.SafePipeHandle, out var pid) || pid != (uint)child.Id)
            throw new InvalidOperationException("Unexpected radio pipe process");
        var bytes = new byte[16];
        pipe.ReadExactlyAsync(bytes.AsMemory(), timeout.Token).AsTask().GetAwaiter().GetResult();
        return BinaryPrimitives.ReadUInt16LittleEndian(bytes.AsSpan(0,2)) == 1 &&
            BinaryPrimitives.ReadUInt16LittleEndian(bytes.AsSpan(2,2)) == 0 &&
            BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(4,4)) == 8 &&
            BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(8,4)) == 3 &&
            bytes[12] == 6 && bytes[13] == 20 && (bytes[14] & ~3) == 0 && bytes[15] == 0;
    }
}
