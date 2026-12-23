"""The temporary on-screen login code is limited to listed phones and switches itself off."""
from datetime import datetime, timedelta, timezone

import pytest

import tests.test_api as t  # noqa: F401  (sets up the SQLite test app and env)
import main


@pytest.fixture(autouse=True)
def sms_off(monkeypatch):
    monkeypatch.setattr(main, "OTP_DEV_MODE", False)
    monkeypatch.setattr(main, "send_otp_sms", lambda phone, otp: (_ for _ in ()).throw(RuntimeError("sms would be sent")))


def _day(n):
    return (datetime.now(timezone.utc).date() + timedelta(days=n)).isoformat()


def test_listed_phone_gets_the_code_on_screen(monkeypatch):
    monkeypatch.setenv("OTP_SCREEN_PHONES", "+91 96888 33017")
    monkeypatch.setenv("OTP_SCREEN_UNTIL", _day(3))
    body = main._otp_response("123456", "9688833017")
    assert body["dev_mode"] is True and body["dev_otp"] == "123456"


@pytest.mark.parametrize("phones,until", [
    ("9000000009", _day(3)),        # a different number
    ("9688833017", _day(-1)),       # expired
    ("9688833017", _day(30)),       # too far ahead: refused
    ("9688833017", "soon"),         # invalid date
    ("9688833017", ""),             # no date
])
def test_everyone_else_still_needs_sms(monkeypatch, phones, until):
    monkeypatch.setenv("OTP_SCREEN_PHONES", phones)
    monkeypatch.setenv("OTP_SCREEN_UNTIL", until)
    with pytest.raises(RuntimeError, match="sms would be sent"):
        main._otp_response("123456", "9688833017")
