// SPDX-License-Identifier: GPL-2.0-only
// Internal integration boundary; not registered as an executable command.
// Never invokes a hardware worker unless explicitly supplied by future trusted deployment.
using System.Diagnostics;
using System.Text.Json;

namespace NekoDrop.Service;

internal static class PugNSupervisedSession
{
    internal sealed record Result(bool Started, PugNRecoveryGuard.Outcome Outcome, string Reason);

    // A distinct pre-launch intent survives a supervisor crash before the
    // worker's own acquisition journal exists. A missing worker journal
    // cannot clear this intent. The deployment gate must protect the parent
    // directory before real use; fixtures use private temporary directories.
    internal static string IntentPath(string journal) => journal+".intent";
    internal static bool IntentAbsent(string journal)
    {
        try { _=File.GetAttributes(IntentPath(journal)); return false; }
        catch (FileNotFoundException) { return true; }
        catch (Exception) { return false; }
    }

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
            if (!IntentAbsent(journal) ||
                PugNRecoveryGuard.InspectJournal(journal)!="journal_missing")
                return new(false,PugNRecoveryGuard.Outcome.ReviewRequired,"previous_recovery_unresolved");
            if (!preflight()) return new(false,PugNRecoveryGuard.Outcome.ReviewRequired,"host_preflight_failed");
        }
        catch (Exception) { return new(false,PugNRecoveryGuard.Outcome.ReviewRequired,"preflight_exception"); }
        var intent=IntentPath(journal);
        var session=Guid.NewGuid();
        var record=JsonSerializer.SerializeToUtf8Bytes(new
        {
            schema=1,session,stage="worker_launch_pending",
            supervisorPid=Environment.ProcessId,timeUtc=DateTimeOffset.UtcNow
        });
        FileStream lease;
        try
        {
            // CreateNew atomically excludes a second supervisor, including
            // when both passed the initial checks. Never overwrite evidence.
            lease=new FileStream(intent,FileMode.CreateNew,FileAccess.ReadWrite,
                FileShare.Read,4096,FileOptions.WriteThrough);
        }
        catch (Exception) { return new(false,PugNRecoveryGuard.Outcome.ReviewRequired,"intent_creation_refused"); }
        bool started=false, clean=false;
        try
        {
            using (lease)
            {
                lease.Write(record);
                lease.Flush(flushToDisk:true);
                // Recheck the separate worker journal after reserving intent.
                if(PugNRecoveryGuard.InspectJournal(journal)!="journal_missing")
                    return new(false,PugNRecoveryGuard.Outcome.ReviewRequired,"worker_journal_appeared");
                using var worker=startWorker();
                started=true;
                _=worker.Handle;
                var observation=PugNRecoveryGuard.Observe(worker,journal,limit,verifyRestoration);
                if(observation.Status!=PugNRecoveryGuard.Outcome.Clean)
                    return new(true,observation.Status,observation.Reason);
                clean=true;
            }
            // Only a verified clean session may remove its own intent.
            // No other legitimate supervisor can replace it before deletion.
            if(!clean || PugNRecoveryGuard.InspectJournal(journal)!="journal_missing" ||
                !File.ReadAllBytes(intent).SequenceEqual(record))
                return new(started,PugNRecoveryGuard.Outcome.ReviewRequired,"intent_or_journal_changed");
            File.Delete(intent);
            if(!IntentAbsent(journal))
                return new(started,PugNRecoveryGuard.Outcome.ReviewRequired,"intent_not_cleared");
            return new(started,PugNRecoveryGuard.Outcome.Clean,"independently_verified");
        }
        catch (Exception)
        {
            // A write, launch, observation or removal failure leaves the
            // persistent intent if present. No forced termination or rebind.
            return new(started,PugNRecoveryGuard.Outcome.ReviewRequired,"session_outcome_uncertain");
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
            if(IntentAbsent(path))throw new Exception("failed worker lost persistent intent");
            refused=Run(path,()=>true,()=>true,()=>throw new Exception("must not restart"),()=>true,TimeSpan.FromSeconds(10));
            if(refused.Started || refused.Reason!="previous_recovery_unresolved")throw new Exception("failed session restart allowed");
            // Fixture-only reset; production has no automatic intent removal.
            File.Delete(IntentPath(path));
            var noRestore=Run(path,()=>true,()=>true,()=>Fixture("--pugn-guard-fixture-ok"),()=>false,TimeSpan.FromSeconds(10));
            if(noRestore.Outcome!=PugNRecoveryGuard.Outcome.ReviewRequired)throw new Exception("unverified restoration accepted");
            if(IntentAbsent(path))throw new Exception("unverified restoration lost persistent intent");
            File.Delete(IntentPath(path)); // fixture only
            var launch=Run(path,()=>true,()=>true,()=>{
                if(IntentAbsent(path))throw new Exception("intent not written before launch");
                throw new IOException("simulated launch failure");
            },()=>true,TimeSpan.FromSeconds(10));
            if(launch.Outcome!=PugNRecoveryGuard.Outcome.ReviewRequired || IntentAbsent(path))
                throw new Exception("uncertain launch lost persistent intent");
            File.Delete(IntentPath(path)); // fixture only
            var timeout=Run(path,()=>true,()=>true,()=>Fixture("--pugn-guard-fixture-slow"),()=>true,TimeSpan.FromMilliseconds(50));
            if(timeout.Outcome!=PugNRecoveryGuard.Outcome.WorkerStillRunning || IntentAbsent(path))
                throw new Exception("timeout lost persistent intent");
            Console.WriteLine("PugN supervised session integration fixtures passed");
        }
        finally { Directory.Delete(dir,true); }
    }
}
