import os
import geopandas as gpd

UPRN_GPKG = "/Users/newbrie/Documents/ReformUK/GitHub/Reference/Boundaries/osopenuprn_202610.gpkg"
BUILDINGS_GPKG = "/Users/newbrie/Documents/ReformUK/GitHub/Reference/Boundaries/zoomstack_residential_buildings.gpkg"
OUT_GPKG = "/Users/newbrie/Documents/ReformUK/GitHub/Reference/Boundaries/uprn_filtered_houses.gpkg"

METRIC_CRS = "EPSG:27700"
OUTPUT_CRS = "EPSG:4326"


def _clean_str(val):
    if val is None:
        return ""
    s = str(val).strip()
    return "" if s.lower() in ("", "none", "nan", "null") else s


def _derive_house_name(row, idx):
    """Canonical unique identifier for node paths and Geo_index keys."""
    for col in ("uprn", "UPRN", "id", "FID", "fid", "osmid"):
        val = _clean_str(row.get(col))
        if val:
            return val if val.upper().startswith("HOUSE_") else f"HOUSE_{val}"
    return f"HOUSE_{idx}"


def _derive_house_label(row, idx):
    """Human-readable label for map tooltips/popups."""
    for col in ("uprn", "UPRN", "name", "name_en", "NAME", "addr_full"):
        val = _clean_str(row.get(col))
        if val:
            return val

    housenum = _clean_str(row.get("addr_housenumber"))
    street = _clean_str(row.get("addr_street"))
    if housenum and street:
        return f"{housenum} {street}"
    if housenum:
        return housenum

    return _derive_house_name(row, idx)


def _resolve_uprn_layer(uprn_path: str) -> str:
    layers_df = gpd.list_layers(uprn_path)
    names = (
        layers_df["name"].tolist()
        if "name" in layers_df.columns and not layers_df.empty
        else []
    )
    for name in names:
        if "uprn" in name.lower():
            return name
    if names:
        return names[0]
    raise ValueError(f"No layers found in UPRN GeoPackage: {uprn_path}")


def _pick_uprn_col(gdf: gpd.GeoDataFrame) -> str | None:
    for col in ("UPRN", "uprn", "id", "ID"):
        if col in gdf.columns:
            return col
    return None


def _compute_uprn_bbox_27700(
    buildings_m: gpd.GeoDataFrame,
    bbox_4326: tuple[float, float, float, float] | None,
    snap_distance_m: float,
) -> tuple[float, float, float, float]:
    if bbox_4326 is not None:
        pts = gpd.GeoSeries.from_xy(
            [bbox_4326[0], bbox_4326[2]],
            [bbox_4326[1], bbox_4326[3]],
            crs="EPSG:4326",
        ).to_crs(METRIC_CRS)
        minx = min(float(pts.iloc[0].x), float(pts.iloc[1].x))
        maxx = max(float(pts.iloc[0].x), float(pts.iloc[1].x))
        miny = min(float(pts.iloc[0].y), float(pts.iloc[1].y))
        maxy = max(float(pts.iloc[0].y), float(pts.iloc[1].y))
    else:
        minx, miny, maxx, maxy = buildings_m.total_bounds

    pad = max(float(snap_distance_m), 0.0)
    return (minx - pad, miny - pad, maxx + pad, maxy + pad)


def filter_buildings_with_uprn(
    buildings_path: str = BUILDINGS_GPKG,
    uprn_path: str = UPRN_GPKG,
    out_path: str = OUT_GPKG,
    buildings_layer: str | None = "house",
    uprn_layer: str | None = None,
    min_area_m2: float = 0.0,
    snap_distance_m: float = 3.0,
    bbox_4326: tuple[float, float, float, float] | None = None,
    target_crs: str | None = OUTPUT_CRS,
) -> gpd.GeoDataFrame:
    """Match UPRN points to at most one best building polygon, set UPRN-based NAME/label,
    and keep only buildings with at least one matched UPRN.
    """
    b_layers = gpd.list_layers(buildings_path)["name"].tolist()
    if not b_layers:
        raise ValueError(f"No layers found in buildings GeoPackage: {buildings_path}")

    resolved_b_layer = buildings_layer if buildings_layer in b_layers else b_layers[0]
    resolved_u_layer = uprn_layer or _resolve_uprn_layer(uprn_path)

    print(
        f"Reading buildings layer '{resolved_b_layer}' from {buildings_path}...",
        flush=True,
    )
    buildings = gpd.read_file(buildings_path, layer=resolved_b_layer, engine="pyogrio")
    if buildings.empty:
        raise ValueError("Buildings GeoDataFrame is empty.")

    buildings = buildings[
        buildings.geometry.notna()
        & ~buildings.geometry.is_empty
        & buildings.geom_type.isin(["Polygon", "MultiPolygon"])
    ].copy()

    if buildings.empty:
        raise ValueError("No valid Polygon/MultiPolygon building geometries found.")

    buildings_m = buildings.to_crs(METRIC_CRS).copy()
    buildings_m["_b_idx"] = buildings_m.index
    buildings_m["area_m2"] = buildings_m.geometry.area

    u_bbox = _compute_uprn_bbox_27700(buildings_m, bbox_4326, snap_distance_m)
    print(
        f"Reading UPRN layer '{resolved_u_layer}' within bbox {tuple(round(v, 1) for v in u_bbox)}...",
        flush=True,
    )
    uprn_gdf = gpd.read_file(
        uprn_path,
        layer=resolved_u_layer,
        bbox=u_bbox,
        engine="pyogrio",
    )
    print(f"Loaded {len(uprn_gdf):,} UPRN points in area.", flush=True)

    uprn_col = _pick_uprn_col(uprn_gdf)
    if not uprn_gdf.empty:
        uprn_m = uprn_gdf[
            uprn_gdf.geometry.notna() & ~uprn_gdf.geometry.is_empty
        ].to_crs(METRIC_CRS).copy()

        if uprn_col:
            uprn_m["_uprn_val"] = uprn_m[uprn_col].apply(_clean_str)
        else:
            uprn_m["_uprn_val"] = uprn_m.index.astype(str)

        uprn_m = uprn_m[uprn_m["_uprn_val"] != ""].copy()
        uprn_m["_uprn_row_id"] = uprn_m.index

        joined = gpd.sjoin_nearest(
            uprn_m[["_uprn_row_id", "_uprn_val", "geometry"]],
            buildings_m[["_b_idx", "geometry"]],
            how="inner",
            max_distance=max(float(snap_distance_m), 0.0),
            distance_col="_dist_m",
        )

        if not joined.empty:
            best_per_uprn = (
                joined.sort_values(["_uprn_row_id", "_dist_m", "_b_idx"])
                .drop_duplicates(subset=["_uprn_row_id"], keep="first")
            )

            primary_uprn = best_per_uprn.groupby("_b_idx")["_uprn_val"].first()
            uprn_counts = best_per_uprn.groupby("_b_idx")["_uprn_val"].nunique()
            uprn_lists = best_per_uprn.groupby("_b_idx")["_uprn_val"].apply(
                lambda s: ",".join(dict.fromkeys(s))
            )
            min_dists = best_per_uprn.groupby("_b_idx")["_dist_m"].min()

            buildings_m["uprn"] = buildings_m["_b_idx"].map(primary_uprn).fillna("")
            buildings_m["uprn_count"] = (
                buildings_m["_b_idx"].map(uprn_counts).fillna(0).astype(int)
            )
            buildings_m["uprns"] = buildings_m["_b_idx"].map(uprn_lists).fillna("")
            buildings_m["nearest_uprn_dist_m"] = buildings_m["_b_idx"].map(min_dists)
        else:
            buildings_m["uprn"] = ""
            buildings_m["uprn_count"] = 0
            buildings_m["uprns"] = ""
            buildings_m["nearest_uprn_dist_m"] = float("nan")
    else:
        buildings_m["uprn"] = ""
        buildings_m["uprn_count"] = 0
        buildings_m["uprns"] = ""
        buildings_m["nearest_uprn_dist_m"] = float("nan")

    buildings_m["has_uprn"] = buildings_m["uprn_count"] > 0

    # Keep ONLY buildings with at least one matched UPRN (plus optional min_area_m2 guard)
    keep_mask = buildings_m["has_uprn"] & (buildings_m["area_m2"] >= float(min_area_m2))
    filtered_m = buildings_m[keep_mask].drop(columns=["_b_idx"]).copy().reset_index(drop=True)

    filtered_m["NAME"] = [
        _derive_house_name(row, idx) for idx, row in filtered_m.iterrows()
    ]
    filtered_m["label"] = [
        _derive_house_label(row, idx) for idx, row in filtered_m.iterrows()
    ]

    dropped_count = len(buildings_m) - len(filtered_m)
    print(
        f"Buildings input: {len(buildings_m):,} | Kept (UPRN-matched): {len(filtered_m):,} "
        f"| Dropped (no UPRN): {dropped_count:,}",
        flush=True,
    )

    out_gdf = filtered_m.to_crs(target_crs) if target_crs else filtered_m

    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    if os.path.exists(out_path):
        os.remove(out_path)

    out_gdf.to_file(out_path, layer="house", driver="GPKG", engine="pyogrio")
    print(f"Saved UPRN-matched buildings to {out_path} (layer='house')", flush=True)
    return out_gdf


if __name__ == "__main__":
    filter_buildings_with_uprn()
