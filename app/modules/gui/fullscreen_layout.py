"""Aspect-preserving game viewport, independent of Tk for tests."""
def fit_game(width: int, height: int) -> tuple[int, int]:
    width, height = max(1, width), max(1, height)
    if width * 160 <= height * 240:
        return width, max(1, width * 160 // 240)
    return max(1, height * 240 // 160), height


def playback_settings(emulator):
    """Read actual core settings, not the button label or a cached speed."""
    return (emulator.get_throttle(), emulator.get_speed_factor(),
            emulator.get_video_enabled(), emulator.get_audio_enabled(),
            emulator.get_render_frameskip())


def restore_playback_settings(emulator, settings):
    """Only apply changes; avoid restarting audio or the renderer needlessly."""
    throttle, factor, video, audio, skip = settings
    if emulator.get_throttle() != throttle:
        emulator.set_throttle(throttle)
    if emulator.get_speed_factor() != factor:
        emulator.set_speed_factor(factor)
    if emulator.get_video_enabled() != video:
        emulator.set_video_enabled(video)
    if emulator.get_audio_enabled() != audio:
        emulator.set_audio_enabled(audio)
    # Throttle and video setters may change frameskip, so restore it last.
    if emulator.get_render_frameskip() != skip:
        emulator.set_render_frameskip(skip)
