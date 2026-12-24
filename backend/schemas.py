import re
from datetime import date as _date, datetime as _datetime
from typing import Any, Literal, Optional, List, Dict

from pydantic import BaseModel, Field, field_validator

LanguageCode = Literal["en", "hi", "ta", "te", "kn", "ml"]

_PHONE_RE = re.compile(r"^\+?[0-9]{10,15}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MAX_PHOTO_CHARS = 3_000_000  # ~2 MB image as a data URL
_MAX_AMOUNT = 100_000_000     # ₹10 crore: anything above is a typing mistake

_TEXT_LIMITS = {
    "customer_address": 300, "guarantor_address": 300, "shop_name": 120,
    "zone": 80, "guarantor_name": 100, "customer_email": 120,
}


def _clean_phone(value: Optional[str], label: str, login: bool = False) -> Optional[str]:
    """Tidy a phone number. Indian trunk/international prefixes (0, 0091) are dropped so the same person
    always has the same number. Numbers people sign in with (`login=True`) must be 10-digit Indian mobiles."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return ""
    compact = re.sub(r"[\s\-().]", "", value)
    if compact.startswith("0091") and len(compact) == 14:
        compact = "+91" + compact[4:]
    elif compact.startswith("0") and len(compact) == 11 and compact.isdigit():
        compact = compact[1:]
    if not _PHONE_RE.match(compact):
        raise ValueError(f"{label} must be a valid mobile number (10-15 digits)")
    if login:
        digits = compact.lstrip("+")
        if len(digits) == 12 and digits.startswith("91"):
            digits = digits[2:]
        if len(digits) != 10:
            raise ValueError(f"{label} must be a 10-digit mobile number")
    return compact


def _clean_date(value: Any, label: str) -> str:
    """A calendar date as YYYY-MM-DD (a full ISO timestamp is cut to its date)."""
    text = str(value or "").strip()
    try:
        return _date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        raise ValueError(f"{label} must be a date like 2026-12-31")


def _clean_timestamp(value: Any, label: str) -> Optional[str]:
    """An ISO date or date-time, kept as sent (so its time zone is preserved). Empty means "now"."""
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip()
    try:
        _datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{label} must be a date/time like 2026-12-31T10:30:00")
    return text


def _clean_person_name(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


class BorrowerFieldsMixin:
    """Shared validation for borrower profile fields (used on create and edit)."""

    @field_validator("customer_name", mode="before", check_fields=False)
    @classmethod
    def _v_name(cls, v):
        if v is None:
            return v
        v = str(v).strip()
        if len(v) < 2:
            raise ValueError("Full name must be at least 2 characters")
        if len(v) > 100:
            raise ValueError("Full name must be at most 100 characters")
        return v

    @field_validator("customer_phone", mode="before", check_fields=False)
    @classmethod
    def _v_phone(cls, v):
        return _clean_phone(v, "Primary mobile", login=True)   # the borrower signs in with it

    @field_validator("alternate_phone", mode="before", check_fields=False)
    @classmethod
    def _v_alt_phone(cls, v):
        return _clean_phone(v, "Alternate mobile")

    @field_validator("guarantor_phone", mode="before", check_fields=False)
    @classmethod
    def _v_guarantor_phone(cls, v):
        return _clean_phone(v, "Guarantor phone")

    @field_validator("customer_email", mode="before", check_fields=False)
    @classmethod
    def _v_email(cls, v):
        if v is None:
            return v
        v = str(v).strip()
        if v and not _EMAIL_RE.match(v):
            raise ValueError("Email address is not valid")
        return v

    @field_validator("aadhaar_number", mode="before", check_fields=False)
    @classmethod
    def _v_aadhaar(cls, v):
        if v is None:
            return v
        digits = re.sub(r"[\s\-]", "", str(v))
        if digits and not re.fullmatch(r"[0-9]{12}", digits):
            raise ValueError("Aadhaar number must be 12 digits")
        return digits

    @field_validator("photo_url", mode="before", check_fields=False)
    @classmethod
    def _v_photo(cls, v):
        if v is None:
            return v
        v = str(v)
        if len(v) > _MAX_PHOTO_CHARS:
            raise ValueError("Photo is too large. Please use a smaller image")
        if v and not (v.startswith("data:image/") or v.startswith("http") or v.startswith("/uploads/")):
            raise ValueError("Photo must be an image")
        return v

    @field_validator("signature_url", mode="before", check_fields=False)
    @classmethod
    def _v_signature(cls, v):
        if v is None:
            return v
        v = str(v)
        if len(v) > _MAX_PHOTO_CHARS:
            raise ValueError("Signature is too large")
        if v and not (v.startswith("data:image/") or v.startswith("http") or v.startswith("/uploads/")):
            raise ValueError("Signature must be an image")
        return v

    @field_validator("customer_address", "guarantor_address", "shop_name", "zone", "guarantor_name",
                     mode="before", check_fields=False)
    @classmethod
    def _v_text(cls, v, info):
        if v is None:
            return v
        v = str(v).strip()
        limit = _TEXT_LIMITS.get(info.field_name, 200)
        if len(v) > limit:
            raise ValueError(f"{info.field_name.replace('_', ' ').capitalize()} must be at most {limit} characters")
        return v


class TransactionCreate(BaseModel):
    customer_id: str
    customer_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    customer_phone: Optional[str] = None
    type: Literal["GAVE", "GOT"] = Field(..., description="Must be 'GAVE' or 'GOT'")
    amount: float = Field(..., gt=0)
    due_date: Optional[str] = None
    notes: Optional[str] = None
    interest_rate_monthly: Optional[float] = Field(
        default=None,
        ge=0,
        le=100,
        description="Monthly interest rate used only for admin-side lending views.",
    )


class CustomerCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    phone_number: Optional[str] = None


class ReminderScheduleEntry(BaseModel):
    transaction_id: str
    customer_id: str
    channel: Literal["whatsapp"]
    day_offset: int
    scheduled_for: str
    status: Literal["scheduled", "queued", "sent", "failed"] = "scheduled"


class DashboardSummaryResponse(BaseModel):
    you_will_give: float
    you_will_get: float
    active_lending_count: int
    active_loans: int
    today_collected: float
    collector_breakdown: List[Dict[str, Any]]
    reminder_day_offsets: List[int]


class TransactionResponse(BaseModel):
    status: str
    data: Dict[str, Any]
    reminders: List[ReminderScheduleEntry]


class AdminLendingRecord(BaseModel):
    transaction_id: str
    customer_id: str
    customer_name: str
    customer_phone: Optional[str] = None
    amount: float
    outstanding_amount: float
    interest_rate_monthly: float
    due_date: Optional[str] = None
    notes: Optional[str] = None
    reminder_schedule: List[ReminderScheduleEntry]


class VoiceToLedgerResponse(BaseModel):
    action: str
    amount: float
    name: str
    confidence: float


class LoanCreate(BorrowerFieldsMixin, BaseModel):
    customer_id: str
    customer_name: str
    customer_email: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_address: Optional[str] = None
    # New fields
    alternate_phone: Optional[str] = None
    shop_name: Optional[str] = None
    aadhaar_number: Optional[str] = None
    photo_url: Optional[str] = None
    # Terms & conditions must be accepted; the digital signature is optional
    terms_accepted: bool = False
    signature_url: Optional[str] = None
    zone: Optional[str] = None
    guarantor_name: Optional[str] = None
    guarantor_phone: Optional[str] = None
    guarantor_address: Optional[str] = None
    # Loan amounts
    loan_amount: float = Field(..., le=_MAX_AMOUNT)
    # Flat ₹ interest & fee breakdown (replaces interest_document + interest_rate_monthly %)
    monthly_interest_amount: float = Field(default=0.0, ge=0, le=_MAX_AMOUNT, description="Monthly interest in flat ₹ (not %)")
    field_visit_charge: float = Field(default=0.0, ge=0, le=_MAX_AMOUNT, description="Field visit / verification charge ₹")
    document_fee: float = Field(default=0.0, ge=0, le=_MAX_AMOUNT, description="Document fee ₹")
    processing_fee: float = Field(default=0.0, ge=0, le=_MAX_AMOUNT, description="Processing / admin fee ₹")
    # Dates & repayment
    start_date: str
    closing_date: str
    repayment_frequency: Literal["daily", "weekly", "monthly", "custom"] = "monthly"
    repayment_amount: Optional[float] = Field(default=0.0, ge=0, le=_MAX_AMOUNT)
    # Preferred language for the post-disbursement SMS
    preferred_language: LanguageCode = "en"
    # Collectors responsible for this borrower (1 to 3, by name)
    assigned_collectors: List[str] = Field(default_factory=list, max_length=3)

    @field_validator("start_date", mode="before")
    @classmethod
    def _v_start(cls, v):
        return _clean_date(v, "Start date")

    @field_validator("closing_date", mode="before")
    @classmethod
    def _v_closing(cls, v):
        return _clean_date(v, "Due date")


class LoanPaymentCreate(BaseModel):
    amount: float = Field(ge=0, le=_MAX_AMOUNT)
    # A late fee collected with this payment. Recorded separately: it never reduces the loan balance.
    penalty_amount: float = Field(default=0.0, ge=0, le=_MAX_AMOUNT)
    payment_method: Literal["Cash", "GPay"]
    payment_date: Optional[str] = None
    collector_name: Optional[str] = None
    collector_phone: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("payment_date", mode="before")
    @classmethod
    def _v_date(cls, v):
        return _clean_timestamp(v, "Payment date")


class LoanPaymentUpdate(BaseModel):
    amount: float = Field(ge=0, le=_MAX_AMOUNT)
    payment_method: Optional[Literal["Cash", "GPay"]] = None      # left out = keep the stored method
    penalty_amount: Optional[float] = Field(default=None, ge=0, le=_MAX_AMOUNT)
    payment_date: Optional[str] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("payment_date", mode="before")
    @classmethod
    def _v_date(cls, v):
        return _clean_timestamp(v, "Payment date")


class LoanPaymentRecord(BaseModel):
    id: str
    loan_id: str
    amount: float
    penalty_amount: Optional[float] = 0.0
    payment_method: str
    payment_date: str
    collector_name: Optional[str] = None
    collector_phone: Optional[str] = None
    notes: Optional[str] = None
    proof_url: Optional[str] = None
    proof_filename: Optional[str] = None
    created_at: Optional[str] = None
    created_by: Optional[str] = None


class LoanPaymentWithBorrower(LoanPaymentRecord):
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None


class LoanStatsResponse(BaseModel):
    total_days_paid: int
    total_days_not_paid: int
    total_paid_amount: float
    total_balance_due: float


class LoanRecord(BaseModel):
    id: str
    customer_id: str
    customer_name: str
    customer_email: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_address: Optional[str] = None
    # New fields
    alternate_phone: Optional[str] = None
    shop_name: Optional[str] = None
    aadhaar_number: Optional[str] = None
    photo_url: Optional[str] = None
    signature_url: Optional[str] = None
    photo_thumb: Optional[str] = None
    has_photo: bool = False
    has_signature: bool = False
    terms_accepted: bool = False
    terms_accepted_at: Optional[str] = None
    zone: Optional[str] = None
    guarantor_name: Optional[str] = None
    guarantor_phone: Optional[str] = None
    guarantor_address: Optional[str] = None
    # Unique borrower account number, assigned at disbursement
    account_number: Optional[str] = None
    preferred_language: Optional[str] = "en"
    assigned_collectors: List[str] = []
    # Accounts of those collectors. Used for permission checks only; never sent to the app (ids contain phones).
    assigned_collector_ids: List[str] = Field(default_factory=list, exclude=True)
    # Amounts
    loan_amount: float
    monthly_interest_amount: Optional[float] = 0.0
    field_visit_charge: Optional[float] = 0.0
    document_fee: Optional[float] = 0.0
    processing_fee: Optional[float] = 0.0
    due_amount: float
    collected_amount: float
    pending_amount: float
    penalty_collected: Optional[float] = 0.0   # late fees received; not part of collected / pending
    status: str
    previous_status: Optional[str] = None
    is_deleted: Optional[bool] = False
    deleted_at: Optional[str] = None
    deleted_by: Optional[str] = None
    created_by: Optional[str] = None
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None
    total_days_paid: int
    total_days_not_paid: int
    created_at: str
    start_date: Optional[str] = None
    closing_date: Optional[str] = None
    repayment_frequency: Optional[str] = "monthly"
    repayment_amount: Optional[float] = 0.0
    reminder_schedule: Optional[List[ReminderScheduleEntry]] = []
    book: Optional[str] = None   # set on a borrower's own loan list: which book (Finance, Fund, ...) holds it


class OTPRequest(BaseModel):
    contact: str  # mobile number
    role: Optional[str] = None  # ignored (older app versions sent it); the role comes from the memberships


class OTPVerify(BaseModel):
    contact: str
    otp: str
    role: Optional[str] = None


class SelectOrgRequest(BaseModel):
    selection_token: str
    organization_id: str
    role: Optional[str] = None


class SwitchOrgRequest(BaseModel):
    organization_id: str
    role: Optional[str] = None


class RegisterOrgRequest(BaseModel):
    registration_token: str
    organization_name: str = Field(..., min_length=2, max_length=80)
    admin_name: str = Field(..., min_length=2, max_length=100)


class AdminNotifyLink(BaseModel):
    name: str
    phone: str
    url: str


class WhatsAppLinks(BaseModel):
    notify_admin_urls: List[AdminNotifyLink] = []
    notify_borrower_url: Optional[str] = None
    message_preview: str


class SMSLinks(BaseModel):
    send_sms_url: Optional[str] = None
    admin_sms_url: Optional[str] = None
    message_preview: str
    language: str


class PaymentResponse(BaseModel):
    status: str
    data: Dict[str, Any]
    whatsapp: WhatsAppLinks
    payment: LoanPaymentRecord


class LoanCreateResponse(BaseModel):
    status: str
    data: LoanRecord
    sms: SMSLinks


class BorrowerOTPRequest(BaseModel):
    phone: str


class BorrowerOTPVerify(BaseModel):
    phone: str
    otp: str


class LoanMergeRequest(BaseModel):
    primary_loan_id: str
    secondary_loan_id: str


class LoanUpdate(BorrowerFieldsMixin, BaseModel):
    """Editable borrower profile fields. All optional — only fields the admin changed are sent.
    Financial fields (amounts, status, payments) are deliberately not editable here."""
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_address: Optional[str] = None
    alternate_phone: Optional[str] = None
    shop_name: Optional[str] = None
    aadhaar_number: Optional[str] = None
    photo_url: Optional[str] = None
    zone: Optional[str] = None
    guarantor_name: Optional[str] = None
    guarantor_phone: Optional[str] = None
    guarantor_address: Optional[str] = None
    preferred_language: Optional[LanguageCode] = None
    assigned_collectors: Optional[List[str]] = Field(default=None, max_length=3)


class ExpenseCreate(BaseModel):
    category: str = Field(..., min_length=1, max_length=60)
    amount: float = Field(..., gt=0, le=_MAX_AMOUNT)
    date: str
    description: Optional[str] = Field(default="", max_length=300)

    @field_validator("date", mode="before")
    @classmethod
    def _v_date(cls, v):
        return _clean_date(v, "Date")


class CapitalCreate(BaseModel):
    amount: float = Field(..., gt=0, le=_MAX_AMOUNT)
    date: str
    note: Optional[str] = Field(default="", max_length=300)

    @field_validator("date", mode="before")
    @classmethod
    def _v_date(cls, v):
        return _clean_date(v, "Date")


class StaffUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    phone: Optional[str] = None
    email: Optional[str] = None
    target: Optional[float] = Field(default=None, ge=0)

    @field_validator("name", mode="before")
    @classmethod
    def _v_name(cls, v):
        return _clean_person_name(v)

    @field_validator("phone", mode="before")
    @classmethod
    def _v_phone(cls, v):
        return None if v is None else _clean_phone(v, "Phone", login=True)


class StaffCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    role: Literal["admin", "manager", "collector"] = "collector"
    phone: Optional[str] = ""
    email: Optional[str] = ""
    target: float = Field(default=0, ge=0)

    @field_validator("name", mode="before")
    @classmethod
    def _v_name(cls, v):
        return _clean_person_name(v)

    @field_validator("phone", mode="before")
    @classmethod
    def _v_phone(cls, v):
        return _clean_phone(v, "Phone", login=True)


# ── Organisation details shown to borrowers (how to pay this lender) ───────────

_UPI_RE = re.compile(r"^[A-Za-z0-9.\-_]{2,256}@[A-Za-z][A-Za-z0-9.\-]{1,63}$")


class PaymentSettingsUpdate(BaseModel):
    upi_id: str = Field(default="", max_length=100)
    payee_name: str = Field(default="", max_length=80)
    contact_phone: str = Field(default="", max_length=20)

    @field_validator("upi_id", mode="before")
    @classmethod
    def _v_upi(cls, v):
        v = str(v or "").strip()
        if v and not _UPI_RE.match(v):
            raise ValueError("UPI ID must look like name@bank")
        return v

    @field_validator("payee_name", mode="before")
    @classmethod
    def _v_payee(cls, v):
        return str(v or "").strip()

    @field_validator("contact_phone", mode="before")
    @classmethod
    def _v_contact(cls, v):
        return _clean_phone(str(v or ""), "WhatsApp number", login=True) or ""


# ── Joining an existing organisation (needs approval) ─────────────────────────

class JoinRequestCreate(BaseModel):
    registration_token: str          # a register or select token: proof the phone passed OTP
    organization_code: str = Field(..., min_length=3, max_length=20)
    name: str = Field(..., min_length=2, max_length=100)

    @field_validator("name", mode="before")
    @classmethod
    def _v_name(cls, v):
        return _clean_person_name(v)


class CreateAnotherOrgRequest(BaseModel):
    """A signed-in person starts another organisation of their own (they become its owner)."""
    organization_name: str = Field(..., min_length=2, max_length=80)
    admin_name: Optional[str] = Field(default=None, min_length=2, max_length=100)

    @field_validator("organization_name", "admin_name", mode="before")
    @classmethod
    def _v_text(cls, v):
        return _clean_person_name(v)


class JoinAnotherRequest(BaseModel):
    """A signed-in person asks to join another organisation (an admin there must approve)."""
    organization_code: str = Field(..., min_length=3, max_length=20)
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)

    @field_validator("name", mode="before")
    @classmethod
    def _v_name(cls, v):
        return _clean_person_name(v)


class DeleteOrgRequest(BaseModel):
    confirm_name: str = Field(..., min_length=1, max_length=80)    # the organisation's name, typed by the owner


class RestoreOrgRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=300)


class JoinRequestApprove(BaseModel):
    role: Literal["collector", "admin"] = "collector"
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)

    @field_validator("name", mode="before")
    @classmethod
    def _v_name(cls, v):
        return _clean_person_name(v)


# ── Subscriptions ──────────────────────────────────────────────────────────────

class CreateOrderRequest(BaseModel):
    plan_type: str = Field(..., min_length=3, max_length=20)


class RenewRequest(BaseModel):
    plan_type: Optional[str] = Field(default=None, max_length=20)


class VerifyPaymentRequest(BaseModel):
    razorpay_order_id: str = Field(..., min_length=5, max_length=64)
    razorpay_payment_id: str = Field(..., min_length=5, max_length=64)
    razorpay_signature: str = Field(..., min_length=10, max_length=200)


class ExtendTrialRequest(BaseModel):
    days: int = Field(..., ge=1, le=365)
    reason: str = Field(..., min_length=3, max_length=300)


class SetSubscriptionStatusRequest(BaseModel):
    status: str = Field(..., pattern="^(trial|active|cancelled|grandfathered)$")
    end_at: Optional[str] = Field(default=None, max_length=40)
    reason: str = Field(..., min_length=3, max_length=300)
