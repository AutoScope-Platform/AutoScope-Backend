"""Branded e-mails: the code and notice layouts, and the logo travelling inside the message."""

from email import message_from_bytes
from unittest.mock import patch

from app.integrations import email_templates
from app.integrations.messaging import SmtpEmail


def test_code_email_shows_the_code_and_what_it_is_for():
    subject, text, html = email_templates.code_email("482913", 10, "password_reset")
    assert subject == "482913 is your AutoScope code"
    assert "482913" in text and "reset your password" in text
    assert "482913" in html and "cid:autoscope-logo" in html and "10 minutes" in html


def test_notice_email_escapes_user_text():
    text, html = email_templates.notice_email("New offer", "Ada <script> offered N5,000")
    assert "Ada <script>" in text
    assert "<script>" not in html and "Ada &lt;script&gt;" in html


def test_smtp_attaches_the_logo_inline(monkeypatch):
    settings = type(
        "S",
        (),
        {
            "smtp_host": "smtp.test",
            "smtp_port": 587,
            "smtp_user": "u",
            "smtp_password": "p",
            "email_from": "AutoScope <no-reply@autoscope.ng>",
        },
    )()
    _subject, text, html = email_templates.code_email("123456", 10, "login")
    with patch("app.integrations.messaging.smtplib.SMTP") as smtp:
        SmtpEmail(settings).send("ada@example.com", "Code", text, html)
    sent = smtp.return_value.__enter__.return_value.send_message.call_args[0][0]
    parsed = message_from_bytes(sent.as_bytes())
    images = [p for p in parsed.walk() if p.get_content_type() == "image/png"]
    assert len(images) == 1 and images[0]["Content-ID"] == "<autoscope-logo>"
    assert {p.get_content_type() for p in parsed.walk()} >= {"text/plain", "text/html"}
