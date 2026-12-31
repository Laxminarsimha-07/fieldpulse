"""Made-up readings, only for trying the dashboard without internet.

The output is marked "demo" and the dashboard shows a banner saying so.
"""
import math
import random
from datetime import date, timedelta

from shapely.geometry import Polygon


def demo_fields():
    rng = random.Random(7)
    sown = date(2026, 7, 10)
    fields = []
    for i in range(6):
        x, y = 79.590 + (i % 3) * 0.0031, 13.640 + (i // 3) * 0.0026
        corners = [(x, y), (x + .0027, y + .0002), (x + .0026, y + .0022), (x + .0001, y + .0021)]
        crop = "paddy" if i < 5 else "groundnut"
        readings = []
        for step in range(0, 125, 5):
            if rng.random() < 0.3:      # cloudy day, no reading
                continue
            age = step / 120
            green = 0.18 + 0.62 * math.exp(-((age - 0.55) / 0.25) ** 2)
            water = green - 0.42 + (0.25 if age < 0.35 else 0)
            if i == 2 and 0.45 < age < 0.8:       # stressed field
                green, water = green - 0.24, water - 0.40
            if i == 4 and 0.3 < age < 0.55:       # late field that recovers
                green -= 0.15
            readings.append({
                "date": (sown + timedelta(days=step)).isoformat(),
                "ndvi": round(green + rng.uniform(-.015, .015), 3),
                "lswi": round(water + rng.uniform(-.015, .015), 3),
                "clear": 1.0,
            })
        fields.append({
            "id": f"F{i + 1:02d}", "name": f"Demo field {i + 1}", "crop": crop,
            "sown_on": sown, "duration_days": 120, "area_ha": 6.4,
            "geometry": Polygon(corners), "readings": readings,
        })
    return fields
