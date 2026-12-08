"""
Keeps a customer's Wave contacts (PBX "External Contacts" in their department) matching their LDAP phone book.

Wave shows External Contacts by department, so each customer's Wave users only see their own.
The LDAP phone book is the master: once a customer is linked, publishing mirrors it into their department.
When a customer is first linked, anything already in their department is merged INTO the phone book first,
so nothing is lost.
"""
from __future__ import annotations

import re

from phonebook import clean_number
from ucm import FIELDS


def to_wave(c: dict) -> dict:
    """Phone book contact -> External Contact fields."""
    notes = []
    if c.get("department"):
        notes.append(f"Company: {c['department']}")
    if c.get("position"):
        notes.append(c["position"])
    if c.get("mobilenumber") and c.get("homenumber"):
        notes.append(f"Mobile {c['mobilenumber']}")
    return {
        "phone_number": c.get("accountnumber", ""),
        "first_name": (c.get("calleridname") or " ".join(x for x in (c.get("firstname"), c.get("lastname")) if x)
                       or c.get("accountnumber", ""))[:64],
        "last_name": "",
        "email": c.get("email", ""),
        "family_number": c.get("homenumber") or c.get("mobilenumber") or "",
        "fax": c.get("fax", ""),
        "comment": " · ".join(notes)[:120],
    }


def from_wave(w: dict) -> dict:
    """External Contact -> phone book contact (used when merging an existing department in)."""
    c = {f: "" for f in FIELDS}
    c["accountnumber"] = clean_number(w.get("phone_number"))
    name = (w.get("fullname") or " ".join(x for x in (w.get("first_name"), w.get("last_name")) if x)).strip()
    c["calleridname"] = "" if name == c["accountnumber"] else name[:64]
    c["email"] = w.get("email") or ""
    c["homenumber"] = clean_number(w.get("family_number"))
    c["fax"] = clean_number(w.get("fax"))
    comment = (w.get("comment") or "").strip()
    m = re.match(r"(?i)^company:\s*([^·]+)", comment)
    c["department"] = (m.group(1).strip() if m else "")[:64]
    return c


def _same(a: dict, b: dict) -> bool:
    keys = ("phone_number", "first_name", "last_name", "email", "family_number", "fax", "comment")
    return all(str(a.get(k) or "").strip() == str(b.get(k) or "").strip() for k in keys)


def merge_preview(phonebook: list[dict], existing_wave: list[dict]) -> dict:
    """What linking would do. Wave contacts not in the phone book get ADDED to the phone book (never deleted)."""
    book = {c["accountnumber"] for c in phonebook}
    to_book, seen, dupes, bad = [], set(), [], []
    for w in existing_wave:
        c = from_wave(w)
        n = c["accountnumber"]
        if not n:
            bad.append(w)
            continue
        if n in book or n in seen:
            dupes.append(w) if n in seen else None
            continue
        seen.add(n)
        to_book.append(c)
    return {"to_book": to_book, "dupes": dupes, "bad": bad,
            "book_after": len(phonebook) + len(to_book), "wave_before": len(existing_wave)}


def plan_sync(phonebook: list[dict], existing_wave: list[dict]) -> dict:
    """Make the department match the phone book exactly."""
    want = {c["accountnumber"]: to_wave(c) for c in phonebook if c.get("accountnumber")}
    have: dict[str, dict] = {}
    remove = []
    for w in existing_wave:
        n = clean_number(w.get("phone_number"))
        if n in want and n not in have:
            have[n] = w
        else:
            remove.append(w)  # not in the phone book any more, or a duplicate of a number already kept
    add = [want[n] for n in want if n not in have]
    update = [(have[n], want[n]) for n in want if n in have and not _same(have[n], want[n])]
    return {"add": add, "update": update, "remove": remove, "same": len(have) - len(update)}


def sync(client, dept_id: int, phonebook: list[dict]) -> dict:
    plan = plan_sync(phonebook, client.list_external(dept_id))
    errors = []
    if plan["remove"]:
        try:
            client.delete_external([int(w["user_id"]) for w in plan["remove"] if w.get("user_id")])
        except Exception as e:
            errors.append(f"remove: {e}")
    for old, new in plan["update"]:
        try:
            client.update_external(int(old["user_id"]), dept_id, new)
        except Exception as e:
            errors.append(f"{new['first_name']} ({new['phone_number']}): {e}")
    for new in plan["add"]:
        try:
            client.add_external(dept_id, new)
        except Exception as e:
            errors.append(f"{new['first_name']} ({new['phone_number']}): {e}")
    return {"added": len(plan["add"]), "updated": len(plan["update"]), "removed": len(plan["remove"]),
            "same": plan["same"], "errors": errors}


def parse_extensions(text: str) -> set[str]:
    """'2000-2010, 2015' -> {'2000', ..., '2010', '2015'}"""
    out = set()
    for part in re.split(r"[,\s]+", text or ""):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)-(\d+)", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 0 <= b - a <= 2000:
                out.update(str(i) for i in range(a, b + 1))
        elif part.isdigit():
            out.add(part)
    return out


def dept_name_for(company: str) -> str:
    """Matches the naming already used on the PBX, e.g. 'Big Spuds Ltd' -> 'Big_Spuds'."""
    s = re.sub(r"\b(ltd|limited|llp|plc)\b\.?", "", company, flags=re.I)
    s = re.sub(r"[^A-Za-z0-9&]+", "_", s.strip()).strip("_")
    return s[:40] or "Customer"
