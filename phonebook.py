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
                     "calleridname", "caller id name", "client", "client name", "customer", "customer name",
                     "contact person", "person", "who", "label", "description", "site", "site name"],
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


def _looks_like_numbers(values) -> float:
    vals = [str(v).strip() for v in values if str(v).strip() and str(v).strip().lower() != "nan"]
    if not vals:
        return 0.0
    return sum(1 for v in vals if len(re.sub(r"\D", "", v)) >= 6 and len(re.sub(r"[\d\s+()\-.]", "", v)) <= 2) / len(vals)


def _looks_like_emails(values) -> float:
    vals = [str(v).strip() for v in values if str(v).strip()]
    return sum(1 for v in vals if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v)) / len(vals) if vals else 0.0


def suggest_mapping(df: pd.DataFrame) -> tuple[dict, dict]:
    """Like map_columns, then guesses unmatched columns from their contents.
    Returns ({ucm_field: source_column}, {source_column: reason we guessed})."""
    mapping, unused = map_columns(df)
    guessed = {}
    for col in unused:
        vals = df[col].head(200).tolist()
        filled = [v for v in vals if str(v).strip()]
        if not filled:
            continue
        if _looks_like_emails(filled) > 0.6 and "email" not in mapping:
            mapping["email"], guessed[col] = col, "looks like email addresses"
        elif _looks_like_numbers(filled) > 0.6:
            for f in ("accountnumber", "mobilenumber", "homenumber"):
                if f not in mapping:
                    mapping[f], guessed[col] = col, "looks like phone numbers"
                    break
        elif "calleridname" not in mapping and not {"firstname", "lastname"} & set(mapping):
            mapping["calleridname"], guessed[col] = col, "looks like names"
        elif "department" not in mapping and _key(col) in ("organisation name", "firm", "account", "account name", "trading name"):
            mapping["department"], guessed[col] = col, "looks like company names"
    return mapping, guessed


def sanity_check(df: pd.DataFrame, mapping: dict) -> list[tuple[str, str]]:
    """Plain-English warnings about the file before it's checked. [(level, message)] level = error|warning|info."""
    out = []
    used = set(mapping.values())
    if "accountnumber" not in mapping and "mobilenumber" not in mapping and "homenumber" not in mapping:
        out.append(("error", "No column is set as a phone number – pick one below."))
    if "calleridname" not in mapping and not {"firstname", "lastname", "department"} & set(mapping):
        out.append(("warning", "No column is set as the name – your contacts would show as bare numbers on the phones."))
    for col in df.columns:
        if col in used:
            continue
        filled = [v for v in df[col].head(200).tolist() if str(v).strip()]
        if filled:
            out.append(("warning", f"Column “{col}” has data ({len(filled)} filled rows) but is being ignored – set it below if it's needed."))
    for f, col in mapping.items():
        filled = [v for v in df[col].head(200).tolist() if str(v).strip()]
        if not filled:
            continue
        if f in NUMBER_FIELDS and _looks_like_numbers(filled) < 0.5:
            out.append(("warning", f"“{col}” is set as {DISPLAY[f]} but most of it doesn't look like phone numbers."))
        if f in ("calleridname", "department", "firstname", "lastname") and _looks_like_numbers(filled) > 0.6:
            out.append(("warning", f"“{col}” is set as {DISPLAY[f]} but it looks like phone numbers."))
    num_col = mapping.get("accountnumber")
    if num_col:
        raw = [str(v).strip() for v in df[num_col] if str(v).strip()]
        fixed = sum(1 for v in raw if re.fullmatch(r"[1-9]\d{9}(\.0)?", re.sub(r"\s", "", v)))
        if fixed:
            out.append(("info", f"{fixed} number(s) had lost their leading 0 (Excel does this) – we'll put it back."))
    if any(_looks_like_numbers([c]) == 1.0 for c in df.columns):
        out.append(("warning", "Your first row looks like a contact, not column headings – add a heading row (e.g. Name, Number) "
                               "or the first contact will be lost."))
    name_col = mapping.get("calleridname")
    num_cols = [mapping[f] for f in ("accountnumber", "mobilenumber", "homenumber") if f in mapping]
    if name_col and num_cols:
        has_num = lambda r: any(str(r[c]).strip() for c in num_cols)
        blank = sum(1 for _, r in df.iterrows() if has_num(r) and not str(r[name_col]).strip())
        if blank:
            out.append(("info", f"{blank} row(s) have a number but no name – they'll be added as number only."))
        stuck = [str(r[name_col]).strip() for _, r in df.iterrows()
                 if not has_num(r) and re.search(r"\d[\d\s]{8,}\d", str(r[name_col]))]
        if stuck:
            out.append(("warning", f"{len(stuck)} row(s) have the phone number typed into the name and no number, so they'll be "
                                   "skipped – e.g. " + ", ".join(f"“{x}”" for x in stuck[:3]) + ". Fix them in your file first."))
    return out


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
        # A contact with a number but no name is allowed (existing PBX books contain these)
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


def to_grandstream_xml(contacts: list[dict], group: str = "") -> str:
    """Grandstream downloadable phone book (Phonebook XML Download). One <Contact> per entry, numbers on account 1."""
    from xml.sax.saxutils import escape as x
    out = ['<?xml version="1.0" encoding="UTF-8"?>', "<AddressBook>", "<version>1</version>"]
    if group:
        out += ["<pbgroup>", "<id>1</id>", f"<name>{x(group)}</name>", "</pbgroup>"]
    n = 0
    for c in sorted(contacts, key=lambda c: (c.get("calleridname") or c.get("accountnumber") or "").lower()):
        nums = [(t, clean_number(c.get(f) or "")) for t, f in (("Work", "accountnumber"), ("Mobile", "mobilenumber"), ("Home", "homenumber"))]
        nums = [(t, v) for t, v in nums if v]
        if not nums:
            continue
        n += 1
        name = (c.get("calleridname") or "").strip() or nums[0][1]
        out += ["<Contact>", f"<id>{n}</id>", f"<FirstName>{x(name)}</FirstName>", "<LastName></LastName>", "<Frequent>0</Frequent>"]
        for t, v in nums:
            out += [f'<Phone type="{t}">', f"<phonenumber>{x(v)}</phonenumber>", "<accountindex>0</accountindex>", "</Phone>"]
        out.append("<Primary>0</Primary>")
        if c.get("department"):
            out.append(f"<Company>{x(str(c['department']))}</Company>")
        if c.get("position"):
            out.append(f"<Job>{x(str(c['position']))}</Job>")
        if group:
            out.append("<Group>1</Group>")
        out.append("</Contact>")
    out.append("</AddressBook>")
    return "\n".join(out) + "\n"


def to_yealink_xml(contacts: list[dict]) -> str:
    """Yealink Remote Phone Book (YealinkIPPhoneDirectory): one DirectoryEntry per contact, up to 3 numbers."""
    from xml.sax.saxutils import escape as x
    out = ['<?xml version="1.0" encoding="UTF-8"?>', "<YealinkIPPhoneDirectory>"]
    for c in sorted(contacts, key=lambda c: (c.get("calleridname") or c.get("accountnumber") or "").lower()):
        nums = [clean_number(c.get(f) or "") for f in ("accountnumber", "mobilenumber", "homenumber")]
        nums = [n for n in nums if n]
        if not nums:
            continue
        name = (c.get("calleridname") or "").strip() or nums[0]
        out.append("<DirectoryEntry>")
        out.append(f"<Name>{x(name)}</Name>")
        for n in nums:
            out.append(f"<Telephone>{x(n)}</Telephone>")
        out.append("</DirectoryEntry>")
    out.append("</YealinkIPPhoneDirectory>")
    return "\n".join(out) + "\n"
