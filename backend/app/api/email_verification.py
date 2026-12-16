from datetime import timedelta
from email.message import EmailMessage
from secrets import randbelow
import smtplib
import ssl

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.common import ApiError
from app.db.models import EmailVerification, as_utc, now


CODE_SECONDS = 600
RESEND_SECONDS = 60
MAX_ATTEMPTS = 5
code_hasher = PasswordHasher()


def send_smtp_code(settings, email, code):
    if not settings.smtp_host or not settings.smtp_from:
        raise ApiError(503, "EMAIL_DELIVERY_UNAVAILABLE", "邮件发送服务尚未配置")
    message = EmailMessage()
    message["From"] = settings.smtp_from
    message["To"] = email
    message["Subject"] = "游念邮箱验证码"
    message.set_content(f"你的游念邮箱验证码是 {code}。验证码在 10 分钟内有效。")
    context = ssl.create_default_context()
    try:
        if settings.smtp_use_ssl:
            connection = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10, context=context)
        else:
            connection = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10)
        with connection as smtp:
            if not settings.smtp_use_ssl:
                smtp.starttls(context=context)
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password.get_secret_value())
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException):
        raise ApiError(503, "EMAIL_DELIVERY_UNAVAILABLE", "验证码暂时发送失败，请稍后重试") from None


def locked_challenge(db, email):
    return db.scalar(select(EmailVerification).where(
        EmailVerification.email_normalized == email,
    ).with_for_update())


def rate_limited():
    return ApiError(429, "EMAIL_CODE_RATE_LIMITED", "请稍后再获取验证码")


def issue_code(db, email, deliver):
    challenge = locked_challenge(db, email)
    sent_at = now()
    if challenge and as_utc(challenge.sent_at) + timedelta(seconds=RESEND_SECONDS) > sent_at:
        raise rate_limited()
    code = f"{randbelow(1_000_000):06d}"
    if challenge is None:
        challenge = EmailVerification(email_normalized=email)
        db.add(challenge)
    challenge.code_hash = code_hasher.hash(code)
    challenge.sent_at = sent_at
    challenge.expires_at = sent_at + timedelta(seconds=CODE_SECONDS)
    challenge.failed_attempts = 0
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise rate_limited() from None
    deliver(email, code)
    db.commit()


def consume_code(db, email, code):
    challenge = locked_challenge(db, email)
    error = ApiError(422, "EMAIL_CODE_INVALID", "验证码无效或已过期，请检查或重新获取")
    if challenge is None or as_utc(challenge.expires_at) <= now() or challenge.failed_attempts >= MAX_ATTEMPTS:
        raise error
    try:
        code_hasher.verify(challenge.code_hash, code)
    except (InvalidHashError, VerifyMismatchError):
        challenge.failed_attempts += 1
        db.commit()
        raise error from None
    db.delete(challenge)
