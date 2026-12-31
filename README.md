# FieldPulse

Crop-stress alerts for individual fields, measured from free Sentinel-2 satellite images.

An officer cannot visit every field each week. FieldPulse checks each field boundary against
recent satellite images, marks fields that look stressed, and says why in plain words.

## How it works

1. **Find images.** Search the public Earth Search STAC catalogue for the chosen dates.
2. **Read only the field.** The images are Cloud Optimised GeoTIFFs, so only the pixels over a field are downloaded.
3. **Remove bad pixels.** Clouds and shadows are masked with the SCL band, and a 5 m edge is trimmed so roads and neighbouring land do not mix in. Dates spoiled by thin haze, which the mask misses, are found because the field "recovers" within days.
4. **Measure.** NDVI shows greenness. LSWI shows leaf and surface water.
5. **Judge.** Three checks run while the crop is growing: a sudden fall in NDVI, NDVI well below similar fields, and a dry LSWI. One failed check means *watch*; two or more mean *stressed*.
6. **Show.** A static map dashboard with the history of every field.

## Run it

Needs Python 3.12 or newer.

```
python -m venv .venv
.venv\Scripts\activate          # Windows (on Linux or Mac: source .venv/bin/activate)
pip install -r requirements.txt

python -m fieldpulse demo       # made-up data, to try the dashboard
python -m http.server --directory docs
```

Open http://localhost:8000.

For real fields, open http://localhost:8000/draw.html, draw each plot, and move the saved
file to `data/fields.geojson`. Each field has these properties:

| Property | Example |
|---|---|
| `name` | North field |
| `crop` | paddy |
| `sown_on` | 2026-07-15 |
| `duration_days` | 120 |

Then run:

```
python -m fieldpulse run --start 2026-07-01 --end 2026-12-15
```

After correcting a crop or sowing date, `python -m fieldpulse judge` applies it to the saved
readings in seconds, without downloading the images again.

## Tests

`python -m pytest` runs 22 tests. They use small images made in the test itself, so no internet is needed.

## What the first real run showed

Five plots near Tirupati, March to December 2026: 100 images gave 243 clear readings.

- With a guessed sowing date of 15 July, 22 readings were flagged. The NDVI curves showed the crop
  was already green in June and harvested around September, so most flags were really harvest.
- After estimating the season from the curves and removing hazy dates, 8 readings were flagged:
  4 for Field 2, which stayed less green than similar plots, and 4 for Field 3, which greened up later.
- Fields 3, 4 and 5 were wetter than they were green (LSWI near or above NDVI) in May and June. That
  fits flooded paddy, but the crop type is still an assumption.

The season dates come from the same images that are then judged, so this is not an accuracy test.
That needs dates and observations from farmers.

## A data problem worth knowing

The catalogue lists a reflectance offset of -0.1 for these images, but the files already have it
removed ([issue #71](https://github.com/Element84/earth-search/issues/71)). Applying it again gives
wrong NDVI values, so FieldPulse ignores it.

## Limits

- The alert limits in `alerts.py` are starting values. They have not been checked against field visits.
- Clouds hide fields for weeks in the monsoon. Radar (Sentinel-1) would help and is not included yet.
- Pixels are 10 m wide (20 m for LSWI), so plots under 40 m wide are not measured, and LSWI is rough for small plots.
- A stressed field needs a visit. The satellite shows that something is wrong, not the cause.

## How this was built

I used an AI assistant (Claude) to write much of the first version of the code. I chose the fields,
ran it on real images, and checked the results.

Satellite data: Copernicus Sentinel-2, through Earth Search by Element 84.
