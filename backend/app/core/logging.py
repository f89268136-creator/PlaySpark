from datetime import datetime, UTC
import json
import logging


def log(service, event, **fields):
    payload = dict(time=datetime.now(UTC).isoformat(), service=service, event=event, **fields)
    logging.getLogger("playspark").info(json.dumps(payload, ensure_ascii=False, default=str))


logging.getLogger("playspark").setLevel(logging.INFO)
if not logging.getLogger("playspark").handlers:
    logging.getLogger("playspark").addHandler(logging.StreamHandler())
