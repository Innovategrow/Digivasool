"""
One-off data tidy-ups for records saved by older versions. REPORT ONLY unless --apply is given.

    python scripts/maintenance.py phones                 # staff/loan numbers saved as 0XXXXXXXXXX / 0091XXXXXXXXXX
    python scripts/maintenance.py phones --apply
    python scripts/maintenance.py collector-ids          # link older loans/payments to collector ACCOUNTS (not names)
    python scripts/maintenance.py collector-ids --apply

phones         A staff member saved as "09811122233" could never sign in (the login looks up 9811122233). Their
               membership is moved to the canonical number (same role, name and profile; old sessions end), and
               loan phone numbers are tidied the same way.
collector-ids  Loans store which collector ACCOUNTS are assigned, and payments which account recorded them, so a
               rename or a namesake can't move anyone's borrowers or collections. Older records only have names;
               this fills in the accounts where the name matches exactly one person in the organisation.

Needs DATABASE_URL (the app's own connection string, from backend/.env). Run `phones` before `collector-ids`.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402  (loads backend/.env)
import identity  # noqa: E402


def _canonical(phone: str) -> str:
    """'09811122233' -> '9811122233'; numbers already canonical (incl. +91XXXXXXXXXX) are returned unchanged."""
    raw = (phone or "").strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    if len(digits) == 14 and digits.startswith("0091"):
        return digits[4:]
    return raw


def _books(org_id):
    with db.as_org(org_id):
        return [b["id"] for b in db.list_books()]


def _each_book(org_id):
    for book in _books(org_id):
        org_tok = db.as_org(org_id)
        org_tok.__enter__()
        tok = db.set_current_business(book)
        try:
            yield book, db.get_db_client()
        finally:
            db.reset_current_business(tok)
            org_tok.__exit__(None, None, None)


def fix_phones(apply: bool):
    moved = 0
    with db.platform_scope():
        members = [d.to_dict() for d in db.get_db_client().collection("memberships").get()]
    for m in members:
        if m.get("status") != "active":
            continue
        new_phone = _canonical(m.get("phone", ""))
        new_id = identity.membership_id(m["org_id"], new_phone)
        if new_id == m["id"]:
            continue
        moved += 1
        print(f"membership {m['id']} ({m.get('name')}, {m.get('role')}): {m.get('phone')} -> {new_phone}")
        if not apply:
            continue
        new = identity.add_membership(m["org_id"], new_phone, m.get("name", ""), m["role"], created_by="maintenance.py")
        identity.update_membership(m["id"], status="inactive", removed_at=identity._now(), removed_by="maintenance.py",
                                   moved_to=new["id"], sessions_revoked_before=time.time())
        identity._index_remove(m.get("phone_key", ""), m["id"])
        for book, client in _each_book(m["org_id"]):
            profile = client.collection("staff").document(m["id"]).get()
            if profile.exists:
                client.collection("staff").document(new["id"]).set({**profile.to_dict(), "id": new["id"], "phone": new_phone})
            for d in client.collection("loans").get():
                ids = d.to_dict().get("assigned_collector_ids") or []
                if m["id"] in ids:
                    d.reference.update({"assigned_collector_ids": [new["id"] if i == m["id"] else i for i in ids]})
            for p in client.collection("loan_payments").where("collector_membership_id", "==", m["id"]).get():
                p.reference.update({"collector_membership_id": new["id"]})
    tidied = 0
    for org in identity.list_orgs(active_only=False):
        for book, client in _each_book(org["id"]):
            for d in client.collection("loans").get():
                loan, changes = d.to_dict(), {}
                for key in ("customer_phone", "alternate_phone", "guarantor_phone"):
                    if loan.get(key) and _canonical(loan[key]) != loan[key]:
                        changes[key] = _canonical(loan[key])
                if changes:
                    tidied += 1
                    print(f"loan {org['id']}/{book}/{d.id} ({loan.get('customer_name')}): {changes}")
                    if apply:
                        d.reference.update(changes)
                        for key in ("customer_phone", "alternate_phone"):
                            if changes.get(key):
                                identity.note_borrower_phone(org["id"], changes[key])
    identity.clear_cache()
    print(f"\n{moved} membership(s) and {tidied} loan(s) {'fixed' if apply else 'to fix (run again with --apply)'}.")


def link_collector_ids(apply: bool):
    loans_done = pays_done = ambiguous = 0
    for org in identity.list_orgs(active_only=False):
        members = identity.org_memberships(org["id"])
        collectors = {m["name"].strip().lower(): m["id"] for m in members if m["role"] == identity.COLLECTOR}
        names = {}
        for m in members:
            names.setdefault(m["name"].strip().lower(), []).append(m["id"])
        for book, client in _each_book(org["id"]):
            for d in client.collection("loans").get():
                loan = d.to_dict()
                if loan.get("assigned_collector_ids") or not loan.get("assigned_collectors"):
                    continue
                ids = [collectors[n.strip().lower()] for n in loan["assigned_collectors"] if n and n.strip().lower() in collectors]
                if ids:
                    loans_done += 1
                    if apply:
                        d.reference.update({"assigned_collector_ids": ids})
            for p in client.collection("loan_payments").get():
                pay = p.to_dict()
                if pay.get("collector_membership_id") or not pay.get("collector_name"):
                    continue
                match = names.get(pay["collector_name"].strip().lower(), [])
                if len(match) == 1:
                    pays_done += 1
                    if apply:
                        p.reference.update({"collector_membership_id": match[0]})
                elif len(match) > 1:
                    ambiguous += 1
    print(f"{loans_done} loan(s) and {pays_done} payment(s) {'linked' if apply else 'can be linked (run again with --apply)'}; "
          f"{ambiguous} payment(s) skipped because the name belongs to several people.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("task", choices=["phones", "collector-ids"])
    ap.add_argument("--apply", action="store_true", help="make the changes (default: report only)")
    args = ap.parse_args()
    print(f"Storage: {db.get_backend_name()}  |  {'APPLYING' if args.apply else 'report only'}\n")
    (fix_phones if args.task == "phones" else link_collector_ids)(args.apply)


if __name__ == "__main__":
    main()
