# Phone Book Manager (LDAP self-service for the multi-tenant Grandstream UCM)

Customers log in, upload a CSV (or edit online), review the changes and press **Publish**.
The app writes straight into *their own* LDAP phone book on the UCM (`ou=<customer>,dc=pbx,dc=com`)
and presses Apply Changes. Admin (username `admin`) adds customers, hands out logins and gets the
Yealink / Grandstream LDAP settings for each customer's phones.

## Files
- `app.py` – the Streamlit app
- `ucm.py` – talks to the Grandstream UCM (login, phone books, contacts, apply)
- `phonebook.py` – CSV reading, UK number clean-up, change calculation
- `.streamlit/config.toml` – dark theme
- `secrets.example.toml` – what to paste into Streamlit Secrets

## Set up (once)
1. Put these files in a GitHub repo and deploy on Streamlit Cloud (main file `app.py`).
2. Create a second, **private** repo for the data (e.g. `phonebook-data`) and a fine-grained GitHub token that can only
   read/write that repo (Contents: Read and write).
3. Secrets: copy `secrets.example.toml`, fill in `[app]` and `[store]`. Log in as `admin` → How to → *Make an encryption key*
   → put it in `[store] key`. Save, reboot. That's the last time Secrets needs touching.

## Day to day (all in the app – see the How to tab)
- **Phone systems → Add a phone system**: name, WAN IP, PBX web login, LDAP root password → *Test & save*.
- **Add customer**: pick the PBX, company name → *Create* → send them the login shown.
- **Phone settings**: the Yealink / Grandstream values for each customer's phones.
- **Staff** (owner only): a login per team member; every change is a commit in the data repo saying who made it.

## Safety built in
- Customers only ever read/write their own phone book; `ou=pbx` (extensions) is never edited.
- PBX passwords are encrypted in the data repo with the key in Secrets; customer/staff passwords are hashed.
- The LDAP root password is hidden from customers unless an admin switches it on for a single-customer PBX.
- A wrong PBX password pauses that PBX instead of retrying (so it can't lock the PBX login).
