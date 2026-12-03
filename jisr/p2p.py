"""Direct-connection helpers: local addresses, UPnP port mapping, parallel connect."""
import ipaddress
import logging
import re
import socket
import threading
import time
import urllib.request
from urllib.parse import urljoin
from xml.etree import ElementTree

log = logging.getLogger("jisr.p2p")


def is_private(ip):
    try:
        a = ipaddress.ip_address(ip)
        return a.is_private or a.is_loopback or a.is_link_local or ip.startswith("100.64.") or \
            ipaddress.ip_address(ip) in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:
        return True


def local_ipv4():
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    return sorted(ip for ip in ips if not ip.startswith("127."))


# ===================================================================== UPnP IGD
class UPnP:
    """Asks the home router to forward a TCP port to this computer (if the router allows it)."""

    SERVICES = ("urn:schemas-upnp-org:service:WANIPConnection:2",
                "urn:schemas-upnp-org:service:WANIPConnection:1",
                "urn:schemas-upnp-org:service:WANPPPConnection:1")

    def __init__(self):
        self.control = None
        self.service = None
        self.local_ip = None
        self.mapped = None            # (external ip, external port)

    def discover(self, timeout=2.5):
        msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
               "MX: 2\r\nST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n\r\n").encode()
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(timeout)
        try:
            s.sendto(msg, ("239.255.255.250", 1900))
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                try:
                    data, addr = s.recvfrom(4096)
                except socket.timeout:
                    break
                m = re.search(rb"(?im)^location:\s*(\S+)", data)
                if m and self._load(m.group(1).decode(), addr[0]):
                    return True
        except OSError as ex:
            log.debug("ssdp: %s", ex)
        finally:
            s.close()
        return False

    def _load(self, location, router_ip):
        try:
            with urllib.request.urlopen(location, timeout=3) as r:
                xml = r.read()
            root = ElementTree.fromstring(xml)
        except Exception as ex:
            log.debug("upnp description: %s", ex)
            return False
        for svc in root.iter():
            if not svc.tag.endswith("service"):
                continue
            fields = {c.tag.split("}")[-1]: (c.text or "").strip() for c in svc}
            if fields.get("serviceType") in self.SERVICES and fields.get("controlURL"):
                self.service = fields["serviceType"]
                self.control = urljoin(location, fields["controlURL"])
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    s.connect((router_ip, 1900))
                    self.local_ip = s.getsockname()[0]
                finally:
                    s.close()
                return True
        return False

    def _soap(self, action, args):
        body = "".join(f"<{k}>{v}</{k}>" for k, v in args)
        envelope = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                    's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
                    f'<u:{action} xmlns:u="{self.service}">{body}</u:{action}></s:Body></s:Envelope>')
        req = urllib.request.Request(self.control, data=envelope.encode(), method="POST", headers={
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPAction": f'"{self.service}#{action}"'})
        with urllib.request.urlopen(req, timeout=4) as r:
            return r.read().decode(errors="replace")

    def external_ip(self):
        try:
            xml = self._soap("GetExternalIPAddress", [])
            m = re.search(r"<NewExternalIPAddress>([^<]+)<", xml)
            return m.group(1) if m else None
        except Exception:
            return None

    def map_port(self, internal_port, lease=3600):
        if not self.control and not self.discover():
            return None
        ext_ip = self.external_ip()
        if not ext_ip or is_private(ext_ip):      # double NAT / carrier-grade NAT: useless
            log.info("UPnP: router has no public address (%s)", ext_ip)
            return None
        for ext_port in [internal_port] + [internal_port + i for i in range(1, 12)]:
            try:
                self._soap("AddPortMapping", [
                    ("NewRemoteHost", ""), ("NewExternalPort", ext_port), ("NewProtocol", "TCP"),
                    ("NewInternalPort", internal_port), ("NewInternalClient", self.local_ip),
                    ("NewEnabled", 1), ("NewPortMappingDescription", "Jisr"),
                    ("NewLeaseDuration", lease)])
                self.mapped = (ext_ip, ext_port)
                log.info("UPnP: %s:%s -> %s:%s", ext_ip, ext_port, self.local_ip, internal_port)
                return self.mapped
            except Exception as ex:
                log.debug("AddPortMapping %s: %s", ext_port, ex)
        return None

    def unmap(self):
        if not self.mapped:
            return
        try:
            self._soap("DeletePortMapping", [("NewRemoteHost", ""), ("NewExternalPort", self.mapped[1]),
                                             ("NewProtocol", "TCP")])
        except Exception:
            pass
        self.mapped = None


# ===================================================================== connect race
def connect_first(candidates, timeout=2.0):
    """Tries all (ip, port) candidates at once; returns the first connected socket or None."""
    if not candidates:
        return None
    winner = {}
    lock = threading.Lock()
    done = threading.Event()
    pending = [len(candidates)]

    def attempt(ip, port):
        try:
            s = socket.create_connection((ip, int(port)), timeout=timeout)
        except OSError:
            s = None
        with lock:
            pending[0] -= 1
            if s is not None and "sock" not in winner:
                winner["sock"] = s
                s = None
                done.set()
            if pending[0] == 0:
                done.set()
        if s is not None:
            s.close()

    for ip, port in candidates:
        threading.Thread(target=attempt, args=(ip, port), daemon=True).start()
    done.wait(timeout + 0.5)
    with lock:
        return winner.get("sock")
