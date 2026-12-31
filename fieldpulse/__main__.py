"""Command line: python -m fieldpulse run --start 2026-07-01 --end 2026-12-15"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

import requests
from shapely.geometry import mapping

from .alerts import add_neighbour_median, judge, split_hazy
from .demo import demo_fields
from .fields import load_fields
from .satellite import field_history, search_images


def build_output(fields, start, end, demo=False):
    for field in fields:
        field["readings"], field["hazy"] = split_hazy(field["readings"])
    add_neighbour_median(fields)
    for field in fields:
        judge(field)
    return {
        "demo": demo, "start": str(start), "end": str(end),
        "made_on": date.today().isoformat(),
        "fields": [{**f, "sown_on": f["sown_on"].isoformat(),
                    "geometry": mapping(f["geometry"])} for f in fields],
    }


def describe(row, readings):
    """Join one row of the field table with its readings."""
    return {
        "id": row["id"], "name": row["name"], "crop": row["crop"],
        "sown_on": row["sown_on"], "duration_days": int(row["duration_days"]),
        "area_ha": float(row["area_ha"]), "geometry": row.geometry, "readings": readings,
    }


def rejudge(args):
    """Use changed crops and dates with the readings we already have."""
    old = json.loads(Path(args.out).read_text(encoding="utf-8"))
    if old["demo"]:
        raise ValueError("The saved results are demo data. Use the run command first.")
    keep = ("date", "ndvi", "lswi", "clear")
    saved = {json.dumps(f["geometry"]): sorted(
        ({k: r[k] for k in keep} for r in f["readings"] + f.get("hazy", [])),
        key=lambda r: r["date"]) for f in old["fields"]}
    fields = []
    for _, row in load_fields(args.fields).iterrows():
        shape = json.dumps(mapping(row.geometry))
        if shape not in saved:
            raise ValueError(f"{row['name']} is new or was redrawn. Use the run command.")
        fields.append(describe(row, saved[shape]))
    return build_output(fields, old["start"], old["end"])


def run(args):
    table = load_fields(args.fields)
    print(f"{len(table)} fields loaded. Searching for images...")
    items = search_images(table.total_bounds, args.start, args.end)
    print(f"{len(items)} images found. Reading each field (this can take several minutes).")
    fields = []
    for _, row in table.iterrows():
        readings = field_history(items, row.geometry)
        print(f"  {row['id']} {row['name']}: {len(readings)} clear dates")
        fields.append(describe(row, readings))
    if not any(f["readings"] for f in fields):
        raise ValueError("No clear readings. Try longer dates, or draw larger fields.")
    return build_output(fields, args.start, args.end)


def main():
    parser = argparse.ArgumentParser(prog="fieldpulse")
    commands = parser.add_subparsers(dest="command", required=True)
    real = commands.add_parser("run", help="measure your fields from satellite images")
    real.add_argument("--fields", default="data/fields.geojson")
    real.add_argument("--start", required=True, type=date.fromisoformat)
    real.add_argument("--end", default=date.today(), type=date.fromisoformat)
    again = commands.add_parser("judge", help="apply new crops or dates without downloading")
    again.add_argument("--fields", default="data/fields.geojson")
    demo = commands.add_parser("demo", help="fill the dashboard with made-up data")
    for command in (real, again, demo):
        command.add_argument("--out", default="docs/data/results.json")
    args = parser.parse_args()

    try:
        if args.command == "demo":
            result = build_output(demo_fields(), "2026-07-10", "2026-11-11", demo=True)
        elif args.command == "judge":
            result = rejudge(args)
        else:
            result = run(args)
    except (ValueError, OSError, requests.RequestException) as error:
        sys.exit(f"Stopped: {error}")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result), encoding="utf-8")
    print(f"Saved {args.out}")


if __name__ == "__main__":
    main()
