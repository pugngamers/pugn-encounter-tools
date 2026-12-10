// SPDX-License-Identifier: GPL-2.0-only
// Independent read-only verification of the exact original adapter.
using System.Diagnostics;
using System.Text.RegularExpressions;

namespace NekoDrop.Service;

internal static class PugNRestorationVerifier
{
    internal sealed record Baseline(string InstanceId, string Inf, string Service, string Provider);
    internal sealed record Evidence(bool SameDevice, bool SameInf, bool SameService,
        bool SameProvider, bool Started, bool VendorBound, bool NoPendingBind,
        bool RadioProcessesAbsent, bool Connected);
    internal static bool Confirm(Evidence e) => e.SameDevice && e.SameInf &&
        e.SameService && e.SameProvider && e.Started && e.VendorBound &&
        e.NoPendingBind && e.RadioProcessesAbsent && e.Connected;

    internal static Baseline Capture(Card.Info card)
    {
        var inf = Path.GetFileName(card.InfPath);
        if (!Regex.IsMatch(card.InstanceId, @"^PCI\\VEN_14C3&DEV_(0616|7922)(?:&|\\|$)", RegexOptions.IgnoreCase) ||
            !Regex.IsMatch(inf, @"^oem[0-9]+\.inf$", RegexOptions.IgnoreCase) ||
            !card.Provider.Contains("MediaTek", StringComparison.OrdinalIgnoreCase) ||
            !Card.VendorDriverStarted(card, card.InstanceId, inf))
            throw new InvalidOperationException("Original signed-package identity must be verified before capture");
        return new(card.InstanceId, inf, card.Service, card.Provider);
    }

    static bool Eq(string a,string b) => string.Equals(a,b,StringComparison.OrdinalIgnoreCase);
    internal static Evidence Inspect(Baseline b)
    {
        var card = Card.Find(b.InstanceId);
        if (card is null) return new(false,false,false,false,false,false,false,false,false);
        bool absent = true;
        foreach (var name in new[] { "nekodrop-radio-mtk", "awdld", "mtkradio" })
        {
            var processes = Process.GetProcessesByName(name);
            if (processes.Length != 0) absent=false;
            foreach (var process in processes) process.Dispose();
        }
        bool vendor=Card.VendorDriverStarted(card,b.InstanceId,b.Inf);
        bool connected=vendor && card.NetworkInterfaceId is Guid wifi &&
            Wlan.Current(out _,readKey:false,interfaceId:wifi) is not null;
        return new(Eq(card.InstanceId,b.InstanceId),Eq(Path.GetFileName(card.InfPath),b.Inf),
            Eq(card.Service,b.Service),Eq(card.Provider,b.Provider),card.Started && card.Problem==0,
            vendor,Card.PendingBind(card.HardwareId) is null,absent,connected);
    }

    internal static bool Verify(Baseline b)
    {
        try { return Confirm(Inspect(b)); }
        catch (Exception) { return false; }
    }

    internal static void SelfTest()
    {
        for (int i=0;i<512;i++)
        {
            bool Bit(int n) => (i & (1<<n)) != 0;
            var evidence = new Evidence(Bit(0),Bit(1),Bit(2),Bit(3),Bit(4),
                Bit(5),Bit(6),Bit(7),Bit(8));
            if (Confirm(evidence) != (i==511)) throw new Exception("Restoration evidence gate failed");
        }
        Console.WriteLine("PugN restoration evidence policy: all 512 combinations passed");
    }
}
