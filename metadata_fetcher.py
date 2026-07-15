import socket
import ssl
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

try:
    import whois
except ImportError:  # pragma: no cover
    whois = None


DEFAULT_TIMEOUT = 6
USER_AGENT = "Mozilla/5.0 (compatible; BrowserHistoryAnalyzer/1.0)"


def get_domain(url):
    parsed = urlparse(url)
    return parsed.hostname or ""


def fetch_page_info(url, timeout=DEFAULT_TIMEOUT):
    result = {"title": None, "description": None, "favicon": None, "error": None}
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        result["error"] = "Unsupported or invalid URL"
        return result

    try:
        headers = {"User-Agent": USER_AGENT}
        resp = requests.get(url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        if soup.title and soup.title.string:
            result["title"] = soup.title.string.strip()

        desc_tag = (soup.find("meta", attrs={"name": "description"})
                    or soup.find("meta", attrs={"property": "og:description"}))
        if desc_tag and desc_tag.get("content"):
            result["description"] = desc_tag["content"].strip()

        icon_tag = soup.find(
            "link",
            rel=lambda v: bool(v) and "icon" in " ".join(v).lower()
            if isinstance(v, list)
            else bool(v) and "icon" in v.lower(),
        )
        if icon_tag and icon_tag.get("href"):
            result["favicon"] = urljoin(url, icon_tag["href"])
        else:
            result["favicon"] = urljoin(url, "/favicon.ico")

    except Exception as e:
        result["error"] = str(e)
    return result


def fetch_ip(domain):
    if not domain:
        return None
    try:
        return socket.gethostbyname(domain)
    except Exception:
        return None


def _first(value):
    if isinstance(value, list):
        return value[0] if value else None
    return value


def fetch_whois_info(domain, timeout=8):
    result = {"registrar": None, "creation_date": None, "expiration_date": None,
              "name_servers": None, "error": None}
    if not domain:
        result["error"] = "No domain found"
        return result
    if whois is None:
        result["error"] = "python-whois is not installed"
        return result
    old_timeout = socket.getdefaulttimeout()
    try:
        socket.setdefaulttimeout(timeout)
        w = whois.whois(domain)
        result["registrar"] = w.registrar
        result["creation_date"] = _first(w.creation_date)
        result["expiration_date"] = _first(w.expiration_date)
        result["name_servers"] = w.name_servers
    except Exception as e:
        result["error"] = str(e)
    finally:
        socket.setdefaulttimeout(old_timeout)
    return result


def fetch_ssl_info(domain, port=443, timeout=DEFAULT_TIMEOUT):
    result = {"issuer": None, "subject": None, "valid_from": None, "valid_to": None, "error": None}
    if not domain:
        result["error"] = "No domain found"
        return result
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((domain, port), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=domain) as ssock:
                cert = ssock.getpeercert()
                result["issuer"] = dict(x[0] for x in cert.get("issuer", []))
                result["subject"] = dict(x[0] for x in cert.get("subject", []))
                result["valid_from"] = cert.get("notBefore")
                result["valid_to"] = cert.get("notAfter")
    except Exception as e:
        result["error"] = str(e)
    return result


def fetch_full_metadata(url):
    domain = get_domain(url)
    parsed = urlparse(url)
    return {
        "url": url,
        "domain": domain,
        "page": fetch_page_info(url),
        "ip": fetch_ip(domain),
        "whois": fetch_whois_info(domain),
        "ssl": fetch_ssl_info(domain) if parsed.scheme == "https" else None,
    }
