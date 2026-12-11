// SPDX-License-Identifier: GPL-2.0-only
// Read-only fresh driver-store export verification. No bind or install.
using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.RegularExpressions;

namespace NekoDrop.Service;

internal static class PugNDriverBackup
{
    internal static string RequireOriginalInf(string path, string expectedInf)
    {
        string basename=Path.GetFileName(path);
        string windows=Environment.GetFolderPath(Environment.SpecialFolder.Windows);
        if(!Regex.IsMatch(basename,@"^oem[0-9]+\.inf$",RegexOptions.IgnoreCase) ||
           !string.Equals(basename,Path.GetFileName(expectedInf),StringComparison.OrdinalIgnoreCase) ||
           !string.Equals(Path.GetFullPath(path),Path.Combine(windows,"INF",basename),StringComparison.OrdinalIgnoreCase) ||
           !File.Exists(path) || (File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0)
            throw new IOException("Original Windows OEM INF is absent or changed");
        return basename;
    }

    static Dictionary<string,string> Inventory(string root)
    {
        var pending=new Stack<string>();
        var files=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        pending.Push(root);
        int entries=0;
        while(pending.Count!=0)
        {
            string dir=pending.Pop();
            if((File.GetAttributes(dir)&FileAttributes.ReparsePoint)!=0)
                throw new IOException("Redirected backup folder");
            foreach(string path in Directory.EnumerateFileSystemEntries(dir))
            {
                if(++entries>4096)throw new IOException("Driver backup too large");
                var attrs=File.GetAttributes(path);
                if((attrs&FileAttributes.ReparsePoint)!=0)throw new IOException("Redirected backup entry");
                if((attrs&FileAttributes.Directory)!=0){pending.Push(path);continue;}
                using var stream=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read);
                if(!files.TryAdd(Path.GetRelativePath(root,path).Replace('\\','/'),
                    Convert.ToHexString(SHA256.HashData(stream))))
                    throw new IOException("Duplicate backup entry");
            }
        }
        return files;
    }

    internal static void RequireFreshMatch(string originalInf,string expectedInf,string backup)
    {
        // Caller must already hold the hardware lease mutex and pass the
        // protected-directory deployment gate. Exporting does not bind.
        string name=RequireOriginalInf(originalInf,expectedInf);
        string scratch=Path.Combine(ServiceConfig.Folder,"export-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(scratch);
        bool exportFinished=false;
        try
        {
            var psi=new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"pnputil.exe"))
            {
                UseShellExecute=false,CreateNoWindow=true
            };
            psi.ArgumentList.Add("/export-driver");
            psi.ArgumentList.Add(name);
            psi.ArgumentList.Add(scratch);
            using var child=Process.Start(psi)??throw new IOException("Driver export could not start");
            if(!child.WaitForExit(60000))
                throw new IOException("Driver export outcome unknown; acquisition refused");
            exportFinished=true;
            if(child.ExitCode!=0)throw new IOException("Original driver export failed");
            var reference=Inventory(scratch);
            var observed=Inventory(backup);
            if(!reference.Keys.Any(p=>p.EndsWith(".inf",StringComparison.OrdinalIgnoreCase)) ||
               !reference.Keys.Any(p=>p.EndsWith(".cat",StringComparison.OrdinalIgnoreCase)) ||
               !reference.Keys.Any(p=>p.EndsWith(".sys",StringComparison.OrdinalIgnoreCase)) ||
               !PugNBenchPolicy.MatchesFiles(reference,observed))
                throw new IOException("Protected original driver backup differs from active driver-store package");
        }
        finally
        {
            // On uncertain process exit leave the scratch directory alone.
            // No driver operation was performed and no hardware lease started.
            if(exportFinished)Directory.Delete(scratch,true);
        }
    }
}
