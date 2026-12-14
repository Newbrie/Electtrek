import os
import fiona
import geopandas as gpd

ZOOMSTACK_GPKG = "/Users/newbrie/Documents/ReformUK/GitHub/Reference/Boundaries/OS_Open_Zoomstack.gpkg"
OUT_GPKG = "/Users/newbrie/Documents/ReformUK/GitHub/Reference/Boundaries/zoomstack_residential_buildings.gpkg"

# Surrey / Dorking & Horley approx bbox in EPSG:4326: (minx, miny, maxx, maxy)
# Set to None to process all of Great Britain
BBOX_4326 = (-0.85, 51.07, 0.06, 51.47)

NON_RESIDENTIAL_LAYERS = [
    "greenspace",
    "woodland",
    "surface_water",
    "airports",
    "sites",
]


def _find_local_buildings_layer(layers: list[str]) -> str:
    for name in layers:
        low = name.lower()
        if "local" in low and "building" in low:
            return name
    for name in layers:
        if "building" in name.lower():
            return name
    raise ValueError(f"No building layer found in GeoPackage. Available layers: {layers}")


def _to_src_bbox(bbox_4326, src_crs):
    if not bbox_4326:
        return None
    s = gpd.GeoSeries.from_xy(
        [bbox_4326[0], bbox_4326[2]],
        [bbox_4326[1], bbox_4326[3]],
        crs="EPSG:4326",
    )
    if src_crs and str(src_crs) != "EPSG:4326":
        s = s.to_crs(src_crs)
    minx, miny = s.iloc[0].x, s.iloc[0].y
    maxx, maxy = s.iloc[1].x, s.iloc[1].y
    return (min(minx, maxx), min(miny, maxy), max(minx, maxx), max(miny, maxy))


def _load_exclusion_gdf(src_path: str, layers: list[str], target_crs, src_bbox):
    """Load non-residential polygons (indexed with sindex) without slow unary_union."""
    layer_lookup = {l.lower(): l for l in layers}
    parts = []

    for candidate in NON_RESIDENTIAL_LAYERS:
        actual = layer_lookup.get(candidate.lower())
        if not actual:
            continue
        gdf = gpd.read_file(src_path, layer=actual, bbox=src_bbox, engine="pyogrio")
        if gdf.empty:
            continue
        gdf = gdf[
            gdf.geometry.notna()
            & ~gdf.geometry.is_empty
            & gdf.geom_type.isin(["Polygon", "MultiPolygon"])
        ]
        if gdf.empty:
            continue
        if target_crs and gdf.crs and gdf.crs != target_crs:
            gdf = gdf.to_crs(target_crs)
        parts.append(gdf[["geometry"]])

    if not parts:
        return None
    combined = gpd.GeoDataFrame(
        gpd.pd.concat(parts, ignore_index=True),
        geometry="geometry",
        crs=target_crs,
    )
    # Trigger spatial index build once
    _ = combined.sindex
    return combined


def build_zoomstack_residential_gpkg(
    src_path: str = ZOOMSTACK_GPKG,
    out_path: str = OUT_GPKG,
    chunk_size: int = 250_000,
    exclude_non_residential_masks: bool = True,
    bbox_4326=BBOX_4326,
    target_crs: str = "EPSG:4326",
) -> None:
    layers = fiona.listlayers(src_path)
    src_layer = _find_local_buildings_layer(layers)
    print(f"Using building layer: '{src_layer}'", flush=True)

    sample = gpd.read_file(src_path, layer=src_layer, rows=1, engine="pyogrio")
    src_crs = sample.crs or "EPSG:27700"
    src_bbox = _to_src_bbox(bbox_4326, src_crs)

    exclusion_gdf = None
    if exclude_non_residential_masks:
        exclusion_gdf = _load_exclusion_gdf(src_path, layers, src_crs, src_bbox)
        count_excl = len(exclusion_gdf) if exclusion_gdf is not None else 0
        print(f"Loaded {count_excl:,} non-residential polygons for spatial exclusion.", flush=True)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    if os.path.exists(out_path):
        os.remove(out_path)

    offset = 0
    total_kept = 0
    appended = False

    while True:
        gdf = gpd.read_file(
            src_path,
            layer=src_layer,
            bbox=src_bbox,
            rows=slice(offset, offset + chunk_size),
            engine="pyogrio",
        )
        if gdf.empty:
            break

        batch_len = len(gdf)
        offset += batch_len

        # 1. Valid polygons/multipolygons only
        gdf = gdf[
            gdf.geometry.notna()
            & ~gdf.geometry.is_empty
            & gdf.geom_type.isin(["Polygon", "MultiPolygon"])
        ]

        # 2. Exclude buildings whose centroid falls inside any non-residential polygon via spatial index
        if not gdf.empty and exclusion_gdf is not None and not exclusion_gdf.empty:
            centroids_gdf = gpd.GeoDataFrame(
                {"_orig_idx": gdf.index},
                geometry=gdf.geometry.centroid,
                crs=gdf.crs or src_crs,
            )
            hits = gpd.sjoin(centroids_gdf, exclusion_gdf, how="inner", predicate="within")
            excluded_indices = set(hits["_orig_idx"].unique())
            if excluded_indices:
                gdf = gdf[~gdf.index.isin(excluded_indices)]

        if not gdf.empty:
            out = gdf.copy()

            id_col = next((c for c in ("uuid", "UUID", "id", "ID", "fid", "FID") if c in out.columns), None)
            if id_col:
                out["id"] = out[id_col].astype(str).str.strip()
            else:
                out["id"] = [str(offset - batch_len + i) for i in range(len(out))]

            out["NAME"] = out["id"].apply(
                lambda v: v if v.upper().startswith("HOUSE_") else f"HOUSE_{v}"
            )

            geom_col = out.active_geometry_name or "geometry"
            keep_cols = [c for c in ("id", "NAME", geom_col) if c in out.columns]
            out = gpd.GeoDataFrame(out[keep_cols], geometry=geom_col, crs=src_crs)

            if target_crs and out.crs and str(out.crs) != target_crs:
                out = out.to_crs(target_crs)

            out.to_file(
                out_path,
                layer="house",
                driver="GPKG",
                engine="pyogrio",
                append=appended,
            )
            appended = True
            total_kept += len(out)
            print(f"Processed {offset:,} rows | Kept {total_kept:,} residential building polygons", flush=True)

        if batch_len < chunk_size:
            break

    print(f"Done: {total_kept:,} features written to {out_path} (layer='house')", flush=True)


if __name__ == "__main__":
    build_zoomstack_residential_gpkg()
