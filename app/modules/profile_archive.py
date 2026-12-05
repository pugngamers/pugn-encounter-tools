"""Remove an inactive profile from the selector without destroying its data."""
import os
from pathlib import Path
from datetime import datetime
import uuid
from turbo_common import ProfileLock


def _redirected(path):
    return path.is_symlink() or getattr(path,"is_junction",lambda:False)()


def archive_profile(profiles_root, profile_path):
    root=Path(profiles_root).resolve(strict=True)
    source=Path(profile_path)
    if _redirected(source) or not source.is_dir() or source.name.startswith("_"):
        raise ValueError("Not a normal game profile directory.")
    source=source.resolve(strict=True)
    if source.parent!=root or not (source/"metadata.yml").is_file():
        raise ValueError("Only a named profile directly inside the profiles folder can be deleted.")
    archive=root/"_deleted"
    if _redirected(archive):
        raise ValueError("Deleted-profile archive must be a local directory.")
    archive.mkdir(exist_ok=True)
    if _redirected(archive) or archive.resolve().parent!=root:
        raise ValueError("Invalid deleted-profile archive directory.")
    dest=archive/(source.name+"--"+datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:8])
    # Windows normally refuses to rename a directory containing the open
    # lock handle. Check the OS lock first, then close our own handle for
    # the rename. A competing open handle can cause the rename to fail;
    # report that failure without deleting or copying any data.
    with ProfileLock(source):
        if os.name!="nt":
            os.rename(source,dest)
            return dest
    os.rename(source,dest)
    return dest
