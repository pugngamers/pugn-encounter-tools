// SPDX-License-Identifier: GPL-2.0-only
// Verify a separately approved runtime before any privileged launch.
// No trust-on-first-use, signing secrets, installation or hardware access.
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace NekoDrop.Service;

internal static class PugNPackageTrust
{
    const string Revision = "b8173a9ac5766c9a1c46d295ccb93404c7dcbef2";
    const string Domain = "PugN MT7922 bench runtime v1\0";
    internal const string ManifestName = "pugn-runtime.json";
    internal const string SignatureName = "pugn-runtime.sig";
    const int MaxManifest = 1024*1024;

    static void RegularPath(string path)
    {
        if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("Reparse points are forbidden");
    }

    static byte[] ReadBounded(string path,int max)
    {
        RegularPath(path);
        using var stream = new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read);
        if (stream.Length <= 0 || stream.Length > max) throw new InvalidDataException("Invalid metadata size");
        var bytes = new byte[(int)stream.Length];
        stream.ReadExactly(bytes);
        if (stream.ReadByte()!=-1) throw new InvalidDataException("Metadata changed");
        return bytes;
    }

    static Dictionary<string,string> Scan(string root)
    {
        var results = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        var pending = new Stack<string>();
        pending.Push(root);
        while (pending.Count>0)
        {
            var dir=pending.Pop();
            RegularPath(dir);
            foreach (var path in Directory.EnumerateFileSystemEntries(dir))
            {
                RegularPath(path);
                if (Directory.Exists(path)) { pending.Push(path); continue; }
                var relative=Path.GetRelativePath(root,path).Replace('\\','/');
                if (relative == ManifestName || relative == SignatureName) continue;
                if (results.Count>=4096) throw new InvalidDataException("Too many runtime files");
                using var stream = new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read);
                if (!results.TryAdd(relative,Convert.ToHexString(SHA256.HashData(stream))))
                    throw new InvalidDataException("Duplicate runtime path");
            }
        }
        return results;
    }

    // trustedPublicKeySpki must come from an independently provisioned,
    // administrator-protected trust root. Never read the key from this package.
    // This verifies content, not directory ACLs or Windows driver signing.
    internal static bool Verify(string root,byte[] trustedPublicKeySpki)
    {
        try
        {
            if (trustedPublicKeySpki.Length==0) return false;
            root=Path.GetFullPath(root);
            for (var dir=new DirectoryInfo(root);dir is not null;dir=dir.Parent) RegularPath(dir.FullName);
            var raw=ReadBounded(Path.Combine(root,ManifestName),MaxManifest);
            var sig=ReadBounded(Path.Combine(root,SignatureName),1024);
            using var rsa=RSA.Create();
            rsa.ImportSubjectPublicKeyInfo(trustedPublicKeySpki,out var read);
            if (read!=trustedPublicKeySpki.Length || rsa.KeySize<3072) return false;
            var message=Encoding.ASCII.GetBytes(Domain).Concat(raw).ToArray();
            if (!rsa.VerifyData(message,sig,HashAlgorithmName.SHA256,RSASignaturePadding.Pss)) return false;
            using var json=JsonDocument.Parse(raw,new JsonDocumentOptions {MaxDepth=5});
            var top=json.RootElement;
            var keys=new HashSet<string>(StringComparer.Ordinal);
            foreach (var field in top.EnumerateObject()) if (!keys.Add(field.Name)) return false;
            if (!keys.SetEquals(new[]{"schema","product","revision","files"}) ||
                top.GetProperty("schema").GetInt32()!=1 ||
                top.GetProperty("product").GetString()!="PugN MT7922 bench runtime" ||
                top.GetProperty("revision").GetString()!=Revision) return false;
            var expected=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
            foreach (var field in top.GetProperty("files").EnumerateObject())
            {
                if (expected.Count>=4096 || !expected.TryAdd(field.Name,field.Value.GetString() ?? "")) return false;
            }
            return PugNBenchPolicy.MatchesFiles(expected,Scan(root));
        }
        catch (Exception) { return false; }
    }

    internal static void SelfTest()
    {
        var root=Path.Combine(Path.GetTempPath(),"pugn-trust-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try
        {
            using var rsa=RSA.Create(3072);
            var pub=rsa.ExportSubjectPublicKeyInfo();
            var data=Encoding.UTF8.GetBytes("harmless test fixture");
            var payload=Path.Combine(root,"fixture.bin");
            File.WriteAllBytes(payload,data);
            var raw=JsonSerializer.SerializeToUtf8Bytes(new {
                schema=1,product="PugN MT7922 bench runtime",revision=Revision,
                files=new Dictionary<string,string>{{"fixture.bin",Convert.ToHexString(SHA256.HashData(data))}}
            });
            var sig=rsa.SignData(Encoding.ASCII.GetBytes(Domain).Concat(raw).ToArray(),HashAlgorithmName.SHA256,RSASignaturePadding.Pss);
            File.WriteAllBytes(Path.Combine(root,ManifestName),raw);
            File.WriteAllBytes(Path.Combine(root,SignatureName),sig);
            if (!Verify(root,pub)) throw new Exception("valid fixture refused");
            if (Verify(root,Array.Empty<byte>())) throw new Exception("missing key accepted");
            using var other=RSA.Create(3072);
            if (Verify(root,other.ExportSubjectPublicKeyInfo())) throw new Exception("wrong publisher accepted");
            File.AppendAllText(payload,"changed");
            if (Verify(root,pub)) throw new Exception("modified payload accepted");
            File.WriteAllBytes(payload,data);
            File.WriteAllText(Path.Combine(root,"extra.dll"),"fixture");
            if (Verify(root,pub)) throw new Exception("extra payload accepted");
            File.Delete(Path.Combine(root,"extra.dll"));
            File.Delete(payload);
            if (Verify(root,pub)) throw new Exception("missing payload accepted");
            File.WriteAllBytes(payload,data);
            sig[0]^=1;
            File.WriteAllBytes(Path.Combine(root,SignatureName),sig);
            if (Verify(root,pub)) throw new Exception("invalid signature accepted");
            Console.WriteLine("PugN runtime signature and exact file verification tests passed");
        }
        finally {Directory.Delete(root,true);}
    }
}
