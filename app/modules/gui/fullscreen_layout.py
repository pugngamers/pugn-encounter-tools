"""Aspect-preserving game viewport, independent of Tk for tests."""
def fit_game(width: int, height: int) -> tuple[int, int]:
    width, height = max(1, width), max(1, height)
    if width * 160 <= height * 240:
        return width, max(1, width * 160 // 240)
    return max(1, height * 240 // 160), height
