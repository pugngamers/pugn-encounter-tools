// SPDX-License-Identifier: GPL-2.0-only
// Fail-closed runtime deployment gate. Does not create trust, change ACLs,
// install a driver or authorize hardware execution by itself.
using System.Security.AccessControl;
using System.Security.Principal;

namespace NekoDrop.Service;

internal static class PugNDeploymentGate
{
    static readonly SecurityIdentifier SystemSid = new(WellKnownSidType.LocalSystemSid,null);
    static readonly SecurityIdentifier AdminSid = new(WellKnownSidType.BuiltinAdministratorsSid,null);

    static bool Trusted(SecurityIdentifier? sid)
    {
        if (sid is null) return false;
        if (sid.Equals(SystemSid) || sid.Equals(AdminSid)) return true;
        // Windows servicing identity, not a caller-supplied name.
        try
        {
            return sid.Equals(new NTAccount(@"NT SERVICE\TrustedInstaller")
                .Translate(typeof(SecurityIdentifier)));
        }
        catch (IdentityNotMappedException) { return false; }
    }

    // Ancestors may allow creation of unrelated siblings (e.g. ProgramData).
    // They may not allow untrusted principals to replace a protected child.
    const FileSystemRights ParentMutation = FileSystemRights.DeleteSubdirectoriesAndFiles |
        FileSystemRights.Delete | FileSystemRights.ChangePermissions |
        FileSystemRights.TakeOwnership | FileSystemRights.WriteAttributes |
        FileSystemRights.WriteExtendedAttributes;
    const FileSystemRights SubtreeMutation = ParentMutation |
        FileSystemRights.WriteData | FileSystemRights.AppendData;

    static void VerifyAcl(FileSystemInfo item,bool ancestor)
    {
        item.Refresh();
        if (!item.Exists || (item.Attributes & FileAttributes.ReparsePoint)!=0)
            throw new IOException("Missing or redirected deployment path");
        FileSystemSecurity acl = item is DirectoryInfo dir
            ? dir.GetAccessControl(AccessControlSections.Owner|AccessControlSections.Access)
            : ((FileInfo)item).GetAccessControl(AccessControlSections.Owner|AccessControlSections.Access);
        if (!Trusted(acl.GetOwner(typeof(SecurityIdentifier)) as SecurityIdentifier))
            throw new IOException("Deployment path has unapproved owner");
        // Inspect raw DACL as well: a null DACL grants unrestricted access.
        var descriptor = new RawSecurityDescriptor(acl.GetSecurityDescriptorBinaryForm(),0);
        if (descriptor.DiscretionaryAcl is null)
            throw new IOException("Deployment path has no restricted DACL");
        var mask=ancestor?ParentMutation:SubtreeMutation;
        foreach (GenericAce generic in descriptor.DiscretionaryAcl)
        {
            if ((generic.AceFlags & AceFlags.InheritOnly)!=0) continue;
            // Refuse unfamiliar ACEs rather than ignoring a possible grant.
            if (generic is not CommonAce ace || ace.IsCallback)
                throw new IOException("Unsupported deployment access rule");
            if (ace.AceQualifier==AceQualifier.AccessDenied) continue;
            if (ace.AceQualifier!=AceQualifier.AccessAllowed)
                throw new IOException("Unsupported deployment access qualifier");
            // Generic access masks may not have been mapped to file rights.
            const uint GenericWrite=0x40000000, GenericAll=0x10000000;
            uint rights=unchecked((uint)ace.AccessMask);
            if (!Trusted(ace.SecurityIdentifier) &&
                ((rights & (uint)mask)!=0 || (rights & (GenericWrite|GenericAll))!=0))
                throw new IOException("Untrusted principal may modify deployment");
        }
    }

    static void VerifyTree(string path)
    {
        var root=new DirectoryInfo(Path.GetFullPath(path));
        for(var ancestor=root.Parent;ancestor is not null;ancestor=ancestor.Parent)
            VerifyAcl(ancestor,true);
        var pending=new Stack<FileSystemInfo>();
        pending.Push(root);
        int entries=0;
        while(pending.Count>0)
        {
            var entry=pending.Pop();
            if (++entries>8192) throw new IOException("Deployment tree exceeds limit");
            VerifyAcl(entry,false);
            if(entry is DirectoryInfo directory)
                foreach(var child in directory.EnumerateFileSystemInfos()) pending.Push(child);
        }
    }

    internal static void RequireApprovedRuntime(string root,string backup)
    {
        string programFiles=Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        string data=Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData);
        string approved=Path.Combine(programFiles,"PugN-MT7922-Bench");
        string trust=Path.Combine(programFiles,"PugN-MT7922-Trust");
        string state=Path.Combine(data,"PugN-MT7922-Bench");
        string approvedBackup=Path.Combine(state,"original-driver-backup");
        static string Norm(string path)=>Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
        if (!StringComparer.OrdinalIgnoreCase.Equals(Norm(root),Norm(approved)) ||
            !StringComparer.OrdinalIgnoreCase.Equals(Norm(backup),Norm(approvedBackup)) ||
            !StringComparer.OrdinalIgnoreCase.Equals(Norm(ServiceConfig.Folder),Norm(state)))
            throw new IOException("Refusing non-isolated deployment paths");
        // The trust anchor must be separately provisioned by the maintainer.
        // Never trust a public key carried inside the runtime directory.
        VerifyTree(trust);
        VerifyTree(approved);
        VerifyTree(state);
        var keyPath=Path.Combine(trust,"publisher.spki");
        using var keyStream=new FileStream(keyPath,FileMode.Open,FileAccess.Read,FileShare.Read);
        if(keyStream.Length<1 || keyStream.Length>2048)
            throw new IOException("Invalid publisher trust anchor");
        var key=new byte[(int)keyStream.Length];
        keyStream.ReadExactly(key);
        if (!PugNPackageTrust.Verify(approved,key))
            throw new IOException("Runtime manifest signature or exact inventory refused");
        // ACL and manifest checks do not independently verify a driver export,
        // kernel driver trust, or recovery after a crashed privileged worker.
    }
}
