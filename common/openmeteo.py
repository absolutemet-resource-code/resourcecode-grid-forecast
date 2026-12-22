"""Small, safe Open-Meteo client.

Rules this file enforces:
- The API key comes ONLY from the environment variable OPENMETEO_API_KEY.
- The key is never printed, logged or saved. Every error message is passed through scrub()
  so a URL with "apikey=..." in it can never leak.
- We do not use requests-cache: it would store full URLs (with the key) in a database file.
  Our own cache stores only the data (see data/download_forecasts.py).
"""
import os
import re
import time

import requests

# Free hosts. With a key we add the "customer-" prefix, as the Open-Meteo docs say.
HOSTS = {
    "forecast": "api.open-meteo.com/v1/forecast",
    "previous_runs": "previous-runs-api.open-meteo.com/v1/forecast",
    "historical_forecast": "historical-forecast-api.open-meteo.com/v1/forecast",
    "archive": "archive-api.open-meteo.com/v1/archive",
    "elevation": "api.open-meteo.com/v1/elevation",
}

_KEY_PATTERN = re.compile(r"(apikey=)[^&\s'\"]+", re.IGNORECASE)


def scrub(text):
    """Remove any API key from a piece of text before it is shown anywhere."""
    text = _KEY_PATTERN.sub(r"\1***", str(text))
    key = os.environ.get("OPENMETEO_API_KEY")
    if key:
        text = text.replace(key, "***")
    return text


def have_key():
    return bool(os.environ.get("OPENMETEO_API_KEY", "").strip())


class OpenMeteoError(RuntimeError):
    pass


class OpenMeteoClient:
    def __init__(self, use_key=True, timeout=180, max_retries=6, pause=1.0):
        self.use_key = use_key and have_key()
        self.timeout = timeout
        self.max_retries = max_retries
        self.pause = pause
        self.session = requests.Session()

    def url(self, api):
        host = HOSTS[api]
        if self.use_key:
            host = "customer-" + host
        return "https://" + host

    def get(self, api, params):
        """GET with retries. Returns parsed JSON. Waits and retries on rate limits and server errors."""
        params = dict(params)
        if self.use_key:
            params["apikey"] = os.environ["OPENMETEO_API_KEY"].strip()
        wait = 5.0
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(self.url(api), params=params, timeout=self.timeout)
            except requests.RequestException as e:
                # The exception text can contain the full URL, so only show its type.
                message = f"network error ({type(e).__name__})"
            else:
                if resp.status_code == 200:
                    time.sleep(self.pause)
                    return resp.json()
                reason = ""
                try:
                    reason = resp.json().get("reason", "")
                except ValueError:
                    pass
                message = f"HTTP {resp.status_code} {reason}"
                # 400 = bad request (wrong variable/model/date). Retrying will not help.
                if resp.status_code in (400, 401, 403):
                    raise OpenMeteoError(scrub(message))
            print(f"  retry {attempt}/{self.max_retries} after {scrub(message)}; waiting {wait:.0f}s")
            time.sleep(wait)
            wait = min(wait * 2, 300)
        raise OpenMeteoError(scrub(f"gave up after {self.max_retries} tries: {message}"))


def estimate_calls(n_locations, n_variables, n_days):
    """Open-Meteo counts a request as several calls when it has more than 10 variables or
    more than 14 days (pricing FAQ: 15 variables x 2 weeks = 1.5 calls). We assume this is
    counted per location, which is the safe (higher) estimate."""
    per_location = max(1.0, n_variables / 10) * max(1.0, n_days / 14)
    return n_locations * per_location
