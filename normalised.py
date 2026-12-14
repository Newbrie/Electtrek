import re
import numpy as np
from decimal import Decimal
import pandas as pd
import os, sys, math, stat, json, statistics
import requests
from requests.auth import HTTPDigestAuth
import config
from config import GENESYS_FILE
from datetime import datetime
import elections
import state





print("Config in Normalised loaded successfully:", config.workdirectories)



def extract_initials(words):
    """Extract initials from word list and return (remaining_words, initials_string)"""
    initials = [w for w in words if re.fullmatch(r'([A-Z]\s?)+', w)]
    remaining = [w for w in words if w not in initials]
    return remaining, ' '.join(initials)

def classify_namecolumn(series):
    """Count how often values in a column appear as common firstnames or surnames"""
# Sample common names (you can expand these sets as needed)
    COMMON_FIRSTNAMES = {'John', 'Jane', 'Mike', 'Manoja', 'David', 'Ashley', 'Robert', 'Emily'}
    COMMON_SURNAMES = {'Smith', 'Davies', 'Thomas', 'Baker', 'Radford', 'Roberts', 'Senthilnathan', 'Stephens'}

    counts = {'firstname': 0, 'surname': 0}
    for val in series.dropna():
        val = val.strip()
        if val in COMMON_FIRSTNAMES:
            counts['firstname'] += 1
        if val in COMMON_SURNAMES:
            counts['surname'] += 1
    return counts

def NormaliseName(df):
    df = df.copy()

    # --- FIX START: Sanitize columns to strings to prevent Boolean/None addition errors ---
    for col in ['Firstname', 'Surname', 'Initials']:
        if col in df.columns:
            df[col] = df[col].fillna('').astype(str)
    # --- FIX END ---

    # Wipe quotes upfront to protect the splitting logic
    if 'ElectorName' in df.columns:
        df['ElectorName'] = (
            df['ElectorName']
            .fillna('')
            .astype(str)
            .str.replace("'", "", regex=False)
            .str.replace('"', '', regex=False)
            .str.strip()
        )

    if 'ElectorName' not in df.columns:
        if 'Initials' not in df.columns:
            df['ElectorName'] = df['Firstname'] + " " + df['Surname']
            df['ElectorName_Normalized'] = df['ElectorName']
        else:
            df['ElectorName'] = df['Firstname'] + " " + df['Initials'] + " " + df['Surname']
            df['ElectorName_Normalized'] = df['ElectorName']
    else:
        # Step 1: Split and extract initials
        parts = df['ElectorName'].apply(lambda x: x.split())
        processed = parts.apply(lambda x: extract_initials(x))

        df['Initials'] = processed.apply(lambda x: x[1])
        df['part1'] = processed.apply(lambda x: x[0][0] if len(x[0]) > 0 else None)
        df['part2'] = processed.apply(lambda x: x[0][1] if len(x[0]) > 1 else None)

        # Step 2: Classify part1 vs part2
        classification = {
            'part1': classify_namecolumn(df['part1']),
            'part2': classify_namecolumn(df['part2'])
        }

        firstname_col = 'part1' if classification['part1']['firstname'] >= classification['part2']['firstname'] else 'part2'
        surname_col = 'part2' if firstname_col == 'part1' else 'part1'

        # Step 3: Assign columns
        df['Firstname'] = df[firstname_col]
        df['Surname'] = df[surname_col]

        # Step 4: Create normalized ElectorName
        df['ElectorName_Normalized'] = df[['Firstname', 'Initials', 'Surname']].fillna('').apply(
            lambda row: ' '.join(filter(None, row)), axis=1
        )

# =========================================================================
    # 🛡️ THE IRONCLAD CLEAN: Strip ALL quote types, including backticks (`) and smart quotes (’‘)
    # =========================================================================
    target_clean_cols = ['ElectorName', 'Firstname', 'Surname', 'ElectorName_Normalized']

    # This pattern catches: standard single quotes, double quotes, backticks, and smart curly quotes
    quote_pattern = r'[\'"`’‘]'

    for col in target_clean_cols:
        if col in df.columns:
            df[col] = (
                df[col]
                .fillna('')
                .astype(str)
                .str.replace(quote_pattern, '', regex=True)  # Using regex=True to match the character set
                .str.strip()
            )
    # =========================================================================
    # Reorder columns
    cols_to_front = ['ElectorName', 'Firstname', 'Initials', 'Surname', 'ElectorName_Normalized']
    df = df[[c for c in cols_to_front if c in df.columns] + [c for c in df.columns if c not in cols_to_front]]

    return df

def DFpostcodetoDF(df):
    vars = list(df.columns)
    vars_ = [d.replace(" ", "_") for d in vars]
    varvalues = [[] for _ in vars]

    DF = pd.DataFrame()

    for i, varb in enumerate(vars):
        for index, elector in df.iterrows():
            value = str(elector[varb])
            if varb == 'Postcode' and len(value) == 8:
                value = value.replace(" ", "")
            varvalues[i].append(value)

    for i, (colname, values) in enumerate(zip(vars_, varvalues)):
        insert_pos = min(i, DF.shape[1])
        if colname in DF.columns:
            print(f"⚠️ Column '{colname}' already exists. Skipping insert.")
            continue
        DF.insert(insert_pos, colname, values)

    return DF

def TabletoDF (T, compress):
# extract into a dataframe from all column names in meta and attrubute section from the source Orange Table
    block = T
    domain = block.domain
    vars = []
    vars_ = []
    varvalues = [[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[],[]]
    tvx = block.Y.shape[1]
    tvy = block.X.shape[1]
    tvm = block.metas.shape[1]
    for d in domain:
      vars.append(d.name)
      vars_.append(d.name.replace(" ","_"))
    DF = pd.DataFrame()
    i = 0
    for var in vars:
      newp = False
  # for every elector in the block ,   extract the variable values into a DF dataframe
      for elector in block:
        if compress and var == 'Postcode' and len(elector['Postcode'].value) == 8:
          varvalues[i].append(elector[var].value.replace(" ",""))
        else:
          varvalues[i].append(elector[var].value)
      DF.insert(i, vars_[i], varvalues[i])
      i=i+1
    return DF
  # electors0 uses compressed postcodes electors10 uses the expanded postcodes to extract elevation by postcode lookup

def extractfactors(data):

    def checkEname(name):
        pattern = r"(?P<Firstname>David|[A-Za-z'-]+)\s*(?P<Initials>(?:[A-Z](?:\s+[A-Z])*)*)\s*(?P<Surname>[A-Za-z'-]+)"
        return re.match(pattern, name)


    datamax = data.shape[0]
    name_order = None

    for col in data.columns:
        i = 0
    #make every column name in the source UpperCase
    #remove unnecessary surplus pre-fix words like ELECTOR, PROPERTY
    # normalise the column names
    # add in derived columns Lat, Long,

        DATA = data.rename(columns= {col: Ncol})
        if Ncol == "ElectorName":
            for name in data[Ncol].astype(str).values.tolist():
                match = checkEname(name)
                if match:
                    # Determine the first match's order for Firstname, Surname, and Initials
                    if name_order is None:
                        if "David" in name:  # If 'David' appears in the name, treat it as Firstname
                            name_order = ('Firstname', 'Surname', 'Initials')
                        else:
                            name_order = ('Firstname', 'Initials', 'Surname')

                    # Extract data based on the determined order
                    firstname = match.group(name_order[0])
                    surname = match.group(name_order[1])
                    initials = match.group(name_order[2]) if match.group(name_order[2]) else None

                    # Output the extracted fields
                    print(f"Firstname: {firstname}, Surname: {surname}, Initials: {initials}")
                    i = i+1
                    if i > 0.95*(datamax) :
                        return DATA

    return DATA

def checkForeName(data):
    pattern = r"^(?!\d+(\.\d+)?$)(?P<Surname>[A-Za-z-]+(?:'[A-Za-z]+)?)\s+(?P<Firstname>[A-Za-z-]+(?:'[A-Za-z]+)?)\s*(?P<Initials>(?:[A-Z](?:\s+[A-Z])*)*)$"
    datamax = data.shape[0]
    for col in data.columns:
        i = 0
        for row in data[col]:
            match = re.match(pattern, str(row))
            if match :
                i = i+1
                surname = match.group("Surname")
                firstname = match.group("Firstname")
                initials = match.group("Initials") if match.group("Initials") else None
                print("Surname: {0}, Firstname: {1}, Initials: {2}".format(surname,firstname,initials))
                if i > 0.95*(datamax) :
                    return col

    return None


def checkENOP(data):
    # Updated pattern to allow brackets in the PD prefix
    pattern = r"([A-Za-z0-9\(\)]+)-(\d+)(?:[./](\d+))?"

    datamax = data.shape[0]
    for col in data.columns:
        # Optimization: Only check string/object columns
        if data[col].dtype == 'object':
            matches = data[col].astype(str).str.match(pattern).sum()
            if matches > 0.95 * datamax:
                return col
    return None


def classify_column(series):
    """
    Classify a column based on regex pattern matching.
    Supports ENOP, ENOT, ENOS, ENO, PD, and Suffix.
    """
    series = series.dropna().astype(str).str.strip()
    patterns = {
            # Allows brackets in the prefix: e.g., (WA)123-456/7 or PD(2)123-456.7
            'ENOP': r'^[A-Za-z\(\)\d]+-\d+[./]\d+$',

            # Allows brackets in the prefix: e.g., (WA)123-456
            'ENOT': r'^[A-Za-z\(\)\d]+-\d+$',

            'ENOS': r'^\d+(?:[./]\d+)?$',
            'ENO':  r'^[1-9]\d*$',

            # Updated PD: Allows letters, numbers, and brackets anywhere
            # e.g., PD123, PD(A)1, (WA)12
            'PD':   r'^[A-Za-z0-9\(\)]+$',

            'Suffix': r'^[1-9]\d*$',
        }

    preferred_order = ['ENOP', 'ENOT', 'ENOS', 'ENO', 'PD', 'Suffix']
    best_label = 'Unknown'
    best_ratio = 0

    for label in preferred_order:
        pattern = patterns[label]
        match_ratio = series.str.match(pattern).mean()
        if match_ratio > best_ratio:
            best_ratio = match_ratio
            best_label = label

    return best_label if best_ratio >= 0.5 else 'Unknown'


def normalise_eno_column(df):
    df = df.copy()

    # 1. Map variations of PD upfront
    pd_rename_map = {'PDCode': 'PD', 'PDcode': 'PD', 'PD_Code': 'PD', 'pdcode': 'PD'}
    if 'PD' not in df.columns:
        df.rename(columns=lambda col: pd_rename_map.get(col, col), inplace=True)

    allowed_cols = {'X', 'PD', 'ENO', 'Suffix', 'ENOT', 'ENOP', 'ENOS'}
    candidate_cols = [col for col in df.columns if col in allowed_cols]

    classification_map = {}
    for col in candidate_cols:
        label = classify_column(df[col])
        if label != 'Unknown':
            classification_map[col] = label

    # Rename columns to recognized roles if not already named that way
    for col, label in classification_map.items():
        if label in {'PD', 'ENO', 'Suffix'} and label not in df.columns:
            df.rename(columns={col: label}, inplace=True)

    # --- THE FIX: Detect if Suffix is trapped inside the 'ENO' column ---
    # We check if there's any float-like dot '.' or slash '/' inside the 'ENO' values
    eno_has_suffix = False
    if 'ENO' in df.columns:
        # Check a sample of non-null string values to see if they contain . or /
        sample_eno = df['ENO'].dropna().astype(str)
        eno_has_suffix = sample_eno.str.contains(r'[\./-]', regex=True).any()

    # Run extraction if Suffix is missing, or if ENO contains combined data
    if 'ENO' not in df.columns or 'PD' not in df.columns or 'Suffix' not in df.columns or eno_has_suffix:
        eno_source_col = None
        source_label = None

        # Find explicit composite columns (ENOT, ENOP, ENOS)
        for col, label in classification_map.items():
            if label in {'ENOT', 'ENOP', 'ENOS'}:
                eno_source_col = col
                source_label = label
                break

        # Fallback: If no explicit composite is classified, but ENO has a nested suffix, target 'ENO'
        if not eno_source_col and eno_has_suffix:
            eno_source_col = 'ENO'
            source_label = 'ENOS'

        if eno_source_col:
            # Replace common dividers with dots to make extraction standard
            parse_series = df[eno_source_col].astype(str).str.strip().str.replace('/', '.', regex=False).str.replace('-', '.', regex=False)

            if source_label in {'ENOT', 'ENOP'}:
                # Extracts PD prefix, digit-based ENO, and trailing Suffix
                df['PD'] = parse_series.str.extract(r'^([A-Za-z0-9\(\)]+)\.')[0] # Changed hyphen matching to dot since we normalized - to .
                df['ENO'] = parse_series.str.extract(r'\.([1-9][0-9]*)')[0]
                df['Suffix'] = parse_series.str.extract(r'\.(\d+)$')[0]

            elif source_label == 'ENOS':
                # Splits '123.4' -> 'ENO': '123', 'Suffix': '4'
                df['ENO'] = parse_series.str.extract(r'^(\d+)')[0]
                df['Suffix'] = parse_series.str.extract(r'\.(\d+)$')[0]

    # 3. Clean up the extracted/existing Suffix column (guaranteeing it exists)
    if 'Suffix' not in df.columns:
        df['Suffix'] = 0
    else:
        df['Suffix'] = pd.to_numeric(df['Suffix'], errors='coerce').fillna(0).astype(int)

    # Derive ENOT/ENOP using sanitized string logic
    df['ENOT'] = None
    valid_enot_mask = df['PD'].notna() & df['ENO'].notna()
    if valid_enot_mask.any():
        df.loc[valid_enot_mask, 'ENOT'] = (
            df.loc[valid_enot_mask, 'PD'].astype(str) +
            '-' +
            df.loc[valid_enot_mask, 'ENO'].astype(float).astype(int).astype(str)
        )

    df['ENOP'] = df['ENOT']
    if valid_enot_mask.any():
        df.loc[valid_enot_mask, 'ENOP'] = (
            df.loc[valid_enot_mask, 'ENOT'] +
            '.' +
            df.loc[valid_enot_mask, 'Suffix'].astype(int).astype(str)
        )

    return df


def contactDetails(df):
    # Allowed statuses
    VALID_STATUSES = {"member", "volunteer", "houseboarder", "captain"}

    # Sample DataFrame
    # df = pd.read_csv("your_file.csv")

    def validate_email(email):
        if pd.isna(email):
            return None
        email = email.strip().lower()
        pattern = r'^[\w\.-]+@[\w\.-]+\.\w+$'
        return email if re.match(pattern, email) else None

    def normalize_uk_mobile(mobile):
        if pd.isna(mobile):
            return None
        mobile = re.sub(r'\D', '', str(mobile))  # Remove non-digit chars
        if mobile.startswith("00447"):
            return "+44" + mobile[4:]
        elif mobile.startswith("447"):
            return "+44" + mobile[2:]
        elif mobile.startswith("07") and len(mobile) == 11:
            return "+44" + mobile[1:]
        elif mobile.startswith("+447") and len(mobile) == 13:
            return mobile
        else:
            return None

    def clean_status(status):
        if pd.isna(status):
            return None
        status_clean = str(status).strip().lower()
        return status_clean if status_clean in VALID_STATUSES else None

    # Apply to DataFrame
    df['Email'] = df['Email'].apply(validate_email)
    df['Mobile'] = df['Mobile'].apply(normalize_uk_mobile)
    df['Status'] = df['Status'].apply(clean_status)

    # Optional: Filter out invalid entries
    df_valid = df.dropna(subset=['email_clean', 'mobile_clean', 'status_clean'])
    return df_valid



def add_row_number(df, column_name='RNO'):

    # Only add if RNO doesn't already exist
    if column_name not in df.columns:
        df[column_name] = range(1, len(df) + 1)

    # Reorder so RNO is the first column
    cols = [column_name] + [col for col in df.columns if col != column_name]
    return df





def split_after_4alpha_and_comma(addr):
    if not isinstance(addr, str):
        return addr, None
    match = re.search(r'([A-Za-z]{4}),', addr)
    if match:
        split_index = match.end()
        part1 = addr[:split_index - 1].strip()
        part2 = addr[split_index:].strip()
        return part1, part2
    return addr, None

def safe_group(match):
    return match.group().rstrip() if match else None


import json
import logging
import math
import re
import statistics

import numpy as np
import pandas as pd
import requests

import state
from state import update_progress

logger = logging.getLogger(__name__)

_ADDRESS_NUM_RE = re.compile(
    r"""
    \b
    (
        (?:Flat|Room|Apartment|House)\s*\d+[A-Za-z]{0,2}\s*,\s*\d+[A-Za-z]{0,2}
        |
        (?:Flat|Room|Apartment|House)?\s*
        \d+[A-Za-z]{0,2}
        (?:\s*[-/]\s*\d+[A-Za-z]{0,2})?
    )
    \b
    """,
    flags=re.IGNORECASE | re.VERBOSE,
)

_FOUR_ALPHA_COMMA_RE = re.compile(r"([A-Za-z]{4}),")

_OUTPUT_COLUMNS = [
    "AddressPrefix",
    "StreetName",
    "AddressNumber",
    "Address_1",
    "Address_2",
    "Address_3",
    "Address_4",
    "Address_5",
    "Address_6",
]


def _split_after_4alpha_and_comma(addr):
    """Splits a string immediately after '4 letters + comma', returning (part1, part2)."""
    if not isinstance(addr, str):
        return addr, None

    match = _FOUR_ALPHA_COMMA_RE.search(addr)
    if not match:
        return addr, None

    split_index = match.end()
    part1 = addr[: split_index - 1].strip()
    part2 = addr[split_index:].strip()
    return part1, part2


def _shift_lines_down_from_2(df, index, row, new_addr2):
    """Shifts Address2..Address5 down into Address3..Address6 and inserts new_addr2 at Address2."""
    df.at[index, "Address6"] = df.at[index, "Address5"]
    df.at[index, "Address5"] = df.at[index, "Address4"]
    df.at[index, "Address4"] = df.at[index, "Address3"]
    df.at[index, "Address3"] = row["Address2"]
    df.at[index, "Address2"] = new_addr2


def _set_mapped_lines(df, index, row, lines):
    """Writes up to six source line values into Address_1..Address_6."""
    for slot, col_name in enumerate(lines, start=1):
        if col_name is None:
            df.loc[index, f"Address_{slot}"] = None
        elif col_name == "Address6":
            df.loc[index, f"Address_{slot}"] = row.get("Address6", None)
        else:
            df.loc[index, f"Address_{slot}"] = row[col_name]


def _is_empty_norm(val):
    return val is None or val == ""


def _parse_address_row(df, index, elector):
    """Extracts prefix, street, address number, and shifted Address_1..Address_6 for one row."""
    addr1_str = str(elector["Address1"])
    addr2_str = str(elector["Address2"])
    postcode_str = str(elector["Postcode"])

    addno1 = _ADDRESS_NUM_RE.search(addr1_str)
    addno2 = _ADDRESS_NUM_RE.search(addr2_str)
    num1 = safe_group(addno1)
    num2 = safe_group(addno2)

    street = None
    prefix = state.normalname(elector["Address1"])
    addno = ""

    if addno1 is None:
        addr = addr2_str
        if addno2 is None:
            addno = ""
            street = state.normalname(elector.Address2)
            df.loc[index, "StreetName"] = street
            _set_mapped_lines(df, index, elector, ["Address3", "Address4", "Address5", "Address6"])
            prefix = state.normalname(elector["Address1"])
        else:
            addno_len = len(addno2.group())
            addno = str(addno2.group())
            addno_idx = addr.index(addno)
            addr = addr2_str.lstrip()
            street = state.normalname(addr[addno_len + addno_idx :])
            _set_mapped_lines(df, index, elector, ["Address2", "Address3", "Address4", "Address5"])
            prefix = state.normalname(elector["Address1"])

            if _is_empty_norm(street):
                street = str(elector.Address3).lstrip()
                _set_mapped_lines(df, index, elector, ["Address3", "Address4", "Address5", "Address6"])
    else:
        if addno2 is None:
            match_text1 = addno1.group()
            start_index1 = addno1.end()
            street = state.normalname(addr1_str[start_index1:])
            _set_mapped_lines(df, index, elector, ["Address1", "Address2", "Address3", "Address4"])
            prefix = ""
            addno = match_text1

            if _is_empty_norm(street):
                street = state.normalname(elector.Address2)
                _set_mapped_lines(
                    df, index, elector, ["Address2", "Address3", "Address4", "Address5", "Address6"]
                )
        else:
            compact_addr2 = re.sub(r"\s+", "", addr2_str)
            compact_postcode = re.sub(r"\s+", "", postcode_str)

            if compact_addr2 == compact_postcode:
                addno = num1
                addno_len = len(num1)
                addno_idx = addr1_str.index(addno)
                prefix = state.normalname(addr1_str[addno_idx + addno_len :])
                _set_mapped_lines(df, index, elector, ["Address1", "Address2", "Address3", "Address4"])
            else:
                start_index1 = addno1.end()
                prefix = state.normalname(addr1_str[start_index1:])
                start_index2 = addno2.end()
                street = state.normalname(addr2_str[start_index2:])

                if _is_empty_norm(street):
                    street = state.normalname(elector["Address3"])
                    _set_mapped_lines(df, index, elector, ["Address4", "Address5", "Address6"])
                else:
                    _set_mapped_lines(df, index, elector, ["Address3", "Address4", "Address5", "Address6"])

            if num1 and num2:
                addno = f"{num1}/{num2}"
            elif num1:
                addno = num1
            elif num2:
                addno = num2
            else:
                addno = ""

    prefix = state.normalname(prefix)
    df.loc[index, "StreetName"] = street
    df.loc[index, "AddressNumber"] = addno

    current_prefix = df.loc[index, "AddressPrefix"]
    if pd.isna(current_prefix) or str(current_prefix).strip() in ("", "nan"):
        df.loc[index, "AddressPrefix"] = prefix


def _update_running_means(running_vals, lat, lon):
    running_vals["Mean_Lat"] = statistics.mean([running_vals["Mean_Lat"], lat])
    running_vals["Mean_Long"] = statistics.mean([running_vals["Mean_Long"], lon])


def _resolve_lat_long(df, index, elector, running_vals):
    """Populates Lat/Long for a row, querying GetTheData only when Lat is missing."""
    lat_val = elector["Lat"]
    if not (isinstance(lat_val, float) and math.isnan(lat_val)):
        _update_running_means(running_vals, elector.Lat, elector.Long)
        return

    postcode_str = str(elector.Postcode)
    if postcode_str == "?":
        df.loc[index, "Lat"] = running_vals["Last_Lat"]
        df.loc[index, "Long"] = running_vals["Last_Long"]
        return

    try:
        url = "http://api.getthedata.com/postcode/" + postcode_str.replace(" ", "+")
        response = requests.get(url)
        logger.debug("Retrieved postcode latlong %s (status=%s)", url, response.status_code)

        if response.status_code == 200:
            payload = json.loads(response.content)
            if payload.get("match") is True and "data" in payload:
                lat = float(payload["data"]["latitude"])
                lon = float(payload["data"]["longitude"])
                df.loc[index, "Lat"] = lat
                df.loc[index, "Long"] = lon
                running_vals["Last_Lat"] = lat
                running_vals["Last_Long"] = lon
                return

        logger.warning("Postcode lookup fallback for %s (status=%s)", postcode_str, response.status_code)
        df.loc[index, "Lat"] = running_vals["Last_Lat"]
        df.loc[index, "Long"] = running_vals["Last_Long"]
        _update_running_means(running_vals, df.loc[index, "Lat"], df.loc[index, "Long"])
    except Exception as exc:
        logger.error("Error resolving lat/long for index %s, postcode %s: %s", index, postcode_str, exc)
        df.loc[index, "Lat"] = running_vals["Last_Lat"]
        df.loc[index, "Long"] = running_vals["Last_Long"]


def NormaliseAddress(RunningVals2, Lookups, ImportFilename, df, progress):
    # Convert postcodes to 8-character compressed format used in postcode files
    df = DFpostcodetoDF(df)

    for col in ("Address2", "Address3", "Address4", "Address5", "Address6"):
        if col not in df.columns:
            df[col] = ""

    # Clean postcodes and drop rows missing a postcode
    df["Postcode"] = (
        df["Postcode"]
        .astype(str)
        .str.strip()
        .replace(["", "nan", "NaN", "None"], np.nan)
    )
    df = df.dropna(subset=["Postcode"])

    electors = df.merge(Lookups["LatLong"], how="left", on="Postcode")
    electors.to_csv(f"{ImportFilename}-latlongs.csv")
    electors = electors.merge(Lookups["Elevation"], how="left", on="Postcode")

    electors["Lat"] = electors["Lat"].astype(float)
    electors["Long"] = electors["Long"].astype(float)

    for col in _OUTPUT_COLUMNS:
        if col not in electors.columns:
            electors[col] = np.nan

    for index, row in electors.iterrows():
        new_addr1, new_addr2 = _split_after_4alpha_and_comma(row["Address1"])
        electors.at[index, "Address1"] = new_addr1
        if new_addr2:
            _shift_lines_down_from_2(electors, index, row, new_addr2)

    RunningVals2.setdefault("Last_Lat", 51.240299)
    RunningVals2.setdefault("Last_Long", -0.562301)
    RunningVals2.setdefault("Mean_Lat", 51.240299)
    RunningVals2.setdefault("Mean_Long", 51.240299)

    total_rows = len(electors)
    stage_name = "address_norm"
    update_progress(progress, stage_name, 0.0, f"Normalising addresses in {ImportFilename}")

    for row_idx, (index, elector) in enumerate(electors.iterrows()):
        update_progress(
            progress,
            stage_name,
            (row_idx + 1) / total_rows,
            f"Normalising addresses ({row_idx + 1}/{total_rows})",
        )

        _parse_address_row(electors, index, elector)

        elev = elector["Elevation"]
        if elev is None or (isinstance(elev, float) and math.isnan(elev)):
            electors.loc[index, "Elevation"] = 0.0
        else:
            electors.loc[index, "Elevation"] = float(elev)

        _resolve_lat_long(electors, index, elector, RunningVals2)

    update_progress(progress, stage_name, 1.0, "Address normalisation complete")
    return electors


def normz(progress, RunningVals1, Lookups, stream, ImportFilename, dfx, autofix, purpose):
    import os
    import pandas as pd
    from state import update_progress

    print(f"____________inside normz_________ {ImportFilename}")
    os.chdir(config.workdirectories['workdir'])

    # ---------------------------------------------
    # Setup
    DQstats = pd.DataFrame(columns=['Election','File','Field','P0', 'P1', 'P2', 'P3'])
    electors100 = dfx.copy()

    print(f"ELECTORS100 COLUMNS1: {electors100.columns}")

    if 'Tags' not in electors100.columns:
        electors100['Tags'] = ""
    electors100['Tags'] = electors100['Tags'].fillna("").astype(str)

    # =========================================================
    # STAGE 1: normz (weight allocated: 0.0 -> 1.0)
    # =========================================================

    update_progress(progress, "normz", 0.0, f"Checking raw fields in {ImportFilename}")

    # --- 1. Raw field check loop (0.00 -> 0.33) ---
    incols = list(electors100.columns)
    Outcols = list(pd.read_excel(GENESYS_FILE).columns)
    matched_cols = list(set(Outcols) & set(incols))
    total_matched = len(matched_cols)

    for idx, y in enumerate(matched_cols):
        DQstats.loc[Outcols.index(y), 'P0'] = 1

        # Calculate sub-fraction within range [0.0, 0.33]
        loop_fraction = 0.33 * ((idx + 1) / max(total_matched, 1))
        update_progress(
            progress,
            "normz",
            round(loop_fraction, 2),
            f"Checking raw fields ({idx + 1}/{total_matched})"
        )

    update_progress(progress, "normz", 0.33, "Raw field check complete")

    if autofix == 0:
        update_progress(progress, "normz", 1.0, "Normz complete")
        return [electors100, DQstats]

    # --- 2. Column renaming loop (0.33 -> 0.66) ---
    INCOLS = [
        x.upper().replace("ELECTOR","").replace("PROPERTY","")
        .replace("REGISTERED","").replace("QUALIFYING","")
        .replace(" ","").replace("_","")
        for x in incols
    ]

    COLNORM = {
        "NUMBERSUFFIX": "Suffix", "SUFFIX": "Suffix",
        "FIRSTNAME":"Firstname", "FORENAME":"Firstname",
        "SURNAME":"Surname", "SECONDNAME":"Surname",
        "INITS":"Initials", "INITIALS":"Initials",
        "MIDDLENAME":"Initials",
        "POSTCODE":"Postcode",
        "NUMBERPREFIX":"PD", "PD":"PD","PDCODE":"PD",
        "NUMBER":"X",
        "SHORTNUMBER":"ENOS",
        "ROLLNO":"ENO", "ENO":"ENO",
        "ADDRESS1":"Address1","ADDRESS2":"Address2",
        "ADDRESS3":"Address3","ADDRESS4":"Address4",
        "ADDRESS5":"Address5","ADDRESS6":"Address6",
        "MARKERS":"Markers","DOB":"DOB",
        "TITLE":"Title","ADDRESSNUMBER":"AddressNumber",
        "AVDescription":"AV",
        "AV":"AV","ELEVATION":"Elevation",
        "ADDRESSPREFIX":"AddressPrefix",
        "LAT":"Lat","LONG":"Long",
        "RNO":"RNO","ENOP":"ENOP","ENOT":"ENOT",
        "FULLNAME":"ElectorName",
        "ELECTORNAME":"ElectorName",
        "NAME":"ElectorName",
        "STREETNAME":"StreetName",
        "AREA":"Area",
        "VI":"VI",
        "VR":"VR",
        "Tags":"Tags",
        "Notes":"Notes"
    }

    Incolstuple = [
        (incols[INCOLS.index(x)], COLNORM[x])
        for x in set(INCOLS) & set(COLNORM.keys())
    ]
    total_renames = len(Incolstuple)

    for idx, (a, b) in enumerate(Incolstuple):
        electors100.rename(columns={a: b}, inplace=True)

        # Calculate sub-fraction within range [0.33, 0.66]
        loop_fraction = 0.33 + (0.33 * ((idx + 1) / max(total_renames, 1)))
        update_progress(
            progress,
            "normz",
            round(loop_fraction, 2),
            f"Renaming column {idx + 1} of {total_renames} ({b})"
        )

    update_progress(progress, "normz", 0.66, "Renaming columns complete")

    if autofix == 1:
        update_progress(progress, "normz", 1.0, "Normz complete")
        return [electors100, DQstats]

    # --- 3. ENO + Name normalisation (0.66 -> 1.00) ---
    print(f"ELECTORS100 COLUMNS2: {electors100.columns}")
    update_progress(progress, "normz", 0.75, "Normalising ENO values...")
    electors100 = normalise_eno_column(electors100)

    update_progress(progress, "normz", 0.90, "Normalising elector names...")
    electors100 = NormaliseName(electors100)
    electors100.reset_index(drop=True, inplace=True)

    update_progress(progress, "normz", 1.0, "Name & ENO normalisation complete")

    if autofix == 2:
        return [electors100, DQstats]

    # =========================================================
    # STAGE 2: address_norm (weight allocated: 0.0 -> 1.0)
    # =========================================================

    update_progress(progress, "address_norm", 0.0, "Starting address normalisation")

    if purpose in ['delta', 'main', 'pledge']:
        print(f"ELECTORS100 COLUMNS3: {electors100.columns}")

        # Let NormaliseAddress handle its internal loop updates
        electors2 = NormaliseAddress(
            RunningVals1,
            Lookups,
            ImportFilename,
            electors100,
            progress
        )
        print(f"ELECTORS2 COLUMNS4: {electors100.columns}")

    elif purpose == 'avi':
        electors2 = pd.DataFrame(electors100, columns=[
            'Election','Purpose','RNO','Tags','PD','Firstname',
            'Surname','ElectorName','ENOP','ENOT','Suffix','ENO','AV','Ward','Division'
        ])

    update_progress(progress, "address_norm", 1.0, "Address normalisation complete")

    # ---------------------------------------------
    # Finalize
    electors2['Tags'] = electors2['Tags'].fillna("").astype(str)

    return [electors2, DQstats]

if __name__ == '__main__':
    # This doesn't run on import
    # It only runs when the module is run directly
    normz()
