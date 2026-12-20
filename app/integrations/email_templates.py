"""Branded HTML for AutoScope e-mails (codes and notifications).

Built for e-mail clients, not browsers: tables, inline styles, web-safe fonts and no CSS
they would strip. The logo travels inside the message (`cid:autoscope-logo`, attached by
the SMTP driver), so it shows without depending on a public image address.
Every e-mail also has a plain-text part for clients that don't show HTML.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

LOGO_CID = "autoscope-logo"
LOGO_PATH = Path(__file__).with_name("email_logo.png")

PURPLE = "#5B1FE0"
PURPLE_DEEP = "#3A0FA8"
ORANGE = "#DC500A"
PEACH = "#FFF1E8"
INK = "#1C1530"
MUTED = "#6B6480"
LINE = "#ECE8F5"
GROUND = "#F6F4FB"
FONT = "'Outfit','Segoe UI',Helvetica,Arial,sans-serif"

CODE_INTROS = {
    "verify_contact": "Use this code to confirm your email address.",
    "login": "Use this code to finish signing in.",
    "password_reset": "Use this code to reset your password.",
    "account_erasure": "Use this code to confirm you want to delete your AutoScope account.",
}


def _layout(preheader: str, content: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><title>AutoScope</title></head>
<body style="margin:0;padding:0;background:{GROUND};">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">{escape(preheader)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{GROUND};">
<tr><td align="center" style="padding:32px 16px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;border-radius:20px;overflow:hidden;border:1px solid {LINE};">
<tr><td style="background:{PURPLE};background-image:linear-gradient(135deg,{PURPLE},{PURPLE_DEEP});padding:22px 28px;">
<table role="presentation" cellpadding="0" cellspacing="0"><tr>
<td style="background:#ffffff;border-radius:12px;padding:5px;line-height:0;"><img src="cid:{LOGO_CID}" width="34" height="34" alt="" style="display:block;border:0;"></td>
<td style="padding-left:12px;font-family:{FONT};font-size:21px;font-weight:700;color:#ffffff;letter-spacing:-0.2px;">AutoScope</td>
</tr></table></td></tr>
<tr><td style="padding:32px 28px 8px;font-family:{FONT};color:{INK};">{content}</td></tr>
<tr><td style="padding:24px 28px 28px;font-family:{FONT};font-size:12px;line-height:18px;color:{MUTED};border-top:1px solid {LINE};">
AutoScope: cars, parts, mechanics, towing and insurance in one place.<br>
This is an automatic email, so replies aren't read. For help, open Support in the AutoScope app.
</td></tr>
</table></td></tr></table></body></html>"""


def code_email(code: str, minutes: int, purpose: str) -> tuple[str, str, str]:
    """(subject, plain text, html) for a one-time code."""
    intro = CODE_INTROS.get(purpose, "Use this code to continue in AutoScope.")
    subject = f"{code} is your AutoScope code"
    text = (
        f"{intro}\n\n{code}\n\nIt expires in {minutes} minutes. Never share it with anyone, "
        "including AutoScope staff.\n\nIf you didn't ask for this code, you can ignore this email."
    )
    content = f"""
<h1 style="margin:0 0 8px;font-size:22px;line-height:28px;font-weight:700;">Your code</h1>
<p style="margin:0 0 24px;font-size:15px;line-height:22px;color:{MUTED};">{escape(intro)}</p>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
<td align="center" style="background:{PEACH};border-radius:14px;padding:20px 12px;font-family:'Courier New',monospace;font-size:34px;font-weight:700;letter-spacing:10px;color:{ORANGE};">{escape(code)}</td>
</tr></table>
<p style="margin:20px 0 8px;font-size:14px;line-height:21px;">It expires in {minutes} minutes. Never share it with anyone, including AutoScope staff.</p>
<p style="margin:0 0 16px;font-size:14px;line-height:21px;color:{MUTED};">If you didn't ask for this code, you can ignore this email. Your account is safe.</p>"""
    return subject, text, _layout(f"{code} is your code. It expires in {minutes} minutes.", content)


def notice_email(title: str, body: str) -> tuple[str, str]:
    """(plain text, html) for a notification. The subject is the title."""
    text = f"{title}\n\n{body}\n\nOpen the AutoScope app to see more."
    paragraphs = "".join(
        f'<p style="margin:0 0 14px;font-size:15px;line-height:23px;">{escape(p)}</p>'
        for p in body.split("\n")
        if p.strip()
    )
    content = f"""
<h1 style="margin:0 0 14px;font-size:22px;line-height:28px;font-weight:700;">{escape(title)}</h1>
{paragraphs}
<p style="margin:6px 0 16px;font-size:14px;line-height:21px;color:{MUTED};">Open the AutoScope app to see more.</p>"""
    return text, _layout(body[:120], content)
