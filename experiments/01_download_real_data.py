"""
Step 1: Download & Lock Real Public Datasets for Northern Thailand (YSC 2027 - 29YMAN00089T)
Sources:
  1. NASA FIRMS VIIRS S-NPP 375m Active Fire Archive (2023 & 2024 Thailand CSVs)
  2. Open-Meteo ERA5-Land Historical Hourly Weather & Soil Moisture (2024-01-01 to 2024-05-02)
  3. Open-Meteo Air Quality (CAMS) Hourly PM2.5 at 15 Northern Thailand Air4Thai Station Coordinates (2023-12-01 to 2024-05-02)
  4. Open-Meteo Elevation (Copernicus/SRTM DEM) for exact Elevation, Slope, and Cyclic Aspect (sin/cos)
"""
import csv
import json
import math
import os
import time
import urllib.request

OUT_DIR = r"d:\LearningForPM2.5Network\YSC-PM2.5Graph-Signal-Processing\experiments\data_locked"
os.makedirs(OUT_DIR, exist_ok=True)

STATIONS = [
    {"id": "st_57t",    "name": "Muang, Mae Hong Son (57t)",      "lat": 19.3003, "lon": 97.9654},
    {"id": "st_pai",    "name": "Pai, Mae Hong Son",              "lat": 19.3582, "lon": 98.4412},
    {"id": "st_sriang", "name": "Mae Sariang, Mae Hong Son",      "lat": 18.1633, "lon": 97.9333},
    {"id": "st_35t",    "name": "Chang Phueak, Chiang Mai (35t)", "lat": 18.8406, "lon": 98.9697},
    {"id": "st_36t",    "name": "Sriphum, Chiang Mai (36t)",      "lat": 18.7909, "lon": 98.9900},
    {"id": "st_cdao",   "name": "Chiang Dao, Chiang Mai",         "lat": 19.3654, "lon": 98.9632},
    {"id": "st_fang",   "name": "Fang, Chiang Mai",               "lat": 19.9167, "lon": 99.2167},
    {"id": "st_73t",    "name": "Muang, Chiang Rai (73t)",        "lat": 19.9090, "lon": 99.8260},
    {"id": "st_msai",   "name": "Mae Sai, Chiang Rai",            "lat": 20.4333, "lon": 99.8833},
    {"id": "st_68t",    "name": "Muang, Lamphun (68t)",           "lat": 18.5744, "lon": 99.0087},
    {"id": "st_37t",    "name": "Phra Bat, Lampang (37t)",        "lat": 18.2831, "lon": 99.5083},
    {"id": "st_70t",    "name": "Muang, Phayao (70t)",            "lat": 19.1670, "lon": 99.9000},
    {"id": "st_75t",    "name": "Muang, Nan (75t)",               "lat": 18.7756, "lon": 100.7731},
    {"id": "st_69t",    "name": "Muang, Phrae (69t)",             "lat": 18.1444, "lon": 100.1417},
    {"id": "st_76t",    "name": "Muang, Tak (76t)",               "lat": 16.8833, "lon": 99.1167},
]

# Northern Thailand 0.25-degree grid (9 x 11 = 99 cells covering 17.75N-19.75N, 97.75E-100.25E)
# Wait: match exact domain of web app: 17.8N to 20.2N (step 0.4 -> 7 rows) x 97.8E to 100.6E (step 0.4 -> 8 cols) = 56 cells
# Let's use 0.2-degree grid? No, 56 cells at 0.2-degree half-step (0.4 deg cell) matches the web app's EXACT 56 cells!
# Even better: 56 cells x 121 days = 6,776 cell-days! Let's check event counts on 56 cells (0.4 deg = ~44km) OR 0.2 deg (~22km, 13x15=195 cells).
# Let's use the EXACT 56 cells from scenarios_data.js so the web app AND the report share 100% identical cells!
LATS = [20.2, 19.8, 19.4, 19.0, 18.6, 18.2, 17.8]
LONS = [97.8, 98.2, 98.6, 99.0, 99.4, 99.8, 100.2, 100.6]
CELLS = []
cid = 1
for r, lat in enumerate(LATS):
    for c, lon in enumerate(LONS):
        CELLS.append({"id": f"cell_{cid}", "row": r, "col": c, "lat": lat, "lon": lon})
        cid += 1


def fetch_bytes(url, retries=3):
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "YSC2027-PM25Network/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except Exception as e:
            print(f"  Retry {attempt+1}/{retries} for {url[:80]}... ({e})")
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Failed to fetch {url}")


def download_firms():
    for yr in (2023, 2024):
        dst = os.path.join(OUT_DIR, f"viirs-snpp_{yr}_Thailand.csv")
        if os.path.exists(dst) and os.path.getsize(dst) > 10000:
            print(f"[SKIP] {dst} already exists ({os.path.getsize(dst):,} bytes)")
            continue
        url = f"https://firms.modaps.eosdis.nasa.gov/data/country/viirs-snpp/{yr}/viirs-snpp_{yr}_Thailand.csv"
        print(f"Downloading NASA FIRMS VIIRS {yr} Thailand...")
        data = fetch_bytes(url)
        with open(dst, "wb") as f:
            f.write(data)
        print(f"  Saved {dst} ({len(data):,} bytes)")


def download_elevation():
    dst = os.path.join(OUT_DIR, "terrain_56cells.json")
    if os.path.exists(dst):
        print(f"[SKIP] {dst} already exists")
        return
    # Query center + N, S, E, W (delta = 0.05 deg ~ 5.5 km) for finite-difference slope & aspect!
    delta = 0.05
    q_lats, q_lons = [], []
    for cell in CELLS:
        lat, lon = cell["lat"], cell["lon"]
        for dlat, dlon in [(0, 0), (delta, 0), (-delta, 0), (0, delta), (0, -delta)]:
            q_lats.append(round(lat + dlat, 4))
            q_lons.append(round(lon + dlon, 4))

    # Open-Meteo elevation accepts up to 100 coords per request
    elevs = []
    for i in range(0, len(q_lats), 80):
        lat_s = ",".join(map(str, q_lats[i:i+80]))
        lon_s = ",".join(map(str, q_lons[i:i+80]))
        url = f"https://api.open-meteo.com/v1/elevation?latitude={lat_s}&longitude={lon_s}"
        j = json.loads(fetch_bytes(url).decode("utf-8"))
        elevs.extend(j["elevation"])
        time.sleep(0.3)

    terrain = {}
    for idx, cell in enumerate(CELLS):
        zc, zn, zs, ze, zw = elevs[idx*5 : idx*5+5]
        dy_m = 2 * delta * 111320.0
        dx_m = 2 * delta * 111320.0 * math.cos(math.radians(cell["lat"]))
        dz_dy = (zn - zs) / dy_m
        dz_dx = (ze - zw) / dx_m
        slope_deg = math.degrees(math.atan(math.hypot(dz_dx, dz_dy)))
        # Aspect: azimuth of steepest descent (0=North, 90=East)
        aspect_rad = math.atan2(-dz_dx, -dz_dy) % (2 * math.pi)
        terrain[cell["id"]] = {
            "elevation": round(zc, 1),
            "slope": round(slope_deg, 2),
            "aspect_deg": round(math.degrees(aspect_rad), 1),
            "sin_aspect": round(math.sin(aspect_rad), 4),
            "cos_aspect": round(math.cos(aspect_rad), 4),
        }
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(terrain, f, indent=2)
    print(f"Saved real Copernicus/SRTM terrain for {len(terrain)} cells -> {dst}")


def download_pm25():
    dst = os.path.join(OUT_DIR, "pm25_15stations_202312_202405.json")
    if os.path.exists(dst):
        print(f"[SKIP] {dst} already exists")
        return
    lat_s = ",".join(str(s["lat"]) for s in STATIONS)
    lon_s = ",".join(str(s["lon"]) for s in STATIONS)
    url = (
        f"https://air-quality-api.open-meteo.com/v1/air-quality"
        f"?latitude={lat_s}&longitude={lon_s}"
        f"&start_date=2023-12-01&end_date=2024-05-02"
        f"&hourly=pm2_5&timezone=Asia%2FBangkok"
    )
    print("Downloading hourly PM2.5 for 15 Northern Thailand station coordinates (Dec 2023 - May 2024)...")
    raw = json.loads(fetch_bytes(url).decode("utf-8"))
    out = {"times": raw[0]["hourly"]["time"], "stations": {}}
    for st, item in zip(STATIONS, raw):
        out["stations"][st["id"]] = item["hourly"]["pm2_5"]
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f)
    print(f"Saved {len(out['times'])} hourly PM2.5 steps x {len(STATIONS)} stations -> {dst} ({os.path.getsize(dst):,} bytes)")


def download_era5():
    dst = os.path.join(OUT_DIR, "era5_56cells_202401_202405.json")
    if os.path.exists(dst):
        print(f"[SKIP] {dst} already exists")
        return
    # Batch 14 cells per request (4 requests total) to stay fast and polite to Open-Meteo Archive API
    all_cells_data = {}
    times = None
    for i in range(0, len(CELLS), 14):
        batch = CELLS[i:i+14]
        lat_s = ",".join(str(c["lat"]) for c in batch)
        lon_s = ",".join(str(c["lon"]) for c in batch)
        url = (
            f"https://archive-api.open-meteo.com/v1/archive"
            f"?latitude={lat_s}&longitude={lon_s}"
            f"&start_date=2023-12-30&end_date=2024-05-02"
            f"&hourly=temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m,wind_direction_10m,soil_moisture_0_to_7cm"
            f"&timezone=Asia%2FBangkok"
        )
        print(f"Downloading ERA5-Land batch {i//14 + 1}/4 ({len(batch)} cells)...")
        raw = json.loads(fetch_bytes(url).decode("utf-8"))
        if times is None:
            times = raw[0]["hourly"]["time"]
        for cell, item in zip(batch, raw):
            h = item["hourly"]
            all_cells_data[cell["id"]] = {
                "temp": h["temperature_2m"],
                "rh": h["relative_humidity_2m"],
                "rain": h["precipitation"],
                "wspd": h["wind_speed_10m"],
                "wdir": h["wind_direction_10m"],
                "soil": h["soil_moisture_0_to_7cm"],
            }
        time.sleep(1.0)
    with open(dst, "w", encoding="utf-8") as f:
        json.dump({"times": times, "cells": all_cells_data}, f)
    print(f"Saved {len(times)} hourly ERA5-Land steps x {len(all_cells_data)} cells -> {dst} ({os.path.getsize(dst):,} bytes)")


if __name__ == "__main__":
    download_firms()
    download_elevation()
    download_pm25()
    download_era5()
    print("ALL REAL DATASETS DOWNLOADED AND LOCKED SUCCESSFULLY!")
