from datetime import timedelta
from uuid import UUID

from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.db.models import now


PREVIEW_SECONDS = 900


def signer(settings):
    return URLSafeTimedSerializer(settings.preview_secret.get_secret_value(), salt="playspark-preview-v1")


def issue(settings, version):
    return signer(settings).dumps(str(version)), now() + timedelta(seconds=PREVIEW_SECONDS)


def permits(settings, ticket, version: UUID):
    try:
        return signer(settings).loads(ticket, max_age=PREVIEW_SECONDS) == str(version)
    except BadSignature:
        return False
