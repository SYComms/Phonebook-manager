"""Minimal Zoho CRM client: token helper, account search, notes and attachments (EU data centre by default)."""
import time

import requests

SCOPE = ("ZohoCRM.modules.accounts.READ,ZohoCRM.modules.contacts.READ,ZohoCRM.modules.notes.ALL,"
         "ZohoCRM.modules.attachments.ALL,ZohoCRM.send_mail.all.CREATE,ZohoCRM.Files.CREATE,"
         "ZohoCRM.settings.emails.READ")
DC = {"eu": ("https://accounts.zoho.eu", "https://www.zohoapis.eu"),
      "com": ("https://accounts.zoho.com", "https://www.zohoapis.com"),
      "uk": ("https://accounts.zoho.uk", "https://www.zohoapis.uk")}


class ZohoError(Exception):
    pass


def console_url(dc="eu"):
    return DC.get(dc, DC["eu"])[0].replace("accounts.", "api-console.")


def exchange_grant_code(client_id, client_secret, code, dc="eu", http=None):
    """Self Client grant code → refresh token."""
    http = http or requests
    r = http.post(f"{DC.get(dc, DC['eu'])[0]}/oauth/v2/token", timeout=20,
                  data={"grant_type": "authorization_code", "client_id": client_id.strip(),
                        "client_secret": client_secret.strip(), "code": code.strip()})
    j = r.json() if r.content else {}
    if "refresh_token" not in j:
        raise ZohoError(j.get("error") or f"HTTP {r.status_code}")
    return j["refresh_token"]


class ZohoCRM:
    def __init__(self, client_id, client_secret, refresh_token, dc="eu", http=None):
        self.cid, self.secret, self.refresh = client_id, client_secret, refresh_token
        self.accounts, self.api = DC.get(dc, DC["eu"])
        self.http = http or requests.Session()
        self._tok, self._exp = None, 0

    def token(self):
        if self._tok and time.time() < self._exp:
            return self._tok
        r = self.http.post(f"{self.accounts}/oauth/v2/token", timeout=20,
                           data={"grant_type": "refresh_token", "client_id": self.cid,
                                 "client_secret": self.secret, "refresh_token": self.refresh})
        j = r.json() if r.content else {}
        if "access_token" not in j:
            raise ZohoError(f"Zoho login failed: {j.get('error') or r.status_code}")
        self._tok, self._exp = j["access_token"], time.time() + int(j.get("expires_in", 3600)) - 120
        return self._tok

    def _h(self):
        return {"Authorization": f"Zoho-oauthtoken {self.token()}"}

    def search_accounts(self, text):
        text = (text or "").strip()
        if len(text) < 2:
            return []
        r = self.http.get(f"{self.api}/crm/v6/Accounts/search", headers=self._h(), timeout=20,
                          params={"word": text, "fields": "Account_Name,Phone,Billing_City", "per_page": 20})
        if r.status_code == 204:
            return []
        if r.status_code != 200:
            raise ZohoError(f"Account search failed (HTTP {r.status_code}): {r.text[:150]}")
        return [{"id": a["id"], "name": a.get("Account_Name", ""), "city": a.get("Billing_City") or "",
                 "phone": a.get("Phone") or ""} for a in r.json().get("data", [])]

    def add_note(self, account_id, title, content):
        r = self.http.post(f"{self.api}/crm/v6/Accounts/{account_id}/Notes", headers=self._h(), timeout=20,
                           json={"data": [{"Note_Title": title, "Note_Content": content}]})
        j = r.json() if r.content else {}
        d = (j.get("data") or [{}])[0]
        if r.status_code not in (200, 201) or d.get("code") != "SUCCESS":
            raise ZohoError(f"Note not added: {d.get('message') or r.text[:150]}")
        return d.get("details", {}).get("id")

    def attach(self, account_id, filename, data, mime="application/pdf"):
        r = self.http.post(f"{self.api}/crm/v6/Accounts/{account_id}/Attachments", headers=self._h(), timeout=60,
                           files={"file": (filename, data, mime)})
        j = r.json() if r.content else {}
        d = (j.get("data") or [{}])[0]
        if r.status_code not in (200, 201) or d.get("code") != "SUCCESS":
            raise ZohoError(f"Attachment not added: {d.get('message') or r.text[:150]}")
        return d.get("details", {}).get("id")

    def account_contacts(self, account_id):
        """Contacts on the Account that have an email address."""
        r = self.http.get(f"{self.api}/crm/v6/Accounts/{account_id}/Contacts", headers=self._h(), timeout=20,
                          params={"fields": "Full_Name,First_Name,Email,Title", "per_page": 50})
        if r.status_code == 204:
            return []
        if r.status_code != 200:
            raise ZohoError(_scope_hint(r, "Couldn't read the Account's contacts"))
        return [{"id": c["id"], "name": c.get("Full_Name") or "", "first": c.get("First_Name") or "",
                 "email": c.get("Email") or "", "title": c.get("Title") or ""}
                for c in r.json().get("data", []) if c.get("Email")]

    def from_addresses(self):
        """The 'from' addresses Zoho allows this login to send from (exact spelling matters)."""
        r = self.http.get(f"{self.api}/crm/v6/settings/emails/actions/from_addresses", headers=self._h(), timeout=20)
        if r.status_code != 200:
            raise ZohoError(_scope_hint(r, "Couldn't read the allowed 'from' addresses"))
        return [{"email": a.get("email", ""), "name": a.get("user_name") or "", "type": (a.get("type") or "").lower()}
                for a in r.json().get("from_addresses", []) if a.get("email")]

    def upload_file(self, filename, data, mime="application/pdf"):
        r = self.http.post(f"{self.api}/crm/v6/files", headers=self._h(), timeout=60, files={"file": (filename, data, mime)})
        j = r.json() if r.content else {}
        d = (j.get("data") or [{}])[0]
        if r.status_code not in (200, 201) or d.get("code") != "SUCCESS":
            raise ZohoError(_scope_hint(r, "Couldn't upload the welcome pack for the email"))
        return d["details"]["id"]

    def send_mail(self, contact_id, from_name, from_email, to_name, to_email, subject, html, file_ids=(), org_email=None):
        """Send via Zoho. Shared addresses (support@) need org_email=true; personal ones false.
        If we don't know, try org_email first, then the other way round."""
        tries = [org_email] if org_email is not None else [True, False]
        last = None
        for oe in tries:
            body = {"data": [{"from": {"user_name": from_name, "email": from_email},
                              "to": [{"user_name": to_name, "email": to_email}],
                              "subject": subject, "content": html, "mail_format": "html",
                              "org_email": bool(oe),
                              "attachments": [{"id": i} for i in file_ids]}]}
            r = self.http.post(f"{self.api}/crm/v6/Contacts/{contact_id}/actions/send_mail", headers=self._h(), timeout=30, json=body)
            j = r.json() if r.content else {}
            d = (j.get("data") or [{}])[0]
            if r.status_code in (200, 201) and d.get("code") == "SUCCESS":
                return True
            last = (r, d)
            if d.get("code") != "INVALID_DATA":
                break
        r, d = last
        raise ZohoError(_scope_hint(r, f"Email not sent: {d.get('message') or ''}"))


def _scope_hint(r, msg):
    txt = r.text[:200] if r is not None else ""
    if "OAUTH_SCOPE_MISMATCH" in txt or "scope" in txt.lower():
        return msg + " – Zoho needs the new permissions: make a fresh grant code on the Zoho tab and update Secrets."
    return f"{msg} (HTTP {r.status_code}): {txt}"
