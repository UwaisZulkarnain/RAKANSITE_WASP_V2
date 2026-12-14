import ipaddress
import logging
import socket
import threading
import time

import psutil

log = logging.getLogger("wasp.comm")


def broadcast_targets():
    targets = {"255.255.255.255"}
    for addrs in psutil.net_if_addrs().values():
        for addr in addrs:
            if addr.family != socket.AF_INET or not addr.netmask:
                continue
            if addr.address.startswith(("127.", "169.254.")):
                continue
            net = ipaddress.IPv4Network(f"{addr.address}/{addr.netmask}", strict=False)
            if net.prefixlen <= 30:
                targets.add(str(net.broadcast_address))
    return sorted(targets)


def beacon_payload(http_port, device_id):
    return f"WASP1 {int(http_port)} {device_id}".encode("ascii")


class Beacon(threading.Thread):
    """Tells the XIAO where the laptop is, on every local network, every 2 s."""

    def __init__(self, http_port, device_id, udp_port=47800, interval_s=2.0):
        super().__init__(daemon=True, name="beacon")
        self.http_port = int(http_port)
        self.device_id = device_id
        self.udp_port = int(udp_port)
        self.interval_s = interval_s
        self.targets = []
        self.sent = 0
        self.last_error = None

    def run(self):
        payload = beacon_payload(self.http_port, self.device_id)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        refresh_at = 0.0
        while True:
            now = time.monotonic()
            if now >= refresh_at:
                try:
                    self.targets = broadcast_targets()
                except Exception as exc:
                    self.last_error = type(exc).__name__
                refresh_at = now + 10
            for target in self.targets:
                try:
                    sock.sendto(payload, (target, self.udp_port))
                    self.sent += 1
                except OSError as exc:
                    self.last_error = type(exc).__name__
            time.sleep(self.interval_s)

    def status(self):
        return {"enabled": True, "port": self.udp_port, "targets": list(self.targets),
                "sent": self.sent, "last_error": self.last_error}