"""Find Sentinel-2 images and measure each field in them.

Images come from Earth Search, a free public catalogue. They are Cloud
Optimised GeoTIFFs, so we read only the few pixels over a field instead of
downloading the whole image (hundreds of MB).
"""
import math
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import rasterio
import rasterio.errors
import requests
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.windows import from_bounds
from rasterio.warp import transform_geom
from shapely.geometry import mapping, shape

from .indices import clear_mask, lswi, ndvi

SEARCH_URL = "https://earth-search.aws.element84.com/v1/search"
COLLECTION = "sentinel-2-l2a"
MIN_CLEAR = 0.7   # skip the image if clouds hide more than 30% of the field
MIN_PIXELS = 10   # smaller than this and the average means little
WORKERS = 8       # images read at the same time; most of the time is spent waiting for downloads
EDGE_BUFFER = 5   # metres trimmed off each side; more would erase small farm plots

GDAL_OPTIONS = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    "GDAL_HTTP_MAX_RETRY": "4",
    "GDAL_HTTP_RETRY_DELAY": "2",
}


def search_images(bbox, start, end, max_cloud=80):
    """Return the catalogue entries that touch bbox between two dates."""
    params = {
        "collections": COLLECTION,
        "bbox": ",".join(str(round(v, 6)) for v in bbox),
        "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
        "limit": 100,
    }
    url, items = SEARCH_URL, []
    while url:
        reply = requests.get(url, params=params, timeout=60)
        reply.raise_for_status()
        page = reply.json()
        items += page["features"]
        # Results come in pages. The "next" link already holds the parameters.
        url = next((l["href"] for l in page.get("links", []) if l["rel"] == "next"), None)
        params = None
    items = [i for i in items if i["properties"].get("eo:cloud_cover", 100) <= max_cloud]
    return sorted(items, key=lambda i: i["properties"]["datetime"])


def _snap(bounds, step=20):
    """Grow the box to the 20 m grid so 10 m and 20 m bands line up."""
    left, bottom, right, top = bounds
    return (math.floor(left / step) * step, math.floor(bottom / step) * step,
            math.ceil(right / step) * step, math.ceil(top / step) * step)


def _read(href, bounds, out_shape=None):
    with rasterio.open(href) as src:
        window = from_bounds(*bounds, transform=src.transform).round_offsets().round_lengths()
        data = src.read(1, window=window, out_shape=out_shape, resampling=Resampling.nearest)
        return data, src.window_transform(window)


def measure_field(item, geometry):
    """Average NDVI and LSWI of one field (lon/lat polygon) in one image.

    Returns None if the field is outside the image, too small or too cloudy.
    """
    assets = {name: item["assets"][name]["href"] for name in ("red", "nir", "swir16", "scl")}
    with rasterio.Env(**GDAL_OPTIONS):
        with rasterio.open(assets["red"]) as src:
            crs, image = src.crs, src.bounds
        field = shape(transform_geom("EPSG:4326", crs, mapping(geometry))).buffer(-EDGE_BUFFER)
        if field.is_empty:
            return None
        box = _snap(field.bounds)
        if (box[0] < image.left or box[1] < image.bottom
                or box[2] > image.right or box[3] > image.top):
            return None

        # Read the small cloud band first. If it is cloudy, stop here.
        red_shape = (round((box[3] - box[1]) / 10), round((box[2] - box[0]) / 10))
        scl, _ = _read(assets["scl"], box, red_shape)
        red, transform = _read(assets["red"], box)
        inside = geometry_mask([mapping(field)], red.shape, transform, invert=True)
        usable = inside & clear_mask(scl)
        if inside.sum() < MIN_PIXELS or usable.sum() / inside.sum() < MIN_CLEAR:
            return None
        nir, _ = _read(assets["nir"], box)
        swir, _ = _read(assets["swir16"], box, red_shape)

    # Metadata lists an offset of -0.1, but these files already have it removed.
    # Subtracting it again would give a wrong NDVI. NDVI is a ratio, so the
    # 0.0001 scale cancels out and raw values can be used directly.
    # See https://github.com/Element84/earth-search/issues/71
    return {
        "date": item["properties"]["datetime"][:10],
        "ndvi": round(float(np.nanmean(ndvi(nir, red)[usable])), 3),
        "lswi": round(float(np.nanmean(lswi(nir, swir)[usable])), 3),
        "clear": round(float(usable.sum() / inside.sum()), 2),
    }


def _measure_or_skip(item, geometry):
    try:
        return measure_field(item, geometry)
    except rasterio.errors.RasterioIOError as error:
        print(f"    skipped one image that could not be read: {error}")
        return None


def field_history(items, geometry):
    """One reading per date. If two images share a date, keep the clearer one."""
    with ThreadPoolExecutor(WORKERS) as pool:
        readings = list(pool.map(lambda item: _measure_or_skip(item, geometry), items))
    best = {}
    for reading in readings:
        if reading and reading["clear"] > best.get(reading["date"], {"clear": 0})["clear"]:
            best[reading["date"]] = reading
    return [best[d] for d in sorted(best)]
