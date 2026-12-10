// SPDX-License-Identifier: GPL-2.0-only
// Offline policy helpers: no Windows hardware or privilege changes.
using System.Security.Cryptography;
using System.Text.RegularExpressions;

namespace NekoDrop.Service;

internal static class PugNBenchPolicy
{
    // Validate exact membership, not merely the presence of an INF/CAT/SYS.
    // A trusted manifest must be provisioned outside this function.
    internal static bool MatchesFiles(IReadOnlyDictionary<string,string> expected,
        IReadOnlyDictionary<string,string> observed)
    {
        if (expected.Count == 0 || expected.Count != observed.Count) return false;
        var normalized = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        foreach (var (name, hash) in expected)
        {
            if (!SafeName(name) || !Regex.IsMatch(hash, "^[0-9a-fA-F]{64}$") ||
                !normalized.TryAdd(name.Replace('\\','/'),hash)) return false;
        }
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var (name, hash) in observed)
        {
            var key = name.Replace('\\','/');
            if (!SafeName(name) || !seen.Add(key) || !normalized.TryGetValue(key,out var approved) ||
                !string.Equals(hash,approved,StringComparison.OrdinalIgnoreCase)) return false;
        }
        return true;
    }

    static bool SafeName(string name)
    {
        var parts = name.Replace('\\','/').Split('/');
        return parts.Length > 0 && parts.All(p => p.Length > 0 && p != "." && p != ".." &&
            Regex.IsMatch(p, @"^[a-zA-Z0-9_. -]+$") && !p.EndsWith('.') && !p.EndsWith(' '));
    }

    // Rebinding is never an automatic response to a hung radio.
    internal static bool MayRestore(bool started, bool shutdownConfirmed, bool pendingBind, bool offBus,
        bool ownershipKnown) => ownershipKnown && !pendingBind && !offBus && (!started || shutdownConfirmed);

    internal static void SelfTest()
    {
        var hash = new string('a',64);
        var expected = new Dictionary<string,string> { ["driver/file.inf"]=hash, ["driver/file.cat"]=hash };
        var observed = new Dictionary<string,string> { ["DRIVER\\file.inf"]=hash, ["driver/file.cat"]=hash.ToUpperInvariant() };
        if (!MatchesFiles(expected,observed)) throw new Exception("matching hashes refused");
        observed["extra.dll"]=hash;
        if (MatchesFiles(expected,observed)) throw new Exception("extra file accepted");
        observed.Remove("extra.dll"); observed["driver/file.cat"]=new string('b',64);
        if (MatchesFiles(expected,observed)) throw new Exception("changed file accepted");
        var escape = new Dictionary<string,string> { ["../file.inf"]=hash };
        if (MatchesFiles(escape,escape)) throw new Exception("escaping name accepted");
        var duplicate = new Dictionary<string,string> { ["a.inf"]=hash, ["A.INF"]=hash };
        if (MatchesFiles(duplicate,duplicate)) throw new Exception("duplicate accepted");
        for (int mask=0; mask<32; mask++)
        {
            bool started=(mask&1)!=0, stopped=(mask&2)!=0, pending=(mask&4)!=0,
                offBus=(mask&8)!=0, known=(mask&16)!=0;
            var actual=MayRestore(started,stopped,pending,offBus,known);
            if (actual && (pending || offBus || !known || (started && !stopped)))
                throw new Exception("unsafe recovery permitted");
        }
        if (!MayRestore(true,true,false,false,true)) throw new Exception("confirmed recovery refused");
        Console.WriteLine("PugN offline helper policy tests passed");
    }
}
