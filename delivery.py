"""Accept a delivery point from coordinates or a full map pin link without fetching it."""
import re
from urllib.parse import parse_qs, unquote, urlsplit

PAIR = re.compile(r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*")


def checked_pair(lat, lng):
    if not -90 <= lat <= 90 or not -180 <= lng <= 180:
        raise ValueError("Enter a valid latitude and longitude for the delivery point.")
    return lat, lng


def parse_pin(value):
    value = value.strip()
    geo = value.removeprefix("geo:")
    match = PAIR.fullmatch(geo.split("?", 1)[0])
    if match:
        return checked_pair(*map(float, match.groups()))
    url = urlsplit(value)
    if url.scheme != "https":
        raise ValueError("Paste coordinates or a full HTTPS map link containing a pin.")
    params = parse_qs(url.query)
    host = url.hostname or ""
    if host in {"google.com", "www.google.com", "maps.google.com", "maps.google.co.in"} and (
        url.path.startswith("/maps") or host.startswith("maps.")
    ):
        path = unquote(url.path)
        marker = re.search(r"!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)", path)
        if marker:
            return checked_pair(*map(float, marker.groups()))
        for key in ("query", "q", "ll"):
            match = PAIR.fullmatch(params.get(key, [""])[0])
            if match:
                return checked_pair(*map(float, match.groups()))
    if host in {"www.openstreetmap.org", "openstreetmap.org"} and "mlat" in params and "mlon" in params:
        return checked_pair(float(params["mlat"][0]), float(params["mlon"][0]))
    raise ValueError("The link has no usable pin coordinates. Copy the pin coordinates or use your current location.")

