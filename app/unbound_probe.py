"""Isolated Unbound boot smoke test using the installed mGBA Python runtime.

No profiles, saves, automation, or game memory writes. No ROM or screenshot
is uploaded. Only a compact JSON report is printed to the terminal.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from modules.unbound_identity import verify_unbound


def smoke_test(path, frames=600):
    if not 1 <= frames <= 3600:
        raise ValueError("Frame count must be between 1 and 3600.")
    identity = verify_unbound(path)
    import mgba.core
    import mgba.image
    import mgba.log
    mgba.log.silence()

    # A disposable ROM copy isolates any emulator-created sidecar files.
    # No battery save is loaded and the real ROM is never opened by mGBA.
    with tempfile.TemporaryDirectory(prefix="pugn-unbound-probe-") as tmp:
        copy = Path(tmp) / "probe.gba"
        shutil.copyfile(path, copy)
        verify_unbound(copy)
        core = mgba.core.load_path(str(copy))
        if not core:
            raise RuntimeError("mGBA could not load the exact ROM.")
        width, height = core.desired_video_dimensions()
        screen = mgba.image.Image(width, height)
        core.set_video_buffer(screen)
        core.reset()
        first = core.frame_counter
        audio = core.get_audio_channels()
        for _ in range(frames):
            core.run_frame()
            audio.clear()
        advanced = core.frame_counter - first
        if advanced != frames:
            raise RuntimeError(f"Unexpected frame advancement: {advanced}")
        if (width, height) != (240, 160):
            raise RuntimeError("Unexpected GBA video dimensions.")
        result = {"identity": identity, "frames_advanced": advanced,
                  "video_dimensions": [width, height],
                  "boot_smoke_test": "passed",
                  "encounter_automation": "not implemented or validated"}
        del core
    verify_unbound(path)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom", type=Path)
    parser.add_argument("--frames", type=int, default=600)
    parser.add_argument("--identity-only", action="store_true")
    args = parser.parse_args()
    print(json.dumps(verify_unbound(args.rom) if args.identity_only else
                     smoke_test(args.rom, args.frames), indent=2, ensure_ascii=True))
