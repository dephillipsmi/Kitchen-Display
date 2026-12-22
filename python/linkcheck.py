"""Can this web page be shown inside the app (an iframe), and a QR code to open it on a phone instead.

check(url) asks the site for its headers from this device. A site that sends X-Frame-Options (DENY or SAMEORIGIN)
or a Content-Security-Policy frame-ancestors list that is not '*' forbids being embedded: the browser shows a blank
frame. Many government and news sites do. For those the page offers a QR code.
"""
import ipaddress
import os
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import segno  # noqa: E402  (bundled in python/vendor, BSD licence)

UA = "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
TTL = 3600
_cache = {}


def public_host(host):
    """Only public web servers: nothing on this device or the home network can be probed through the app."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    return True


class NonPublic(Exception):
    pass


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Every redirect hop must also be a public web address (a public site must not be able to bounce
    this device onto the home network)."""
    def __init__(self, allow_private=False):
        self.allow_private = allow_private

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urllib.parse.urlparse(newurl)
        if u.scheme not in ("http", "https") or not u.hostname or \
                (not self.allow_private and not public_host(u.hostname)):
            raise NonPublic(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def judge(headers):
    """(framable, reason) from response headers."""
    xfo = (headers.get("X-Frame-Options") or "").strip()
    if xfo:
        return False, "X-Frame-Options: " + xfo
    for csp in headers.get_all("Content-Security-Policy") or []:
        for part in csp.split(";"):
            bits = part.split()
            if bits and bits[0].lower() == "frame-ancestors":
                if "*" in bits[1:]:
                    return True, ""
                return False, "frame-ancestors " + " ".join(bits[1:])
    return True, ""


def check(url, allow_private=False, timeout=6):
    now = time.time()
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return {"ok": False, "framable": False, "reason": "not a web address"}
    if not allow_private and not public_host(u.hostname):
        return {"ok": False, "framable": False, "reason": "not a public web address"}
    hit = _cache.get(url)
    if hit and now - hit[0] < TTL:
        return hit[1]
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*"})
    try:
        r = urllib.request.build_opener(_SafeRedirect(allow_private)).open(req, timeout=timeout)
        status, headers = r.status, r.headers
        r.close()
    except NonPublic:
        return {"ok": False, "framable": False, "reason": "the link redirects to a non-public address"}
    except urllib.error.HTTPError as e:
        status, headers = e.code, e.headers
    except Exception as e:
        # not cached: the network may just be down; the page then tries the frame anyway
        return {"ok": False, "framable": None, "reason": "cannot reach the site (%s)" % (getattr(e, "reason", None) or e)}
    framable, why = judge(headers)
    if status >= 300:
        # some sites refuse a script but serve a real browser: unknown, so the page tries the frame
        out = {"ok": False, "framable": None, "reason": "the site answered HTTP %d to this device" % status}
    else:
        out = {"ok": True, "framable": framable, "reason": why}
    _cache[url] = (now, out)
    return out


def blocked(url, hosts):
    """True if the link's host is one of `hosts` or a subdomain of one (links that are known not to work)."""
    try:
        h = (urllib.parse.urlparse(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return True
    return any(h == b or h.endswith("." + b) for b in (x.lower().lstrip(".") for x in hosts))


def qr_svg(url):
    return segno.make(url, error="m").svg_inline(scale=7, border=3, dark="#000", light="#fff", omitsize=True)
