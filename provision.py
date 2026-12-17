"""Phone settings files ("push config") for Grandstream GRP and Yealink desk phones.

The phones are pointed once at   https://<download service>/<login>/prov   with the customer's desk-phone
login. They then fetch their own file by MAC address on boot and every 2 hours:
    Grandstream  cfg<mac>.xml      Yealink  <mac>.cfg
Files are stored in the data repo as phones/prov/<login>/<mac>.gs.xml or <mac>.yl.cfg.

No SIP account details are ever put in these files – only the keys and the phone book settings.
The phone book password is NOT stored either: the file holds {{PASSWORD}}, and the download service
fills in the password the phone itself just logged in with.
"""
import re
from xml.sax.saxutils import escape

PASSWORD = "{{PASSWORD}}"
INTERVAL_MIN = 120  # how often phones re-check (minutes)

KEY_TYPES = ["None", "BLF", "Speed dial"]
# Grandstream key modes (string form, accepted by GRP firmware) and Yealink line key types
GS_MODE = {"None": "none", "BLF": "blf", "Speed dial": "speeddial"}
YL_TYPE = {"None": 0, "BLF": 16, "Speed dial": 13}


def clean_mac(mac: str) -> str:
    m = re.sub(r"[^0-9a-fA-F]", "", mac or "").lower()
    return m if len(m) == 12 else ""


def file_path(login: str, mac: str, brand: str) -> str:
    return f"phones/prov/{login}/{clean_mac(mac)}.{'gs.xml' if brand == 'grandstream' else 'yl.cfg'}"


def _keys(keys):
    """Tidy key rows -> [(position, type, value, label)], positions 1-based, sorted."""
    out = []
    for k in keys or []:
        try:
            pos = int(k.get("key") or 0)
        except (TypeError, ValueError):
            continue
        typ = k.get("type") if k.get("type") in KEY_TYPES else "None"
        if pos < 2:          # key 1 is always the phone's own line (set by GDMS / the account) – never touched
            continue
        val = str(k.get("value") or "").strip()
        if typ != "None" and not val:
            typ = "None"
        out.append((pos, typ, val, str(k.get("label") or "").strip()[:32]))
    return sorted(out)


# ------------------------------------------------------------------------------------------ Grandstream GRP
def _gs_vpk(n: int):
    """P-value numbers for Virtual Programmable Key n: (mode, account, description, value)."""
    if n <= 6:
        b = 1363 + 2 * (n - 1)
        return b, b + 1, b + 102, b + 103
    b = 23800 + 4 * (n - 7)
    return b, b + 1, b + 2, b + 3


def grandstream(login: str, mac: str, phone: dict, host: str, company: str = "") -> str:
    """cfg<mac>.xml for a Grandstream GRP26xx."""
    p = {
        # keep checking this server every 2 hours (config only – firmware path is left alone)
        "P212": "2", "P237": f"{host}/{login}/prov", "P1360": login, "P1361": PASSWORD,
        "P194": "1", "P193": str(INTERVAL_MIN),
        # phone book download (same as the manual "Desk phones" settings)
        "P330": "3", "P331": f"{host}/{login}", "P6713": login, "P6714": PASSWORD, "P332": str(INTERVAL_MIN),
    }
    for pos, typ, val, label in _keys(phone.get("keys")):
        m, a, d, v = _gs_vpk(pos)
        p[f"P{m}"] = GS_MODE[typ]
        p[f"P{a}"] = "0"            # account 1
        p[f"P{d}"] = label if typ != "None" else ""
        p[f"P{v}"] = val if typ != "None" else ""
    body = "\n".join(f"    <{k}>{escape(v)}</{k}>" for k, v in p.items())
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<!-- {escape(company or login)} – {escape(phone.get("name", ""))} – '
            f'made by Phone Book Manager -->\n<gs_provision version="1">\n  <mac>{clean_mac(mac)}</mac>\n'
            f'  <config version="1">\n{body}\n  </config>\n</gs_provision>\n')


# ------------------------------------------------------------------------------------------ Yealink
def yealink(login: str, mac: str, phone: dict, host: str, company: str = "") -> str:
    """<mac>.cfg for a Yealink T-series."""
    base = f"https://{host}"
    lines = [
        "#!version:1.0.0.1",
        f"## {company or login} - {phone.get('name', '')} - made by Phone Book Manager",
        "auto_provision.repeat.enable = 1",
        f"auto_provision.repeat.minutes = {INTERVAL_MIN}",
        f"remote_phonebook.data.1.url = {base}/{login}/{PASSWORD}/yealink.xml",
        f"remote_phonebook.data.1.name = {company or login}",
        "features.remote_phonebook.enable = 1",
        f"features.remote_phonebook.flash_time = {INTERVAL_MIN * 60}",
    ]
    for pos, typ, val, label in _keys(phone.get("keys")):
        lines += [f"linekey.{pos}.type = {YL_TYPE[typ]}",
                  f"linekey.{pos}.line = 1",
                  f"linekey.{pos}.value = {val if typ != 'None' else ''}",
                  f"linekey.{pos}.extension = {val if typ == 'BLF' else ''}",   # BLF pickup – keep in step with the value
                  f"linekey.{pos}.label = {label if typ != 'None' else ''}"]
    return "\n".join(lines) + "\n"


def build(login: str, mac: str, phone: dict, host: str, company: str = "") -> str:
    fn = grandstream if phone.get("brand") == "grandstream" else yealink
    return fn(login, mac, phone, host, company)


def setup_rows(login: str, brand: str, host: str, pw: str):
    """What to type into the phone once, so it starts fetching its settings."""
    if brand == "grandstream":
        return [("Where", "Maintenance → Upgrade and Provisioning"),
                ("Config Upgrade Via", "HTTPS"),
                ("Config Server Path", f"{host}/{login}/prov"),
                ("HTTP/HTTPS User Name", login),
                ("HTTP/HTTPS Password", pw),
                ("Then", "Save and Apply, then press Start Provisioning (or reboot)")]
    return [("Where", "Settings → Auto Provision"),
            ("Server URL", f"https://{host}/{login}/prov/"),
            ("Username", login),
            ("Password", pw),
            ("Then", "Confirm, then press Auto Provision Now")]
