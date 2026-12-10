// SPDX-License-Identifier: GPL-2.0-only
// Internal integration boundary; not registered as an executable command.
// Never invokes a hardware worker unless explicitly supplied by future trusted deployment.
using System.Diagnostics;

namespace NekoDrop.Service;

internal static class PugNSupervisedSession
{
    internal sealed record Result(bool Started, PugNRecoveryGuard.Outcome Outcome, string Reason);

    // Trust, host state and recovery checks must run before any worker starts.
    // Keep the real worker handle, never guess a PID from a journal.
    internal static Result Run(string journal, Func<bool> trust, Func<bool> preflight,
        Func<Process> startWorker, Func<bool> verifyRestoration, TimeSpan limit)
    {
        if (limit <= TimeSpan.Zero || limit > TimeSpan.FromMinutes(5))
            throw new ArgumentOutOfRangeException(nameof(limit));
        try
        {
            if (!trust()) return new(false,PugNRecoveryGuard.Outcome.ReviewRequired,"runtime_not_trusted");
            if (PugNRecoveryGuard.InspectJournal(journal)!="journal_missing")
                return new(false,PugNRecoveryGuard.Outcome.ReviewRequired,"previous_recovery_unresolved");
            if (!preflight()) return new(false,PugNRecoveryGuard.Outcome.ReviewRequired,"host_preflight_failed");
        }
        catch (Exception) { return new(false,PugNRecoveryGuard.Outcome.ReviewRequired,"preflight_exception"); }
        Process worker;
        try { worker=startWorker(); }
        catch (Exception) { return new(false,PugNRecoveryGuard.Outcome.ReviewRequired,"worker_launch_uncertain"); }
        using (worker)
        {
            try
            {
                var observation=PugNRecoveryGuard.Observe(worker,journal,limit,verifyRestoration);
                return new(true,observation.Status,observation.Reason);
            }
            catch (Exception)
            {
                return new(true,PugNRecoveryGuard.Outcome.ReviewRequired,"worker_observation_failed");
            }
        }
    }

    internal static void SelfTest()
    {
        var dir=Path.Combine(Path.GetTempPath(),"pugn-session-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        var path=Path.Combine(dir,"journal.json");
        Process Fixture(string mode)
        {
            var psi=new ProcessStartInfo("dotnet"){UseShellExecute=false,CreateNoWindow=true};
            psi.ArgumentList.Add(typeof(PugNSupervisedSession).Assembly.Location);
            psi.ArgumentList.Add(mode);
            return Process.Start(psi) ?? throw new Exception("fixture not started");
        }
        try
        {
            var refused=Run(path,()=>false,()=>true,()=>throw new Exception("must not start"),()=>true,TimeSpan.FromSeconds(10));
            if(refused.Started || refused.Reason!="runtime_not_trusted")throw new Exception("trust gate failed");
            refused=Run(path,()=>true,()=>false,()=>throw new Exception("must not start"),()=>true,TimeSpan.FromSeconds(10));
            if(refused.Started || refused.Reason!="host_preflight_failed")throw new Exception("preflight gate failed");
            File.WriteAllText(path,"incomplete");
            refused=Run(path,()=>true,()=>true,()=>throw new Exception("must not start"),()=>true,TimeSpan.FromSeconds(10));
            if(refused.Started || refused.Reason!="previous_recovery_unresolved")throw new Exception("journal gate failed");
            File.Delete(path);
            var ok=Run(path,()=>true,()=>true,()=>Fixture("--pugn-guard-fixture-ok"),()=>true,TimeSpan.FromSeconds(10));
            if(!ok.Started || ok.Outcome!=PugNRecoveryGuard.Outcome.Clean)throw new Exception("successful session refused");
            var fail=Run(path,()=>true,()=>true,()=>Fixture("--pugn-guard-fixture-fail"),()=>true,TimeSpan.FromSeconds(10));
            if(!fail.Started || fail.Outcome!=PugNRecoveryGuard.Outcome.ReviewRequired)throw new Exception("worker failure accepted");
            var noRestore=Run(path,()=>true,()=>true,()=>Fixture("--pugn-guard-fixture-ok"),()=>false,TimeSpan.FromSeconds(10));
            if(noRestore.Outcome!=PugNRecoveryGuard.Outcome.ReviewRequired)throw new Exception("unverified restoration accepted");
            Console.WriteLine("PugN supervised session integration fixtures passed");
        }
        finally { Directory.Delete(dir,true); }
    }
}
