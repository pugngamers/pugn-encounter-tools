// SPDX-License-Identifier: GPL-2.0-only
// PugN experimental extension to NekoDrop 2.9.5 (2026-12-10).
// Compiled against the pinned upstream Supervisor. Not wired into Program.cs;
// no command, installer, privileged service or binary is distributed yet.
using System.Diagnostics;
using System.Security.Principal;
using Microsoft.Win32;

namespace NekoDrop.Service;

public sealed partial class Supervisor
{
    internal sealed record PugNBenchResult(bool Hello, bool CleanShutdown, bool DriverRestored, bool WifiConnected);

    static bool PugNIsMtk(string id) =>
        System.Text.RegularExpressions.Regex.IsMatch(id, @"^PCI\\VEN_14C3&DEV_(0616|7922)(?:&|\\|$)", System.Text.RegularExpressions.RegexOptions.IgnoreCase);

    // A separate helper process must own the complete call and supervise
    // failures independently. This prototype is intentionally not callable
    // by the stock service or production PokeBot. No Supervisor.Dispose after
    // an ambiguous shutdown: it could attempt another driver bind.
    internal PugNBenchResult PugNBench(string expectedInf, string verifiedBackupFolder, CancellationToken supervisorLifetime)
    {
        if (!WindowsIdentity.GetCurrent().IsSystem)
            throw new InvalidOperationException("Dedicated LocalSystem helper required");
        using var mutex = new Mutex(false, @"Global\PugN.MT7922.Bench");
        // No acquisition until separately approved runtime and protected staging pass.
        PugNDeploymentGate.RequireApprovedRuntime(_root,verifiedBackupFolder);
        if (!mutex.WaitOne(0)) throw new InvalidOperationException("Radio lease already held");
        try
        {
            supervisorLifetime.ThrowIfCancellationRequested();
            return PugNBenchLocked(expectedInf, verifiedBackupFolder, supervisorLifetime);
        }
        finally { mutex.ReleaseMutex(); }
    }

    PugNBenchResult PugNBenchLocked(string expectedInf, string verifiedBackupFolder, CancellationToken supervisorLifetime)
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
        PugNDriverBackup.RequireFreshMatch(card.InfPath,expectedInf,verifiedBackupFolder);
        // Re-read active identity after export before any change to the card.
        if (Card.Find(card.InstanceId) is not { } refreshed ||
            !Card.VendorDriverStarted(refreshed,card.InstanceId,expectedInf) ||
            !string.Equals(refreshed.InfPath,card.InfPath,StringComparison.OrdinalIgnoreCase) ||
            Card.PendingBind(card.HardwareId) is not null)
            throw new InvalidOperationException("Driver identity changed during preflight");
        if (card.NetworkInterfaceId is not Guid wifi || Wlan.Current(out _, readKey: false, interfaceId: wifi) is null)
            throw new InvalidOperationException("Start with connected Windows Wi-Fi");
        if (_cfg.CardOffBus) throw new InvalidOperationException("Previous off-bus condition requires review");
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
        supervisorLifetime.ThrowIfCancellationRequested();
        Record("acquisition_pending");
        bool hello = false, clean = true, restored = false, connected = false;
        bool launchAttempted = false, proxyConfirmed = false;
        int offBusSeen = 0, shutdownConfirmed = 0;
        void BenchRadioLine(string line)
        {
            // Preserve the upstream off-bus guard even without its AWDL supervisor.
            if (OffBus(line)) Interlocked.Exchange(ref offBusSeen, 1);
            if (line.EndsWith(" mtkradio: PUGN_RAW_SHUTDOWN_CONFIRMED",StringComparison.Ordinal))
                Interlocked.Exchange(ref shutdownConfirmed,1);
            Say("PugN bench radio: " + line);
        }
        Process? child = null;
        try
        {
            _wanted = true;
            _cfg.Mode = NetMode.OnDemand;
            supervisorLifetime.ThrowIfCancellationRequested();
            TakeCard(card); // Bench-only upstream overlay, exact identity, no implicit rebind.
            if (Card.Find(card.InstanceId) is not { Started: true } taken || !Card.TakenByProxy(taken))
                throw new InvalidOperationException("Register proxy did not start");
            proxyConfirmed=true;
            Record("proxy_bound");
            supervisorLifetime.ThrowIfCancellationRequested();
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
                "--firmware", firmware, "--pugn-ldn-passive", "--no-block-ack", "--run-for", "30" })
                startInfo.ArgumentList.Add(arg);
            child = _radio = new Process { StartInfo = startInfo };
            supervisorLifetime.ThrowIfCancellationRequested();
            Record("launch_pending");
            launchAttempted = true;
            if (!child.Start()) throw new InvalidOperationException("Radio launch not confirmed");
            Record("radio_started", child.Id);
            child.OutputDataReceived += (_, e) => { if (e.Data is not null) BenchRadioLine(e.Data); };
            child.ErrorDataReceived += (_, e) => { if (e.Data is not null) BenchRadioLine(e.Data); };
            child.BeginOutputReadLine();
            child.BeginErrorReadLine();
            // First physical milestone: isolated pipe and driver-reported
            // channel transitions, with raw TX rejected by the daemon.
            using var deadline = CancellationTokenSource.CreateLinkedTokenSource(supervisorLifetime);
            deadline.CancelAfter(TimeSpan.FromSeconds(24));
            using (var link = PugNRawPipe.ConnectAsync(child,deadline.Token).GetAwaiter().GetResult())
            {
                if (link.InitialChannel!=6) throw new IOException("Unexpected initial channel");
                foreach (byte channel in new byte[]{1,6,11,6})
                    link.ConfirmChannelAsync(channel,deadline.Token).GetAwaiter().GetResult();
                hello=true;
                Record("hello_verified", child.Id);
            }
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
                        // Pipe closure may already have initiated shutdown.
                        // Broken stdin is not proof either way; require the
                        // retained process exit and positive shutdown marker.
                        try
                        {
                            child.StandardInput.WriteLine("quit");
                            child.StandardInput.Flush();
                            child.StandardInput.Close();
                        }
                        catch (IOException) { }
                    }
                    clean = child.WaitForExit(12000) && child.ExitCode == 0;
                    if (clean) child.WaitForExit(); // Drain async output before evaluating off-bus evidence.
                    clean = clean && Volatile.Read(ref shutdownConfirmed)==1;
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
            // If acquisition itself failed, do not initiate a second bind.
            // An untouched original adapter is acceptable evidence only
            // when no radio was launched and exact restoration is observed.
            if (!proxyConfirmed && !launchAttempted && PugNRestorationVerifier.Verify(baseline))
            {
                restored=connected=true;
            }
            else if (proxyConfirmed && PugNBenchPolicy.MayRestore(launchAttempted, clean,
                Card.PendingBind(card.HardwareId) is not null, _cfg.CardOffBus, true))
            {
                Record("restore_pending");
                _radio = null;
                // Do not let upstream choose another driver-store package if
                // the exact preflight INF vanished during this session.
                PugNDriverBackup.RequireOriginalInf(_cfg.VendorInf,expectedInf);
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

}
