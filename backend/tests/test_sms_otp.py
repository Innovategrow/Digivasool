"""Login OTP delivery: cheap OTP route first, Quick SMS while that route is not enabled."""
import os
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services import sms  # noqa: E402


@pytest.fixture
def calls(monkeypatch):
    monkeypatch.setenv("FAST2SMS_API_KEY", "k")
    monkeypatch.setenv("OTP_DEV_MODE", "false")
    made, answers = [], {}

    def fake(api_key, params):
        made.append(params["route"])
        return answers.get(params["route"], "")
    monkeypatch.setattr(sms, "_fast2sms", fake)
    return made, answers


def test_uses_the_otp_route_when_it_works(calls):
    made, _ = calls
    sms.send_otp_sms("+91 96888 33017", "123456")
    assert made == ["otp"]


def test_falls_back_to_quick_sms_while_the_otp_route_is_blocked(calls):
    made, answers = calls
    answers["otp"] = "Before using OTP Message API, complete website verification."
    sms.send_otp_sms("9688833017", "123456")
    assert made == ["otp", "q"]


def test_tells_the_user_when_both_routes_fail(calls):
    made, answers = calls
    answers["otp"] = "verification needed"
    answers["q"] = "recharge 100 INR first"
    with pytest.raises(HTTPException) as e:
        sms.send_otp_sms("9688833017", "123456")
    assert e.value.status_code == 503 and made == ["otp", "q"]
