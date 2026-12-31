import json
from argparse import Namespace
from datetime import date

import geopandas as gpd
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform_geom
from shapely.geometry import box, mapping, shape

from fieldpulse import satellite
from fieldpulse.__main__ import build_output, describe, rejudge
from fieldpulse.alerts import add_neighbour_median, crop_stage, judge, split_hazy
from fieldpulse.fields import load_fields
from fieldpulse.indices import clear_mask, lswi, ndvi

UTM = "EPSG:32644"
LEFT, TOP = 330_000, 1_510_000


def test_ndvi_by_hand():
    assert ndvi([0.50], [0.08])[0] == pytest.approx(0.724, abs=0.001)


def test_uint16_values_do_not_wrap_around():
    red, nir = np.array([3000], "uint16"), np.array([1000], "uint16")
    assert ndvi(nir, red)[0] == pytest.approx(-0.5)


def test_empty_pixels_are_nan():
    assert np.isnan(lswi([0], [0])[0])


def test_cloud_and_shadow_are_masked():
    assert clear_mask([3, 4, 5, 6, 9]).tolist() == [False, True, True, True, False]


def make_image(folder, cloudy=False, cloud_cover=5, day="2026-09-01"):
    """A 1 km square image: healthy crop on the left half, bare soil on the right."""
    def save(name, size, left, right):
        pixels = 1000 // size
        data = np.full((pixels, pixels), right, "uint16")
        data[:, : pixels // 2] = left
        path = folder / f"{name}.tif"
        with rasterio.open(path, "w", driver="GTiff", height=pixels, width=pixels, count=1,
                           dtype="uint16", crs=UTM, nodata=0,
                           transform=from_origin(LEFT, TOP, size, size)) as out:
            out.write(data, 1)
        return {"href": str(path)}

    folder.mkdir(exist_ok=True)
    return {
        "properties": {"datetime": f"{day}T05:00:00Z", "eo:cloud_cover": cloud_cover},
        "assets": {
            "red": save("red", 10, 800, 2000), "nir": save("nir", 10, 5000, 2500),
            "swir16": save("swir", 20, 2500, 3000),
            "scl": save("scl", 20, 9 if cloudy else 4, 5),
        },
    }


def lonlat(x0, y0, x1, y1):
    field = box(LEFT + x0, TOP - y1, LEFT + x1, TOP - y0)
    return shape(transform_geom(UTM, "EPSG:4326", mapping(field)))


def test_field_is_measured_from_its_own_pixels(tmp_path):
    item = make_image(tmp_path / "a")
    crop = satellite.measure_field(item, lonlat(105, 105, 395, 395))
    soil = satellite.measure_field(item, lonlat(605, 605, 895, 895))
    assert crop["ndvi"] == pytest.approx(4200 / 5800, abs=0.001)
    assert crop["lswi"] == pytest.approx(2500 / 7500, abs=0.001)
    assert soil["ndvi"] == pytest.approx(500 / 4500, abs=0.001)


def test_edge_buffer_ignores_the_neighbouring_land(tmp_path):
    # This field ends exactly where the bare soil begins.
    reading = satellite.measure_field(make_image(tmp_path / "a"), lonlat(100, 100, 500, 500))
    assert reading["ndvi"] == pytest.approx(4200 / 5800, abs=0.001)


def test_cloudy_outside_and_tiny_fields_give_nothing(tmp_path):
    clear = make_image(tmp_path / "a")
    cloudy = make_image(tmp_path / "b", cloudy=True)
    assert satellite.measure_field(cloudy, lonlat(100, 100, 400, 400)) is None
    assert satellite.measure_field(clear, lonlat(900, 100, 1300, 400)) is None
    assert satellite.measure_field(clear, lonlat(100, 100, 115, 115)) is None


def test_history_keeps_one_reading_per_date(tmp_path):
    items = [make_image(tmp_path / "a"), make_image(tmp_path / "b"),
             make_image(tmp_path / "c", day="2026-09-06")]
    history = satellite.field_history(items, lonlat(100, 100, 400, 400))
    assert [r["date"] for r in history] == ["2026-09-01", "2026-09-06"]


def test_search_follows_pages_and_drops_cloudy_images(monkeypatch):
    def item(day, cloud):
        return {"properties": {"datetime": day, "eo:cloud_cover": cloud}}

    pages = {
        satellite.SEARCH_URL: {"features": [item("2026-09-06", 10), item("2026-09-03", 99)],
                               "links": [{"rel": "next", "href": "page2"}]},
        "page2": {"features": [item("2026-09-01", 20)], "links": []},
    }

    class Reply:
        def __init__(self, page): self.page = page
        def raise_for_status(self): pass
        def json(self): return self.page

    monkeypatch.setattr(satellite.requests, "get", lambda url, **_: Reply(pages[url]))
    found = satellite.search_images((79, 13, 80, 14), "2026-09-01", "2026-09-30")
    assert [i["properties"]["datetime"] for i in found] == ["2026-09-01", "2026-09-06"]


def make_field(values, water=0.3, crop="paddy", sown=date(2026, 7, 1)):
    return {"crop": crop, "sown_on": sown, "duration_days": 120,
            "readings": [{"date": d, "ndvi": v, "lswi": water} for d, v in values]}


@pytest.mark.parametrize("day,stage", [
    (date(2026, 6, 30), "before sowing"), (date(2026, 7, 10), "early"),
    (date(2026, 8, 20), "growing"), (date(2026, 10, 15), "ripening"),
    (date(2026, 11, 15), "after harvest")])
def test_crop_stage(day, stage):
    assert crop_stage(day, date(2026, 7, 1), 120) == stage


def test_sudden_drop_is_watch_and_drop_plus_dry_is_stressed():
    values = [("2026-08-20", 0.70), ("2026-08-25", 0.50)]
    for water, expected in ((0.3, "watch"), (-0.1, "stressed")):
        field = make_field(values, water)
        add_neighbour_median([field])
        judge(field)
        assert field["readings"][-1]["status"] == expected


def test_same_drop_while_ripening_is_not_an_alert():
    field = make_field([("2026-10-10", 0.70), ("2026-10-15", 0.50)])
    add_neighbour_median([field])
    judge(field)
    assert field["readings"][-1]["status"] == "not judged"


def test_neighbours_must_be_the_same_crop():
    day = "2026-08-20"
    weak = make_field([(day, 0.45)])
    paddy = [make_field([(day, 0.70)]) for _ in range(2)]
    maize = make_field([(day, 0.10)], crop="maize")
    add_neighbour_median([weak, *paddy, maize])
    judge(weak)
    assert weak["readings"][0]["neighbours"] == 0.70
    assert weak["readings"][0]["status"] == "watch"
    assert maize["readings"][0]["neighbours"] is None


def save_fields(path, **changes):
    row = {"name": "A", "crop": " Paddy ", "sown_on": "2026-07-01", "duration_days": 120, **changes}
    square = lonlat(0, 0, 100, 100)
    gpd.GeoDataFrame([row], geometry=[square], crs="EPSG:4326").to_file(path, driver="GeoJSON")
    return path


def test_area_is_in_hectares(tmp_path):
    fields = load_fields(save_fields(tmp_path / "f.geojson"))
    assert fields.area_ha[0] == pytest.approx(1.0, abs=0.01)
    assert fields.crop[0] == "paddy"


def test_bad_field_files_give_a_clear_message(tmp_path):
    with pytest.raises(ValueError, match="2026-07-15"):
        load_fields(save_fields(tmp_path / "a.geojson", sown_on="July"))
    with pytest.raises(ValueError, match="more than 0"):
        load_fields(save_fields(tmp_path / "b.geojson", duration_days=0))


def test_judge_uses_new_dates_with_saved_readings(tmp_path):
    fields = save_fields(tmp_path / "f.geojson")
    out = tmp_path / "results.json"
    row = load_fields(fields).iloc[0]
    readings = [{"date": d, "ndvi": v, "lswi": 0.3, "clear": 1.0}
                for d, v in (("2026-08-20", 0.70), ("2026-08-25", 0.50))]
    first = build_output([describe(row, readings)], "2026-07-01", "2026-12-15")
    assert first["fields"][0]["readings"][1]["status"] == "watch"
    out.write_text(json.dumps(first))

    save_fields(fields, sown_on="2026-05-01")  # so late August is ripening
    second = rejudge(Namespace(fields=fields, out=out))
    assert second["fields"][0]["readings"][1]["status"] == "not judged"
    assert second["fields"][0]["readings"][1]["ndvi"] == 0.50


def test_judge_refuses_demo_data(tmp_path):
    out = tmp_path / "results.json"
    out.write_text('{"demo": true}')
    with pytest.raises(ValueError, match="demo"):
        rejudge(Namespace(fields="x", out=out))


def test_haze_is_removed_but_a_lasting_fall_is_kept():
    # Real readings of one field: haze on 26 June and 11 July, then harvest.
    values = [("2026-06-25", 0.871), ("2026-06-26", 0.626), ("2026-07-11", 0.447),
              ("2026-07-13", 0.851), ("2026-07-23", 0.895), ("2026-08-25", 0.593),
              ("2026-09-01", 0.167)]
    clear, hazy = split_hazy([{"date": d, "ndvi": v} for d, v in values])
    assert [r["date"] for r in hazy] == ["2026-06-26", "2026-07-11"]
    assert [r["ndvi"] for r in clear] == [0.871, 0.851, 0.895, 0.593, 0.167]
