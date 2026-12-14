"""
Where the app keeps phone systems, customers and staff logins, so nobody has to edit Streamlit Secrets.

GitHubStore  – a JSON file in a private GitHub repo (every save is a commit = full change history)
LocalStore   – a JSON file on disk (for testing / demo only: Streamlit Cloud forgets files on restart)

Passwords for the PBXs are encrypted with a key that only lives in Secrets ([store] key),
so the repo on its own is useless to anyone who gets hold of it.
"""
from __future__ import annotations

import base64
import copy
import json
import os
import threading
import time

import requests

try:
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:  # pragma: no cover
    Fernet = None
    InvalidToken = Exception

EMPTY = {"version": 1, "pbx": {}, "tenants": {}, "staff": {}}
ENCRYPTED_FIELDS = ("password", "bind_password")


class StoreError(Exception):
    pass


def new_key() -> str:
    if Fernet is None:
        raise StoreError("The 'cryptography' package is missing – add it to requirements.txt")
    return Fernet.generate_key().decode()


class _Crypto:
    def __init__(self, key: str | None):
        self.f = Fernet(key.encode()) if (key and Fernet) else None

    def enc(self, value: str) -> str:
        if not value:
            return ""
        if not self.f:
            raise StoreError("No encryption key set – add [store] key to Secrets first")
        return "enc:" + self.f.encrypt(value.encode()).decode()

    def dec(self, value: str) -> str:
        if not value or not str(value).startswith("enc:"):
            return value or ""
        if not self.f:
            raise StoreError("Data is encrypted but no [store] key is set in Secrets")
        try:
            return self.f.decrypt(value[4:].encode()).decode()
        except InvalidToken:
            raise StoreError("Couldn't decrypt saved passwords – the [store] key in Secrets has changed")


class BaseStore:
    def __init__(self, key: str | None):
        self.crypto = _Crypto(key)
        self.lock = threading.RLock()

    # --- to implement
    def _read(self) -> tuple[dict, str | None]:
        raise NotImplementedError

    def _write(self, data: dict, version: str | None, message: str) -> str | None:
        raise NotImplementedError

    # --- public
    def load(self) -> dict:
        data, _ = self._read()
        out = copy.deepcopy(EMPTY)
        out.update(data or {})
        for p in out["pbx"].values():  # hand back plain-text passwords to the app (never shown to customers)
            for f in ENCRYPTED_FIELDS:
                if f in p:
                    p[f] = self.crypto.dec(p[f])
        return out

    # extra files beside the data file (desk-phone XML phone books)
    def get_file(self, path: str) -> str | None:
        return self._get_file(path)[0]

    def put_file(self, path: str, text: str, message: str) -> bool:
        """Write a text file; returns False if it was already identical (nothing written)."""
        old, ver = self._get_file(path)
        if old == text:
            return False
        self._put_file(path, text, ver, message)
        return True

    def delete_file(self, path: str, message: str):
        old, ver = self._get_file(path)
        if old is not None:
            self._del_file(path, ver, message)

    def update(self, change, message: str) -> dict:
        """change(data) edits the (decrypted) data in place. Retries once if someone else saved first."""
        with self.lock:
            for attempt in (1, 2, 3):
                raw, version = self._read()
                data = copy.deepcopy(EMPTY)
                data.update(raw or {})
                for p in data["pbx"].values():
                    for f in ENCRYPTED_FIELDS:
                        if f in p:
                            p[f] = self.crypto.dec(p[f])
                change(data)
                to_save = copy.deepcopy(data)
                for p in to_save["pbx"].values():
                    for f in ENCRYPTED_FIELDS:
                        if f in p:
                            p[f] = self.crypto.enc(p[f])
                try:
                    self._write(to_save, version, message)
                    return data
                except _Conflict:
                    if attempt == 3:
                        raise StoreError("Someone else saved at the same moment – please try again")
                    time.sleep(0.5)
        return data


class _Conflict(Exception):
    pass


class LocalStore(BaseStore):
    def __init__(self, path: str, key: str | None):
        super().__init__(key)
        self.path = path
        self.label = f"local file {path} (demo – not kept on Streamlit Cloud)"

    def _read(self):
        if not os.path.exists(self.path):
            return copy.deepcopy(EMPTY), None
        with open(self.path, encoding="utf-8") as fh:
            return json.load(fh), None

    def _side(self, path):
        return os.path.join(os.path.dirname(os.path.abspath(self.path)), "pbstore-files", path)

    def _get_file(self, path):
        p = self._side(path)
        if not os.path.exists(p):
            return None, None
        with open(p, encoding="utf-8") as fh:
            return fh.read(), None

    def _put_file(self, path, text, ver, message):
        p = self._side(path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)

    def _del_file(self, path, ver, message):
        try:
            os.remove(self._side(path))
        except FileNotFoundError:
            pass

    def _write(self, data, version, message):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, self.path)


class GitHubStore(BaseStore):
    API = "https://api.github.com"

    def __init__(self, token: str, repo: str, key: str | None, path: str = "phonebook-data.json", branch: str = "main"):
        super().__init__(key)
        self.repo, self.path, self.branch = repo.strip(), path, branch
        self.http = requests.Session()
        self.http.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                  "X-GitHub-Api-Version": "2022-11-28"})
        self.label = f"GitHub {self.repo}/{self.path} ({self.branch})"

    def _url(self):
        return f"{self.API}/repos/{self.repo}/contents/{self.path}"

    def _read(self):
        r = self.http.get(self._url(), params={"ref": self.branch}, timeout=20)
        if r.status_code == 404:
            # file not created yet – check the repo itself is reachable so a typo isn't silently ignored
            rr = self.http.get(f"{self.API}/repos/{self.repo}", timeout=20)
            if rr.status_code != 200:
                raise StoreError(f"Can't reach GitHub repo '{self.repo}' (HTTP {rr.status_code}) – check the repo name and token access")
            return copy.deepcopy(EMPTY), None
        if r.status_code == 401:
            raise StoreError("GitHub token was rejected (expired or wrong) – update [store] github_token")
        if r.status_code != 200:
            raise StoreError(f"GitHub read failed (HTTP {r.status_code}): {r.text[:150]}")
        j = r.json()
        content = base64.b64decode(j.get("content", "")).decode("utf-8") or "{}"
        return json.loads(content), j.get("sha")

    def _file_url(self, path):
        return f"{self.API}/repos/{self.repo}/contents/{path}"

    def _get_file(self, path):
        r = self.http.get(self._file_url(path), params={"ref": self.branch}, timeout=20)
        if r.status_code == 404:
            return None, None
        if r.status_code != 200:
            raise StoreError(f"GitHub read of {path} failed (HTTP {r.status_code})")
        j = r.json()
        return base64.b64decode(j.get("content", "")).decode("utf-8"), j.get("sha")

    def _put_file(self, path, text, ver, message):
        body = {"message": message, "branch": self.branch, "content": base64.b64encode(text.encode("utf-8")).decode()}
        if ver:
            body["sha"] = ver
        r = self.http.put(self._file_url(path), json=body, timeout=20)
        if r.status_code not in (200, 201):
            raise StoreError(f"GitHub save of {path} failed (HTTP {r.status_code}): {r.text[:150]}")

    def _del_file(self, path, ver, message):
        r = self.http.delete(self._file_url(path), json={"message": message, "branch": self.branch, "sha": ver}, timeout=20)
        if r.status_code not in (200, 404):
            raise StoreError(f"GitHub delete of {path} failed (HTTP {r.status_code})")

    def _write(self, data, version, message):
        body = {"message": message, "branch": self.branch,
                "content": base64.b64encode(json.dumps(data, indent=2).encode()).decode()}
        if version:
            body["sha"] = version
        r = self.http.put(self._url(), json=body, timeout=20)
        if r.status_code in (409, 422) and version:
            raise _Conflict()
        if r.status_code == 403:
            raise StoreError("GitHub token can't write to the repo – give it 'Contents: Read and write' on that repo")
        if r.status_code not in (200, 201):
            raise StoreError(f"GitHub save failed (HTTP {r.status_code}): {r.text[:150]}")
        return r.json().get("content", {}).get("sha")
