"""Optional e-mail. Without SMTP_* settings nothing is sent and the call only reports that."""
import logging
import smtplib
from email.message import EmailMessage

from ..config import get_settings

log = logging.getLogger("ogfs.mail")


def send_mail(to: str, subject: str, body: str) -> bool:
    s = get_settings()
    if not s.smtp_enabled:
        log.info("E-mail not configured; not sent: %s", subject)
        return False
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, f"[Odisha Grid] {subject}"
    msg.set_content(body)
    try:
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
            smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password or "")
            smtp.send_message(msg)
        return True
    except Exception as e:                       # never let e-mail failure break the request
        log.warning("E-mail to %s failed: %s", to, e)
        return False
