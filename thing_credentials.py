"""Protect Thing and channel configuration at the openHAB REST boundary."""

import re
from urllib.parse import quote

import requests

MASK = "***REDACTED***"

_SECRET_NAMES = {
    "auth",
    "authorization",
    "key",
    "pin",
    "pincode",
    "psk",
    "pwd",
    "bearer",
}
_SECRET_PARTS = (
    "password",
    "passwd",
    "passphrase",
    "secret",
    "token",
    "apikey",
    "privatekey",
    "accesskey",
    "authkey",
    "credential",
    "sessionkey",
    "signingkey",
)


def _sensitive_name(name):
    normalized = re.sub(r"[^a-z0-9]", "", name.lower())
    return normalized in _SECRET_NAMES or any(p in normalized for p in _SECRET_PARTS)


def _contains_named_secret(value):
    if isinstance(value, dict):
        return any(
            _sensitive_name(key) or _contains_named_secret(child)
            for key, child in value.items()
        )
    if isinstance(value, list):
        return any(_contains_named_secret(child) for child in value)
    return False


class ThingCredentials:
    """Reuse public type descriptions within one operation, never stored credentials."""

    def __init__(self, base_url, session):
        self.base_url = base_url
        self.session = session
        self.password_fields = {}

    def _declared_fields(self, endpoint, type_uid):
        """None means the schema is unavailable: mask the entire configuration."""
        key = (endpoint, type_uid)
        if not type_uid:
            return None
        if key not in self.password_fields:
            field = "parameters" if endpoint == "channel-types" else "configParameters"
            try:
                response = self.session.get(
                    f"{self.base_url}/rest/{endpoint}/{quote(type_uid, safe='')}",
                    timeout=5,
                )
                response.raise_for_status()
                params = response.json()[field]
                self.password_fields[key] = {
                    param["name"]
                    for param in params
                    if str(param.get("context")).lower() == "password"
                }
            except (requests.RequestException, KeyError, ValueError, TypeError):
                self.password_fields[key] = None
        return self.password_fields[key]

    def _masked_part(self, part, endpoint, type_key):
        masked = dict(part)
        for section in ("configuration", "properties"):
            fields = part.get(section)
            if not fields:
                continue
            declared = (
                self._declared_fields(endpoint, part.get(type_key))
                if section == "configuration"
                else set()
            )
            masked[section] = {
                name: (
                    MASK
                    if (
                        declared is None
                        or name in declared
                        or _sensitive_name(name)
                        or _contains_named_secret(value)
                    )
                    else value
                )
                for name, value in fields.items()
            }
        return masked

    def public_thing(self, stored):
        public = self._masked_part(stored, "thing-types", "thingTypeUID")
        public["channels"] = [
            self._masked_part(channel, "channel-types", "channelTypeUID")
            for channel in stored.get("channels", [])
        ]
        return public

    def _restore_part(self, incoming, stored, endpoint, type_key):
        public = self._masked_part(stored, endpoint, type_key)
        if endpoint == "channel-types":
            # openHAB replaces each submitted channel as a whole.
            for key in ("configuration", "properties", type_key):
                if key in public:
                    incoming.setdefault(key, public[key])
        for section in ("configuration", "properties"):
            if section not in incoming:
                continue
            fields = dict(incoming[section])
            masked_keys = {
                key for key, value in public.get(section, {}).items() if value == MASK
            }
            placeholders = {key for key, value in fields.items() if value == MASK}
            if placeholders - masked_keys:
                raise ValueError("No stored credential matches the placeholder")
            retained = (masked_keys - fields.keys()) | placeholders
            if retained and incoming.get(type_key, stored.get(type_key)) != stored.get(
                type_key
            ):
                raise ValueError("Cannot reuse a credential across types")
            fields.update({key: stored[section][key] for key in retained})
            incoming[section] = fields

    def prepare_write(self, payload, stored):
        """Resolve placeholders only against the same Thing/channel, section and key."""
        self._restore_part(payload, stored, "thing-types", "thingTypeUID")
        channels = {channel["uid"]: channel for channel in stored.get("channels", [])}
        for channel in payload.get("channels", []):
            original = channels.get(channel["uid"], {})
            self._restore_part(channel, original, "channel-types", "channelTypeUID")
        return payload
