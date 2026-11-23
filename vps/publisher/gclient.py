"""HTTP client có OAuth, tự refresh token và retry có kiểm soát."""
import logging
import random
import time

import requests

from .auth import get_creds, refresh

log = logging.getLogger("publisher")


class ApiError(Exception):
    def __init__(self, status: int, reason: str, message: str):
        super().__init__(f"HTTP {status} {reason}: {message}")
        self.status, self.reason, self.message = status, reason, message


class QuotaExceeded(ApiError):
    """Hết quota API hoặc chạm giới hạn upload của kênh trong ngày."""


QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded"}
RATE_REASONS = {"rateLimitExceeded", "userRateLimitExceeded"}


def error_reason(r: requests.Response):
    try:
        err = r.json().get("error", {})
        errs = err.get("errors") or [{}]
        return errs[0].get("reason", "") or err.get("status", ""), err.get("message", r.text[:300])
    except Exception:
        return "", r.text[:300]


def backoff(attempt: int) -> None:
    time.sleep(min(60, 2 ** attempt) + random.random())


class GoogleHttp:
    def __init__(self, account: str):
        self.account = account
        self.creds = get_creds(account)
        self.session = requests.Session()

    def auth_headers(self, extra=None) -> dict:
        if not self.creds.valid:
            refresh(self.account, self.creds)
        h = {"Authorization": f"Bearer {self.creds.token}"}
        if extra:
            h.update(extra)
        return h

    def raw(self, method, url, **kw) -> requests.Response:
        """Một request, không retry (dùng cho PUT chunk upload)."""
        headers = self.auth_headers(kw.pop("headers", None))
        return self.session.request(method, url, headers=headers, timeout=kw.pop("timeout", 300), **kw)

    def request(self, method, url, *, ok=(200, 201, 204), tries=6, timeout=120, headers=None, **kw):
        last = None
        for i in range(tries):
            try:
                r = self.session.request(method, url, headers=self.auth_headers(headers), timeout=timeout, **kw)
            except (requests.ConnectionError, requests.Timeout) as e:
                last = e
                log.warning("Mạng lỗi (%s), thử lại lần %d", e.__class__.__name__, i + 1)
                backoff(i)
                continue
            if r.status_code in ok:
                return r
            reason, msg = error_reason(r)
            if r.status_code == 401 and i == 0:
                refresh(self.account, self.creds)
                continue
            if reason in QUOTA_REASONS:
                raise QuotaExceeded(r.status_code, reason, msg)
            if r.status_code >= 500 or reason in RATE_REASONS or r.status_code == 429:
                last = ApiError(r.status_code, reason, msg)
                backoff(i)
                continue
            raise ApiError(r.status_code, reason, msg)
        if isinstance(last, Exception):
            raise last
        raise ApiError(0, "retry", "Hết số lần thử")
