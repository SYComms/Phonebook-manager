"""CSV reading, number clean-up and change calculation for tenant phone books."""
from __future__ import annotations

import io
import re

import pandas as pd

from ucm import FIELDS

# Friendly column names shown to customers -> UCM field
DISPLAY = {
    "accountnumber": "Number",
    "calleridname": "Name",
    "firstname": "First name",
    "lastname": "Last name",
    "department": "Company",
    "mobilenumber": "Mobile",
    "homenumber": "Other number",
    "email": "Email",
    "fax": "Fax",
    "position": "Job title",
}
TEMPLATE_COLUMNS = ["Name", "Company", "Number", "Mobile", "Other number", "Email", "Job title"]

ALIASES = {
    "accountnumber": ["number", "phone", "phone number", "telephone", "telephone number", "tel", "office",
                      "office number", "main number", "landline", "account number", "accountnumber", "work", "work phone"],
    "calleridname": ["name", "full name", "contact", "contact name", "display name", "callerid name",
                     "calleridname", "caller id name"],
    "firstname": ["first name", "firstname", "forename", "given name"],
    "lastname": ["last name", "lastname", "surname", "family name"],
    "department": ["company", "company name", "organisation", "organization", "business", "department"],
    "mobilenumber": ["mobile", "mobile number", "mobilenumber", "cell", "mobile phone"],
    "homenumber": ["other", "other number", "home", "home number", "homenumber", "direct dial", "ddi", "alternative"],
    "email": ["email", "e-mail", "email address"],
    "fax": ["fax", "fax number"],
    "position": ["job title", "title", "position", "role"],
}
NUMBER_FIELDS = ("accountnumber", "mobilenumber", "homenumber", "fax")


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def template_csv() -> bytes:
    df = pd.DataFrame([
        ["Acme Plumbing", "Acme Plumbing Ltd", "01743 123456", "07700 900123", "", "office@acme.co.uk", ""],
        ["Jane Smith", "Smith & Co Accountants", "01952 654321", "", "01952 654300", "jane@smithco.co.uk", "Partner"],
    ], columns=TEMPLATE_COLUMNS)
    return df.to_csv(index=False).encode("utf-8-sig")


def clean_number(value) -> str:
    """UK-friendly: strips spaces/brackets/dashes, +44 / 0044 -> 0. Keeps short extensions."""
    s = str(value or "").strip()
    if not s or s.lower() == "nan":
        return ""
    if re.fullmatch(r"\d+\.0", s):  # Excel turned it into a float
        s = s[:-2]
    s = re.sub(r"\(0\)", "", s)
    plus = s.startswith("+")
    digits = re.sub(r"\D", "", s)
    if plus and digits.startswith("44"):
        digits = "0" + digits[2:]
    elif digits.startswith("0044"):
        digits = "0" + digits[4:]
    elif plus:
        digits = "00" + digits
    elif len(digits) == 10 and digits[0] in "123789" and not digits.startswith("0"):
        digits = "0" + digits  # Excel dropped the leading zero
    return digits


def read_upload(file) -> pd.DataFrame:
    raw = file.getvalue() if hasattr(file, "getvalue") else file
    name = getattr(file, "name", "").lower()
    if name.endswith((".xlsx", ".xls")):
        return pd.read_excel(io.BytesIO(raw), dtype=str).fillna("")
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return pd.read_csv(io.BytesIO(raw), dtype=str, encoding=enc, sep=None, engine="python").fillna("")
        except UnicodeDecodeError:
            continue
    raise ValueError("Could not read that file – please save it as CSV (UTF-8).")


def map_columns(df: pd.DataFrame) -> tuple[dict, list[str]]:
    """Returns ({ucm_field: source_column}, [unused source columns])."""
    mapping, used = {}, set()
    keyed = {_key(c): c for c in df.columns}
    for field in FIELDS:
        for alias in [_key(DISPLAY[field])] + [_key(a) for a in ALIASES[field]]:
            if alias in keyed and keyed[alias] not in used:
                mapping[field] = keyed[alias]
                used.add(keyed[alias])
                break
    unused = [c for c in df.columns if c not in used]
    return mapping, unused


def normalise(df: pd.DataFrame, mapping: dict) -> tuple[list[dict], list[dict]]:
    """Returns (good contacts, problems[{row, reason}])."""
    good, problems, seen = [], [], set()
    for i, row in df.iterrows():
        c = {f: str(row[mapping[f]]).strip() if f in mapping else "" for f in FIELDS}
        for f in NUMBER_FIELDS:
            c[f] = clean_number(c[f])
        if not c["accountnumber"]:  # fall back to mobile / other as the main number
            for alt in ("mobilenumber", "homenumber"):
                if c[alt]:
                    c["accountnumber"], c[alt] = c[alt], ""
                    break
        if not c["calleridname"]:
            c["calleridname"] = " ".join(x for x in (c["firstname"], c["lastname"]) if x) or c["department"]
        line = i + 2  # header is line 1
        if not any(c.values()):
            continue
        if not c["accountnumber"]:
            problems.append({"Line": line, "Name": c["calleridname"], "Problem": "No phone number"})
            continue
        if not 3 <= len(c["accountnumber"]) <= 20:
            problems.append({"Line": line, "Name": c["calleridname"], "Problem": f"Number looks wrong ({c['accountnumber']})"})
            continue
        if not c["calleridname"]:
            problems.append({"Line": line, "Name": "", "Problem": f"No name for {c['accountnumber']}"})
            continue
        if c["accountnumber"] in seen:
            problems.append({"Line": line, "Name": c["calleridname"], "Problem": f"Duplicate number {c['accountnumber']} – first one kept"})
            continue
        seen.add(c["accountnumber"])
        c["calleridname"] = c["calleridname"][:64]
        good.append(c)
    return good, problems


def diff(current: list[dict], incoming: list[dict], replace: bool) -> dict:
    cur = {c["accountnumber"]: c for c in current}
    new = {c["accountnumber"]: c for c in incoming}
    add = [new[k] for k in new if k not in cur]
    update = [new[k] for k in new if k in cur and any((new[k].get(f) or "") != (cur[k].get(f) or "") for f in FIELDS)]
    same = [new[k] for k in new if k in cur and new[k] not in update]
    remove = [cur[k] for k in cur if k not in new] if replace else []
    return {"add": add, "update": update, "remove": remove, "same": same}


def to_display(contacts: list[dict], cols=None) -> pd.DataFrame:
    cols = cols or ["calleridname", "department", "accountnumber", "mobilenumber", "homenumber", "email", "position"]
    return pd.DataFrame([{DISPLAY[f]: c.get(f, "") for f in cols} for c in contacts], columns=[DISPLAY[f] for f in cols])


def from_display(df: pd.DataFrame) -> list[dict]:
    rev = {v: k for k, v in DISPLAY.items()}
    mapping = {rev[c]: c for c in df.columns if c in rev}
    good, _ = normalise(df.fillna(""), mapping)
    return good


def export_csv(contacts: list[dict]) -> bytes:
    return to_display(contacts).to_csv(index=False).encode("utf-8-sig")
