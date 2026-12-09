using System.Text.Json;
using PKHeX.Core;

// Read-only companion. A legal-format result is not proof of natural acquisition.
try
{
    if (args.Length == 1 && args[0] == "--self-test")
    {
        var sample = new PK3 { PID = 0x12341234, ID32 = 0, Species = 4, IV_HP = 31, IV_SPA = 27, IV_SPE = 31 };
        sample.RefreshChecksum();
        if (!sample.ChecksumValid || !sample.IsShiny || sample.IV_HP != 31 || sample.IV_SPA != 27)
            throw new InvalidOperationException("Synthetic PK3 decode test failed.");
        Console.WriteLine("PKHEX_CHECK status=PASS (synthetic checksum and identity only)");
        return 0;
    }
    if (args.Length != 1)
        throw new ArgumentException("Usage: PugN.PKHeXCheck <verified-starter.pk3>");
    var path = args[0];
    var bytes = File.ReadAllBytes(path);
    if (bytes.Length is not (80 or 100))
        throw new ArgumentException("Expected an 80- or 100-byte Gen III Pokémon record.");
    var pk = new PK3(bytes);
    if (!pk.ChecksumValid || pk.Species == 0 || pk.Species > 386 || pk.FlagIsBadEgg || pk.IsEgg)
        throw new InvalidDataException("Invalid Gen III Pokémon record.");
    var analysis = new LegalityAnalysis(pk);
    Console.WriteLine(JsonSerializer.Serialize(new {
        species = pk.Species, speciesInternal = pk.SpeciesInternal, abilitySlot = pk.AbilityBit ? 1 : 0, level = pk.CurrentLevel, pid = pk.PID, tid = pk.TID16, sid = pk.SID16,
        shiny = pk.IsShiny, nature = (int)pk.Nature,
        ivs = new[] { pk.IV_HP, pk.IV_ATK, pk.IV_DEF, pk.IV_SPA, pk.IV_SPD, pk.IV_SPE },
        checksumValid = pk.ChecksumValid, parsed = analysis.Parsed, legal = analysis.Valid
    }));
    return analysis.Parsed && analysis.Valid ? 0 : 2;
}
catch (Exception ex)
{
    Console.Error.WriteLine(ex.Message);
    return 1;
}
