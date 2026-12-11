#!/usr/bin/env python
"""VoxCity LAC: voxel city models for Latin America and the Caribbean.

Reads cities.json, and for each city:
  1. generates a VoxCity model (buildings, trees, land cover, terrain) from open data;
  2. runs three simulations (sky view index, green view index, annual solar irradiance);
  3. computes the sunlight analyses (site/data/<id>.sun.js): hourly irradiance on roofs and walls,
     hourly irradiance at pedestrian level, a tree-planting scenario and, where OpenStreetMap
     has bus stops, shade at two bus stops under two planting plans;
  4. builds the location map from OpenStreetMap (roads, parks, water, district names);
  5. saves the model (models/<id>.h5) and the data the web gallery reads (site/data/<id>.js).

Usage:
  python build.py                 # all cities in cities.json
  python build.py bogota          # one city
  python build.py --force bogota  # ignore the saved model and download again
  python build.py --index         # only rewrite site/data/cities.js from what is built
"""
import os
os.environ.setdefault("MPLBACKEND", "Agg")

import argparse
import base64
import gzip
import json
import math
import sys
import time
import warnings
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "models"
WORK = ROOT / "work"
DATA = ROOT / "site" / "data"

# ISO 3166-1 alpha-2 codes accepted as Latin America and the Caribbean.
LAC_ISO2 = {
    # South America
    "AR", "BO", "BR", "CL", "CO", "EC", "GY", "PY", "PE", "SR", "UY", "VE", "GF", "FK",
    # Mexico and Central America
    "MX", "BZ", "CR", "SV", "GT", "HN", "NI", "PA",
    # Caribbean
    "AG", "AI", "AW", "BB", "BL", "BQ", "BS", "CU", "CW", "DM", "DO", "GD", "GP", "HT",
    "JM", "KN", "KY", "LC", "MF", "MQ", "MS", "PR", "SX", "TC", "TT", "VC", "VG", "VI",
}

SOURCES = {
    "building_source": "OpenStreetMap",
    "building_complementary_source": "Global Building Atlas",
    "land_cover_source": "OpenStreetMap",
    "canopy_height_source": "High Resolution 1m Global Canopy Height Maps v2",
    "dem_source": "FABDEM",
}

VIEW_HEIGHT = 1.5  # metres above ground, pedestrian eye level

# Sunlight analyses
DATES = ["01-01", "08-01"]            # two study days of the typical weather year
HOURS = list(range(6, 21))            # local standard time, 06:00 to 20:00
SIDES = ["roof", "north", "east", "south", "west"]
FLUX_STEP = 5                         # W/m2 per stored unit (uint8, 255 = no value)
TREE_HEIGHT = 10.0                    # hypothetical trees, metres
TREE_CROWN_BASE = 5.0                 # crown occupies 5 m to 10 m above ground
TREE_COUNT = 6
TREE_SPACING = 150.0                  # metres between trees spread across the neighbourhood
BUS_HOURS = list(range(12, 18))       # 12:00 to 17:00
BUS_RADIUS = 30.0                     # metres around a stop
BUS_CUTOFF = 100.0                    # W/m2 of reduction that counts as shade gained
BUS_NEAR = 50.0                       # plan B: trees within this distance of a stop
BUS_TREE_SPACING = 20.0
BUS_STOP_SPACING = 150.0              # the two stops are at least this far apart
LOCATOR_HALF = 2000.0                 # the location map covers 4 km x 4 km


def box(lon, lat, size_m):
    """Square of size_m metres centred on (lon, lat), as VoxCity rectangle vertices."""
    dlat = size_m / 2 / 111320.0
    dlon = size_m / 2 / (111320.0 * math.cos(math.radians(lat)))
    return [(lon - dlon, lat - dlat), (lon - dlon, lat + dlat),
            (lon + dlon, lat + dlat), (lon + dlon, lat - dlat)]


def check_lac(city):
    """Refuse a city whose centre does not fall in Latin America and the Caribbean."""
    import reverse_geocoder as rg
    lon, lat = city["center"]
    cc = rg.search((lat, lon), mode=1, verbose=False)[0]["cc"]
    if cc not in LAC_ISO2:
        raise SystemExit(f"{city['id']}: centre falls in {cc}, outside Latin America and the Caribbean.")
    if cc != city["iso2"]:
        raise SystemExit(f"{city['id']}: cities.json says {city['iso2']} but the centre falls in {cc}.")


def b64gz(arr):
    return base64.b64encode(gzip.compress(np.ascontiguousarray(arr).tobytes(), 9)).decode("ascii")


def quantize(grid, vmax):
    """Float grid to uint8 0..254 over [0, vmax]; 255 marks cells with no value."""
    g = np.asarray(grid, dtype=float)
    out = np.full(g.shape, 255, dtype=np.uint8)
    ok = np.isfinite(g)
    out[ok] = np.clip(np.round(g[ok] / vmax * 254), 0, 254).astype(np.uint8)
    return out


# Extra public Overpass (OpenStreetMap) servers with worldwide data, tried before VoxCity's own list.
# Public servers go up and down: on 2026-12-10 only the first one below answered.
# Override with the VOXLAC_OVERPASS environment variable (comma-separated URLs, tried first of all).
EXTRA_OVERPASS = [
    "https://overpass.openstreetmap.fr/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]


def add_overpass_servers():
    from voxcity.downloader import osm
    first = [u.strip() for u in os.environ.get("VOXLAC_OVERPASS", "").split(",") if u.strip()]
    merged = []
    for u in first + EXTRA_OVERPASS + list(osm.OVERPASS_ENDPOINTS):
        if u not in merged:
            merged.append(u)
    osm.OVERPASS_ENDPOINTS[:] = merged


def generate(city, cfg, force):
    from voxcity.generator import get_voxcity, load_voxcity, save_voxcity
    add_overpass_servers()
    h5 = MODELS / f"{city['id']}.h5"
    if h5.exists() and not force:
        print(f"[{city['id']}] using saved model {h5.name}")
        return load_voxcity(str(h5))
    work = WORK / city["id"]
    work.mkdir(parents=True, exist_ok=True)
    rect = box(*city["center"], cfg["size_m"])
    t = time.time()
    model = get_voxcity(
        rect, cfg["meshsize"],
        complement_building_footprints=True,
        output_dir=str(work / "output"),
        **SOURCES,
    )
    MODELS.mkdir(exist_ok=True)
    save_voxcity(str(h5), model)
    print(f"[{city['id']}] model generated in {time.time() - t:.0f}s")
    return model


def simulate(city, model):
    from voxcity.simulator.view import get_view_index, get_sky_view_factor_map
    from voxcity.simulator.solar import get_global_solar_irradiance_using_epw
    work = WORK / city["id"]
    common = dict(view_point_height=VIEW_HEIGHT, obj_export=False)
    # Sky: share of rays cast over the whole upper hemisphere (0 to 90 degrees) that reach the sky.
    svi = get_sky_view_factor_map(model, show_plot=False, **common)
    # Green: share of rays in the horizontal field of view (-30 to +30 degrees) that end on vegetation.
    gvi = get_view_index(model, mode="green", **common)
    have = sorted((work / "epw").glob("*.epw"))
    weather = dict(epw_file_path=str(have[0])) if have else dict(download_nearest_epw=True, output_dir=str(work / "epw"))
    solar_wh = get_global_solar_irradiance_using_epw(
        model, calc_type="cumulative", show_plot=False,
        start_time="01-01 00:00:00", end_time="12-31 23:00:00", **weather, **common,
    )
    epw_meta = {}
    metas = sorted((work / "epw").glob("*.json"))
    if metas:
        m = json.loads(metas[-1].read_text())
        epw_meta = {k: m.get(k) for k in ("station_name", "name", "wmo", "distance_km", "data_period") if m.get(k) is not None}
        if not epw_meta:
            epw_meta = {"file": metas[-1].stem}
    return svi, gvi, np.asarray(solar_wh) / 1000.0, epw_meta  # solar in kWh/m2 per year


def epw_file(city):
    files = sorted((WORK / city["id"] / "epw").glob("*.epw"))
    if not files:
        raise SystemExit(f"{city['id']}: no EPW weather file in work/{city['id']}/epw")
    return str(files[0])


def flux8(values):
    """W/m2 to uint8 units of FLUX_STEP; 255 marks no value."""
    v = np.asarray(values, dtype=float)
    out = np.full(v.shape, 255, dtype=np.uint8)
    ok = np.isfinite(v)
    out[ok] = np.clip(np.round(v[ok] / FLUX_STEP), 0, 254).astype(np.uint8)
    return out


def ground_level(vox):
    """Number of ground voxels at the bottom of each column (terrain plus the land-cover layer)."""
    ground = (vox == -1) | (vox > 0)
    return np.where(ground.all(axis=2), vox.shape[2], np.argmin(ground, axis=2))


def plant(model, sites, meshsize):
    """Copy of the model with a hypothetical tree at each site: a plus-shaped crown of five cells."""
    import copy
    m2 = copy.deepcopy(model)
    vox = m2.voxels.classes
    ni, nj, nk = vox.shape
    gk = ground_level(np.asarray(vox))
    k0, k1 = int(round(TREE_CROWN_BASE / meshsize)), int(round(TREE_HEIGHT / meshsize))
    crown = []
    for (i, j) in sites:
        for di, dj in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
            a, b = i + di, j + dj
            if not (0 <= a < ni and 0 <= b < nj):
                continue
            added = False
            for k in range(gk[a, b] + k0, min(nk, gk[a, b] + k1)):
                if vox[a, b, k] == 0:
                    vox[a, b, k] = -2
                    added = True
            if added:
                crown.append(a * nj + b)
    return m2, sorted(set(crown))


def spread(score, eligible, count, spacing_cells, margin=8):
    """Greedy pick of the highest-scoring eligible cells, at least spacing_cells apart."""
    ni, nj = score.shape
    s = np.where(eligible, score, -np.inf)
    s[:margin, :] = s[-margin:, :] = -np.inf
    s[:, :margin] = s[:, -margin:] = -np.inf
    ii, jj = np.mgrid[0:ni, 0:nj]
    sites = []
    while len(sites) < count and np.isfinite(s).any():
        flat = int(np.argmax(s))
        i, j = divmod(flat, nj)
        sites.append((i, j))
        s[(ii - i) ** 2 + (jj - j) ** 2 < spacing_cells ** 2] = -np.inf
    return sites


def sun_analysis(city, cfg, model, stops, svf_base):
    """Hourly sunlight on building surfaces and at pedestrian level, plus the planting scenarios."""
    from scipy.ndimage import uniform_filter
    import pytz
    from voxcity.simulator.view import get_surface_view_factor, get_sky_view_factor_map
    from voxcity.simulator.solar import (get_building_global_solar_irradiance_using_epw,
                                         get_building_solar_irradiance, get_direct_solar_irradiance_map)
    from voxcity.simulator.solar.integration import read_epw_for_solar_simulation
    from voxcity.simulator.solar.temporal import get_solar_positions_astral

    ms = float(cfg["meshsize"])
    vox = np.asarray(model.voxels.classes)
    ni, nj, nk = vox.shape
    n = ni * nj
    epw = epw_file(city)
    df, lon, lat, tz, _elev = read_epw_for_solar_simulation(epw)
    # Sun position and weather for every frame, the way VoxCity's own EPW wrappers derive them.
    sky, weather = {}, {}
    for d in DATES:
        mo, day = (int(x) for x in d.split("-"))
        rows = []
        for h in HOURS:
            r = df[(df.index.month == mo) & (df.index.day == day) & (df.index.hour == h)]
            if not len(r):
                sky[(d, h)] = (0.0, -90.0, 0.0, 0.0)
                rows.append([0, 0, -90])
                continue
            utc = r.index.tz_localize(pytz.FixedOffset(int(tz * 60))).tz_convert(pytz.UTC)
            pos = get_solar_positions_astral(utc, lon, lat)
            az, el = float(pos.iloc[0]["azimuth"]), float(pos.iloc[0]["elevation"])
            dni, dhi = float(r.iloc[0]["DNI"]), float(r.iloc[0]["DHI"])
            sky[(d, h)] = (az, el, dni, dhi)
            rows.append([int(round(dni)), int(round(dhi)), int(round(el))])
        weather[d] = rows                # per hour: direct normal, diffuse horizontal (W/m2), sun elevation (degrees)
    # Reference day: of the two, the one with more direct sun between 12:00 and 17:00.
    def afternoon(d):
        return sum(weather[d][HOURS.index(h)][0] for h in BUS_HOURS)
    ref_date = max(DATES, key=afternoon)

    # ---- building surfaces -------------------------------------------------
    mesh = get_surface_view_factor(model, value_name="svf", target_values=(0,), inclusion_mode=False, sky_diffuse=True)
    centers = np.asarray(mesh.triangles_center)
    normals = np.asarray(mesh.face_normals)
    side = np.full(len(centers), -1)
    side[normals[:, 2] > 0.5] = 0
    side[normals[:, 1] > 0.5] = 1      # +y is north
    side[normals[:, 0] > 0.5] = 2      # +x is east
    side[normals[:, 1] < -0.5] = 3
    side[normals[:, 0] < -0.5] = 4
    inside = centers - normals * ms * 0.5          # a point inside the voxel the face belongs to
    fj = np.floor(inside[:, 0] / ms).astype(int)
    fi = np.floor(inside[:, 1] / ms).astype(int)
    svf = np.asarray(mesh.metadata["svf"], dtype=float)
    ok = (side >= 0) & (fi >= 0) & (fi < ni) & (fj >= 0) & (fj < nj) & np.isfinite(svf)
    key = side * n + fi * nj + fj

    def by_side(values):
        """Mean of the face values over each (side, column)."""
        v = np.asarray(values, dtype=float)
        good = ok & np.isfinite(v)
        tot = np.bincount(key[good], weights=v[good], minlength=5 * n)
        cnt = np.bincount(key[good], minlength=5 * n)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(cnt > 0, tot / cnt, np.nan).reshape(5, n)

    present = (np.bincount(key[ok], minlength=5 * n) > 0).reshape(5, n)
    cells = [np.flatnonzero(present[s]) for s in range(5)]

    jan = get_building_global_solar_irradiance_using_epw(
        model, calc_type="cumulative", building_svf_mesh=mesh, epw_file_path=epw,
        period_start="01-01 00:00:00", period_end="01-31 23:59:59")
    jan_kwh = by_side(np.asarray(jan.metadata["global"], dtype=float) / 1000.0)

    hourly = {d: [np.zeros((len(HOURS), len(cells[s])), dtype=np.uint8) for s in range(5)] for d in DATES}
    max_surface = 0.0
    for d in DATES:
        for hi, h in enumerate(HOURS):
            az, el, dni, dhi = sky[(d, h)]
            if dni <= 0 and dhi <= 0:
                continue                 # night: the frame stays at zero
            up = el > 0
            r = get_building_solar_irradiance(model, mesh, az, el if up else 1.0, dni if up else 0.0, dhi)
            g = by_side(np.asarray(r.metadata["global"], dtype=float))
            for s in range(5):
                vals = np.nan_to_num(g[s][cells[s]], nan=0.0)
                max_surface = max(max_surface, float(vals.max()) if vals.size else 0.0)
                hourly[d][s][hi] = flux8(vals)

    # ---- pedestrian level --------------------------------------------------
    # Global horizontal irradiance at 1.5 m, combined exactly as VoxCity's get_global_solar_irradiance_map does
    # (direct + sky view factor x diffuse), with the sky view factor computed once per model instead of per frame.
    svf_base = np.asarray(svf_base, dtype=float)
    valid = np.isfinite(svf_base)

    def sky_view(m):
        return np.asarray(get_sky_view_factor_map(m, show_plot=False, view_point_height=VIEW_HEIGHT, obj_export=False), dtype=float)

    def ground(m, svf, d, h):
        az, el, dni, dhi = sky[(d, h)]
        diffuse = svf * dhi
        if el <= 0 or dni <= 0:
            g = diffuse
        else:
            direct = np.asarray(get_direct_solar_irradiance_map(m, az, el, dni, show_plot=False,
                                                                view_point_height=VIEW_HEIGHT), dtype=float)
            g = np.where(np.isnan(direct), diffuse, direct + diffuse)
        return np.where(valid, np.nan_to_num(g, nan=0.0), np.nan)

    base = {(d, h): ground(model, svf_base, d, h) for d in DATES for h in HOURS}
    gcells = np.flatnonzero(valid.ravel())
    max_ground = max(float(np.nanmax(g)) for g in base.values())

    # Ground class of each column as stored in the voxels (1 to 14; 9 water, 12 road, 13 building).
    gk = ground_level(vox)
    gcode = np.take_along_axis(vox, np.clip(gk - 1, 0, nk - 1)[..., None], axis=2)[..., 0]
    bh = np.nan_to_num(np.asarray(model.buildings.heights, dtype=float))
    ch = np.nan_to_num(np.asarray(model.tree_canopy.top, dtype=float))
    eligible = valid & (bh <= 0) & (ch <= 0) & (gcode != 12) & (gcode != 9) & (gcode != 13)

    # Six trees across the neighbourhood: centres of the open ground that gets most sun over the reference day.
    day_sum = sum(np.nan_to_num(base[(ref_date, h)], nan=0.0) for h in HOURS)
    openness = uniform_filter(day_sum, size=5, mode="constant")
    sites = spread(openness, eligible, TREE_COUNT, TREE_SPACING / ms, margin=int(round(40.0 / ms)))
    planted_model, crown = plant(model, sites, ms)
    svf_planted = sky_view(planted_model)
    planted = {(d, h): ground(planted_model, svf_planted, d, h) for d in DATES for h in HOURS}
    max_reduction = 0.0
    plan_frames = {d: [] for d in DATES}
    for d in DATES:
        for h in HOURS:
            b8 = flux8(base[(d, h)].ravel()[gcells]).astype(int)
            a8 = flux8(planted[(d, h)].ravel()[gcells]).astype(int)
            pos = np.flatnonzero(a8 != b8)
            lower = int(np.count_nonzero((base[(d, h)] - planted[(d, h)]).ravel()[gcells] >= FLUX_STEP))
            if pos.size:
                max_reduction = max(max_reduction, float(((b8 - a8)[pos]).max() * FLUX_STEP))
            plan_frames[d].append({"n": lower, "pos": b64gz(pos.astype("<u4")), "val": b64gz(a8[pos].astype(np.uint8))})

    out = {
        "id": city["id"], "dates": DATES, "hours": HOURS, "step": FLUX_STEP, "ref_date": ref_date,
        "weather": weather, "tz": tz, "lat": round(float(lat), 3),
        "surface": {
            "max_flux": int(math.ceil(max(max_surface, 1.0) / 50.0) * 50),
            "max_jan_kwh": round(float(np.nanmax(jan_kwh)), 1),
            "sides": {SIDES[s]: {
                "cells": b64gz(cells[s].astype("<u4")),
                "jan": b64gz(np.clip(np.round(np.nan_to_num(jan_kwh[s][cells[s]]) * 10), 0, 65534).astype("<u2")),
                "hourly": {d: b64gz(hourly[d][s]) for d in DATES},
            } for s in range(5)},
        },
        "ground": {
            "max_flux": int(math.ceil(max(max_ground, 1.0) / 50.0) * 50),
            "cells": b64gz(gcells.astype("<u4")),
            "hourly": {d: b64gz(np.stack([flux8(base[(d, h)].ravel()[gcells]) for h in HOURS])) for d in DATES},
        },
        "planting": {
            "sites": [[int(i), int(j)] for i, j in sites], "crown": [int(c) for c in crown],
            "height_m": TREE_HEIGHT, "spacing_m": TREE_SPACING,
            "max_reduction": int(max(FLUX_STEP, math.ceil(max_reduction / 10.0) * 10)),
            "frames": plan_frames,
        },
    }

    # ---- bus stops ---------------------------------------------------------
    out["bus"] = bus_analysis(model, ms, stops, base, planted, valid, eligible, ref_date, sites, crown, ground, sky_view)

    path = DATA / f"{city['id']}.sun.js"
    path.write_text("window.VOXLAC_SUN=window.VOXLAC_SUN||{};window.VOXLAC_SUN[%s]=%s;\n" % (
        json.dumps(city["id"]), json.dumps(out, ensure_ascii=False, separators=(",", ":"))), encoding="utf-8")
    summary = {
        "ref_date": ref_date, "dates": DATES, "hours": [HOURS[0], HOURS[-1]],
        "max_jan_surface_kwh_m2": out["surface"]["max_jan_kwh"],
        "trees": len(sites), "bus_stops": [s["name"] for s in out["bus"]["stops"]] if out["bus"] else [],
    }
    print(f"[{city['id']}] sunlight: reference day {ref_date}, {len(sites)} trees, "
          f"{len(summary['bus_stops'])} bus stops, wrote {path.name} ({path.stat().st_size / 1024:.0f} KB)")
    return summary


def bus_analysis(model, ms, stops, base, planted, valid, eligible, ref_date, sites_a, crown_a, ground, sky_view):
    """Shade gained near two bus stops under two plans of six trees each. None if the area lacks two stops."""
    ni, nj = valid.shape
    ii, jj = np.mgrid[0:ni, 0:nj]

    def cell_of(x, y):
        return int(math.floor(y / ms)), int(math.floor(x / ms))

    cand = []
    probe = base[(ref_date, 14)]
    edge = int(round(40.0 / ms))
    for s in stops:
        i, j = cell_of(s["x"], s["y"])
        if not (edge <= i < ni - edge and edge <= j < nj - edge):
            continue
        if not valid[i, j]:
            near = [(abs(a - i) + abs(b - j), a, b) for a in (i - 1, i, i + 1) for b in (j - 1, j, j + 1) if valid[a, b]]
            if not near:
                continue
            _, i, j = min(near)
        cand.append({"name": s["name"], "x": s["x"], "y": s["y"], "i": i, "j": j, "flux": float(probe[i, j])})
    cand.sort(key=lambda c: (-c["flux"], c["name"]))
    chosen = []
    for c in cand:
        if all(math.hypot(c["x"] - o["x"], c["y"] - o["y"]) >= BUS_STOP_SPACING for o in chosen):
            chosen.append(c)
        if len(chosen) == 2:
            break
    if len(chosen) < 2:
        return None

    # Plan B: three trees near each stop, on the nearest eligible cells at least 20 m apart.
    sites_b = []
    for c in chosen:
        dist = np.hypot((jj + 0.5) * ms - c["x"], (ii + 0.5) * ms - c["y"])
        ok = eligible & (dist <= BUS_NEAR)
        for (a, b) in sites_b:
            ok &= np.hypot(ii - a, jj - b) * ms >= BUS_TREE_SPACING
        mine = []
        while len(mine) < 3 and ok.any():
            flat = int(np.argmin(np.where(ok, dist, np.inf)))
            a, b = divmod(flat, nj)
            mine.append((a, b))
            ok &= np.hypot(ii - a, jj - b) * ms >= BUS_TREE_SPACING
        sites_b += mine
    model_b, crown_b = plant(model, sites_b, ms)
    svf_b = sky_view(model_b)

    rings = [np.hypot((jj + 0.5) * ms - c["x"], (ii + 0.5) * ms - c["y"]) <= BUS_RADIUS for c in chosen]
    plans = []
    for label, sites, crown, after_of in (
            ("a", sites_a, crown_a, lambda h: planted[(ref_date, h)]),
            ("b", sites_b, crown_b, None)):
        frames = []
        for h in BUS_HOURS:
            b = base[(ref_date, h)]
            a = after_of(h) if after_of is not None else ground(model_b, svf_b, ref_date, h)
            gain = valid & ((b - a) >= BUS_CUTOFF)
            cell_area = ms * ms
            frames.append({
                "cells": [int(v) for v in np.flatnonzero(gain.ravel())],
                "areas": [int(np.count_nonzero(gain & (rings[0] | rings[1])) * cell_area),
                          int(np.count_nonzero(gain & rings[0]) * cell_area),
                          int(np.count_nonzero(gain & rings[1]) * cell_area)],
                "total": int(np.count_nonzero(gain) * cell_area),
                "readings": [[int(round(b[c["i"], c["j"]])), int(round(a[c["i"], c["j"]]))] for c in chosen],
            })
        plans.append({"sites": [[int(i), int(j)] for i, j in sites], "crown": [int(c) for c in crown], "frames": frames})
    return {
        "date": ref_date, "hours": BUS_HOURS, "radius_m": BUS_RADIUS, "cutoff": BUS_CUTOFF,
        "stops": [{"name": c["name"], "x": round(c["x"], 1), "y": round(c["y"], 1), "i": c["i"], "j": c["j"]} for c in chosen],
        "candidates": len(cand), "plans": plans,
    }


MAJOR_ROADS = {"motorway", "trunk", "primary", "secondary", "tertiary", "motorway_link", "trunk_link", "primary_link"}


def fetch_osm_context(city):
    """OpenStreetMap features around the study area, cached in work/<id>/osm_context.json."""
    import requests
    from voxcity.downloader import osm
    add_overpass_servers()
    cache = WORK / city["id"] / "osm_context.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    lon, lat = city["center"]

    def bbox(half):
        dlat = half / 111320.0
        dlon = half / (111320.0 * math.cos(math.radians(lat)))
        return f"{lat - dlat:.6f},{lon - dlon:.6f},{lat + dlat:.6f},{lon + dlon:.6f}"

    big, small = bbox(LOCATOR_HALF), bbox(520)
    query = f"""[out:json][timeout:90];
(
 way["highway"~"^(motorway|trunk|primary|secondary|tertiary|motorway_link|trunk_link|primary_link|residential|unclassified|living_street|pedestrian)$"]({big});
 way["leisure"~"^(park|garden)$"]({big});
 relation["leisure"="park"]({big});
 way["landuse"~"^(grass|forest|recreation_ground|cemetery)$"]({big});
 way["natural"~"^(water|wood)$"]({big});
 relation["natural"="water"]({big});
 way["waterway"~"^(river|canal|stream)$"]({big});
 node["place"~"^(suburb|neighbourhood|quarter)$"]({big});
 node["highway"="bus_stop"]({small});
 node["public_transport"="platform"]({small});
);
out tags geom;"""
    for endpoint in list(osm.OVERPASS_ENDPOINTS):
        try:
            r = requests.post(endpoint, data={"data": query}, headers={"User-Agent": "voxcity-lac-build/1.0"}, timeout=120)
            if r.status_code == 200 and r.text.lstrip().startswith("{"):
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(r.text, encoding="utf-8")
                return r.json()
        except Exception:
            continue
    raise SystemExit(f"{city['id']}: no Overpass server answered for the location map")


def context(city, cfg):
    """Location map (SVG paths in metres from the centre, y pointing south) and named bus stops."""
    from shapely.geometry import LineString, Polygon, box as sbox
    from shapely.ops import linemerge, polygonize, unary_union
    data = fetch_osm_context(city)
    lon0, lat0 = city["center"]
    kx, ky = 111320.0 * math.cos(math.radians(lat0)), 111320.0
    H = LOCATOR_HALF
    clip = sbox(-H, -H, H, H)

    def xy(p):
        return ((p["lon"] - lon0) * kx, (p["lat"] - lat0) * ky)

    lines = {"major": [], "minor": [], "waterway": []}
    polys = {"park": [], "water": []}
    labels, stops, streets, parks = [], [], {}, []
    for e in data.get("elements", []):
        t = e.get("tags", {})
        if e["type"] == "node":
            x, y = xy(e)
            if t.get("place") and t.get("name"):
                if abs(x) <= H and abs(y) <= H:
                    labels.append({"x": round(x), "y": round(-y), "t": t["name"], "k": "district"})
            elif (t.get("highway") == "bus_stop" or t.get("public_transport") == "platform") and (t.get("name") or t.get("ref")):
                stops.append({"name": t.get("name") or t.get("ref"), "lx": x, "ly": y})
            continue
        parts = [e["geometry"]] if e["type"] == "way" and e.get("geometry") else [
            m["geometry"] for m in e.get("members", []) if m.get("geometry") and m.get("role", "") in ("outer", "")]
        geoms = [LineString([xy(p) for p in g]) for g in parts if len(g) >= 2]
        if not geoms:
            continue
        if t.get("highway"):
            kind = "major" if t["highway"] in MAJOR_ROADS else "minor"
            for g in geoms:
                g = g.intersection(clip)
                if g.is_empty:
                    continue
                lines[kind].append(g)
                if kind == "major" and t.get("name") and g.geom_type == "LineString":
                    inner = g.intersection(sbox(-1500, -1500, 1500, 1500))
                    if not inner.is_empty and inner.geom_type == "LineString":
                        best = streets.get(t["name"])
                        streets[t["name"]] = [(best[0] if best else 0.0) + inner.length,
                                              inner if not best or inner.length > best[1].length else best[1]]
        elif t.get("waterway"):
            lines["waterway"] += [g.intersection(clip) for g in geoms]
        else:
            kind = "water" if t.get("natural") == "water" else "park"
            for poly in polygonize(unary_union(geoms)):
                poly = poly.buffer(0).intersection(clip)
                if poly.is_empty or poly.area < 400:
                    continue
                polys[kind].append(poly)
                if kind == "park" and t.get("name") and poly.area >= 5000:
                    parks.append((poly.area, t["name"], poly.representative_point()))

    def line_path(geoms, tol):
        merged = linemerge([g for g in geoms if not g.is_empty and g.geom_type == "LineString"] +
                           [p for g in geoms if g.geom_type == "MultiLineString" for p in g.geoms])
        merged = merged.simplify(tol)
        parts = list(merged.geoms) if hasattr(merged, "geoms") else [merged]
        return "".join("M" + " ".join(f"{round(x)},{round(-y)}" for x, y in p.coords) for p in parts if not p.is_empty)

    def poly_path(geoms, tol):
        out = []
        merged = unary_union(geoms).simplify(tol) if geoms else None
        for g in (list(merged.geoms) if merged is not None and hasattr(merged, "geoms") else [merged] if merged is not None else []):
            if g.is_empty or g.geom_type != "Polygon":
                continue
            for ring in [g.exterior] + list(g.interiors):
                out.append("M" + " ".join(f"{round(x)},{round(-y)}" for x, y in ring.coords[:-1]) + "Z")
        return "".join(out)

    for name, (total, seg) in sorted(streets.items(), key=lambda kv: -kv[1][0])[:40]:
        mid = seg.interpolate(0.5, normalized=True)
        labels.append({"x": round(mid.x), "y": round(-mid.y), "t": name, "k": "street"})
    for area, name, pt in sorted(parks, key=lambda p: -p[0])[:20]:
        labels.append({"x": round(pt.x), "y": round(-pt.y), "t": name, "k": "place"})

    half = cfg["size_m"] / 2
    for s in stops:                    # into model coordinates: metres east and north of the south-west corner
        s["x"], s["y"] = s.pop("lx") + half, s.pop("ly") + half
    seen, unique = set(), []
    for s in sorted(stops, key=lambda s: (s["name"], s["x"], s["y"])):
        k = (s["name"], round(s["x"] / 25), round(s["y"] / 25))
        if k not in seen:
            seen.add(k)
            unique.append(s)
    stamp = (data.get("osm3s", {}).get("timestamp_osm_base") or "")[:10]
    loc = {
        "half": H, "study_half": half, "osm_date": stamp,
        "paths": {"park": poly_path(polys["park"], 3), "water": poly_path(polys["water"], 3),
                  "waterway": line_path(lines["waterway"], 3),
                  "minor": line_path(lines["minor"], 2.5), "major": line_path(lines["major"], 2)},
        "labels": labels,
    }
    return loc, unique


def export(city, cfg, model, svi, gvi, solar, epw_meta, sun=None, locator=None):
    vox = np.asarray(model.voxels.classes).astype(np.int8)       # [north, east, up]
    ni, nj, nk = vox.shape
    bh = np.nan_to_num(np.asarray(model.buildings.heights, dtype=float))
    ch = np.nan_to_num(np.asarray(model.tree_canopy.top, dtype=float))
    dem = np.asarray(model.dem.elevation, dtype=float)
    dem_min = float(np.nanmin(dem))
    lc = np.asarray(model.land_cover.classes)

    gdf = model.extras.get("building_gdf")
    n_bld = int(len(gdf)) if gdf is not None else 0
    n_default = int(gdf["height_estimated"].sum()) if gdf is not None and "height_estimated" in gdf else 0
    is_bld = bh > 0
    open_cells = np.isfinite(svi)
    solar_max = float(np.nanmax(solar))

    stats = {
        "buildings": n_bld,
        "buildings_default_height": n_default,
        "max_building_height_m": round(float(bh.max()), 1),
        "mean_building_height_m": round(float(bh[is_bld].mean()), 1) if is_bld.any() else 0.0,
        "built_share": round(float(is_bld.mean()), 3),
        "tree_canopy_share": round(float((ch > 0).mean()), 3),
        "mean_sky_view": round(float(np.nanmean(svi)), 3),
        "mean_green_view": round(float(np.nanmean(gvi)), 3),
        "mean_solar_kwh_m2_year": round(float(np.nanmean(solar)), 0),
        "max_solar_kwh_m2_year": round(solar_max, 0),
        "elevation_min_m": round(dem_min, 1),
        "elevation_max_m": round(float(np.nanmax(dem)), 1),
    }

    payload = {
        "id": city["id"],
        "name": city["name"], "area": city["area"], "country": city["country"], "iso2": city["iso2"],
        "center": city["center"], "size_m": cfg["size_m"], "meshsize": cfg["meshsize"],
        "shape": [ni, nj, nk],
        "rectangle_vertices": [list(v) for v in box(*city["center"], cfg["size_m"])],
        "sources": SOURCES, "epw": epw_meta, "stats": stats,
        "view_point_height": VIEW_HEIGHT,
        "sun": sun,
        "locator": locator,
        "vox": b64gz(vox),
        "bh": b64gz(np.clip(np.round(bh * 10), 0, 65535).astype("<u2")),            # decimetres
        "ch": b64gz(np.clip(np.round(ch * 10), 0, 65535).astype("<u2")),            # decimetres
        "dem": b64gz(np.clip(np.round((np.nan_to_num(dem, nan=dem_min) - dem_min) * 10), 0, 65535).astype("<u2")),
        "dem_min": dem_min,
        "lc": b64gz(lc.astype(np.uint8)),
        "layers": {
            "svi": {"max": 1.0, "data": b64gz(quantize(svi, 1.0))},
            "gvi": {"max": 1.0, "data": b64gz(quantize(gvi, 1.0))},
            "solar": {"max": solar_max, "data": b64gz(quantize(solar, solar_max))},
        },
    }
    DATA.mkdir(parents=True, exist_ok=True)
    out = DATA / f"{city['id']}.js"
    out.write_text("window.VOXLAC=window.VOXLAC||{};window.VOXLAC[%s]=%s;\n" % (
        json.dumps(city["id"]), json.dumps(payload, ensure_ascii=False, separators=(",", ":"))), encoding="utf-8")
    meta = {k: v for k, v in payload.items() if k not in ("vox", "bh", "ch", "dem", "lc", "layers", "locator")}
    (DATA / f"{city['id']}.meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[{city['id']}] shape {vox.shape}, {n_bld} buildings ({n_default} with default height), "
          f"max height {stats['max_building_height_m']} m, wrote {out.name} ({out.stat().st_size / 1024:.0f} KB)")


def write_index(cfg):
    """site/data/cities.js: the catalogue the gallery reads, limited to cities already built."""
    entries = []
    for city in cfg["cities"]:
        meta = DATA / f"{city['id']}.meta.json"
        if meta.exists():
            entries.append(json.loads(meta.read_text(encoding="utf-8")))
    (DATA / "cities.js").write_text(
        "window.VOXLAC_CITIES=%s;\n" % json.dumps(entries, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"index: {len(entries)} of {len(cfg['cities'])} cities")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cities", nargs="*", help="city ids from cities.json (default: all)")
    ap.add_argument("--force", action="store_true", help="download and regenerate even if models/<id>.h5 exists")
    ap.add_argument("--index", action="store_true", help="only rewrite site/data/cities.js")
    args = ap.parse_args()

    cfg = json.loads((ROOT / "cities.json").read_text(encoding="utf-8"))
    if not args.index:
        wanted = [c for c in cfg["cities"] if not args.cities or c["id"] in args.cities]
        unknown = set(args.cities) - {c["id"] for c in cfg["cities"]}
        if unknown:
            raise SystemExit(f"not in cities.json: {', '.join(sorted(unknown))}")
        for city in wanted:
            check_lac(city)
            model = generate(city, cfg, args.force)
            svi, gvi, solar, epw_meta = simulate(city, model)
            locator, stops = context(city, cfg)
            sun = sun_analysis(city, cfg, model, stops, svi)
            export(city, cfg, model, svi, gvi, solar, epw_meta, sun, locator)
    write_index(cfg)


if __name__ == "__main__":
    sys.exit(main())
