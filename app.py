"""
Phone Book Manager – lets each customer on a shared Grandstream UCM manage
their own LDAP phone book, and gives SY Comms an admin view to set them up.
"""
from __future__ import annotations

import hashlib
import hmac
import html as html_lib
import inspect
import re
import secrets as pysecrets
import string
import time
from urllib.parse import urlparse

import pandas as pd
import streamlit as st

import phonebook as pb
from ucm import BASE_DN, PROTECTED_DNS, VERSION, MockUCM, UCMClient, UCMError, dn_for

st.set_page_config(page_title="Phone Book Manager", page_icon="📇", layout="wide")

# ============================================================ design system
CSS = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
:root{--bg:#0A0E1A;--surface:#111827;--surface-2:#161F33;--surface-3:#1C2740;--border:rgba(148,163,184,.14);--border-strong:rgba(148,163,184,.26);--text:#E7EAF3;--muted:#8C98B0;--faint:#5E6A82;--accent:#7C83FF;--accent-2:#38D6F5;--accent-soft:rgba(124,131,255,.14);--good:#34D399;--warn:#FBBF24;--risk:#FB923C;--bad:#F87171;--radius:14px;--grad:linear-gradient(135deg,#7C83FF 0%,#38D6F5 100%);}
html,body,[class*="css"],.stApp,button,input,textarea,select{font-family:'Inter',system-ui,-apple-system,'Segoe UI',sans-serif!important}
.stApp{background:radial-gradient(1200px 500px at 85% -10%,rgba(56,214,245,.07),transparent 60%),radial-gradient(900px 500px at 10% -20%,rgba(124,131,255,.10),transparent 60%),var(--bg)}
[data-testid="stHeader"]{background:transparent}[data-testid="stDecoration"]{display:none}footer{visibility:hidden}
.block-container{padding-top:1.6rem!important;padding-bottom:3rem!important;max-width:1400px}
[data-testid="stSidebar"]{background:linear-gradient(180deg,#0D1322 0%,#0A0E1A 100%);border-right:1px solid var(--border)}
[data-testid="stWidgetLabel"] p{font-size:.76rem!important;font-weight:600!important;color:var(--muted)!important;text-transform:uppercase;letter-spacing:.06em}
[data-testid="stCaptionContainer"]{color:var(--muted)!important}
[class*="st-key-card-"]{background:linear-gradient(180deg,rgba(22,31,51,.85) 0%,rgba(17,24,39,.85) 100%);border:1px solid var(--border)!important;border-radius:var(--radius);padding:22px 22px 18px;box-shadow:0 1px 0 rgba(255,255,255,.03) inset,0 20px 40px -24px rgba(0,0,0,.6);margin-bottom:18px}
[data-baseweb="input"],[data-baseweb="select"]>div,[data-baseweb="textarea"]{background:var(--surface)!important;border:1px solid var(--border-strong)!important;border-radius:10px!important}
[data-baseweb="input"]:focus-within,[data-baseweb="select"]>div:focus-within,[data-baseweb="textarea"]:focus-within{border-color:var(--accent)!important;box-shadow:0 0 0 3px var(--accent-soft)!important}
[data-baseweb="input"]>div,[data-baseweb="base-input"]{background:transparent!important}
.stButton button,.stDownloadButton button,.stFormSubmitButton button{border-radius:10px!important;font-weight:600!important;border:1px solid var(--border-strong)!important;background:var(--surface-2)!important;color:var(--text)!important;transition:all .15s ease}
.stButton button:hover,.stDownloadButton button:hover{border-color:var(--accent)!important;transform:translateY(-1px)}
.stButton button[kind="primary"],.stDownloadButton button[kind="primary"],.stFormSubmitButton button,[data-testid="stBaseButton-primary"]{background:var(--grad)!important;border:none!important;color:#0A0E1A!important;box-shadow:0 8px 24px -10px rgba(124,131,255,.8)}
.stButton button[kind="primary"] p,[data-testid="stBaseButton-primary"] p,.stFormSubmitButton button p,.stDownloadButton button[kind="primary"] p{color:#0A0E1A!important;font-weight:700!important}
[data-testid="stTabs"] [role="tablist"],[data-baseweb="tab-list"]{gap:4px;background:var(--surface);padding:4px;border-radius:12px;border:1px solid var(--border);width:fit-content}
[data-testid="stTabs"] [role="tab"],[data-baseweb="tab"]{border-radius:9px!important;padding:8px 16px!important;color:var(--muted)!important;background:transparent!important}
[data-testid="stTabs"] [role="tab"][aria-selected="true"],[data-baseweb="tab"][aria-selected="true"]{background:var(--surface-3)!important;color:var(--text)!important}
[data-baseweb="tab-highlight"],[data-baseweb="tab-border"],[data-testid="stTabs"] .react-aria-SelectionIndicator{display:none!important}
[data-testid="stDataFrame"]{border:1px solid var(--border);border-radius:12px;overflow:hidden}
[data-testid="stExpander"] details{background:var(--surface);border:1px solid var(--border)!important;border-radius:12px!important}
[data-testid="stAlert"]{border-radius:12px!important}
[data-testid="stFileUploaderDropzone"]{background:var(--surface)!important;border:1.5px dashed var(--border-strong)!important;border-radius:12px!important}
.pe-hero{display:flex;align-items:center;justify-content:space-between;gap:24px;flex-wrap:wrap;padding:6px 2px 22px;margin-bottom:18px;border-bottom:1px solid var(--border)}
.pe-eyebrow{display:inline-flex;align-items:center;gap:8px;font-size:.72rem;font-weight:700;letter-spacing:.14em;text-transform:uppercase;color:var(--accent-2);margin-bottom:8px}
.pe-eyebrow .dot{width:7px;height:7px;border-radius:50%;background:var(--good);box-shadow:0 0 0 4px rgba(52,211,153,.15)}
.pe-eyebrow .dot.off{background:var(--bad);box-shadow:0 0 0 4px rgba(248,113,113,.15)}
.pe-title{font-size:2.05rem;font-weight:800;letter-spacing:-.035em;line-height:1.1;color:var(--text)}
.pe-title span{background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent}
.pe-sub{color:var(--muted);font-size:.95rem;margin-top:8px;max-width:620px}
.pe-stepper{display:flex;align-items:center;gap:6px;background:var(--surface);border:1px solid var(--border);border-radius:999px;padding:6px}
.pe-step{display:flex;align-items:center;gap:8px;padding:7px 14px 7px 7px;border-radius:999px;font-size:.82rem;font-weight:600;color:var(--faint);white-space:nowrap}
.pe-step .num{width:24px;height:24px;border-radius:50%;display:grid;place-items:center;font-size:.72rem;font-weight:700;border:1px solid var(--border-strong)}
.pe-step.done{color:var(--muted)}.pe-step.done .num{background:rgba(52,211,153,.14);border-color:rgba(52,211,153,.45);color:var(--good)}
.pe-step.active{background:var(--surface-3);color:var(--text)}.pe-step.active .num{background:var(--grad);border:none;color:#0A0E1A}
.pe-step-sep{width:14px;height:1px;background:var(--border-strong)}
.pe-section{display:flex;align-items:center;gap:12px;margin-bottom:16px}
.pe-section .badge{width:34px;height:34px;border-radius:10px;display:grid;place-items:center;background:var(--accent-soft);color:var(--accent);font-weight:800;font-size:.85rem;border:1px solid rgba(124,131,255,.3)}
.pe-section .t{font-size:1.08rem;font-weight:700;color:var(--text)}.pe-section .s{font-size:.82rem;color:var(--muted);margin-top:2px}
.pe-chip{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;font-size:.76rem;font-weight:600;background:var(--surface-3);color:var(--text);border:1px solid var(--border);white-space:nowrap;margin:0 6px 6px 0}
.pe-chip.accent{background:var(--accent-soft);color:#B9BDFF;border-color:rgba(124,131,255,.3)}
.pe-chip.good{background:rgba(52,211,153,.12);color:var(--good);border-color:rgba(52,211,153,.3)}
.pe-chip.warn{background:rgba(251,191,36,.12);color:var(--warn);border-color:rgba(251,191,36,.3)}
.pe-chip.bad{background:rgba(248,113,113,.12);color:var(--bad);border-color:rgba(248,113,113,.3)}
.pe-logo{width:40px;height:40px;border-radius:12px;background:var(--grad);display:grid;place-items:center;color:#0A0E1A;box-shadow:0 10px 24px -10px rgba(124,131,255,.9)}
.pe-login-head{text-align:center;margin:8vh 0 22px}.pe-login-head .pe-logo{width:54px;height:54px;margin:0 auto 16px;border-radius:16px}
.pe-login-head .t{font-size:1.6rem;font-weight:800;letter-spacing:-.03em;color:var(--text)}.pe-login-head .s{color:var(--muted);font-size:.92rem;margin-top:6px}
.pe-kpi{background:var(--surface);border:1px solid var(--border);border-top:2px solid var(--accent);border-radius:14px;padding:14px 16px}
.pe-kpi .l{font-size:.68rem;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
.pe-kpi{display:flex;justify-content:space-between;align-items:center}.pe-kpi .v{margin-top:0!important;font-size:1.35rem;font-weight:800;letter-spacing:-.03em;color:var(--text);margin-top:4px}
.pe-brand{display:flex;align-items:center;gap:12px;margin:4px 0 18px}.pe-brand .n{font-weight:800;color:var(--text);font-size:1.02rem}.pe-brand .tg{font-size:.76rem;color:var(--muted)}
.pe-status{display:flex;align-items:center;justify-content:space-between;font-size:.82rem;color:var(--muted);padding:7px 0;border-bottom:1px solid var(--border)}
.pe-status b{color:var(--text);font-weight:600;display:flex;align-items:center;gap:7px}.pe-status .d{width:7px;height:7px;border-radius:50%;background:var(--good)}.pe-status .d.off{background:var(--bad)}
.pe-empty{display:flex;gap:16px;align-items:flex-start;padding:8px 2px}
.pe-empty .ic{width:46px;height:46px;border-radius:12px;background:var(--accent-soft);color:var(--accent);display:grid;place-items:center;flex-shrink:0}
.pe-empty .t{font-weight:700;color:var(--text);margin-bottom:6px}.pe-empty ol{margin:0;padding-left:18px;color:var(--muted);font-size:.88rem;line-height:1.7}
.pe-settings{width:100%;border-collapse:collapse;font-size:.86rem}
.pe-settings td{padding:9px 10px;border-bottom:1px solid var(--border);vertical-align:top}
.pe-settings td:first-child{color:var(--muted);width:38%;font-weight:600}
.pe-settings code{background:var(--surface-3);color:#C9CCFF;padding:2px 7px;border-radius:6px;font-size:.82rem;word-break:break-all}
.pe-note{font-size:.82rem;color:var(--muted);margin-top:10px}
"""
st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)

ICON_BOOK = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/><line x1="9" y1="7" x2="16" y2="7"/><line x1="9" y1="11" x2="14" y2="11"/></svg>'
ICON_UPLOAD = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>'
ICON_USERS = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>'


def esc(v):
    return html_lib.escape(str(v if v is not None else ""), quote=True)


def render_html(markup, target=None):
    (target or st).markdown("".join(l.strip() for l in markup.splitlines()), unsafe_allow_html=True)


def chip(text, tone=""):
    return f'<span class="pe-chip {tone}">{esc(text)}</span>'


def section_header(num, title, subtitle=""):
    render_html(f'<div class="pe-section"><div class="badge">{num}</div><div><div class="t">{esc(title)}</div>'
                + (f'<div class="s">{esc(subtitle)}</div>' if subtitle else "") + "</div></div>")


def empty_state(icon, title, steps):
    items = "".join(f"<li>{esc(s)}</li>" for s in steps)
    render_html(f'<div class="pe-empty"><div class="ic">{icon}</div><div><div class="t">{esc(title)}</div><ol>{items}</ol></div></div>')


def _full_width():
    try:
        if "width" in inspect.signature(st.button).parameters:
            return {"width": "stretch"}
    except (TypeError, ValueError):
        pass
    return {"use_container_width": True}


FULL_WIDTH = _full_width()


def columns(spec, **kw):
    try:
        return st.columns(spec, vertical_alignment="bottom", **kw)
    except TypeError:
        return st.columns(spec, **kw)


def show_df(df, **kw):
    try:
        st.dataframe(df, width="stretch", hide_index=True, **kw)
    except TypeError:
        st.dataframe(df, use_container_width=True, hide_index=True, **kw)


def hero(target, eyebrow, title, accent, sub, steps=None, online=True):
    stepper = ""
    if steps:
        parts = []
        for i, (label, state) in enumerate(steps, 1):
            num = "✓" if state == "done" else str(i)
            parts.append(f'<div class="pe-step {state}"><div class="num">{num}</div>{esc(label)}</div>')
        stepper = '<div class="pe-stepper">' + '<div class="pe-step-sep"></div>'.join(parts) + "</div>"
    dot = "dot" if online else "dot off"
    render_html(f'<div class="pe-hero"><div><div class="pe-eyebrow"><span class="{dot}"></span>{esc(eyebrow)}</div>'
                f'<div class="pe-title">{esc(title)} <span>{esc(accent)}</span></div><div class="pe-sub">{esc(sub)}</div></div>'
                f'{stepper}</div>', target)


# ============================================================ config
def cfg(section, key, default=None):
    try:
        return st.secrets[section][key]
    except (KeyError, FileNotFoundError, AttributeError):
        return default
    except Exception:
        return default


def tenants() -> dict:
    try:
        raw = st.secrets.get("tenants", {})
        return {str(k): dict(v) for k, v in raw.items()}
    except Exception:
        return {}


BRAND = cfg("app", "brand", "SY Comms")


def pbxs() -> dict:
    """{id: settings}. New style: [pbx.<id>] sections. Old style single [ucm]/[ldap] still works as id "main"."""
    out = {}
    try:
        for k, v in st.secrets.get("pbx", {}).items():
            out[str(k)] = dict(v)
    except Exception:
        pass
    if not out:
        try:
            if "ucm" in st.secrets:
                legacy = dict(st.secrets["ucm"])
                ldap = dict(st.secrets.get("ldap", {}))
                legacy.setdefault("name", "Main PBX")
                if ldap.get("server"):
                    legacy["ldap_server"] = ldap["server"]
                for a, b in (("port", "ldap_port"), ("tls_mode", "ldap_tls"), ("bind_dn", "bind_dn"), ("bind_password", "bind_password")):
                    if a in ldap:
                        legacy[b] = ldap[a]
                out["main"] = legacy
        except Exception:
            pass
    return out


def pbx_label(pid) -> str:
    p = pbxs().get(pid, {})
    return f"{p.get('name', pid)} ({urlparse(_url(p)).hostname or pid})"


def _url(p: dict) -> str:
    u = str(p.get("url", ""))
    return u if "://" in u or not u else "https://" + u


def tenant_pbx(slug: str) -> str:
    t = tenants().get(slug, {})
    ids = list(pbxs())
    return str(t.get("pbx") or (ids[0] if ids else ""))


def auto_apply(pid) -> bool:
    return bool(pbxs().get(pid, {}).get("auto_apply", True))


def is_mock(pid) -> bool:
    return bool(pbxs().get(pid, {}).get("mock", False))


def get_client(pid):
    p = pbxs().get(pid)
    if not p:
        return None
    url = _url(p)
    endpoint = p.get("endpoint") or (url.rstrip("/") + "/ucm/cgi" if url else None)
    # Cache keyed on the settings, so changing Secrets always builds a fresh connection
    return _make_client(pid, bool(p.get("mock", False)), url, p.get("username", ""), p.get("password", ""),
                        endpoint, p.get("mode", "cgi"), bool(p.get("verify_tls", False)), VERSION)


@st.cache_resource(show_spinner=False)
def _make_client(pid, mock, url, username, password, endpoint, mode, verify_tls, _version):
    if mock:
        m = MockUCM()
        # demo data so the app has something to show
        for slug, t in tenants().items():
            if tenant_pbx(slug) != pid:
                continue
            dn = dn_for(t.get("phonebook", slug))
            m.ensure_phonebook(t.get("phonebook", slug))
            if not m.books[dn]:
                for c in [
                    {"accountnumber": "01743123456", "calleridname": "Acme Plumbing", "department": "Acme Plumbing Ltd", "mobilenumber": "07700900123"},
                    {"accountnumber": "01952654321", "calleridname": "Jane Smith", "department": "Smith & Co Accountants", "homenumber": "01952654300", "email": "jane@smithco.co.uk", "position": "Partner"},
                    {"accountnumber": "01691777888", "calleridname": "Oswestry Motors", "department": "Oswestry Motors", "mobilenumber": ""},
                ]:
                    m.add_contact(dn, {**{f: "" for f in pb.FIELDS}, **c})
        return m
    if not url:
        return None
    return UCMClient(base_url=url, username=username, password=password,
                     endpoint=endpoint, mode=mode, verify_tls=verify_tls)


# ============================================================ passwords
def hash_password(pw: str) -> str:
    salt = pysecrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()
    return f"pbkdf2${200_000}${salt}${h}"


def check_password(pw: str, stored: str) -> bool:
    try:
        algo, iters, salt, h = stored.split("$")
        if algo != "pbkdf2":
            return False
        test = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(iters)).hex()
        return hmac.compare_digest(test, h)
    except Exception:
        return False


def generate_password(n=14) -> str:
    alphabet = "".join(c for c in string.ascii_letters + string.digits if c not in "O0Il1")
    return "".join(pysecrets.choice(alphabet) for _ in range(n))


def slugify(name: str) -> str:
    s = re.sub(r"\b(ltd|limited|llp|plc|uk|the)\b\.?", "", name.lower())
    s = re.sub(r"[^a-z0-9]+", "", s)
    return s[:24] or "customer"


# ============================================================ login
def login_screen():
    _, mid, _ = st.columns([1, 1.1, 1])
    with mid:
        render_html(f'<div class="pe-login-head"><div class="pe-logo">{ICON_BOOK}</div>'
                    f'<div class="t">Phone Book Manager</div><div class="s">Manage the contacts your {esc(BRAND)} desk phones can search</div></div>')
        with st.container(key="card-login"):
            locked_until = st.session_state.get("locked_until", 0)
            if time.time() < locked_until:
                st.error(f"Too many attempts – try again in {int(locked_until - time.time())} seconds.")
                return
            with st.form("login"):
                user = st.text_input("Username").strip().lower()
                pw = st.text_input("Password", type="password")
                ok = st.form_submit_button("Sign in", **FULL_WIDTH)
            if ok:
                admin_pw = cfg("app", "admin_password")
                t = tenants().get(user)
                if user == "admin" and admin_pw and hmac.compare_digest(pw, str(admin_pw)):
                    st.session_state.update(role="admin", tenant=None)
                    st.rerun()
                elif t and t.get("password_hash") and check_password(pw, t["password_hash"]) and not t.get("disabled"):
                    st.session_state.update(role="tenant", tenant=user)
                    st.rerun()
                else:
                    n = st.session_state.get("fails", 0) + 1
                    st.session_state["fails"] = n
                    if n >= 5:
                        st.session_state["locked_until"] = time.time() + 120
                        st.session_state["fails"] = 0
                    st.error("Username or password not recognised.")
        st.caption(f"Need help? Contact {cfg('app', 'support', 'support@sycomms.co.uk')}")


# ============================================================ PBX helpers
def load_contacts(client, dn, force=False):
    key = f"contacts::{id(client)}::{dn}"
    if force or key not in st.session_state:
        st.session_state[key] = client.list_contacts(dn)
    return st.session_state[key]


def publish(client, dn, changes, apply=True) -> dict:
    ops = ([("remove", c) for c in changes["remove"]] + [("update", c) for c in changes["update"]]
           + [("add", c) for c in changes["add"]])
    errors, done = [], 0
    bar = st.progress(0.0, text="Publishing to the phone system…")
    for i, (kind, c) in enumerate(ops, 1):
        try:
            if kind in ("remove", "update"):
                client.delete_contact(dn, c["accountnumber"])
            if kind in ("add", "update"):
                client.add_contact(dn, c)
            done += 1
        except (UCMError, Exception) as e:  # keep going, report at the end
            errors.append({"Contact": c.get("calleridname"), "Number": c.get("accountnumber"), "Action": kind, "Error": str(e)[:160]})
        bar.progress(i / max(len(ops), 1), text=f"Publishing… {i}/{len(ops)}")
    client.refresh_phonebook(dn)
    applied = False
    if apply and done:
        try:
            client.apply_changes()
            applied = True
        except Exception as e:
            errors.append({"Contact": "-", "Number": "-", "Action": "apply", "Error": str(e)[:160]})
    bar.empty()
    return {"done": done, "errors": errors, "applied": applied, "at": time.strftime("%H:%M")}


# ============================================================ tenant view
def tenant_view(slug: str, as_admin=False):
    t = tenants().get(slug, {})
    prefix = t.get("phonebook", slug)
    dn = dn_for(prefix)
    name = t.get("name", slug)
    pid = tenant_pbx(slug)
    client = get_client(pid)
    hero_slot = st.empty()

    if as_admin:
        if st.button("← Back to admin"):
            st.session_state.pop("admin_as", None)
            st.rerun()

    pending = st.session_state.get(f"pending::{slug}")
    result = st.session_state.get(f"result::{slug}")

    online = True
    contacts = []
    try:
        if client is None:
            raise UCMError("this customer's phone system isn't set up in Secrets")
        contacts = load_contacts(client, dn)
    except Exception as e:
        online = False
        st.error(f"Couldn't reach the phone system just now. Please try again shortly. ({str(e)[:120]})")

    # ---------------------------------------------------- 01 current phone book
    with st.container(key="card-current"):
        c1, c2, c3 = st.columns([3, 1, 1])
        with c1:
            section_header("01", "Your phone book", f"{len(contacts)} contacts your phones can search right now")
        with c2:
            if st.button("↻ Refresh", key="refresh", **FULL_WIDTH):
                st.session_state.pop(f"contacts::{id(client)}::{dn}", None)
                st.rerun()
        with c3:
            st.download_button("Download CSV", pb.export_csv(contacts), file_name=f"{prefix}-phonebook.csv",
                               mime="text/csv", disabled=not contacts, **FULL_WIDTH)
        if contacts:
            q = st.text_input("Search", placeholder="Name, company or number", label_visibility="collapsed")
            df = pb.to_display(contacts)
            if q:
                ql = q.lower()
                df = df[df.apply(lambda r: ql in " ".join(map(str, r.values)).lower(), axis=1)]
            show_df(df, height=min(420, 38 + 35 * max(len(df), 1)))
        elif online:
            empty_state(ICON_BOOK, "Your phone book is empty", [
                "Download the template below and fill in your contacts",
                "Upload it in step 02",
                "Check the changes and press Publish – your phones update straight away",
            ])

    # ---------------------------------------------------- 02 make changes
    with st.container(key="card-changes"):
        section_header("02", "Make changes", "Upload a spreadsheet, or edit your contacts online")
        tab_up, tab_edit = st.tabs(["Upload a file", "Edit online"])
        with tab_up:
            a, b = st.columns([2, 1])
            with a:
                up = st.file_uploader("CSV or Excel file", type=["csv", "xlsx", "xls"], key=f"up::{slug}::{st.session_state.get('up_gen', 0)}")
            with b:
                st.download_button("Download template", pb.template_csv(), file_name="phonebook-template.csv", mime="text/csv", **FULL_WIDTH)
                mode = st.radio("When I upload", ["Replace my whole phone book", "Only add or update contacts"],
                                key="upmode", help="Replace removes anyone who isn't in your file.")
            if up is not None:
                try:
                    raw = pb.read_upload(up)
                    mapping, unused = pb.map_columns(raw)
                    if "accountnumber" not in mapping and "mobilenumber" not in mapping:
                        st.error("We couldn't find a phone number column. Please use the template's column names (Name, Company, Number, Mobile…).")
                    else:
                        found = ", ".join(pb.DISPLAY[f] + (f" ← “{mapping[f]}”" if pb.DISPLAY[f] != mapping[f] else "") for f in mapping)
                        st.caption(f"Columns found: {found}" + (f" · Ignored: {', '.join(map(str, unused))}" if unused else ""))
                        if st.button("Check my file", type="primary", key="check_file"):
                            good, problems = pb.normalise(raw, mapping)
                            st.session_state[f"pending::{slug}"] = {
                                "contacts": good, "problems": problems, "replace": mode.startswith("Replace"),
                                "source": f"file “{up.name}”"}
                            st.session_state.pop(f"result::{slug}", None)
                            st.rerun()
                except Exception as e:
                    st.error(f"Couldn't read that file: {e}")
        with tab_edit:
            st.caption("Change, add (bottom row) or delete rows, then press Review my edits. Nothing changes on your phones until you publish.")
            edit_cols = ["calleridname", "department", "accountnumber", "mobilenumber", "homenumber", "email", "position"]
            edited = st.data_editor(pb.to_display(contacts, edit_cols), num_rows="dynamic", hide_index=True,
                                    key=f"editor::{slug}::{st.session_state.get('ed_gen', 0)}", **FULL_WIDTH)
            if st.button("Review my edits", type="primary", key="review_edits"):
                rev = {v: k for k, v in pb.DISPLAY.items()}
                good, problems = pb.normalise(edited.fillna(""), {rev[c]: c for c in edited.columns})
                st.session_state[f"pending::{slug}"] = {"contacts": good, "problems": problems, "replace": True, "source": "online edits"}
                st.session_state.pop(f"result::{slug}", None)
                st.rerun()

    # ---------------------------------------------------- 03 review & publish
    changes = None
    with st.container(key="card-review"):
        section_header("03", "Review & publish", "Nothing changes on your phones until you press Publish")
        if result:
            if result["errors"]:
                st.warning(f"Published {result['done']} change(s) at {result['at']}, but {len(result['errors'])} didn't go through:")
                show_df(pd.DataFrame(result["errors"]))
            else:
                st.success(f"Done – {result['done']} change(s) published at {result['at']}. Your phones will see them on their next search.")
            if result["done"] and not result["applied"]:
                st.info("Changes are saved on the phone system and will go live after the next system update.")
        if not pending:
            if not result:
                empty_state(ICON_UPLOAD, "No changes waiting", [
                    "Upload a file or edit your contacts online in step 02",
                    "We'll show you exactly what will be added, changed and removed",
                    "Press Publish to send it to your phones",
                ])
        else:
            changes = pb.diff(contacts, pending["contacts"], pending["replace"])
            n_changes = len(changes["add"]) + len(changes["update"]) + len(changes["remove"])
            render_html(
                f'<div style="margin-bottom:10px">From {esc(pending["source"])}: '
                + chip(f"{len(changes['add'])} new", "good") + chip(f"{len(changes['update'])} changed", "accent")
                + chip(f"{len(changes['remove'])} removed", "bad" if changes["remove"] else "")
                + chip(f"{len(changes['same'])} unchanged")
                + (chip(f"{len(pending['problems'])} skipped", "warn") if pending["problems"] else "") + "</div>")
            tabs = st.tabs(["New", "Changed", "Removed", "Skipped rows"])
            for tab, key in zip(tabs[:3], ["add", "update", "remove"]):
                with tab:
                    if changes[key]:
                        show_df(pb.to_display(changes[key]), height=min(320, 38 + 35 * len(changes[key])))
                    else:
                        st.caption("Nothing here.")
            with tabs[3]:
                if pending["problems"]:
                    st.caption("These rows won't be published. Fix them in your file and upload again if you need them.")
                    show_df(pd.DataFrame(pending["problems"]))
                else:
                    st.caption("Every row was fine.")

            risky = pending["replace"] and len(contacts) >= 5 and len(changes["remove"]) > len(contacts) * 0.5
            confirmed = True
            if risky:
                st.warning(f"This will remove {len(changes['remove'])} of your {len(contacts)} existing contacts.")
                confirmed = st.checkbox("Yes, I want to remove them", key="confirm_remove")
            b1, b2, _ = st.columns([1.2, 1, 3])
            with b1:
                go = st.button(f"Publish {n_changes} change{'s' if n_changes != 1 else ''}", type="primary",
                               disabled=(n_changes == 0 or not confirmed or not online), **FULL_WIDTH)
            with b2:
                if st.button("Discard", **FULL_WIDTH):
                    st.session_state.pop(f"pending::{slug}", None)
                    st.session_state["up_gen"] = st.session_state.get("up_gen", 0) + 1
                    st.rerun()
            if go:
                res = publish(client, dn, changes, auto_apply(pid))
                st.session_state[f"result::{slug}"] = res
                st.session_state.pop(f"pending::{slug}", None)
                st.session_state.pop(f"contacts::{id(client)}::{dn}", None)
                st.session_state["up_gen"] = st.session_state.get("up_gen", 0) + 1
                st.session_state["ed_gen"] = st.session_state.get("ed_gen", 0) + 1
                st.rerun()

    # ---------------------------------------------------- 04 phone setup
    with st.container(key="card-setup"):
        section_header("04", "Set up your phones", "The settings that point your desk phones at this phone book")
        with st.expander("Show phone settings", expanded=False):
            phone_setup_panel(slug, admin=as_admin, key=f"tv::{slug}")

    # hero last so the stepper reflects this run
    steps = [("Prepare", "done" if pending or result else "active"),
             ("Review", "done" if result and not pending else ("active" if pending else "")),
             ("Publish", "done" if result and not pending else "")]
    hero(hero_slot, f"{name} · {'admin view' if as_admin else 'connected'}" if online else f"{name} · offline",
         "Your shared", "phone book", "Keep the contacts on your desk phones up to date – no support ticket needed.",
         steps, online)

    if not as_admin:
        with st.sidebar:
            sidebar_brand()
            render_html(f'<div class="pe-status">Company<b>{esc(name)}</b></div>'
                        f'<div class="pe-status">Phone system<b><span class="d{"" if online else " off"}"></span>{"Online" if online else "Offline"}</b></div>'
                        f'<div class="pe-status">Contacts<b>{len(contacts)}</b></div>')
            st.write("")
            st.caption(f"Questions? {cfg('app', 'support', 'support@sycomms.co.uk')}")
            if st.button("Log out", **FULL_WIDTH):
                st.session_state.clear()
                st.rerun()


def sidebar_brand():
    render_html(f'<div class="pe-brand"><div class="pe-logo">{ICON_BOOK}</div><div><div class="n">Phone Book Manager</div>'
                f'<div class="tg">{esc(BRAND)}</div></div></div>')


# ============================================================ admin view
def ldap_settings(prefix: str, pid: str) -> dict:
    p = pbxs().get(pid, {})
    host = p.get("ldap_server") or urlparse(_url(p)).hostname or "your-pbx"
    return {
        "host": host, "port": str(p.get("ldap_port", 389)), "tls": p.get("ldap_tls", "LDAP"),
        "base": dn_for(prefix),
        "user": p.get("bind_dn", f"cn=admin,{BASE_DN}"),
        "password": p.get("bind_password", ""),
        "name_filter": "(|(CallerIDName=%)(FirstName=%)(LastName=%)(Department=%))",
        "number_filter": "(|(AccountNumber=%)(MobileNumber=%)(HomeNumber=%))",
        "name_attr": "CallerIDName Department",
        "number_attr": "AccountNumber MobileNumber HomeNumber",
        "display": "%CallerIDName",
    }


def settings_table(rows):
    body = "".join(f"<tr><td>{esc(k)}</td><td><code>{esc(v)}</code></td></tr>" for k, v in rows)
    render_html(f'<table class="pe-settings">{body}</table>')


def toml_str(v: str) -> str:
    v = str(v)
    return f"'{v}'" if '"' in v or "\\" in v else f'"{v}"'


@st.cache_data(ttl=60, show_spinner=False)
def _pbx_status(pid, _key):
    """(online, {dn: count}, error) – cached for a minute so the admin pages stay quick."""
    client = get_client(pid)
    if client is None:
        return False, {}, "not set up"
    try:
        return True, client.phonebook_counts(), ""
    except Exception as e:
        return False, {}, str(e)[:200]


def pbx_status(pid):
    p = pbxs().get(pid, {})
    return _pbx_status(pid, (p.get("url"), p.get("username"), p.get("password"), p.get("endpoint"), p.get("mock"),
                             st.session_state.get("status_gen", 0)))


def phone_setup_panel(slug: str, admin: bool, key: str):
    """Yealink / Grandstream LDAP settings for one customer. Customers never see the LDAP password."""
    t = tenants().get(slug, {})
    pid = tenant_pbx(slug)
    s = ldap_settings(t.get("phonebook", slug), pid)
    label = t.get("name", slug)
    if admin:
        st.caption(f"Phone system: {pbx_label(pid)}")
        show_pw = st.toggle("Show LDAP password", value=False, key=f"{key}::pw") if s["password"] else False
        pw_txt = s["password"] if show_pw else ("•••••••• (LDAP root password)" if s["password"]
                                                else "LDAP Root Password from this PBX's LDAP Server page")
        pw_copy = s["password"] if show_pw else "<LDAP password>"
    else:
        show_pw = False
        pw_txt = f"Set by {BRAND} support – {cfg('app', 'support', 'support@sycomms.co.uk')}"
        pw_copy = f"(ask {BRAND} support)"
    yealink = [
        ("LDAP Enable", "ON"), ("LDAP Label", label),
        ("LDAP Name Filter", s["name_filter"]), ("LDAP Number Filter", s["number_filter"]),
        ("LDAP TLS Mode", s["tls"]), ("LDAP Server Address", s["host"]), ("Port", s["port"]),
        ("LDAP Username", s["user"]), ("LDAP Password", pw_txt), ("LDAP Base", s["base"]),
        ("Max Hits", "50"), ("LDAP Name Attributes", s["name_attr"]),
        ("LDAP Number Attributes", s["number_attr"]), ("LDAP Display Name", s["display"]),
        ("Protocol", "Version 3"), ("LDAP Lookup for Incoming Call", "ON"),
    ]
    grandstream = [
        ("Connection Mode", s["tls"]), ("Server Address", s["host"]), ("Port", s["port"]),
        ("Base DN", s["base"]), ("User Name", s["user"]), ("Password", pw_txt),
        ("LDAP Number Filter", s["number_filter"]), ("LDAP Name Filter", s["name_filter"]),
        ("LDAP Version", "Version 3"), ("LDAP Name Attributes", s["name_attr"]),
        ("LDAP Number Attributes", s["number_attr"]), ("LDAP Displaying Name Attributes", "CallerIDName"),
        ("Max Hits", "50"), ("LDAP Lookup for Incoming Call", "Yes"),
    ]

    def as_text(rows):
        return "\n".join(f"{k}: {pw_copy if k in ('LDAP Password', 'Password') else v}" for k, v in rows)

    ty, tg = st.tabs(["Yealink", "Grandstream (GRP26 / DP720)"])
    with ty:
        st.caption("On the phone's web page: **Directory → LDAP**. Fill in these fields, leave anything else as it is, press Confirm.")
        settings_table(yealink)
        st.caption("Then **Directory → Settings**: move LDAP into the enabled Directory list and into *Search Source List in Dialing*.")
        with st.expander("Copy all as text"):
            st.code(as_text(yealink), language="text")
        if admin:
            with st.expander("Yealink auto-provisioning (.cfg) lines"):
                st.code("\n".join([
                    "ldap.enable = 1", f"ldap.name_filter = {s['name_filter']}", f"ldap.number_filter = {s['number_filter']}",
                    f"ldap.tls_mode = {1 if str(s['tls']).upper() == 'LDAPS' else 0}", f"ldap.host = {s['host']}", f"ldap.port = {s['port']}",
                    f"ldap.base = {s['base']}", f"ldap.user = {s['user']}", f"ldap.password = {pw_copy}",
                    "ldap.max_hits = 50", f"ldap.name_attr = {s['name_attr']}", f"ldap.numb_attr = {s['number_attr']}",
                    f"ldap.display_name = {s['display']}", "ldap.version = 3", "ldap.call_in_lookup = 1", "ldap.ldap_sort = 1",
                ]), language="ini")
    with tg:
        st.caption("On the phone's web page: **Phonebook → LDAP** (DP720: on the DP750/752 base station). Fill in these fields and Save & Apply.")
        settings_table(grandstream)
        with st.expander("Copy all as text"):
            st.code(as_text(grandstream), language="text")
    if admin:
        render_html('<div class="pe-note">The <b>Base</b> keeps customers apart – each phone only searches its own '
                    '<code>ou=…</code>. Never give a customer\'s phone <code>dc=pbx,dc=com</code> or <code>ou=pbx</code> '
                    '(that shows every tenant). The LDAP password is the PBX\'s master LDAP login – it is never shown in '
                    'the customer portal. Phones on the PBX\'s own LAN can use its LAN address instead.</div>')
    else:
        render_html(f'<div class="pe-note">Searching on the phone: Directory → <b>{esc(label)}</b> → type part of a name, '
                    'company or number. Incoming calls from numbers in your phone book show the contact\'s name.</div>')


def admin_view():
    hero_slot = st.empty()
    ts, ps = tenants(), pbxs()
    status = {pid: pbx_status(pid) for pid in ps}
    any_online = any(v[0] for v in status.values())

    with st.sidebar:
        sidebar_brand()
        rows = "".join(f'<div class="pe-status">{esc(ps[pid].get("name", pid))}<b><span class="d{"" if status[pid][0] else " off"}"></span>'
                       f'{"Online" if status[pid][0] else "Offline"}</b></div>' for pid in ps) or '<div class="pe-status">Phone systems<b>none yet</b></div>'
        render_html(rows)
        st.write("")
        n_contacts = sum(status.get(tenant_pbx(s), (0, {}, ""))[1].get(dn_for(t.get("phonebook", s)), 0) for s, t in ts.items())
        tiles = "".join(f'<div class="pe-kpi"><div class="l">{label}</div><div class="v">{val}</div></div>' for label, val in (
            ("Customers", len(ts)), ("Phone systems", len(ps)), ("Contacts", n_contacts)))
        render_html(f'<div style="display:grid;gap:10px">{tiles}</div>')
        st.write("")
        if st.button("↻ Refresh status", **FULL_WIDTH):
            st.session_state["status_gen"] = st.session_state.get("status_gen", 0) + 1
            st.rerun()
        if st.button("Log out", **FULL_WIDTH):
            st.session_state.clear()
            st.rerun()

    tab_c, tab_n, tab_p, tab_x = st.tabs(["Customers", "Add customer", "Phone settings", "Phone systems"])

    # ---------------------------------------------------- customers
    with tab_c:
        with st.container(key="card-tenants"):
            section_header("01", "Customers", "Everyone who can log in and manage a phone book")
            if not ts:
                empty_state(ICON_USERS, "No customers yet", [
                    "Add your phone systems on the Phone systems tab",
                    "Open Add customer, pick their phone system and enter the company name",
                    "Paste the generated block into Secrets and send the customer their login",
                ])
            else:
                rows = []
                for slug, t in ts.items():
                    pid = tenant_pbx(slug)
                    dn = dn_for(t.get("phonebook", slug))
                    online, counts, _ = status.get(pid, (False, {}, ""))
                    rows.append({"Customer": t.get("name", slug), "Login": slug,
                                 "Phone system": ps.get(pid, {}).get("name", pid or "—"), "Phone book": dn,
                                 "On PBX": ("✅" if dn in counts else "❌ missing") if online else "? offline",
                                 "Contacts": counts.get(dn, 0), "Status": "Disabled" if t.get("disabled") else "Active"})
                show_df(pd.DataFrame(rows))
                a, b = columns([2, 1])
                with a:
                    pick = st.selectbox("Manage a customer's phone book", list(ts), format_func=lambda s: f"{ts[s].get('name', s)} ({s})")
                with b:
                    if st.button("Open phone book", type="primary", **FULL_WIDTH):
                        st.session_state["admin_as"] = pick
                        st.rerun()
            # phone books on each PBX that nobody can log in to yet
            for pid in ps:
                mine = {dn_for(t.get("phonebook", s)) for s, t in ts.items() if tenant_pbx(s) == pid}
                orphans = [d for d in status[pid][1] if d not in PROTECTED_DNS and d not in mine]
                if orphans:
                    st.caption(f"{ps[pid].get('name', pid)}: phone books with no customer login yet – "
                               + ", ".join(f"{d.split(',')[0][3:]} ({status[pid][1][d]})" for d in orphans)
                               + ". Use Add customer with that name to give them a login.")

    # ---------------------------------------------------- add customer
    with tab_n:
        with st.container(key="card-new"):
            section_header("02", "Add a customer", "Creates (or links) their phone book on the PBX and generates a login")
            if not ps:
                st.info("Add a phone system first on the Phone systems tab.")
            else:
                pid = st.selectbox("Phone system", list(ps), format_func=pbx_label, key="new_pbx")
                name = st.text_input("Company name", placeholder="e.g. Acme Plumbing Ltd")
                c1, c2 = st.columns(2)
                with c1:
                    login = st.text_input("Login / phone book name", value=slugify(name) if name else "",
                                          help="Lowercase letters and numbers only. Also the phone book: ou=<this>,dc=pbx,dc=com. "
                                               "Use an existing phone book's name (e.g. caleral) to link it.").strip().lower()
                with c2:
                    st.text_input("Phone book DN", value=dn_for(login) if login else "", disabled=True)
                valid = bool(re.fullmatch(r"[a-z0-9]{2,24}", login or "")) and login not in ("admin", "pbx")
                if login and not valid:
                    st.warning("Use 2–24 lowercase letters/numbers (not 'admin' or 'pbx').")
                match = next((d for d in status[pid][1] if login and d.lower() == dn_for(login).lower()), None)
                book = match.split(",")[0][3:] if match else login   # keep the PBX's own spelling, e.g. AQM
                if match:
                    st.info(f"That phone book already exists on this PBX as {match} ({status[pid][1][match]} contacts) – it'll be linked, nothing is deleted.")
                if login in ts:
                    st.info("This login already exists – this will give them a new password.")
                if st.button("Create / link phone book & generate login", type="primary",
                             disabled=not (name and valid) or not status[pid][0]):
                    try:
                        created = get_client(pid).ensure_phonebook(book)
                        pw = generate_password()
                        st.session_state["new_tenant"] = {"name": name, "login": login, "book": book, "pw": pw, "pbx": pid,
                                                          "hash": hash_password(pw), "created": created}
                        st.session_state["status_gen"] = st.session_state.get("status_gen", 0) + 1
                    except Exception as e:
                        st.error(f"Couldn't create the phone book: {e}")
                nt = st.session_state.get("new_tenant")
                if nt:
                    st.success(("Phone book created on the PBX. " if nt["created"] else "Existing phone book linked. ")
                               + "Two last steps:")
                    st.markdown("**1. Add this to the end of your app's Secrets** (Streamlit Cloud → app → Settings → Secrets), then save:")
                    st.code(f'[tenants.{nt["login"]}]\nname = {toml_str(nt["name"].replace(chr(34), ""))}\npbx = "{nt["pbx"]}"\n'
                            f'phonebook = "{nt.get("book", nt["login"])}"\npassword_hash = "{nt["hash"]}"', language="toml")
                    st.markdown("**2. Send the customer their login** (the password is only shown here once):")
                    st.code(f"Phone Book Manager: {cfg('app', 'url', '<your app link>')}\nUsername: {nt['login']}\nPassword: {nt['pw']}", language="text")
                    if st.button("Done – clear this"):
                        st.session_state.pop("new_tenant", None)
                        st.rerun()

    # ---------------------------------------------------- phone settings
    with tab_p:
        with st.container(key="card-phones"):
            section_header("03", "Phone settings", "What to put in each customer's phones so they only see their own book")
            if not ts:
                st.caption("Add a customer first.")
            else:
                pick = st.selectbox("Customer", list(ts), format_func=lambda s: f"{ts[s].get('name', s)} ({s})", key="ps_pick")
                phone_setup_panel(pick, admin=True, key="admin_ps")

    # ---------------------------------------------------- phone systems
    with tab_x:
        with st.container(key="card-pbx"):
            section_header("04", "Phone systems", "The PBXs this app manages phone books on")
            if not ps:
                empty_state(ICON_BOOK, "No phone systems yet", ["Fill in the form below", "Paste the block into Secrets", "Press Test"])
            for pid, p in ps.items():
                online, counts, err = status[pid]
                with st.expander(f"{'🟢' if online else '🔴'}  {p.get('name', pid)} — {urlparse(_url(p)).hostname}"
                                 f"{' · demo' if p.get('mock') else ''}", expanded=not online):
                    client = get_client(pid)
                    ep = getattr(client, "endpoint", None)
                    st.caption((f"Endpoint: {ep.mode.upper()} {ep.url}" if ep else "Not connected yet.")
                               + f" · Auto-apply {'on' if auto_apply(pid) else 'off'} · App version {VERSION}")
                    if err:
                        st.error(err)
                    c1, c2 = st.columns(2)
                    with c1:
                        if st.button("Test connection", type="primary", key=f"test::{pid}", disabled=client is None, **FULL_WIDTH):
                            try:
                                if hasattr(client, "auth"):
                                    client.cookie = None
                                try:
                                    client.login(force=True)
                                except TypeError:  # connection built by older code – rebuild it
                                    _make_client.clear()
                                    client = get_client(pid)
                                    client.login(force=True)
                                st.success(f"Logged in and found {len(client.phonebook_dns())} phone book(s).")
                                st.session_state["status_gen"] = st.session_state.get("status_gen", 0) + 1
                            except Exception as e:
                                st.error(str(e))
                            for line in getattr(client, "last_probe", []):
                                st.caption(line)
                    with c2:
                        if st.button("Apply changes on this PBX", key=f"apply::{pid}", disabled=not online, **FULL_WIDTH):
                            try:
                                client.apply_changes()
                                st.success("Apply Changes sent.")
                            except Exception as e:
                                st.error(str(e))
                    if counts:
                        who = {dn_for(t.get("phonebook", s)): t.get("name", s) for s, t in ts.items() if tenant_pbx(s) == pid}
                        show_df(pd.DataFrame([{"Phone book": d, "Contacts": n,
                                               "Customer": "Extensions (built-in, never edited)" if d in PROTECTED_DNS else who.get(d, "— no login yet")}
                                              for d, n in counts.items()]))

        with st.container(key="card-addpbx"):
            section_header("05", "Add a phone system", "Generates the block to paste into Secrets")
            c1, c2 = st.columns(2)
            with c1:
                p_name = st.text_input("Name", placeholder="e.g. Hosted PBX 244")
                p_ip = st.text_input("WAN IP or hostname", placeholder="e.g. 185.195.118.244").strip()
                p_user = st.text_input("PBX web login username", placeholder="e.g. SYCOMMS")
            with c2:
                p_id = st.text_input("Short ID", value=slugify(p_name) if p_name else "", help="Letters/numbers, used to link customers to this PBX").strip().lower()
                p_ldap = st.text_input("Address phones use for LDAP (optional)", placeholder="Leave blank to use the WAN IP")
                st.caption("Passwords aren't typed here – you add them in Secrets so they never pass through the app.")
            if st.button("Generate Secrets block", type="primary", disabled=not (p_name and p_ip and p_user and re.fullmatch(r"[a-z0-9]{2,24}", p_id or ""))):
                host = re.sub(r"^https?://", "", p_ip).split("/")[0]
                st.code("\n".join([
                    f"[pbx.{p_id}]", f"name = {toml_str(p_name)}", f'url = "https://{host}"', f'endpoint = "https://{host}/ucm/cgi"',
                    'mode = "cgi"', f"username = {toml_str(p_user)}", 'password = "PBX-WEB-LOGIN-PASSWORD"',
                    f'ldap_server = "{(p_ldap or host).strip()}"', "ldap_port = 389", 'bind_password = "LDAP-ROOT-PASSWORD"',
                    "auto_apply = true", "verify_tls = false",
                ]), language="toml")
                st.caption("Paste at the end of Secrets, swap in the two passwords, save – then Refresh status and press Test.")

    hero(hero_slot, f"{BRAND} · admin" + (" · demo mode" if any(is_mock(p) for p in ps) else ""), "Customer", "phone books",
         "Set up customers, hand out logins and get the right LDAP settings for their phones.", None, any_online or not ps)


# ============================================================ router
role = st.session_state.get("role")
if not role:
    if not cfg("app", "admin_password") and not tenants():
        st.error("This app isn't set up yet: add an [app] admin_password in Secrets.")
    else:
        login_screen()
elif role == "admin":
    if st.session_state.get("admin_as") in tenants():
        tenant_view(st.session_state["admin_as"], as_admin=True)
    else:
        admin_view()
else:
    tenant_view(st.session_state["tenant"])
