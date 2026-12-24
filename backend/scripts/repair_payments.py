"""
Find, and only when told to, repair what the 22-24 Dec 2026 production bug left behind.

From commit bfcbb8c (deployed 22 Dec 2026) until the fix, every document *update* failed on Postgres.
Recording a payment saved the payment row and then crashed BEFORE the loan's totals were updated, so:
  * those payment rows are not counted in their loan's collected / pending amounts, and
  * a collector who retried got one extra row per retry (same money, several rows).
A failed "merge borrowers" could also leave the kept borrower with the other one's amounts added while
the other one stayed active (counted twice).

Never delete such a row from the app: the app would subtract money that was never added. Use this script.

    python scripts/repair_payments.py                     # REPORT ONLY - changes nothing
    python scripts/repair_payments.py --since 2026-12-22T00:00:00+05:30
    python scripts/repair_payments.py --keep <payment_id> [--keep <id> ...]      # a real payment: add it to its loan
    python scripts/repair_payments.py --discard <payment_id> [--discard <id> ...]  # a failed attempt / duplicate: remove the row

Check each listed row against the collector's cash and the borrower before choosing keep or discard.
Needs DATABASE_URL (the app's own connection string, from backend/.env). Only rows this script reports as
unapplied can be kept or discarded, so a normal payment can never be counted twice.
"""
import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402  (loads backend/.env)
import identity  # noqa: E402

DEFAULT_SINCE = "2026-12-22T00:00:00+05:30"
AUDIT_WINDOW = timedelta(minutes=5)


def _ts(value):
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _money(value):
    try:
        return round(float(value or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _books(org_id):
    with db.as_org(org_id):          # custom books belong to each organisation
        return [b["id"] for b in db.list_books()]


class _Scope:
    """Run inside one organisation and book."""

    def __init__(self, org, book):
        self.org, self.book = org, book

    def __enter__(self):
        self._o = db.as_org(self.org).__enter__()
        self._b = db.set_current_business(self.book)
        return db.get_db_client()

    def __exit__(self, *exc):
        db.reset_current_business(self._b)
        self._o.__exit__(*exc)


def _has_audit(audits, payment, customer_name):
    """A payment that really updated its loan has a PAYMENT_RECORDED audit entry written right after it."""
    created = _ts(payment.get("created_at"))
    prefix = f"₹{payment.get('amount')} collected from {customer_name}"
    for a in audits:
        if a.get("action") == "PAYMENT_RECORDED" and str(a.get("detail", "")).startswith(prefix):
            at = _ts(a.get("created_at"))
            if created is None or (at and timedelta(0) <= at - created <= AUDIT_WINDOW):
                return True
    return False


def find_unapplied(since):
    """[(org, book, payment, loan)] for payments made since `since` whose loan totals never included them."""
    found = []
    for org in identity.list_orgs(active_only=False):
        for book in _books(org["id"]):
            with _Scope(org["id"], book) as client:
                fresh = [d.to_dict() for d in client.collection("loan_payments").get()]
                fresh = [p for p in fresh if (_ts(p.get("created_at")) or since) >= since and not p.get("repair")]
                if not fresh:
                    continue
                audits = [d.to_dict() for d in client.collection("audit_log").get()]
                loans = {d.id: d.to_dict() for d in client.collection("loans").get()}
                for p in fresh:
                    loan = loans.get(p.get("loan_id"), {})
                    if not _has_audit(audits, p, loan.get("customer_name", "")):
                        found.append((org["id"], book, p, loan))
    return found


def find_suspect_merges(since):
    """Kept borrowers whose amount grew without a successful merge (the other borrower may be counted twice)."""
    found = []
    for org in identity.list_orgs(active_only=False):
        for book in _books(org["id"]):
            with _Scope(org["id"], book) as client:
                audits = [d.to_dict() for d in client.collection("audit_log").get()]
                merged = {a.get("detail", "").rsplit(" into ", 1)[-1] for a in audits if a.get("action") == "LOAN_MERGED"}
                for d in client.collection("loans").get():
                    loan = d.to_dict()
                    if d.id in merged or (_ts(loan.get("updated_at")) or since) < since:
                        continue
                    created = [a for a in audits if a.get("action") == "LOAN_CREATED"
                               and f"account={loan.get('account_number')}" in str(a.get("detail", ""))]
                    for a in created:
                        try:
                            original = float(str(a["detail"]).split("₹", 1)[1].split(" ", 1)[0])
                        except (IndexError, ValueError):
                            continue
                        if _money(loan.get("loan_amount")) > _money(original):
                            found.append((org["id"], book, d.id, loan.get("customer_name"), original, loan.get("loan_amount")))
    return found


def keep(org, book, payment, loan):
    """Count a real payment: add it to its loan's totals exactly as recording it would have."""
    with _Scope(org, book) as client:
        ref = client.collection("loans").document(payment["loan_id"])
        current = ref.get().to_dict() or {}
        amount = _money(payment.get("amount"))
        due, collected = _money(current.get("due_amount")), _money(current.get("collected_amount")) + amount
        pending = _money(due - collected)
        paid_day = amount > 0
        changes = {
            "collected_amount": _money(collected), "pending_amount": pending,
            "total_days_paid": int(current.get("total_days_paid", 0) or 0) + (1 if paid_day else 0),
            "total_days_not_paid": int(current.get("total_days_not_paid", 0) or 0) + (0 if paid_day else 1),
            "updated_at": datetime.now(timezone.utc).isoformat(), "updated_by": "repair_payments.py",
        }
        if not (current.get("is_deleted") or current.get("status") in {"deleted", "merged"}):
            changes["status"] = "closed" if pending <= 0 else "active"
        with db.atomic(book):
            ref.update(changes)
            client.collection("loan_payments").document(payment["id"]).update(
                {"repair": "kept", "repaired_at": datetime.now(timezone.utc).isoformat()})
            client.collection("audit_log").add({
                "actor": "repair_payments.py", "action": "PAYMENT_RECORDED",
                "detail": f"₹{payment.get('amount')} collected from {loan.get('customer_name', '')} by "
                          f"{payment.get('collector_name')} (applied by repair; payment {payment['id']})",
                "created_at": datetime.now(timezone.utc).isoformat()})
        return changes


def discard(org, book, payment, loan):
    """Remove a failed attempt / duplicate row. The loan totals never included it, so they stay as they are."""
    with _Scope(org, book) as client:
        with db.atomic(book):
            client.collection("loan_payments").document(payment["id"]).delete()
            client.collection("audit_log").add({
                "actor": "repair_payments.py", "action": "PAYMENT_DISCARDED",
                "detail": f"Removed unapplied ₹{payment.get('amount')} row for {loan.get('customer_name', '')} "
                          f"by {payment.get('collector_name')} (payment {payment['id']}, created {payment.get('created_at')})",
                "created_at": datetime.now(timezone.utc).isoformat()})


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--since", default=DEFAULT_SINCE, help=f"only rows created at/after this time (default {DEFAULT_SINCE})")
    ap.add_argument("--keep", action="append", default=[], metavar="PAYMENT_ID")
    ap.add_argument("--discard", action="append", default=[], metavar="PAYMENT_ID")
    args = ap.parse_args()
    since = _ts(args.since)
    if since is None:
        sys.exit("--since must be an ISO date/time, e.g. 2026-12-22T00:00:00+05:30")
    if set(args.keep) & set(args.discard):
        sys.exit("A payment can't be both kept and discarded.")

    print(f"Storage: {db.get_backend_name()}  |  looking at rows created since {since.isoformat()}\n")
    rows = find_unapplied(since)
    by_id = {p["id"]: (org, book, p, loan) for org, book, p, loan in rows}

    if not (args.keep or args.discard):
        if not rows:
            print("No unapplied payment rows found.")
        current = None
        for org, book, p, loan in sorted(rows, key=lambda r: (r[0], r[1], r[2].get("loan_id", ""), r[2].get("created_at", ""))):
            head = (org, book, p.get("loan_id"))
            if head != current:
                current = head
                print(f"\n{org} / {book} / {loan.get('customer_name', '?')} (A/C {loan.get('account_number', '?')}, loan {p.get('loan_id')})"
                      f"  collected ₹{_money(loan.get('collected_amount')):,.2f}  pending ₹{_money(loan.get('pending_amount')):,.2f}")
            print(f"   payment {p['id']}  ₹{_money(p.get('amount')):,.2f}  {p.get('payment_method')}  by {p.get('collector_name')}"
                  f"  date {p.get('payment_date')}  saved {p.get('created_at')}")
        merges = find_suspect_merges(since)
        if merges:
            print("\nPossible half-finished merges (the kept borrower's amount grew, but no merge was recorded):")
            for org, book, loan_id, name, original, now in merges:
                print(f"   {org} / {book} / {name} (loan {loan_id}): created at ₹{original:,.0f}, now ₹{_money(now):,.0f}")
            print("   Check these by hand: the other borrower may still be active and counted twice.")
        if rows:
            print("\nNothing was changed. For each row: --keep <id> if it is a real payment, --discard <id> if it is a duplicate"
                  " or a failed attempt. Rows of the same loan saved seconds apart are usually retries of ONE payment.")
        return

    unknown = [i for i in args.keep + args.discard if i not in by_id]
    if unknown:
        sys.exit(f"Not an unapplied row (already counted, already repaired, or wrong id): {', '.join(unknown)}")
    for pid in args.keep:
        org, book, p, loan = by_id[pid]
        changes = keep(org, book, p, loan)
        print(f"kept     {pid}: {loan.get('customer_name')} now collected ₹{changes['collected_amount']:,.2f}, pending ₹{changes['pending_amount']:,.2f}")
    for pid in args.discard:
        org, book, p, loan = by_id[pid]
        discard(org, book, p, loan)
        print(f"discarded {pid}: ₹{_money(p.get('amount')):,.2f} row for {loan.get('customer_name')} removed (totals unchanged)")


if __name__ == "__main__":
    main()
