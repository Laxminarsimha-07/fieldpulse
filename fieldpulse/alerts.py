"""Decide whether a field looks stressed, and say why in plain words.

Three simple checks, used only while the crop should be growing. One failed
check means "watch"; two or more mean "stressed". The limits are starting
values, not calibrated ones: they should be tuned with real field visits.
"""
from datetime import date
from statistics import median

DROP_LIMIT = 0.12        # NDVI fall since the previous clear image
DROP_WINDOW = 20         # ...if that image is at most this many days older
BEHIND_LIMIT = 0.12      # NDVI below similar fields on the same day
DRY_LIMIT = 0.0          # LSWI below this suggests a dry crop
SOWING_GAP = 15          # "similar" = same crop, sown within this many days
MIN_NEIGHBOURS = 2
HAZE_DIP = 0.1           # NDVI dip that recovers...
HAZE_WINDOW = 20         # ...within this many days is haze, not stress


def crop_stage(day, sown_on, duration):
    age = (day - sown_on).days / duration
    if age < 0:
        return "before sowing"
    if age < 0.25:
        return "early"
    if age < 0.75:
        return "growing"
    if age <= 1:
        return "ripening"
    return "after harvest"


def split_hazy(readings):
    """Separate readings spoiled by thin haze that the cloud mask missed.

    Haze makes a field look less green for one date, then it "recovers". Real
    stress does not heal in a few days. So a reading is hazy if NDVI is well
    below both the clear reading before it and the one after it.
    """
    clear, hazy = list(readings), []
    i = 1
    while i < len(clear) - 1:
        before, now, after = clear[i - 1 : i + 2]
        days = (date.fromisoformat(after["date"]) - date.fromisoformat(before["date"])).days
        if days <= HAZE_WINDOW and now["ndvi"] <= min(before["ndvi"], after["ndvi"]) - HAZE_DIP:
            hazy.append(clear.pop(i))
            i = max(i - 1, 1)  # look again: hazy dates often come in pairs
        else:
            i += 1
    return clear, sorted(hazy, key=lambda r: r["date"])


def add_neighbour_median(fields):
    """Add the median NDVI of similar fields to every reading."""
    for field in fields:
        similar = [
            other for other in fields
            if other is not field and other["crop"] == field["crop"]
            and abs((other["sown_on"] - field["sown_on"]).days) <= SOWING_GAP
        ]
        for reading in field["readings"]:
            values = [r["ndvi"] for o in similar for r in o["readings"]
                      if r["date"] == reading["date"]]
            enough = len(values) >= MIN_NEIGHBOURS
            reading["neighbours"] = round(median(values), 3) if enough else None


def judge(field):
    """Add stage, status and reasons to every reading of one field."""
    previous = None
    for reading in field["readings"]:
        day = date.fromisoformat(reading["date"])
        stage = crop_stage(day, field["sown_on"], field["duration_days"])
        reasons = []
        # Falling greenness is normal when a crop ripens, so only judge growth.
        if stage == "growing":
            if previous:
                gap = (day - date.fromisoformat(previous["date"])).days
                fall = previous["ndvi"] - reading["ndvi"]
                if gap <= DROP_WINDOW and fall >= DROP_LIMIT:
                    reasons.append(f"Greenness fell by {fall:.2f} in {gap} days")
            if reading["neighbours"] is not None:
                behind = reading["neighbours"] - reading["ndvi"]
                if behind >= BEHIND_LIMIT:
                    reasons.append(f"{behind:.2f} less green than similar fields")
            if reading["lswi"] < DRY_LIMIT:
                reasons.append(f"Crop looks dry (water index {reading['lswi']:.2f})")
            status = ("healthy", "watch", "stressed")[min(len(reasons), 2)]
        else:
            status = "not judged"
        reading.update(stage=stage, status=status, reasons=reasons)
        previous = reading
