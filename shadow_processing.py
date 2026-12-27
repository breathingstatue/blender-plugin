"""Grayscale shadow masks: smooth coverage, antialiased edges, adjustable density."""
import numpy as np


def shadow_pixels(pixels, width, height, threshold, output_size, density=0.82, softness=1.25):
    rgba = np.asarray(pixels, dtype=np.float32).reshape(height, width, 4)
    # Threshold actual occlusion. The former fourth-root remap amplified faint
    # surrounding AO into solid coverage, making the silhouette too wide.
    mask = np.clip(1.0 - rgba[:, :, :3].mean(axis=2), 0.0, 1.0)
    coverage = np.clip((mask - threshold + 0.04) / 0.08, 0.0, 1.0)
    coverage = coverage * coverage * (3.0 - 2.0 * coverage)
    if width != height or width % output_size:
        raise ValueError('Shadow bake must be a square integer multiple of its output size.')
    factor = width // output_size
    sigma = max(0.0, float(softness)) * factor
    if sigma > 0:
        radius = max(1, int(np.ceil(3 * sigma)))
        offsets = np.arange(-radius, radius + 1, dtype=np.float32)
        weights = np.exp(-(offsets * offsets) / (2 * sigma * sigma))
        weights /= weights.sum()
        for axis in (0, 1):
            pad = [(0, 0), (0, 0)]
            pad[axis] = (radius, radius)
            padded = np.pad(coverage, pad, mode='constant')
            blurred = np.zeros_like(coverage)
            for i, weight in enumerate(weights):
                section = [slice(None), slice(None)]
                section[axis] = slice(i, i + coverage.shape[axis])
                blurred += weight * padded[tuple(section)]
            coverage = blurred
    # Area downsampling preserves partial pixel coverage along diagonal edges.
    coverage = coverage.reshape(output_size, factor, output_size, factor).mean(axis=(1, 3))
    result = np.ones((output_size, output_size, 4), dtype=np.float32)
    result[:, :, :3] = (np.clip(coverage, 0, 1) * np.clip(density, 0, 1))[:, :, None]
    return result.reshape(-1)
