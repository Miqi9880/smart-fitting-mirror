import pytest
from PIL import Image

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")  # The GPU worker owns this dependency.
from backend.trouser_hem import restore_ankle_background


def scene():
    labels = {0: "background", 6: "pants", 15: "feet"}
    old = np.zeros((200, 240), np.uint8)
    new = old.copy()
    for left in (67, 128):
        old[36:167, left - 7:left + 42] = 6
        new[36:163, left:left + 36] = 6
        old[164:183, left + 3:left + 28] = 15
        new[163:183, left + 3:left + 28] = 15
    src = np.full((*old.shape, 3), (201, 185, 161), dtype=np.uint8)
    src[old == 6] = [153, 147, 121]
    src[old == 15] = [22, 24, 19]
    target = np.full_like(src, (201, 185, 161))
    target[new == 6] = [40, 70, 100]
    target[new == 15] = [22, 24, 19]
    return src, target, old, new, labels


def test_old_cuff_removed_without_painting_new_seams_or_shoes():
    src, target, old, new, labels = scene()
    leftover = np.zeros_like(old, bool)
    leftover[149:161, 61:67] = True
    generated = target.copy()
    generated[leftover] = src[leftover]
    result = restore_ankle_background(Image.fromarray(src), Image.fromarray(generated), old, new, labels)
    assert result is not None
    out = np.asarray(result)
    assert np.all(out[new != 0] == generated[new != 0])
    assert np.all(out[:134] == generated[:134])
    assert np.abs(out[leftover].astype(float) - target[leftover]).mean() < 7


def test_clean_floor_and_missing_shoes_skip_correction():
    src, clean, old, new, labels = scene()
    assert restore_ankle_background(Image.fromarray(src), Image.fromarray(clean), old, new, labels) is None
    new[new == 15] = 0
    assert restore_ankle_background(Image.fromarray(src), Image.fromarray(clean), old, new, labels) is None
