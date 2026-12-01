"""Abuse protection: rate limits, duplicate-flood detection and auto-ban.

Built on the ``limits`` library (the engine behind Flask-Limiter), which is
framework-agnostic and supports shared storage (``redis://``, ``memcached://``,
``mongodb://``...) so bans can be shared across serverless instances.

Every violation emits a log line ``ABUSE ip=<ip> reason=<reason>`` that a
fail2ban filter can consume (see docs/abuse-protection.md).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from limits import RateLimitItem, RateLimitItemPerSecond, parse
from limits.storage import storage_from_string
from limits.strategies import MovingWindowRateLimiter
from loguru import logger


@dataclass(frozen=True)
class AbuseConfig:
    enabled: bool = True
    storage_uri: str = "memory://"
    per_ip: str | None = "60/minute"
    per_token: str | None = "120/minute"
    duplicate: str | None = "5/minute"  # same body from same IP
    auth_failures: str | None = "10/hour"  # wrong/missing token from same IP
    ban_after: int = 3  # violations within ban_window -> ban (0 disables auto-ban)
    ban_window: str = "10/hour"  # only the period is used; count comes from ban_after
    ban_seconds: int = 3600
    trust_forwarded_for: bool = False
    allowlist: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_dict(cls, d: dict | None) -> "AbuseConfig":
        d = dict(d or {})
        unknown = set(d) - set(cls.__dataclass_fields__)
        if unknown:
            from .config import ConfigError

            raise ConfigError(f"[abuse]: unknown keys {sorted(unknown)}")
        for k in ("per_ip", "per_token", "duplicate", "auth_failures"):
            if d.get(k) in ("", False):
                d[k] = None
        if "allowlist" in d:
            d["allowlist"] = tuple(d["allowlist"])
        cfg = cls(**d)
        cfg.validate()
        return cfg

    def validate(self) -> None:
        from .config import ConfigError

        for k in ("per_ip", "per_token", "duplicate", "auth_failures", "ban_window"):
            v = getattr(self, k)
            if v:
                try:
                    parse(v)
                except ValueError as e:
                    raise ConfigError(f"[abuse].{k}: invalid rate {v!r} ({e})") from e
        if self.ban_after < 0 or self.ban_seconds < 1:
            raise ConfigError("[abuse]: ban_after must be >= 0 and ban_seconds >= 1")


# Used for legacy configs (webhooks.txt / --webhooks): rate limiting only, no
# duplicate detection and no auto-ban, so existing clients that repeat the same
# alert are not locked out after upgrading.
LEGACY_ABUSE = AbuseConfig(per_ip="120/minute", per_token=None, duplicate=None, ban_after=0)


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    status: int = 200
    reason: str = ""


ALLOW = Verdict(True)


class AbuseGuard:
    def __init__(self, cfg: AbuseConfig):
        self.cfg = cfg
        self._limiter = MovingWindowRateLimiter(storage_from_string(cfg.storage_uri))
        self._items: dict[str, RateLimitItem | None] = {
            k: (parse(getattr(cfg, k)) if getattr(cfg, k) else None)
            for k in ("per_ip", "per_token", "duplicate", "auth_failures")
        }
        win = parse(cfg.ban_window)
        self._violation_item = type(win)(max(cfg.ban_after, 1), win.multiples)
        self._ban_item = RateLimitItemPerSecond(1, cfg.ban_seconds)

    # -- bans --------------------------------------------------------------
    def is_banned(self, ip: str) -> bool:
        return not self._limiter.test(self._ban_item, "ban", ip)

    def _violation(self, ip: str, reason: str) -> None:
        logger.warning("ABUSE ip={} reason={}", ip, reason)
        if self.cfg.ban_after == 0:
            return
        self._limiter.hit(self._violation_item, "violations", ip)
        if not self._limiter.test(self._violation_item, "violations", ip):  # N-th violation in window
            self._limiter.hit(self._ban_item, "ban", ip)
            logger.warning("ABUSE ip={} reason=banned seconds={}", ip, self.cfg.ban_seconds)

    def _over(self, kind: str, *keys: str) -> bool:
        item = self._items[kind]
        return item is not None and not self._limiter.hit(item, kind, *keys)

    # -- checks (called by core) -----------------------------------------
    def _skip(self, ip: str) -> bool:
        return not self.cfg.enabled or ip in self.cfg.allowlist

    def pre_auth(self, ip: str) -> Verdict:
        if self._skip(ip):
            return ALLOW
        if self.is_banned(ip):
            return Verdict(False, 403, "banned")
        if self._over("per_ip", ip):
            self._violation(ip, "per_ip")
            return Verdict(False, 429, "per_ip")
        return ALLOW

    def auth_failed(self, ip: str) -> None:
        if self._skip(ip):
            return
        if self._over("auth_failures", ip):
            self._violation(ip, "auth_failures")

    def post_auth(self, ip: str, token_name: str | None, body: bytes) -> Verdict:
        if self._skip(ip):
            return ALLOW
        if token_name and self._over("per_token", token_name):
            self._violation(ip, "per_token")
            return Verdict(False, 429, "per_token")
        if body:
            digest = hashlib.sha256(body).hexdigest()[:32]
            if self._over("duplicate", ip, digest):
                self._violation(ip, "duplicate")
                return Verdict(False, 429, "duplicate")
        return ALLOW
