"""Restore the visible reference hem without scaling a fitted T-shirt horizontally."""

import cv2
import numpy as np
from PIL import Image


def largest_piece(mask):
    count, ids, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    if count == 1:
        return None
    return ids == (1 + stats[1:, cv2.CC_STAT_AREA].argmax())


def smooth(value):
    fraction = np.clip(value, 0, 1)
    return fraction ** 2 * (3 - 2 * fraction)


def hem_positions(base, fitted, protected):
    """Compare the same visible centre columns on both silhouettes."""
    if base is None or fitted is None:
        return None
    ys, xs = np.where(fitted)
    height, width = np.ptp(ys), np.ptp(xs)
    if height < 40 or width < 28:
        return None
    lower = xs[ys > ys.max() - height * .15]
    centre = np.median(lower)
    columns = np.arange(max(0, round(centre - width * .10)),
                        min(base.shape[1], round(centre + width * .10) + 1))
    edges = []
    for mask in (base, fitted):
        band = mask[:, columns]
        edges.append(mask.shape[0] - 1 - np.argmax(band[::-1], axis=0))
    target, initial = edges
    bottom = np.maximum(target, initial)
    valid = (np.minimum(target, initial) >= ys.min() + height * .65) & (bottom < base.shape[0] - 3)
    valid &= base[:, columns].any(axis=0) & fitted[:, columns].any(axis=0)
    for y in edges:
        for offset in (-2, 0, 2):
            valid &= ~protected[np.clip(y + offset, 0, base.shape[0] - 1), columns]
    if np.count_nonzero(valid) < max(6, .6 * len(columns)):
        return None
    return float(np.median(target[valid])), float(np.median(initial[valid])), height, width


def extend_hem(rgb, mask, protected, reference, initial, height, width):
    yy, xx = np.indices(mask.shape, dtype=np.float32)
    amount = reference - initial
    start = initial - min(.145 * height, .23 * width)
    end = initial - 5
    if end <= start:
        return rgb
    sample_y = yy.copy()
    for _ in range(10):
        sample_y = yy - amount * smooth((sample_y - start) / (end - start))
    sample_y = sample_y.astype(np.float32)

    def warp(array):
        return cv2.remap(array, xx, sample_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    margin = cv2.dilate(mask.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(np.float32)
    margin = cv2.GaussianBlur(margin, (0, 0), .9)
    alpha = np.maximum(margin, warp(margin)) * smooth((yy - start) / 6)
    alpha *= 1 - warp(protected.astype(np.float32))
    alpha[protected] = 0
    alpha = alpha[:, :, None]
    return np.rint(rgb * (1 - alpha) + warp(rgb.astype(np.float32)) * alpha).clip(0, 255).astype(np.uint8)


def grip_points(hands, top):
    count, components, stats, _ = cv2.connectedComponentsWithStats(hands.astype(np.uint8))
    _, garment_x = np.where(top)
    centre = np.median(garment_x)
    distance = cv2.distanceTransform((~top).astype(np.uint8), cv2.DIST_L2, 5)
    points = []
    for index in range(1, count):
        x, y, width, height, area = stats[index]
        if area < 90 or width < .60 * height:
            continue
        yy, xx = np.where((components == index) & (distance < 6))
        if len(xx) < 8:
            continue
        left = x + width / 2 < centre
        inside = xx >= x + .68 * width if left else xx <= x + .32 * width
        contact = inside & (yy > y + .05 * height) & (yy < y + .47 * height)
        if contact.sum() >= 3:
            points.append((np.median(xx[contact]), np.median(yy[contact]), width, left))
    if len(points) == 2 and points[0][3] != points[1][3] and abs(points[0][1] - points[1][1]) <= .18 * np.ptp(garment_x):
        return points
    return []


def grip_shading(rgb, source, source_top, hands, fitted_top, protected):
    if source_top is None:
        return rgb
    points = grip_points(hands, source_top)
    if not points:
        return rgb
    yy, xx = np.indices(hands.shape, dtype=np.float32)
    support = np.zeros(hands.shape, np.float32)
    for px, py, width, left in points:
        toward = (xx - px) * (1 if left else -1)
        distance = (toward / (.79 * width)) ** 2 + ((yy - py - .06 * width) / (.50 * width)) ** 2
        support = np.maximum(support, (1 - smooth((distance - .20) / .80)) * smooth((toward + 4) / 8))
    interior = source_top & fitted_top & ~protected
    edge = cv2.distanceTransform(interior.astype(np.uint8), cv2.DIST_L2, 5)
    support *= smooth((edge - .7) / 3)
    luminance = np.asarray(source, dtype=np.float32) @ np.float32([.2126, .7152, .0722])
    log_luminance = np.log(np.maximum(luminance, 4))
    weights = source_top.astype(np.float32)

    def lowpass(sigma):
        numerator = cv2.GaussianBlur(log_luminance * weights, (0, 0), sigma)
        return numerator / np.maximum(cv2.GaussianBlur(weights, (0, 0), sigma), .001)

    gain = np.exp(1.38 * np.clip(lowpass(1.4) - lowpass(15), -.24, .20) * support)
    return np.rint(rgb * gain[:, :, None]).clip(0, 255).astype(np.uint8)


def restore_tee_length(source, candidate, source_mask, baseline_mask, candidate_mask, labels):
    ids = {name: index for index, name in labels.items()}
    src = np.asarray(source_mask)
    fit = np.asarray(candidate_mask)
    base_top = largest_piece(np.asarray(baseline_mask) == ids["top"])
    fit_top = largest_piece(fit == ids["top"])
    foreground = [ids[key] for key in ("face", "hair", "glasses", "arms", "hands", "bag") if key in ids]
    protected = np.isin(src, foreground) | np.isin(fit, foreground)
    positions = hem_positions(base_top, fit_top, protected)
    if positions is None:
        return candidate.copy(), "hem_not_visible"
    target, initial, height, width = positions
    amount = target - initial
    if amount < 0 or amount > .09 * height:
        return candidate.copy(), "outside_extension_range"
    rgb = np.asarray(candidate)
    if amount:
        rgb = extend_hem(rgb, fit_top, protected, target, initial, height, width)
    rgb = grip_shading(rgb, source, largest_piece(src == ids["top"]), src == ids["hands"], fit_top, protected)
    return Image.fromarray(rgb), f"reference_y={target:.1f} initial_y={initial:.1f} extension_px={amount:.1f}"
