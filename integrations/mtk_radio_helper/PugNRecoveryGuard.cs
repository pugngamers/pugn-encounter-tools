// SPDX-License-Identifier: GPL-2.0-only
// Independent process observation and journal interpretation.
// This guard never kills a hardware process or rebinds a driver.
using System.Diagnostics;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace NekoDrop.Service;

internal static class PugNRecoveryGuard
{
    internal enum Outcome { Clean, ReviewRequired, WorkerStillRunning }
    internal sealed record Observation(Outcome Status, string Reason);
    static readonly HashSet<string> Stages = new(StringComparer.Ordinal)
    {
        "acquisition_pending", "proxy_bound", "launch_pending", "radio_started",
        "hello_verified", "restore_pending", "driver_restored", "wifi_restored"
    };

    // A journal is evidence only. Missing, stale, malformed, or incomplete
    // evidence after a failed worker cannot justify another driver bind.
    internal static string InspectJournal(string path)
    {
        try
        {
            var info = new FileInfo(path);
            var attributes = File.GetAttributes(path);
            if ((attributes & (FileAttributes.ReparsePoint | FileAttributes.Directory)) != 0 || info.Length > 16384)
                return "journal_untrusted";
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read,
                FileShare.ReadWrite | FileShare.Delete);
            if (stream.Length > 16384) return "journal_untrusted";
            using var json = JsonDocument.Parse(stream, new JsonDocumentOptions { MaxDepth = 8 });
            var e = json.RootElement;
            if (e.GetProperty("schema").GetInt32() != 1 ||
                !e.GetProperty("session").TryGetGuid(out var session) || session == Guid.Empty ||
                e.GetProperty("ownerPid").GetInt32() <= 0 ||
                !e.GetProperty("timeUtc").TryGetDateTimeOffset(out _) ||
                !Regex.IsMatch(e.GetProperty("expectedInf").GetString() ?? "", @"^oem[0-9]+\.inf$", RegexOptions.IgnoreCase))
                return "journal_untrusted";
            var stage = e.GetProperty("stage").GetString();
            return stage is not null && Stages.Contains(stage) ? stage : "journal_untrusted";
        }
        catch (FileNotFoundException) { return "journal_missing"; }
        catch (DirectoryNotFoundException) { return "journal_untrusted"; }
        catch (Exception) { return "journal_untrusted"; }
    }

    // The caller must retain the actual Process handle for the worker it
    // started. Never attach to a journal PID (PID reuse is possible).
    // Independently verified restoration must be supplied by a future
    // hardware-specific observer, not inferred from the worker exit code.
    internal static Observation Observe(Process worker, string journal, TimeSpan limit,
        Func<bool> verifyRestoration)
    {
        if (limit <= TimeSpan.Zero || limit > TimeSpan.FromMinutes(5))
            throw new ArgumentOutOfRangeException(nameof(limit));
        if (!worker.WaitForExit((int)Math.Ceiling(limit.TotalMilliseconds)))
            return new(Outcome.WorkerStillRunning, "deadline_elapsed_no_forced_termination");
        if (worker.ExitCode != 0)
            return new(Outcome.ReviewRequired, "worker_failed:" + InspectJournal(journal));
        if (InspectJournal(journal) != "journal_missing")
            return new(Outcome.ReviewRequired, "recovery_journal_remains");
        try
        {
            return verifyRestoration()
                ? new(Outcome.Clean, "independently_verified")
                : new(Outcome.ReviewRequired, "restoration_unverified");
        }
        catch (Exception) { return new(Outcome.ReviewRequired, "restoration_check_failed"); }
    }

    internal static void SelfTest()
    {
        var folder = Path.Combine(Path.GetTempPath(), "pugn-guard-test-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(folder);
        var journal = Path.Combine(folder,"journal.json");
        Process Start(string arg)
        {
            // Only fixed benign fixture commands; no hardware entrypoint.
            var psi = new ProcessStartInfo("dotnet") { UseShellExecute=false, CreateNoWindow=true };
            psi.ArgumentList.Add(typeof(PugNRecoveryGuard).Assembly.Location);
            psi.ArgumentList.Add(arg);
            return Process.Start(psi) ?? throw new Exception("fixture start failed");
        }
        void Expect(string arg, Outcome expected, Func<bool> verify, int ms=10000)
        {
            using var process = Start(arg);
            var actual = Observe(process,journal,TimeSpan.FromMilliseconds(ms),verify);
            if (actual.Status != expected) throw new Exception("guard fixture: " + actual);
            // This fixture self-exits. No forced termination even on timeout.
            if (!process.WaitForExit(10000)) throw new Exception("fixture did not self-exit");
        }
        try
        {
            Expect("--pugn-guard-fixture-ok",Outcome.Clean,()=>true);
            Expect("--pugn-guard-fixture-ok",Outcome.ReviewRequired,()=>false);
            Expect("--pugn-guard-fixture-fail",Outcome.ReviewRequired,()=>throw new Exception("must not verify"));
            Expect("--pugn-guard-fixture-slow",Outcome.WorkerStillRunning,()=>throw new Exception("must not verify"),50);
            File.WriteAllText(journal,"invalid json");
            if (InspectJournal(journal)!="journal_untrusted") throw new Exception("invalid journal accepted");
            Expect("--pugn-guard-fixture-ok",Outcome.ReviewRequired,()=>true);
            File.WriteAllText(journal,JsonSerializer.Serialize(new {
                schema=1, session=Guid.NewGuid(), stage="radio_started",
                timeUtc=DateTimeOffset.UtcNow, ownerPid=123, expectedInf="oem12.inf", radioPid=456
            }));
            if (InspectJournal(journal)!="radio_started") throw new Exception("stage not recognized");
            Expect("--pugn-guard-fixture-fail",Outcome.ReviewRequired,()=>true);
            Expect("--pugn-guard-fixture-ok",Outcome.ReviewRequired,()=>true);
            Console.WriteLine("PugN independent process recovery guard fixture tests passed");
        }
        finally { Directory.Delete(folder,true); }
    }
}
