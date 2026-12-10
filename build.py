#!/usr/bin/env python
"""VoxCity LAC: voxel city models for Latin America and the Caribbean.

Reads cities.json, and for each city:
  1. generates a VoxCity model (buildings, trees, land cover, terrain) from open data;
  2. runs three simulations (sky view index, green view index, annual solar irradiance);
  3. saves the model (models/<id>.h5) and the data the web gallery reads (site/data/<id>.js).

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
    solar_wh = get_global_solar_irradiance_using_epw(
        model, calc_type="cumulative", download_nearest_epw=True,
        output_dir=str(work / "epw"), show_plot=False,
        start_time="01-01 00:00:00", end_time="12-31 23:00:00", **common,
    )
    epw_meta = {}
    metas = sorted((work / "epw").glob("*.json"))
    if metas:
        m = json.loads(metas[-1].read_text())
        epw_meta = {k: m.get(k) for k in ("station_name", "name", "wmo", "distance_km", "data_period") if m.get(k) is not None}
        if not epw_meta:
            epw_meta = {"file": metas[-1].stem}
    return svi, gvi, np.asarray(solar_wh) / 1000.0, epw_meta  # solar in kWh/m2 per year


def export(city, cfg, model, svi, gvi, solar, epw_meta):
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
    meta = {k: v for k, v in payload.items() if k not in ("vox", "bh", "ch", "dem", "lc", "layers")}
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
            export(city, cfg, model, svi, gvi, solar, epw_meta)
    write_index(cfg)


if __name__ == "__main__":
    sys.exit(main())
