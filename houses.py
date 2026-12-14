import networkx as nx
import re, numpy as np, geopandas as gpd
from shapely import line_merge
from shapely.geometry import LineString, Point
from shapely.ops import substring

CRS_M = 27700  # British National Grid, metres

def _num(label):
    m = re.match(r"\s*(\d+)", str(label))
    return int(m.group(1)) if m else None

def _tangent(line, s):
    a = line.interpolate(max(s - 2, 0)); b = line.interpolate(min(s + 2, line.length))
    dx, dy = b.x - a.x, b.y - a.y
    n = np.hypot(dx, dy) or 1.0
    return dx / n, dy / n

def place_houses(houses, street_geom, anchors=None, offset_m=12, pad=0.04):
    """
    houses : list of {"id", "label"} in register order
    street_geom : (Multi)LineString in EPSG:4326
    anchors : up to 2 of {"id", "lonlat": (lon, lat)}
    """
    anchors = (anchors or [])[:2]
    g = gpd.GeoSeries([street_geom], crs=4326).to_crs(CRS_M).iloc[0]
    line = line_merge(g) if g.geom_type == "MultiLineString" else g
    if line.geom_type == "MultiLineString":
        line = max(line.geoms, key=lambda l: l.length)
    L = line.length

    # --- position index x per house
    nums = [_num(h["label"]) for h in houses]
    known = [i for i, n in enumerate(nums) if n is not None]
    xs = np.zeros(len(houses))
    if known:
        kx = [(nums[i] + 1) // 2 for i in known]
        xs = np.interp(range(len(houses)), known, kx)
    else:
        xs = np.arange(len(houses), dtype=float)
    parity = [(n % 2) if n is not None else None for n in nums]
    idx = {h["id"]: i for i, h in enumerate(houses)}

    span = max(xs.max() - xs.min(), 1.0)
    base_slope = (1 - 2 * pad) * L / span

    # --- project anchors
    A = []
    for a in anchors:
        p = gpd.GeoSeries([Point(a["lonlat"])], crs=4326).to_crs(CRS_M).iloc[0]
        s = line.project(p)
        b = line.interpolate(s); tx, ty = _tangent(line, s)
        cross = tx * (p.y - b.y) - ty * (p.x - b.x)
        side = 0 if abs(cross) < 1 else (1 if cross > 0 else -1)   # left = +1
        A.append(dict(i=idx[a["id"]], s=s, side=side, pt=p))

    # --- fit s = s0 + slope * x
    if not A:
        slope = base_slope; s0 = pad * L - slope * xs.min()
    elif len(A) == 1 or abs(xs[A[0]["i"]] - xs[A[1]["i"]]) < 1e-9:
        xa, sa = xs[A[0]["i"]], A[0]["s"]
        def overflow(sg):
            s = sa + sg * base_slope * (xs - xa)
            return np.clip(-s, 0, None).sum() + np.clip(s - L, 0, None).sum()
        slope = base_slope * (1 if overflow(1) <= overflow(-1) else -1)
        s0 = sa - slope * xa
    else:
        (x1, s1), (x2, s2) = [(xs[a["i"]], a["s"]) for a in A]
        slope = (s2 - s1) / (x2 - x1); s0 = s1 - slope * x1
    s_all = np.clip(s0 + slope * xs, 0, L)

    # --- which side is odd on (in line frame)
    odd_side = 1 if slope >= 0 else -1                      # default
    for a in A:
        if a["side"] and parity[a["i"]] is not None:
            odd_side = a["side"] if parity[a["i"]] == 1 else -a["side"]
            break

    status = "guess" if not A else "fitted"
    rows = []
    for i, h in enumerate(houses):
        s = s_all[i]; b = line.interpolate(s); tx, ty = _tangent(line, s)
        sg = odd_side if parity[i] == 1 else -odd_side if parity[i] == 0 else odd_side
        pt = Point(b.x - ty * sg * offset_m, b.y + tx * sg * offset_m)
        st = status
        a = next((a for a in A if a["i"] == i), None)
        if a: pt, st = a["pt"], "anchor"
        rows.append(dict(id=h["id"], label=h["label"], status=st, geometry=pt))
    return gpd.GeoDataFrame(rows, crs=CRS_M).to_crs(4326)

COLOURS = {"guess": "#f59e0b", "fitted": "#16a34a", "anchor": "#2563eb"}


def build_graph(geom_m):
    G = nx.Graph()
    lines = list(geom_m.geoms) if geom_m.geom_type == "MultiLineString" else [geom_m]
    for ln in lines:
        a, b = (round(ln.coords[0][0], 1), round(ln.coords[0][1], 1)), \
               (round(ln.coords[-1][0], 1), round(ln.coords[-1][1], 1))
        G.add_edge(a, b, geom=ln, w=ln.length)   # snap tolerance ~0.1 m
    return G

def tour(G):
    """Return list of (LineString oriented along travel, cumulative_start)."""
    leaves = [n for n, d in G.degree() if d == 1] or list(G.nodes)
    # spine = longest leaf-to-leaf path; start from its lower-left end
    best = max(((u, v) for u in leaves for v in leaves if u < v),
               key=lambda p: nx.shortest_path_length(G, *p, weight="w"), default=(leaves[0],) * 2)
    start = min(best)                                   # deterministic; flip later via anchors
    spine = set(zip(*(lambda p: (p[:-1], p[1:]))(nx.shortest_path(G, *best, weight="w"))))

    pieces, seen = [], set()
    def walk(node, parent):
        # visit spine edge last so branches are done "on the way"
        nbrs = sorted(G[node], key=lambda n: ((node, n) in spine or (n, node) in spine))
        for n in nbrs:
            if n == parent or frozenset((node, n)) in seen: continue
            seen.add(frozenset((node, n)))
            ln = G[node][n]["geom"]
            if Point(ln.coords[0]).distance(Point(node)) > 0.5:
                ln = LineString(ln.coords[::-1])
            pieces.append(ln)
            walk(n, node)
            if not G.degree(n) == 1 or (node, n) in spine: continue
            pieces.append(LineString(ln.coords[::-1]))   # come back out of a spur
    walk(start, None)

    out, c = [], 0.0
    for p in pieces:
        out.append((p, c)); c += p.length
    return out, c

def point_at(tour_pieces, s):
    for p, c0 in tour_pieces:
        if s <= c0 + p.length or p is tour_pieces[-1][0]:
            return p.interpolate(min(max(s - c0, 0), p.length))

def project(tour_pieces, pt):
    p, c0 = min(tour_pieces, key=lambda t: t[0].distance(pt))
    return c0 + p.project(pt)
