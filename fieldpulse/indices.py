"""The two satellite indices, and the cloud mask."""
import numpy as np

# Sentinel-2 labels every pixel in its SCL (scene classification) band.
# 4 = plants, 5 = bare soil, 6 = water. Water stays in because a newly planted
# paddy field is flooded. Everything else (cloud, shadow, no data) is dropped.
CLEAR_CLASSES = (4, 5, 6)


def _normalised_difference(a, b):
    a, b = np.asarray(a, dtype="float64"), np.asarray(b, dtype="float64")
    total = a + b
    out = np.full(total.shape, np.nan)
    np.divide(a - b, total, out=out, where=total > 0)
    return out


def ndvi(nir, red):
    """Greenness. Healthy leaves reflect a lot of NIR and absorb red."""
    return _normalised_difference(nir, red)


def lswi(nir, swir):
    """Leaf and surface water. Water absorbs SWIR, so wet crops score higher."""
    return _normalised_difference(nir, swir)


def clear_mask(scl):
    return np.isin(scl, CLEAR_CLASSES)
