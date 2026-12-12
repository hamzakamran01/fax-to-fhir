"""Patient confirmation rules (F19): template, numbers, replies."""

from __future__ import annotations

import pytest

from faxfhir_core import confirmation as c

CLINIC = c.ClinicIdentity(name="Example Cardiology", phone="(413) 555-0199")


def test_message_names_the_clinic_and_callback_only() -> None:
    message = c.confirmation_message(CLINIC)
    assert message.startswith("Example Cardiology:")
    assert "(413) 555-0199" in message
    assert "STOP" in message
    assert len(message) <= c.MAX_SMS_LENGTH


def test_message_length_is_enforced() -> None:
    with pytest.raises(ValueError, match="message_too_long"):
        c.confirmation_message(c.ClinicIdentity(name="x" * 300, phone="1"))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("(413) 555-0142", "+14135550142"),
        ("1-413-555-0142 ext 9", "+14135550142"),
        ("555-0142", None),
        ("", None),
        (None, None),
    ],
)
def test_sms_number(raw: str | None, expected: str | None) -> None:
    assert c.sms_number(raw) == expected


@pytest.mark.parametrize(
    ("body", "reply"),
    [
        ("YES", c.Reply.CONFIRMED),
        ("yes please", c.Reply.CONFIRMED),
        (" Y ", c.Reply.CONFIRMED),
        ("STOP", c.Reply.OPTED_OUT),
        ("Stop all", c.Reply.OPTED_OUT),
        ("unsubscribe", c.Reply.OPTED_OUT),
        ("No", c.Reply.WRONG_NUMBER),
        ("wrong number", c.Reply.WRONG_NUMBER),
        ("Who is this?", c.Reply.OTHER),
        ("", c.Reply.OTHER),
        ("123", c.Reply.OTHER),
    ],
)
def test_parse_reply(body: str, reply: c.Reply) -> None:
    assert c.parse_reply(body) is reply


def test_stop_wins_over_yes_words_later_in_the_message() -> None:
    assert c.parse_reply("STOP yes") is c.Reply.OPTED_OUT
