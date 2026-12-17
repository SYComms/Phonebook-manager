"""
Talks to a Grandstream UCM / GCC phone system to manage its LDAP phonebooks.

The action names below were taken from the UCM's own web interface
(LDAP Server > LDAP Phonebook) and tested on the SY Comms GCC6010:
    listPhonebookDn, addPhonebook + phonebookAdd, listLDAPContacts,
    addContact, deleteContact, phonebookUpdate, applyChanges

Two ways of logging in are supported:
    "api" - Grandstream's official HTTPS API (Integrations > API Configuration),
            JSON body {"request": {...}}. Recommended: use a dedicated API user.
    "cgi" - the same endpoint the web pages use, form-encoded.
Both use challenge -> login(token = md5(challenge + password)) -> cookie.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

VERSION = "6.6 (customer phone keys, off by default)"
BASE_DN = "dc=pbx,dc=com"
PROTECTED_DNS = {f"ou=pbx,{BASE_DN}"}  # the built-in extensions phonebook – never touch

# Contact fields used by the UCM (order = column order in the app)
FIELDS = [
    "accountnumber", "calleridname", "firstname", "lastname", "department",
    "mobilenumber", "homenumber", "email", "fax", "position",
]


class UCMError(Exception):
    def __init__(self, message: str, status=None):
        super().__init__(message)
        self.status = status


STATUS_HINTS = {
    -6: "Session expired",
    -7: "Connection/session problem",
    -8: "Request timed out",
    -15: "Invalid value sent to the PBX",
    -25: "Item already exists",
    -37: "Wrong username or password",
    -121: "Wrong username or password",
    -43: "Not permitted for this user (check API user permissions)",
    -45: "Too many login attempts – IP may be blacklisted on the PBX",
    -47: "No permission for this action – API users can't manage phone books; use mode = \"cgi\" with a web login",
    -68: "Login restricted (check permitted IPs on the API user)",
}


def dn_for(prefix: str) -> str:
    return f"ou={prefix},{BASE_DN}"


@dataclass
class Endpoint:
    mode: str  # "api" or "cgi"
    url: str


def candidate_endpoints(base_url: str) -> list[Endpoint]:
    p = urlparse(base_url if "://" in base_url else "https://" + base_url)
    root = f"{p.scheme}://{p.netloc}"
    host = p.hostname
    # GCC boxes: /ucm/cgi · stand-alone UCMs (often on port 8089): /cgi
    return [Endpoint("cgi", f"{root}/ucm/cgi"), Endpoint("cgi", f"{root}/cgi")]


class UCMClient:
    def __init__(self, base_url: str, username: str, password: str,
                 endpoint: str | None = None, mode: str | None = None,
                 verify_tls: bool = False, timeout: int = 20):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.verify = verify_tls
        self.timeout = timeout
        self.http = requests.Session()
        self.cookie: str | None = None
        self.endpoint: Endpoint | None = Endpoint(mode or "api", endpoint) if endpoint else None
        self.lock = threading.RLock()
        self.last_probe: list[str] = []
        self.auth: dict = {}
        self.bad_login = ""
        self.bad_login_at = 0.0
        self.last_http = None

    # ------------------------------------------------------------ transport
    def _send(self, ep: Endpoint, payload: dict) -> dict:
        payload = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in payload.items()}
        if ep.mode == "api":
            r = self.http.post(ep.url, json={"request": payload}, verify=self.verify, timeout=self.timeout)
        else:
            headers = {}
            # Only hand-set a cookie header if the PBX didn't give us real HTTP cookies
            if payload.get("cookie") and not len(self.http.cookies):
                headers["Cookie"] = f"session-identify={payload['cookie']}"
            r = self.http.post(ep.url, data=payload, headers=headers, verify=self.verify, timeout=self.timeout)
        r.raise_for_status()
        self.last_http = r
        try:
            return r.json()
        except ValueError:
            raise UCMError(f"PBX returned non-JSON from {ep.url} (HTTP {r.status_code})")

    SESSION_KEYS = ("cookie", "session_name", "session", "sid", "session_id")

    def _login_on(self, ep: Endpoint) -> dict:
        """Returns the extra parameters every later request needs (e.g. {"cookie": ...})."""
        self.http.cookies.clear()
        ch = self._send(ep, {"action": "challenge", "user": self.username, "version": "1.0"})
        if ch.get("status") != 0:
            raise UCMError(f"challenge failed: {self._explain(ch.get('status'))}", ch.get("status"))
        challenge = (ch.get("response") or {}).get("challenge")
        if not challenge:
            raise UCMError("challenge returned no challenge string")
        token = hashlib.md5((challenge + self.password).encode()).hexdigest()
        lg = self._send(ep, {"action": "login", "user": self.username, "token": token})
        if lg.get("status") != 0:
            left = (lg.get("response") or {}).get("remain_num") if isinstance(lg.get("response"), dict) else None
            raise UCMError(f"login failed: {self._explain(lg.get('status'))}"
                           + (f" – {left} attempt(s) left before the PBX locks this login" if left not in (None, "") else ""),
                           lg.get("status"))
        resp = lg.get("response") or {}
        if isinstance(resp, dict) and resp.get("need_mfa") == "yes":
            raise UCMError("login needs two-factor (MFA) for this user – use a user without MFA")
        auth = {k: str(resp[k]) for k in self.SESSION_KEYS if isinstance(resp, dict) and resp.get(k)}
        for k in self.SESSION_KEYS:  # sometimes it sits at the top level
            if lg.get(k) and k not in auth:
                auth[k] = str(lg[k])
        if not auth and not len(self.http.cookies):
            keys = ", ".join(resp.keys()) if isinstance(resp, dict) else type(resp).__name__
            raise UCMError(f"logged in but no session found. Reply fields: [{keys}] · "
                           f"top-level: [{', '.join(lg.keys())}] · "
                           f"Set-Cookie names: [{', '.join(self.last_http.cookies.keys())}]")
        return auth

    BAD_LOGIN = (-37, -121, -45, -68)

    def login(self, force: bool = False) -> Endpoint:
        with self.lock:
            # After a wrong password, don't keep retrying on every page load (that can lock the PBX login)
            if not force and self.bad_login and time.time() - self.bad_login_at < 900:
                raise UCMError(f"Paused after a failed login – check the password, then press Test connection. ({self.bad_login})")
            tries = [self.endpoint] if self.endpoint else candidate_endpoints(self.base_url)
            self.last_probe = []
            last_err = None
            for ep in tries:
                try:
                    auth = self._login_on(ep)
                    # Logging in isn't enough: the official API user can't manage phonebooks (status -47),
                    # so prove we can list them before settling on this endpoint.
                    probe = self._send(ep, {"action": "listPhonebookDn", "options": "dn", **auth})
                    if probe.get("status") != 0:
                        raise UCMError(f"logged in (session via {', '.join(auth) or 'http cookie'}), but "
                                       f"listPhonebookDn gave {self._explain(probe.get('status'))}", probe.get("status"))
                    self.auth, self.endpoint, self.bad_login = auth, ep, ""
                    self.cookie = "ok"
                    self.last_probe.append(f"✔ {ep.mode.upper()} {ep.url} (session via {', '.join(auth) or 'http cookie'})")
                    return ep
                except (requests.RequestException, UCMError) as e:
                    last_err = e
                    if isinstance(e, UCMError) and e.status in self.BAD_LOGIN:
                        self.bad_login, self.bad_login_at = str(e), time.time()
                        self.last_probe.append(f"✘ {ep.mode.upper()} {ep.url} – {str(e)[:300]}")
                        raise UCMError(f"Could not log in to the PBX: {e}", e.status)
                    self.last_probe.append(f"✘ {ep.mode.upper()} {ep.url} – {str(e)[:300]}")
            raise UCMError(f"Could not log in to the PBX. Last error: {last_err}")

    def call(self, action: str, **params) -> dict:
        with self.lock:
            for attempt in (1, 2):
                if not self.cookie or not self.endpoint:
                    self.login()
                payload = {"action": action, **params, **self.auth}
                res = self._send(self.endpoint, payload)
                status = res.get("status")
                if status in (-6, -7) and attempt == 1:  # session expired -> re-login once
                    self.cookie = None
                    continue
                if status != 0:
                    raise UCMError(f"{action}: {self._explain(status)}", status)
                return res.get("response") or {}
        raise UCMError(f"{action}: session could not be re-established")

    @staticmethod
    def _explain(status) -> str:
        return f"status {status}" + (f" ({STATUS_HINTS[status]})" if status in STATUS_HINTS else "")

    # ------------------------------------------------------------ phonebooks
    def list_phonebooks(self) -> list[dict]:
        out, page = [], 1
        while True:
            r = self.call("listPhonebookDn", item_num="100", sidx="id", sord="asc", page=str(page))
            rows = r.get("ldap_phonebooks") or []
            if isinstance(rows, dict):
                rows = [rows]
            out.extend(rows)
            if page >= int(r.get("total_page") or 1):
                return out
            page += 1

    def phonebook_dns(self) -> list[str]:
        return [str(r.get("dn")) for r in self.list_phonebooks() if isinstance(r, dict) and r.get("dn")]

    def phonebook_counts(self) -> dict[str, int]:
        """{dn: contact count} – rows look like {id, dn, prefix, count, isSpecial}."""
        return {str(r.get("dn")): int(r.get("count") or 0)
                for r in self.list_phonebooks() if isinstance(r, dict) and r.get("dn")}

    def ensure_phonebook(self, prefix: str) -> bool:
        """Create ou=<prefix> if missing. Returns True if it was created."""
        dn = dn_for(prefix)
        if dn.lower() in {d.lower() for d in self.phonebook_dns()}:
            return False
        self.call("addPhonebook", dn_id="", phonebook_prefix=prefix, ldap_phonebooks=dn)
        try:
            self.call("phonebookAdd", phonebook_add=dn)
        except UCMError:
            pass  # the web page fires this too; failures are non-fatal
        return True

    # ------------------------------------------------------------ contacts
    def list_contacts(self, dn: str) -> list[dict]:
        out, page = [], 1
        while True:
            r = self.call("listLDAPContacts", phonebook_dn=dn, page=str(page),
                          item_num="200", sord="asc", sidx="accountnumber")
            rows = r.get("phonebook_dn") or []
            out.extend({f: str(row.get(f) or "") for f in FIELDS} for row in rows)
            if page >= int(r.get("total_page") or 1):
                return out
            page += 1

    def add_contact(self, dn: str, contact: dict):
        self._guard(dn)
        self.call("addContact", phonebook_dn=dn, **{f: contact.get(f, "") or "" for f in FIELDS})

    def delete_contact(self, dn: str, accountnumber: str):
        self._guard(dn)
        self.call("deleteContact", ldap_contacts={"phonebook_dn": dn, "accountnumber": accountnumber})

    def refresh_phonebook(self, dn: str):
        try:
            self.call("phonebookUpdate", phonebook_update=dn)
        except UCMError:
            pass

    def apply_changes(self):
        self.call("applyChanges")


    # ------------------------------------------------------------ Wave: departments & external contacts
    # Taken from the PBX's Contacts pages (GCC6010, Dec 2026):
    #   listDepartment, addDepartment, listExternalCloudUsers, updateUsersDepartment,
    #   listExternalContact, addExternalContact, updateExternalContact, deleteExternalContact
    def list_departments(self) -> list[dict]:
        rows = self.call("listDepartment").get("local_department_info") or []
        return [{"id": int(r.get("department_id") or 0), "name": str(r.get("name") or "").strip() or "Enterprise Root Directory",
                 "father_id": int(r.get("father_id") or 0), "policy_id": int(r.get("policy_id") or 0),
                 "users": int(r.get("users_cnt") or 0)} for r in rows]

    def add_department(self, name: str, policy_id: int = 3, father_id: int = 1) -> int:
        """policy 3 = 'Department & Sub-Department Contacts' (each customer only sees their own)."""
        name = name.strip()[:60]
        self.call("addDepartment", name=name, policy_id=str(policy_id), father_id=str(father_id), dept_auth="", type="0")
        for d in self.list_departments():
            if d["name"] == name and d["father_id"] == father_id:
                return d["id"]
        raise UCMError(f"Department '{name}' was created but couldn't be found afterwards")

    def list_extension_users(self) -> list[dict]:
        rows = self.call("listExternalCloudUsers").get("local_users") or []
        return [{"user_id": int(r.get("user_id") or 0), "extension": str(r.get("user_name") or ""),
                 "department_id": int(r.get("department_id") or 0),
                 "name": " ".join(x for x in (r.get("first_name"), r.get("last_name")) if x),
                 # 'sync to contacts' on the extension – off means Wave ignores its department and may show everyone
                 "in_contacts": str(r.get("enable_contact", 1)) not in ("0", "no", "false")} for r in rows]

    def wave_ldap_enabled(self):
        """'Display LDAP Contacts on Wave' (LDAP Server → LDAP Phonebook → LDAP Settings). True/False, None if unknown."""
        try:
            v = str(self.call("getLdapSetting").get("wave_ldap", "")).lower()
        except Exception:
            return None
        return {"yes": True, "no": False}.get(v)

    def turn_off_wave_ldap(self) -> bool:
        """Best effort: untick 'Display LDAP Contacts on Wave'. Verified by reading it back; False = do it by hand."""
        for action in ("updateLdapSetting", "setLdapSetting"):
            try:
                self.call(action, wave_ldap="no")
            except Exception:
                continue
            if self.wave_ldap_enabled() is False:
                return True
        return self.wave_ldap_enabled() is False

    def user_contact_settings(self, extension: str) -> dict:
        """Per-extension Contact Privileges: policy_id 0 = 'Same as Department Contact Privileges', else an override."""
        r = self.call("getUser", user_name=str(extension)).get("user_name") or {}
        return {"policy_id": int(r.get("policy_id") or 0),
                "in_contacts": str(r.get("enable_contact", 1)) not in ("0", "no", "false")}

    def move_users_to_department(self, user_ids: list[int], dept_id: int):
        if user_ids:
            self.call("updateUsersDepartment", user_id=",".join(str(u) for u in user_ids),
                      department_id=str(dept_id), department_type="0")

    def list_external(self, dept_id: int | None = None) -> list[dict]:
        out, page = [], 1
        while True:
            r = self.call("listExternalContact", page=str(page), item_num="200", sord="asc", sidx="phone_number")
            rows = r.get("external_contact_users") or []
            out.extend(rows)
            if page >= int(r.get("total_page") or 1) or not rows:
                break
            page += 1
        if dept_id is not None:
            out = [x for x in out if int(x.get("department_id") or 0) == int(dept_id)]
        return out

    @staticmethod
    def _ext_payload(dept_id, w: dict) -> dict:
        return {"phone_number": w.get("phone_number", ""), "first_name": w.get("first_name", ""), "last_name": w.get("last_name", ""),
                "email": w.get("email", ""), "family_number": w.get("family_number", ""), "fax": w.get("fax", ""),
                "comment": w.get("comment", ""), "policy_id": "0", "department_id": str(dept_id), "department_type": "0"}

    def add_external(self, dept_id: int, w: dict):
        self.call("addExternalContact", user_name=w.get("phone_number", ""), **self._ext_payload(dept_id, w))

    def update_external(self, user_id: int, dept_id: int, w: dict):
        self.call("updateExternalContact", user_id=str(user_id), **self._ext_payload(dept_id, w))

    def delete_external(self, user_ids: list[int]):
        for i in range(0, len(user_ids), 50):
            chunk = user_ids[i:i + 50]
            if chunk:
                self.call("deleteExternalContact", user_id=",".join(str(u) for u in chunk))

    @staticmethod
    def _guard(dn: str):
        if dn in PROTECTED_DNS or not dn.endswith("," + BASE_DN) or not dn.startswith("ou="):
            raise UCMError(f"Refusing to edit protected or invalid phonebook {dn}")


class MockUCM:
    """In-memory stand-in for demos and testing (set ucm.mock = true in Secrets)."""

    def __init__(self, *a, **k):
        self.books: dict[str, dict[str, dict]] = {f"ou=pbx,{BASE_DN}": {}}
        self.endpoint = Endpoint("mock", "memory://ucm")
        self.last_probe = ["✔ MOCK in-memory PBX (no real system connected)"]
        self.applied = 0
        self.lock = threading.RLock()
        self.depts = {1: {"id": 1, "name": "Enterprise Root Directory", "father_id": 0, "policy_id": 1, "users": 0}}
        self.ext_users = [{"user_id": 100 + i, "extension": str(2000 + i), "department_id": 1, "name": f"User {2000 + i}"} for i in range(6)]
        self.external: dict[int, dict] = {}
        self._next = 500

    def login(self, force=False):
        return self.endpoint

    def list_phonebooks(self):
        return [{"dn": dn, "prefix": dn.split(",")[0][3:], "count": len(c)} for dn, c in self.books.items()]

    def phonebook_dns(self):
        return list(self.books)

    def phonebook_counts(self):
        return {dn: len(c) for dn, c in self.books.items()}

    def ensure_phonebook(self, prefix):
        dn = dn_for(prefix)
        if dn.lower() in {d.lower() for d in self.books}:
            return False
        self.books[dn] = {}
        return True

    def list_contacts(self, dn):
        return [dict(c) for c in sorted(self.books.get(dn, {}).values(), key=lambda c: c["accountnumber"])]

    def add_contact(self, dn, contact):
        UCMClient._guard(dn)
        if contact["accountnumber"] in self.books.setdefault(dn, {}):
            raise UCMError("addContact: status -25 (Item already exists)", -25)
        self.books[dn][contact["accountnumber"]] = {f: contact.get(f, "") or "" for f in FIELDS}
        time.sleep(0.02)

    def delete_contact(self, dn, accountnumber):
        UCMClient._guard(dn)
        self.books.get(dn, {}).pop(accountnumber, None)

    def refresh_phonebook(self, dn):
        pass

    def apply_changes(self):
        self.applied += 1

    # Wave (mock)
    def list_departments(self):
        for d in self.depts.values():
            d["users"] = sum(1 for x in self.ext_users if x["department_id"] == d["id"])
        return [dict(d) for d in self.depts.values()]

    def add_department(self, name, policy_id=3, father_id=1):
        i = max(self.depts) + 1
        self.depts[i] = {"id": i, "name": name.strip(), "father_id": father_id, "policy_id": policy_id, "users": 0}
        return i

    def list_extension_users(self):
        return [dict(x) for x in self.ext_users]

    def user_contact_settings(self, extension):
        return {"policy_id": 0, "in_contacts": True}

    wave_ldap = False

    def wave_ldap_enabled(self):
        return self.wave_ldap

    def turn_off_wave_ldap(self):
        self.wave_ldap = False
        return True

    def move_users_to_department(self, user_ids, dept_id):
        for x in self.ext_users:
            if x["user_id"] in user_ids:
                x["department_id"] = dept_id

    def list_external(self, dept_id=None):
        rows = [dict(v) for v in self.external.values()]
        return [r for r in rows if dept_id is None or r["department_id"] == dept_id]

    def add_external(self, dept_id, w):
        self._next += 1
        self.external[self._next] = {**w, "user_id": self._next, "department_id": dept_id}

    def update_external(self, user_id, dept_id, w):
        self.external[user_id] = {**w, "user_id": user_id, "department_id": dept_id}

    def delete_external(self, user_ids):
        for i in user_ids:
            self.external.pop(i, None)
