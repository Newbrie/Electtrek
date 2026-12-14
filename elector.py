import os
import logging
from pathlib import Path

import pandas as pd
import threading
import state
from state import normalname
import paths
from paths import IGNORABLE_SEGMENTS,TYPE_SEGMENT, TYPED_PARENT_LEVELS, FILE_SUFFIXES, GROUP_TO_TYPE
from config import ELECTOR_FILE, LOG_FILE


# ------------------------
# Logging Setup
# ------------------------
# Ensure parent directory exists before initializing FileHandler
Path(LOG_FILE).parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
    filename=LOG_FILE,
    force=True  # 👈 Prevents Flask/libraries from ignoring this config
)

logger = logging.getLogger(__name__)

_lock = threading.RLock()

shapecolumn = {
    "elector": "ElectorName",
    "street": "StreetName",
    "house": "AddressNumber",
    "polling_district": "PD",
    "walk": "WalkName",
    "ward": "Ward",
    "division": "Division",
    "constituency": "Constituency",
    "county": "County",
    "nation": "Nation",
    "country": "Country"
}

# 🛠️ Centralized normalization helper function
def normalize_dataframe_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Modifies the target structural columns of the dataframe in-place for high-speed indexing."""
    columns_to_norm = ["Country", "Nation", "County", "Constituency", "Ward", "Division", "PD", "WalkName", "StreetName"]
    for col in columns_to_norm:
        if col in df.columns:
            df[col] = df[col].astype(str).str.strip().str.upper()
    return df

def find_node_by_path(basepath: str, debug=False):
    from nodes import get_trek_root, TYPE_SEGMENT
    import nodes

    if debug:
        print(f"[DEBUG] find_node_by_path: {basepath}")

    if not basepath:
        return None

    # Typed steps: filename and sequential duplicates removed, WARDS/DIVS kept
    parts = paths.stepify_typed(basepath)
    if not parts:
        return None

    # Fast path: node_path is the typed key, so an exact registry hit needs no walk
    hit = nodes.TREK_NODES_BY_PATH.get("/".join(parts))
    if hit is not None:
        return hit

    root = get_trek_root()
    if root is None or root.value != parts[0]:
        return None

    node = root
    pending_seg = None          # 'WARDS' / 'DIVS' waiting for the node that follows it

    for part in parts[1:]:
        if part.upper() in IGNORABLE_SEGMENTS:
            pending_seg = part.upper()
            continue

        def is_match(c):
            if c.value != part:
                return False
            if pending_seg:
                return TYPE_SEGMENT.get(str(c.type).lower(), "").upper() == pending_seg
            return True

        candidates = [c for c in node.children if is_match(c)]

        if not candidates:
            if debug:
                print(f"[DEBUG] Traversal broke at '{part}' (segment={pending_seg}) under '{node.node_path}'")
                print(f"[DEBUG] Available children: {[(repr(c.value), c.type) for c in node.children]}")
            return None

        if len(candidates) > 1 and debug:
            print(f"[DEBUG] Ambiguous '{part}' under '{node.node_path}': "
                  f"{[c.type for c in candidates]}. Pass a typed path to disambiguate.")

        node = candidates[0]
        pending_seg = None

    # A trailing group segment (".../WARDS") names a header, not a node
    if pending_seg and debug:
        print(f"[DEBUG] Path ended on group header '{pending_seg}'; returning parent '{node.node_path}'")

    return node

def resolve_targets(df, uiScope, region_value, street, house):
    scope_col = shapecolumn.get(uiScope)
    if not scope_col:
        return df.iloc[0:0].index

    # ✅ Super fast direct equality matches because everything is pre-normalized!
    region_match = df[scope_col] == state.normalname(region_value).upper()
    street_match = df['StreetName'] == state.normalname(street).upper()

    house_norm = state.normalname(str(house)).upper()
    house_num_match = df['AddressNumber'].astype(str).str.strip().str.upper() == house_norm if 'AddressNumber' in df.columns else pd.Series(False, index=df.index)
    house_name_match = df['AddressPrefix'].astype(str).str.strip().str.upper() == house_norm if 'AddressPrefix' in df.columns else pd.Series(False, index=df.index)

    return df[
        region_match &
        street_match &
        (house_num_match | house_name_match)
    ].index

def apply_mutation(df, indexes, tags):
    for idx in indexes:
        existing_raw = str(df.at[idx, 'Tags']).strip()
        if existing_raw.lower() in ['nan', 'none', '', '0', '0.0']:
            existing = set()
        else:
            existing = {t.strip() for t in existing_raw.split(',') if t.strip()}

        for code, stateval in tags.items():
            if str(stateval).lower() == 'y':
                existing.add(code)
            elif code in existing:
                existing.remove(code)

        df.at[idx, 'Tags'] = ", ".join(sorted(existing))

class ElectorManager:
    def __init__(self):
        self._combined = pd.DataFrame()
        self._elections = {}
        logger.info("Initializing ElectorManager")

        if os.path.exists(ELECTOR_FILE):
            try:
                df = pd.read_csv(ELECTOR_FILE, sep='\t', encoding='utf-8')

                if 'Election' in df.columns:
                    df['Election'] = df['Election'].astype(str).str.strip()

                for ename, group in df.groupby('Election'):
                    group_df = group.copy()

                    # 🚀 PRE-NORMALIZE HERE (On file initialization setup)
                    normalize_dataframe_columns(group_df)

                    self._elections[ename.strip()] = group_df

                # 1. Bake the progress tags into memory once
                self._inject_baked_data()

                # 2. Build the combined view
                self.rebuild_combined()
                logger.info(f"Elections loaded and baked: {list(self._elections.keys())}")

            except Exception as e:
                logger.exception(f"Could not load {ELECTOR_FILE}: {e}")

    def _inject_baked_data(self, specific_ename=None):
        from baked_data import baked_manager

        try:
            all_events = baked_manager.load()
        except Exception as e:
            print(f"⚠️ [INJECT] Failed to load baked data file from disk: {e}")
            return

        if not all_events:
            print("⚠️ [INJECT] No historical events returned from baked_manager.load(). Skipping.")
            return

        print(f"📦 [DEBUG] Total fresh events loaded from baked_data: {len(all_events)}")

        targets = (
            [specific_ename]
            if specific_ename and specific_ename in self._elections
            else list(self._elections.keys())
        )

        print(f"🚀 [INJECT] Initializing event logs replay against targets: {targets}")

        for ename in targets:
            print(f"📂 [ELECTION METRIC PROCESSING]: Replaying events onto '{ename}'...")
            df = self._elections[ename].copy()
            print(f"📊 [DEBUG] DataFrame shape for '{ename}': {df.shape}")

            walk_lookup = {}
            pd_lookup = {}

            if 'WalkName' in df.columns:
                zipped_walk = zip(df.index, df['WalkName'], df['StreetName'], df.get('AddressPrefix', df.get('AddressNumber', df.index)))
                for idx, wk, st, hs in zipped_walk:
                    key = (
                        state.normalname(wk),
                        state.normalname(st),
                        state.normalname(hs)
                    )
                    if key not in walk_lookup:
                        walk_lookup[key] = []
                    walk_lookup[key].append(idx)
                print(f"🔍 [DEBUG] Built walk_lookup index with {len(walk_lookup)} unique location keys.")
            else:
                print("⚠️ [DEBUG WARNING] 'WalkName' column missing from DataFrame!")

            if 'PD' in df.columns:
                zipped_pd = zip(df.index, df['PD'], df['StreetName'], df.get('AddressPrefix', df.get('AddressNumber', df.index)))
                for idx, pd_code, st, hs in zipped_pd:
                    key = (
                        state.normalname(pd_code),
                        state.normalname(st),
                        state.normalname(hs)
                    )
                    if key not in pd_lookup:
                        pd_lookup[key] = []
                    pd_lookup[key].append(idx)
                print(f"🔍 [DEBUG] Built pd_lookup index with {len(pd_lookup)} unique location keys.")
            else:
                print("⚠️ [DEBUG WARNING] 'PD' column missing from DataFrame!")

            tags_dict = df['Tags'].astype(str).replace(['nan', 'None', '0', '0.0'], '').to_dict() if 'Tags' in df.columns else {}
            vi_dict = df['VI'].astype(str).replace(['nan', 'None'], '').to_dict() if 'VI' in df.columns else {}

            processed_count = 0
            matched_count = 0
            unmatched_samples = 0

            for ev in all_events:
                if not isinstance(ev, dict):
                    print(f"❌ [DEBUG] Event skipped - expected dict, got: {type(ev)}")
                    continue

                if 'election' in ev and str(ev.get('election')).strip() != ename:
                    continue

                processed_count += 1
                ui_scope = str(ev.get('uiScope', 'walk')).lower()

                event_key = (
                    str(ev.get('region')).strip().upper(),
                    str(ev.get('street')).strip().upper(),
                    str(ev.get('house')).strip().upper()
                )

                if ui_scope == 'walk':
                    indexes = walk_lookup.get(event_key)
                elif ui_scope == 'polling_district':
                    indexes = pd_lookup.get(event_key)
                else:
                    indexes = walk_lookup.get(event_key) or pd_lookup.get(event_key)

                if not indexes:
                    if unmatched_samples < 5:
                        print(f"🕵️‍♂️ [DEBUG UNMATCHED] No DataFrame row index found for Event Key: {event_key} (uiScope: {ui_scope})")
                        unmatched_samples += 1
                    elif unmatched_samples == 5:
                        print("🕵️‍♂️ [DEBUG UNMATCHED] ... more unmatched rows found (suppressing further samples).")
                        unmatched_samples += 1
                    continue

                matched_count += 1
                ev_type = ev.get('type')

                if ev_type in ['tag', 'elector_tag']:
                    code = ev.get('code')
                    if not code:
                        continue

                    canonical_idx = indexes[0]
                    existing_raw = tags_dict.get(canonical_idx, '')
                    existing = {t.strip() for t in existing_raw.split(',') if t.strip()}

                    if ev.get('value') == 'y':
                        existing.add(code)
                    else:
                        existing.discard(code)

                    tags_dict[canonical_idx] = ", ".join(sorted(existing))

                elif ev_type == 'vi':
                    try:
                        vote_count = int(ev.get('votes') or 0)
                    except (ValueError, TypeError):
                        vote_count = 0

                    vi_val = ev.get('vi') or ev.get('value') or ''
                    target_indexes = indexes[:vote_count]

                    for idx in target_indexes:
                        vi_dict[idx] = vi_val

            print(f"📈 [DEBUG SUMMARY] Processed {processed_count} dict events. Successfully matched keys to rows {matched_count} times.")

            df['Tags'] = pd.Series(tags_dict, dtype=object)
            df['VI'] = pd.Series(vi_dict, dtype=object)

            self._elections[ename] = df
            print(f"💾 [SUCCESS] Replay completed for target ledger collection: '{ename}'")

    def refresh_baked_data(self):
        with _lock:
            logger.info("Refreshing baked data in memory...")
            self._inject_baked_data()
            self.rebuild_combined()

    def rebuild_combined(self):
        if not self._elections:
            self._combined = pd.DataFrame()
            return
        combined = pd.concat(self._elections.values(), ignore_index=True)

        # 🚀 PRE-NORMALIZE HERE (Ensures master compound dataframe matches indices perfectly)
        normalize_dataframe_columns(combined)

        self._combined = combined


    def elector_for_path(self, resolved_levels, raw_path):
        with _lock:
            if not resolved_levels:
                logger.error("❌ elector_for_path received empty resolved_levels.")
                return pd.DataFrame()

            # Extract election key safely
            (c_election, elevels), = resolved_levels.items()

            df = self._elections.get(c_election)
            if df is None or df.empty:
                # 🛡️ Fallback: If requested election is missing, use any available baked election in memory
                if self._elections:
                    c_election, df = next(iter(self._elections.items()))
                    logger.warning(f"⚠️ Requested election not found; falling back to active memory election '{c_election}'.")
                else:
                    logger.error(f"❌ Election '{c_election}' NOT FOUND in memory and no elections are loaded.")
                    return pd.DataFrame()

            # 1. Inspect raw_path for L4 (ward/division) and L5 (walk/street) context
            raw_path_upper = str(raw_path).upper()
            path_segments = {
                p.strip().upper()
                for p in raw_path_upper.split("/")
                if p.strip()
            }

            has_wards = "WARDS" in path_segments
            has_divs = "DIVS" in path_segments
            has_walks = "WALKS" in path_segments
            has_streets = "STREETS" in path_segments
            has_houses = "HOUSES" in path_segments
            has_units = "UNITS" in path_segments

            l4_type = "division" if has_divs else ("ward" if has_wards else None)
            l5_type = "street" if has_streets else ("walk" if has_walks else ("house" if has_houses else ("unit" if has_units else None)))

            if l4_type and l5_type:
                parent_context = f"{'div' if l4_type == 'division' else 'ward'}_{'streets' if l5_type == 'street' else 'walks'}"
            elif l4_type:
                parent_context = l4_type
            elif l5_type:
                parent_context = l5_type
            else:
                parent_context = None

            raw_parts = [str(part).strip() for part in paths.stepify_typed(raw_path)]
            logger.info(
                f"🔍 elector_for_path: {raw_path} -> {raw_parts} "
                f"(Context: {parent_context} | L4={l4_type}, L5={l5_type})"
            )

            mask = pd.Series(True, index=df.index)
            initial_count = len(df)

            geo_idx = 0
            for target_val in raw_parts:
                if target_val.upper() in IGNORABLE_SEGMENTS:
                    continue

                if geo_idx not in elevels:
                    break

                level_raw = elevels[geo_idx].lower()
                current_geo_idx = geo_idx
                geo_idx += 1

                level_candidates = [l.strip() for l in level_raw.split("/") if l.strip()]

                # Prioritize context-specific layer names for this depth
                preferred_types = []
                if current_geo_idx == 4 and l4_type:
                    preferred_types.append(l4_type)
                elif current_geo_idx >= 5 and l5_type:
                    preferred_types.append(l5_type)
                else:
                    if l4_type:
                        preferred_types.append(l4_type)
                    if l5_type:
                        preferred_types.append(l5_type)

                for pref in reversed(preferred_types):
                    if pref in level_candidates:
                        level_candidates.remove(pref)
                        level_candidates.insert(0, pref)

                # Resolve to first matching DataFrame column
                col_name = next(
                    (shapecolumn.get(l) for l in level_candidates if shapecolumn.get(l) in df.columns),
                    None,
                )
                if not col_name:
                    continue

                sub_mask = mask & (df[col_name] == target_val)
                if not sub_mask.any():
                    logger.warning(
                        f"⚠️ Level '{level_raw}' (ctx='{parent_context}', col '{col_name}') "
                        f"value '{target_val}' matched 0 electors."
                    )
                    return pd.DataFrame()

                mask = sub_mask

            filtered_df = df[mask]
            logger.info(f"🏁 FILTER COMPLETE: {initial_count} -> {len(filtered_df)} rows")
            return filtered_df

    def delete_by_election(self, election_id: str) -> int:
        """Completely removes all elector records for a given election ID.

        Bypasses spatial hierarchy matching to prevent orphaned records or
        unmatched 'OUTSIDE' rows from lingering during deactivation.
        """
        with _lock:
            # 1. Normalize key representation if needed
            c_election = str(election_id).strip()

            # 2. Check if the election DataFrame exists
            if c_election not in self._elections:
                logger.warning(f"⚠️ Deactivate/Delete skipped: Election '{c_election}' not found in manager.")
                return 0

            df = self._elections[c_election]
            deleted_count = len(df) if df is not None else 0

            # 3. Purge the election dataset completely from memory
            del self._elections[c_election]

            # 4. Rebuild combined indices and persist state if records were purged
            if deleted_count > 0:
                self.rebuild_combined()
                self.save()
                logger.info(f"🗑️ Deactivated '{c_election}': Purged all {deleted_count} elector records.")
            else:
                logger.info(f"Deactivated '{c_election}': Election contained 0 records.")

            return deleted_count


    def delete_elector_for_path(self, resolved_levels, raw_path):
        from elections import CurrentElection
        import pandas as pd

        with _lock:
            assert len(resolved_levels) == 1, f"Expected 1 election, got {len(resolved_levels)}"

            (c_election, elevels), = resolved_levels.items()
            df = self._elections.get(c_election)
            if df is None or df.empty:
                logger.warning(f"No data found for election '{c_election}'")
                return 0

            target_node = find_node_by_path(raw_path, debug=False)
            if not target_node:
                logger.error(f"❌ Failed to resolve tree layout for deletion: {raw_path}")
                return 0

            node_type = target_node.type
            node_value = state.normalname(target_node.value).upper()

            col = shapecolumn.get(node_type)
            if not col or col not in df.columns:
                logger.warning(f"Spatial column for '{node_type}' not found.")
                return 0

            original_len = len(df)

            # ✅ Optimized direct match without inner loop casting overhead
            path_mask = df[col] == node_value

            if path_mask.any():
                self._elections[c_election] = df[~path_mask].copy()
                deleted_count = original_len - len(self._elections[c_election])
            else:
                deleted_count = 0

            if deleted_count > 0:
                self.rebuild_combined()
                self.save()
                logger.info(f"🗑️ Deleted {deleted_count} electors from '{c_election}' for territory: {node_value}")
            else:
                logger.info(f"No electors found to delete for territory: {node_value}")

            return deleted_count

    @staticmethod
    def add_household_vi(df, indexes, vi, votes):
        if not indexes:
            return

        try:
            vote_count = int(votes or 0)
        except (ValueError, TypeError):
            vote_count = 0

        target_indexes = indexes[:vote_count]

        for idx in indexes:
            if idx in df.index:
                if idx in target_indexes:
                    df.at[idx, 'VI'] = str(vi)
                else:
                    df.at[idx, 'VI'] = ''

    def add_or_update(self, election, df: pd.DataFrame):
        with _lock:
            df_copy = df.copy()

            # 🚀 PRE-NORMALIZE HERE (On hot API updates)
            normalize_dataframe_columns(df_copy)

            self._elections[election] = df_copy
            self._inject_baked_data(election)
            self.rebuild_combined()
            self.save()
            logger.info(f"Election '{election}' updated, normalized, and baked.")

    def save(self):
        with _lock:
            all_df = []
            for ename, df in self._elections.items():
                df_copy = df.copy()
                df_copy['Election'] = ename
                all_df.append(df_copy)
            if all_df:
                combined = pd.concat(all_df, ignore_index=True)
                combined.to_csv(ELECTOR_FILE, sep='\t', encoding='utf-8', index=False)

    def get(self, election):
        with _lock:
            result = self._elections.get(election)
            return result.copy() if result is not None else pd.DataFrame()

    @property
    def elections(self):
        return self._elections

# Single instance
electors = ElectorManager()
