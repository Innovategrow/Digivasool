from __future__ import annotations

"""
Disbursement SMS templates in multiple Indian languages.

No paid SMS gateway is configured for this project (see backend/.env.example —
only a commented-out Twilio placeholder exists), so messages are delivered via
an `sms:` deep link that opens the phone's own messaging app with the text
pre-filled, the same pattern already used for the WhatsApp confirmations in
main.py. Tapping "Send SMS" sends it for free over the collector/admin's own
number. To switch to silent, fully-automatic delivery later, plug a real
gateway (Twilio / MSG91 / Fast2SMS) into `queue_disbursement_sms` below and
call it from main.py instead of only returning the deep link.
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException

SUPPORTED_LANGUAGES = {
    "en": "English",
    "hi": "Hindi",
    "ta": "Tamil",
    "te": "Telugu",
    "kn": "Kannada",
    "ml": "Malayalam",
}

DEFAULT_LANGUAGE = "en"

# {name}, {account_number}, {loan_amount}, {cash_disbursed} placeholders, then the repayment clause below
_TEMPLATES = {
    "en": "Dear {name}, your loan of Rs.{loan_amount} has been disbursed. "
          "Cash handed over: Rs.{cash_disbursed}. Your Account No: {account_number}. {repayment} - DigiVasool",
    "hi": "प्रिय {name}, आपका Rs.{loan_amount} का लोन जारी कर दिया गया है। "
          "नकद राशि: Rs.{cash_disbursed}. आपका खाता संख्या: {account_number}. {repayment} - DigiVasool",
    "ta": "அன்புள்ள {name}, உங்கள் Rs.{loan_amount} கடன் வழங்கப்பட்டது. "
          "கையில் தரப்பட்ட தொகை: Rs.{cash_disbursed}. உங்கள் கணக்கு எண்: {account_number}. {repayment} - DigiVasool",
    "te": "ప్రియమైన {name}, మీ Rs.{loan_amount} రుణం మంజూరు చేయబడింది. "
          "చేతికి ఇచ్చిన నగదు: Rs.{cash_disbursed}. మీ ఖాతా సంఖ్య: {account_number}. {repayment} - DigiVasool",
    "kn": "ಪ್ರಿಯ {name}, ನಿಮ್ಮ Rs.{loan_amount} ಸಾಲವನ್ನು ವಿತರಿಸಲಾಗಿದೆ. "
          "ಕೈಗೆ ನೀಡಿದ ನಗದು: Rs.{cash_disbursed}. ನಿಮ್ಮ ಖಾತೆ ಸಂಖ್ಯೆ: {account_number}. {repayment} - DigiVasool",
    "ml": "പ്രിയ {name}, നിങ്ങളുടെ Rs.{loan_amount} വായ്പ വിതരണം ചെയ്തു. "
          "കൈയിൽ നൽകിയ തുക: Rs.{cash_disbursed}. നിങ്ങളുടെ അക്കൗണ്ട് നമ്പർ: {account_number}. {repayment} - DigiVasool",
}

# The repayment clause states the instalment AND, separately, the full amount due by the final date, so a
# borrower never reads "Rs.200 by <final date>" as the whole repayment.
#   installment: "<label>: Rs.<amount> <how often>, "   full: "<full amount> Rs.<total> <by date>."
_REPAYMENT = {
    "en": {"label": "Repayment", "full": "full amount Rs.{total} by {due}.", "full_only": "Repay the full amount Rs.{total} by {due}.",
           "freq": {"daily": "per day", "weekly": "per week", "monthly": "per month", "custom": "per instalment"}},
    "hi": {"label": "चुकौती", "full": "पूरी राशि Rs.{total} {due} तक।", "full_only": "पूरी राशि Rs.{total} {due} तक चुकाएं।",
           "freq": {"daily": "प्रतिदिन", "weekly": "प्रति सप्ताह", "monthly": "प्रति माह", "custom": "प्रति किस्त"}},
    "ta": {"label": "திருப்பிச் செலுத்துதல்", "full": "முழுத் தொகை Rs.{total} {due} க்குள்.",
           "full_only": "முழுத் தொகை Rs.{total} ஐ {due} க்குள் செலுத்தவும்.",
           "freq": {"daily": "தினமும்", "weekly": "வாரந்தோறும்", "monthly": "மாதந்தோறும்", "custom": "ஒவ்வொரு தவணைக்கும்"}},
    "te": {"label": "తిరిగి చెల్లింపు", "full": "మొత్తం Rs.{total} {due} లోపు.", "full_only": "మొత్తం Rs.{total} ను {due} లోపు చెల్లించండి.",
           "freq": {"daily": "ప్రతిరోజూ", "weekly": "ప్రతి వారం", "monthly": "ప్రతి నెల", "custom": "ప్రతి వాయిదాకు"}},
    "kn": {"label": "ಮರುಪಾವತಿ", "full": "ಪೂರ್ಣ ಮೊತ್ತ Rs.{total} {due} ರೊಳಗೆ.", "full_only": "ಪೂರ್ಣ ಮೊತ್ತ Rs.{total} ಅನ್ನು {due} ರೊಳಗೆ ಪಾವತಿಸಿ.",
           "freq": {"daily": "ಪ್ರತಿದಿನ", "weekly": "ಪ್ರತಿ ವಾರ", "monthly": "ಪ್ರತಿ ತಿಂಗಳು", "custom": "ಪ್ರತಿ ಕಂತಿಗೆ"}},
    "ml": {"label": "തിരിച്ചടവ്", "full": "മുഴുവൻ തുക Rs.{total} {due} നകം.", "full_only": "മുഴുവൻ തുക Rs.{total} {due} നകം അടയ്ക്കുക.",
           "freq": {"daily": "ദിവസവും", "weekly": "ആഴ്ചതോറും", "monthly": "മാസംതോറും", "custom": "ഓരോ ഗഡുവിനും"}},
}


def _repayment_clause(language: str, installment: float, frequency: str, total: float, due_date: str) -> str:
    parts = _REPAYMENT.get(language, _REPAYMENT[DEFAULT_LANGUAGE])
    total_text, due = f"{total:,.0f}", due_date or "-"
    if installment and installment > 0:
        how_often = parts["freq"].get(frequency or "monthly", parts["freq"]["custom"])
        return f"{parts['label']}: Rs.{installment:,.0f} {how_often}, " + parts["full"].format(total=total_text, due=due)
    return parts["full_only"].format(total=total_text, due=due)


def build_disbursement_sms(
    *,
    language: str,
    name: str,
    account_number: str,
    loan_amount: float,
    cash_disbursed: float,
    installment: float,
    due_date: str,
    frequency: str = "monthly",
    total_due: float | None = None,
) -> str:
    """Render the post-disbursement SMS in the borrower's preferred Indian language."""
    template = _TEMPLATES.get(language, _TEMPLATES[DEFAULT_LANGUAGE])
    return template.format(
        name=name,
        account_number=account_number,
        loan_amount=f"{loan_amount:,.0f}",
        cash_disbursed=f"{cash_disbursed:,.0f}",
        repayment=_repayment_clause(language, installment, frequency,
                                    loan_amount if total_due is None else total_due, due_date),
    )


def queue_disbursement_sms(phone: str, message: str) -> None:
    """Placeholder for a real SMS gateway (Twilio / MSG91 / Fast2SMS) integration."""
    print("Queued disbursement SMS ->", phone, ":", message)


def queue_disbursement_sms_batch(messages: list[tuple[str, str]]) -> None:
    """Send every (phone, message) pair concurrently so the admin copy never waits on the borrower's."""
    if not messages:
        return
    with ThreadPoolExecutor(max_workers=len(messages)) as pool:
        list(pool.map(lambda pm: queue_disbursement_sms(*pm), messages))


def _fast2sms(api_key: str, params: dict) -> str:
    """One Fast2SMS bulkV2 call. Returns "" on success, otherwise Fast2SMS's own reason."""
    request = urllib.request.Request(
        f"https://www.fast2sms.com/dev/bulkV2?{urllib.parse.urlencode(params)}",
        headers={"authorization": api_key, "cache-control": "no-cache"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        return "" if result.get("return") else str(result.get("message") or result)
    except urllib.error.HTTPError as exc:  # keep Fast2SMS's reason (bad key, no balance, route not enabled)
        try:
            return f"{exc} {exc.read().decode('utf-8', 'replace')[:300]}"
        except Exception:
            return str(exc)
    except Exception as exc:  # network error, timeout, bad JSON
        return str(exc)


_OTP_MESSAGES = {
    "login": "{otp} is your DigiVasool login code. It is valid for 5 minutes. Do not share it with anyone.",
    # Sent while a lender registers the borrower. Worded so it is never mistaken for a login code.
    "verify": "{otp} is the code to confirm your mobile number with your lender on DigiVasool. "
              "This is NOT a login code. Valid for 5 minutes.",
}


def send_otp_sms(phone: str, otp: str, purpose: str = "login") -> None:
    """Deliver a login OTP through Fast2SMS.

    Tries the cheap "otp" route first; Fast2SMS only opens it after website verification. While it is
    unavailable, falls back to the "q" (Quick SMS) route, which needs one wallet recharge of 100 INR.
    Needs FAST2SMS_API_KEY in the environment. Without a key the OTP is only printed to the server log,
    which is fine for OTP_DEV_MODE testing; with OTP_DEV_MODE off a missing key or a gateway failure
    raises a 503 so the user is told instead of waiting for an SMS that never comes.
    """
    api_key = os.environ.get("FAST2SMS_API_KEY", "").strip()
    dev_mode = os.environ.get("OTP_DEV_MODE", "").strip().lower() in {"1", "true", "yes", "on"}
    if not api_key:
        if not dev_mode:
            raise HTTPException(status_code=503, detail="SMS service is not configured. Contact the admin.")
        print(f"[dev] Login OTP for {phone}: {otp}")  # only ever printed in OTP_DEV_MODE
        return

    digits = "".join(ch for ch in phone if ch.isdigit())
    number = digits[-10:]  # Fast2SMS takes the 10-digit Indian number
    otp_error = _fast2sms(api_key, {"route": "otp", "variables_values": otp, "numbers": number})
    if not otp_error:
        return
    message = _OTP_MESSAGES.get(purpose, _OTP_MESSAGES["login"]).format(otp=otp)
    quick_error = _fast2sms(api_key, {"route": "q", "message": message, "numbers": number, "flash": "0"})
    if not quick_error:
        return
    print(f"Fast2SMS OTP to {phone} failed. otp route: {otp_error} | quick route: {quick_error}")
    if not dev_mode:
        raise HTTPException(status_code=503, detail="Could not send the OTP SMS. Please try again.")
