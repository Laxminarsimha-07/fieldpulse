"""Load and check the field boundaries in data/fields.geojson."""
from datetime import date
from pathlib import Path

import geopandas as gpd

REQUIRED = ["name", "crop", "sown_on", "duration_days"]


def load_fields(path):
    if not Path(path).exists():
        raise ValueError(f"{path} not found. Draw fields at https://geojson.io and save them there.")
    fields = gpd.read_file(path)
    if fields.empty:
        raise ValueError(f"{path} has no fields. Draw some at https://geojson.io first.")

    missing = [column for column in REQUIRED if column not in fields.columns]
    if missing:
        raise ValueError(f"Every field needs these properties: {', '.join(missing)}")

    fields = fields.reset_index(drop=True)
    for i, row in fields.iterrows():
        label = f"Field {i + 1} ({row['name']})"
        if row[REQUIRED].isna().any():
            raise ValueError(f"{label} has an empty property. Fill in: {', '.join(REQUIRED)}")
        if row.geometry is None or row.geometry.geom_type not in ("Polygon", "MultiPolygon"):
            raise ValueError(f"{label} is not a polygon.")
        if not row.geometry.is_valid:
            raise ValueError(f"{label} has a boundary that crosses itself. Redraw it.")
        try:
            date.fromisoformat(str(row["sown_on"])[:10])
        except ValueError:
            raise ValueError(f"{label}: sown_on must look like 2026-07-15.") from None
        if int(row["duration_days"]) <= 0:
            raise ValueError(f"{label}: duration_days must be more than 0.")

    # GeoJSON is in degrees. Convert to metres before measuring area.
    metres = fields.to_crs(fields.estimate_utm_crs())
    fields["area_ha"] = (metres.area / 10_000).round(2)
    fields["sown_on"] = [date.fromisoformat(str(d)[:10]) for d in fields["sown_on"]]
    fields["duration_days"] = fields["duration_days"].astype(int)
    fields["crop"] = fields["crop"].astype(str).str.strip().str.lower()
    fields["id"] = [f"F{i + 1:02d}" for i in range(len(fields))]
    return fields
