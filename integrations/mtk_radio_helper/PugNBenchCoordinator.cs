// SPDX-License-Identifier: GPL-2.0-only
// Real supervised preflight composition. The candidate only exposes read-only
// checks. The internal hardware worker is deliberately not dispatched yet.
using System.Diagnostics;
using System.Security.Principal;

namespace NekoDrop.Service;

internal static class PugNBenchCoordinator
{
    internal const string WorkerName="PugNBenchHelper";
    internal static string Journal => Path.Combine(ServiceConfig.Folder,"pugn-mt7922-recovery-required");
    internal static string Backup => Path.Combine(ServiceConfig.Folder,"original-driver-backup");

    static PugNRestorationVerifier.Baseline CaptureOriginal()
    {
        var card=Card.Find()??throw new IOException("No recognized adapter");
        var baseline=PugNRestorationVerifier.Capture(card);
        if(!PugNRestorationVerifier.Verify(baseline))
            throw new IOException("Original connected adapter not verified");
        return baseline;
    }

    static void RequireLocalSystem()
    {
        if(!WindowsIdentity.GetCurrent().IsSystem)
            throw new IOException("Dedicated LocalSystem supervisor required");
    }

    // The actual worker can reuse this lifetime. Parent stdin EOF is a
    // cooperative shutdown request, not permission to force-stop hardware.
    // Read at most one byte; no commands, secrets, or unbounded input.
    internal static async Task WatchParentAsync(Stream lifetime,CancellationTokenSource stop)
    {
        var one=new byte[1];
        try { await lifetime.ReadAsync(one.AsMemory(),stop.Token).ConfigureAwait(false); }
        catch (Exception) { }
        finally { try { stop.Cancel(); } catch (ObjectDisposedException) { } }
    }

    // Real independent parent process with exact original driver baseline.
    // Uses the already verified fixed runtime's distinct executable rather
    // than PATH resolution. Child is restricted to read-only backup export.
    internal static PugNSupervisedSession.Result RunPreflight()
    {
        RequireLocalSystem();
        var root=AppContext.BaseDirectory;
        var baseline=CaptureOriginal();
        var exe=Path.Combine(root,WorkerName+".exe");
        return PugNSupervisedSession.Run(Journal,
            ()=>{PugNDeploymentGate.RequireApprovedRuntime(root,Backup);return File.Exists(exe);},
            ()=>PugNRestorationVerifier.Verify(baseline),
            ()=>{
                var psi=new ProcessStartInfo(exe)
                {
                    WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,
                    RedirectStandardInput=true
                };
                psi.ArgumentList.Add("--pugn-worker-preflight");
                psi.ArgumentList.Add(baseline.Inf);
                return Process.Start(psi)??throw new IOException("Preflight worker launch failed");
            },
            ()=>PugNRestorationVerifier.Verify(baseline),TimeSpan.FromSeconds(90));
    }

    internal static int WorkerPreflight(string expectedInf)
    {
        RequireLocalSystem();
        PugNDeploymentGate.RequireApprovedRuntime(AppContext.BaseDirectory,Backup);
        if(PugNSupervisedSession.IntentAbsent(Journal) ||
           PugNRecoveryGuard.InspectJournal(Journal)!="journal_missing")
            throw new IOException("Supervisor intent absent or prior worker journal remains");
        using var stop=new CancellationTokenSource();
        _=WatchParentAsync(Console.OpenStandardInput(),stop);
        stop.Token.ThrowIfCancellationRequested();
        var card=Card.Find()??throw new IOException("No original adapter");
        var baseline=PugNRestorationVerifier.Capture(card);
        PugNDriverBackup.RequireFreshMatch(card.InfPath,expectedInf,Backup);
        stop.Token.ThrowIfCancellationRequested();
        if(!PugNRestorationVerifier.Verify(baseline)) return 1;
        Console.WriteLine("Supervised read-only preflight passed; hardware launch NOT authorized.");
        return 0;
    }

    // Hardware implementation shares the cancellation contract and protected
    // baseline. Never register this method as a CLI command until the
    // independent physical failure recovery design has been validated.
    internal static int RunPhysicalWorker(string expectedInf,CancellationToken supervisorLifetime)
    {
        RequireLocalSystem();
        PugNDeploymentGate.RequireApprovedRuntime(AppContext.BaseDirectory,Backup);
        if(PugNSupervisedSession.IntentAbsent(Journal) ||
           PugNRecoveryGuard.InspectJournal(Journal)!="journal_missing")
            throw new IOException("Supervisor intent absent or prior worker journal remains");
        supervisorLifetime.ThrowIfCancellationRequested();
        // Deliberately do not Dispose: upstream Dispose can rebind a card
        // after an ambiguous failure. PugNBench owns its shutdown path.
        var supervisor=new Supervisor();
        var result=supervisor.PugNBench(expectedInf,Backup,supervisorLifetime);
        return result.Hello && result.CleanShutdown && result.DriverRestored && result.WifiConnected?0:1;
    }
}
