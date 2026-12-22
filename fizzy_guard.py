"""FIZZY guard (2.2.0): shared security checks for the node, pool and dashboards. Not a chain rule.

1. Browser protection. FIZZY's local-only pages and commands (HQ, mining dashboard, node /addpeer, pool unlock)
   listen on 127.0.0.1. A web page open in your browser can still try to send requests to 127.0.0.1, or use
   "DNS rebinding" to look like it. local_request() only lets a request through when it really comes from this
   computer, to this exact address and port, from this program's own page (or from a script, not a browser),
   and, for commands, as JSON (a cross-site page cannot send JSON without the browser asking first).
2. Peer addresses learned from other nodes must point at the public internet, so a stranger cannot make your
   node knock on machines inside your home network (router admin pages and the like).
3. Downloads from peers are size-capped, so a hostile peer cannot fill your memory.
"""
import ipaddress
import socket
import urllib.parse

LOCAL_IPS = ("127.0.0.1", "::1", "::ffff:127.0.0.1")
LOCAL_NAMES = ("127.0.0.1", "localhost", "[::1]")
MAX_RESPONSE = 64 * 1024 * 1024          # largest reply accepted from a peer (500 full blocks fit easily)


def _host_port(value):
    """'127.0.0.1:8650' -> ('127.0.0.1', 8650); '[::1]:8650' -> ('[::1]', 8650); no port -> (host, None)."""
    value = (value or "").strip().lower()
    if value.startswith("["):
        host, _, rest = value.partition("]")
        host += "]"
        port = rest[1:] if rest.startswith(":") else ""
    else:
        host, _, port = value.partition(":")
    try:
        return host, int(port) if port else None
    except ValueError:
        return host, -1


def local_request(handler, port, command=False):
    """True only for a request from this computer to http://127.0.0.1:<port> (or localhost) that is not a
    cross-site browser request. command=True also requires a JSON body (POST commands)."""
    if handler.client_address[0] not in LOCAL_IPS:
        return False
    h = handler.headers
    host, hport = _host_port(h.get("Host", ""))
    if host not in LOCAL_NAMES or hport not in (None, port):
        return False                                         # DNS rebinding: Host is some other name
    origin = h.get("Origin")
    if origin is not None:
        o = urllib.parse.urlsplit(origin.strip().lower())
        if o.scheme != "http" or (o.hostname or "") not in ("127.0.0.1", "localhost", "::1") or o.port != port:
            return False                                     # another web site, or another local page/port
    if (h.get("Sec-Fetch-Site") or "").lower() in ("cross-site", "same-site"):
        return False
    if command and not (h.get("Content-Type") or "").lower().startswith("application/json"):
        return False                                         # forms and text/plain posts from web pages
    return True


def is_public_host(host):
    """True if every address the host name resolves to is on the public internet."""
    host = (host or "").strip("[]")
    if not host:
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError, OSError):
        return False
    if not infos:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            return False
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast:
            return False
    return True


def public_url(url):
    """A peer URL learned from another node is only tried if it points at the public internet."""
    try:
        return is_public_host(urllib.parse.urlsplit(url).hostname)
    except ValueError:
        return False


def read_limited(resp, limit=MAX_RESPONSE):
    data = resp.read(limit + 1)
    if len(data) > limit:
        raise ValueError("reply too large (over %d MB)" % (limit // (1024 * 1024)))
    return data
