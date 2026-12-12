"""Bounded Apple Web Push adapter. No automatic schedule.

Only hq_today_delivery's reviewed handoff should use this transport. No timer
messages, task content, URLs from payloads, retries, or subscription logging.
"""
import base64
import hmac
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from cryptography.hazmat.primitives.asymmetric.ec import derive_private_key, SECP256R1
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

import hq_timer_push as push

HARD_TIMEOUT_SECONDS = 4
NETWORK_TIMEOUT_SECONDS = 2
# No queued notification after a device comes back online much later.
TTL_SECONDS = 0


def _validated_key(private, public):
    raw = push._bytes(private, 32)
    key = derive_private_key(int.from_bytes(raw, "big"), SECP256R1())
    actual = base64.urlsafe_b64encode(key.public_key().public_bytes(
        Encoding.X962, PublicFormat.UncompressedPoint)).decode().rstrip("=")
    if not hmac.compare_digest(actual, push._point(public)):
        raise ValueError("Push key pair mismatch")
    return key


def _contact(value):
    if not isinstance(value, str) or len(value) > 254 or not re.fullmatch(
        r"mailto:[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}", value
    ):
        raise ValueError("Push contact required")
    return value


def _subscription(value):
    if not isinstance(value, dict) or set(value) != {"endpoint", "keys"}:
        raise ValueError("Invalid subscription")
    keys = value["keys"]
    if not isinstance(keys, dict) or set(keys) != {"p256dh", "auth"}:
        raise ValueError("Invalid subscription")
    push._bytes(keys["auth"], 16)
    return {"endpoint": push._endpoint(value["endpoint"]),
            "keys": {"p256dh": push._point(keys["p256dh"]), "auth": keys["auth"]}}


def _send_child(data):
    """One isolated HTTPS request; only the exit status leaves the child."""
    import requests
    from py_vapid import Vapid
    from pywebpush import webpush

    kind = data.get("kind", "today")
    if kind not in ("today", "today_test"):
        raise ValueError("Unsupported push type")
    subscription = _subscription(data["subscription"])
    key = _validated_key(data["private"], data["public"])
    contact = _contact(data["contact"])

    class NoRedirectSession(requests.Session):
        def post(self, url, **kwargs):
            # Never follow a provider redirect or accept an alternate endpoint.
            if url != subscription["endpoint"]:
                raise ValueError("Unexpected push destination")
            kwargs["allow_redirects"] = False
            return super().post(url, **kwargs)

    with NoRedirectSession() as session:
        session.trust_env = False
        session.mount("https://", requests.adapters.HTTPAdapter(max_retries=0))
        response = webpush(
            subscription, data=json.dumps({"kind": kind}, separators=(",", ":")), vapid_private_key=Vapid(key),
            vapid_claims={"sub": contact, "aud": "https://web.push.apple.com"},
            content_encoding="aes128gcm", ttl=TTL_SECONDS,
            timeout=NETWORK_TIMEOUT_SECONDS, requests_session=session,
            verbose=False)
        try:
            return response.status_code in (200, 201, 202)
        finally:
            response.close()


def configuration_status():
    """Allowlisted local readiness states; never return keys, contact or errors.

    This checks configuration only, not device consent, delivery or scheduling.
    No network or persistent writes.
    """
    if not all(os.environ.get(name, "").strip() for name in (
        "HQ_TIMER_PUSH_PUBLIC_KEY", "HQ_TODAY_PUSH_PRIVATE_KEY", "HQ_TODAY_PUSH_CONTACT"
    )):
        return "missing"
    try:
        _validated_key(os.environ.get("HQ_TODAY_PUSH_PRIVATE_KEY", ""), push.public_key())
        _contact(os.environ.get("HQ_TODAY_PUSH_CONTACT", ""))
    except (ValueError, TypeError):
        return "invalid"
    if os.environ.get("HQ_TODAY_PUSH_MANUAL_ENABLED") != "1":
        return "disabled"
    return "configured"


def make_transport(*, kind="today"):
    """Fail closed without explicit matching server-side configuration.

    Returning a callable does not contact Apple or reserve a daily attempt.
    No production configuration is changed by this module.
    """
    if kind not in ("today", "today_test"):
        return None
    private = os.environ.get("HQ_TODAY_PUSH_PRIVATE_KEY", "")
    public = push.public_key()
    contact = os.environ.get("HQ_TODAY_PUSH_CONTACT", "")
    try:
        _validated_key(private, public)
        _contact(contact)
    except (ValueError, TypeError):
        return None

    def transport(subscription, payload):
        if payload != {"kind": kind}:
            return False
        try:
            # Recheck the active public key before any process or network call.
            if public != push.public_key():
                return False
            data = {"subscription": _subscription(subscription),
                    "private": private, "public": public, "contact": contact, "kind": kind}
            # Secrets only via stdin; no inherited app environment, output or
            # exception text. A child timeout also bounds slow DNS/TLS/response.
            result = subprocess.run(
                [sys.executable, str(Path(__file__).resolve())],
                input=json.dumps(data).encode("ascii"), env={},
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=HARD_TIMEOUT_SECONDS, check=False)
            return result.returncode == 0
        except (ValueError, TypeError, OSError, subprocess.SubprocessError):
            return False

    return transport


def reviewed_transport():
    """Explicit deployment gate for the owner-requested manual handoff only.

    This does not enable a schedule or replace per-device consent.
    """
    if os.environ.get("HQ_TODAY_PUSH_MANUAL_ENABLED") != "1":
        return None
    return make_transport()


def reviewed_test_transport():
    """Test feature flag is independent of regular Today reminder delivery."""
    if os.environ.get("HQ_OWNER_PUSH_TEST_ENABLED") != "1":
        return None
    return make_transport(kind="today_test")


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(8193)
        if len(raw) > 8192:
            raise ValueError("Invalid input")
        accepted = _send_child(json.loads(raw))
    except Exception:
        accepted = False
    sys.exit(0 if accepted else 1)
