"""Clean exposed cuff fragments on a locally uniform floor after a long-trouser edit."""

import cv2
import numpy as np
from PIL import Image


def dilate(mask, radius):
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2)
    return cv2.dilate(mask.astype(np.uint8), kernel).astype(bool)


def restore_ankle_background(source, generated, before_labels, after_labels, labels):
    """Return a corrected image only where both a surviving old edge and nearby floor are visible."""
    ids = {name: int(key) for key, name in labels.items()}
    if not {"background", "pants", "feet"}.issubset(ids):
        return None
    before, after = np.asarray(before_labels), np.asarray(after_labels)
    old_pants, new_pants = before == ids["pants"], after == ids["pants"]
    old_shoes, new_shoes = before == ids["feet"], after == ids["feet"]
    if not all(mask.any() for mask in (old_pants, new_pants, old_shoes, new_shoes)):
        return None

    old_y, new_y = np.nonzero(old_pants)[0], np.nonzero(new_pants)[0]
    length = min(np.ptp(old_y), np.ptp(new_y))
    if length < 45 or abs(np.percentile(old_y, 99) - np.percentile(new_y, 99)) > .15 * length:
        return None
    y = np.arange(before.shape[0])[:, None]
    start = min(old_y.max(), new_y.max()) - .24 * length
    band = (y >= start) & (y <= max(old_y.max(), new_y.max()) + .055 * length)
    if not (band & old_shoes & new_shoes).any():
        return None

    radius = max(3, round(.032 * length))
    background = after == ids["background"]
    old_background = before == ids["background"]
    exposed = (old_pants | old_shoes) & background & band
    if exposed.sum() < max(16, .0003 * length ** 2):
        return None
    allowed = background & (old_background | old_pants | old_shoes) & band
    possible = dilate(exposed, radius) & allowed
    ys, _ = np.where(possible)
    xs = np.nonzero(band & (old_pants | new_pants | new_shoes))[1]
    pad = max(24, round(length * .24))
    y0, x0 = max(0, ys.min() - pad), max(0, xs.min() - pad)
    box = np.s_[y0:ys.max() + pad + 1, x0:xs.max() + pad + 1]
    frame = np.asarray(generated)[box]
    earlier = np.asarray(source)[box]
    known = ~dilate(~(background & old_background) | exposed, radius + 2)[box]
    if known.sum() < .25 * known.size:
        return None

    samples = cv2.GaussianBlur(frame, (0, 0), max(1., radius / 3))
    detail = frame.astype(np.float32) - samples
    plate = frame.copy()
    reliable = np.zeros(known.shape, dtype=bool)
    support = possible[box]
    columns = np.arange(frame.shape[1])
    for row in np.flatnonzero(support.any(axis=1)):
        cols = np.flatnonzero(known[row])
        if len(cols) < 6:
            continue
        missing = np.flatnonzero(~known[row] & (columns > cols[0]) & (columns < cols[-1]))
        for gap in np.split(missing, np.where(np.diff(missing) > 1)[0] + 1):
            if not gap.size or not support[row, gap].any():
                continue
            left, right = gap[0] - 1, gap[-1] + 1
            endpoints = samples[row, [left, right]].astype(np.float32)
            if np.abs(endpoints[0] - endpoints[1]).mean() > 42:
                continue
            fraction = (gap - left)[:, None] / (right - left)
            base = endpoints[0] * (1 - fraction) + endpoints[1] * fraction
            # Take only fine texture from verified floor next to this gap.
            donors = cols[(np.arange(len(gap)) + row) % len(cols)]
            plate[row, gap] = np.clip(np.rint(base + .55 * detail[row, donors]), 0, 255)
            reliable[row, gap] = True

    difference = np.abs(frame.astype(np.float32) - plate).mean(axis=2)
    source_difference = np.abs(frame.astype(np.float32) - earlier).mean(axis=2)
    core = support & reliable
    evidence = core & (difference > 12) & (source_difference < difference + 5)
    count, components, stats, _ = cv2.connectedComponentsWithStats(core.astype(np.uint8))
    accept = np.zeros_like(core)
    for index in range(1, count):
        component = components == index
        if np.count_nonzero(evidence & component) >= max(12, .08 * stats[index, cv2.CC_STAT_AREA]):
            accept |= component
    if not accept.any():
        return None
    alpha = cv2.GaussianBlur(accept.astype(np.float32), (0, 0), max(1., radius / 4))
    alpha *= allowed[box] & reliable & dilate(accept, radius // 2)
    alpha *= np.clip((np.arange(frame.shape[0])[:, None] + y0 - start) / (.06 * length), 0, 1)
    # Preserve a subtle contact shadow at the visible shoe edge.
    shoe_distance = cv2.distanceTransform((~new_shoes[box]).astype(np.uint8), cv2.DIST_L2, 5)
    shadow = 1 - .085 * np.exp(-shoe_distance / max(2., radius * .65))
    colour = plate * shadow[:, :, None]
    out = np.array(generated)
    out[box] = np.rint(frame * (1 - alpha[:, :, None]) + colour * alpha[:, :, None]).clip(0, 255)
    return Image.fromarray(out)
