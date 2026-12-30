"""Find and test the printer on the home network. Read-only: it only asks devices who they are."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
import time

from ..cc2.http import PrinterHttp, PrinterHttpError
from .tools import SetupError

DISCOVERY_PORT = 52700
HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(?::\d{1,5})?")
TAILNET = ipaddress.ip_network("100.64.0.0/10")


def networks() -> list[ipaddress.IPv4Network]:
    """The /24 around each home-network address of this PC (the one used for the internet first)."""
    ips: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # no packet is sent; it only picks the outgoing address
            ips.append(s.getsockname()[0])
        except OSError:
            pass
    try:
        ips += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    out: list[ipaddress.IPv4Network] = []
    for ip in ips:
        a = ipaddress.ip_address(ip)
        if not a.is_private or a.is_loopback or a.is_link_local or a in TAILNET:
            continue
        n = ipaddress.ip_network(f"{ip}/24", strict=False)
        if n not in out:
            out.append(n)
    return out[:3]


async def _open(ip: str, port: int, timeout: float) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    w.close()
    return True


async def _is_printer(ip: str, port: int, timeout: float) -> bool:
    """Asked for its system info without an access code, a CC2 refuses and names its X-Token header. Routers and
    smart-home boxes can have the same two ports open, but answer with a web page or something else."""
    async def ask() -> bytes:
        r, w = await asyncio.open_connection(ip, port)
        try:
            w.write(f"GET /system/info HTTP/1.1\r\nHost: {ip}\r\nConnection: close\r\n\r\n".encode())
            await w.drain()
            return (await r.readuntil(b"\r\n\r\n")).lower()
        finally:
            w.close()
    try:
        head = await asyncio.wait_for(ask(), timeout)
    except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        return False
    return head.split(b"\r\n", 1)[0].split(b" ")[1:2] in ([b"401"], [b"403"]) and b"x-token" in head


def discover(nets: list[ipaddress.IPv4Network], known: str = "", port: int = DISCOVERY_PORT, rounds: int = 3,
             listen: float = 1.2) -> list[str]:
    """Elegoo's own "who is there?" (UDP, method 7000): a CC2 answers with its name and serial number. Sent to
    everyone at once and to each address by itself, because a firewall can drop the answers to a broadcast."""
    ask = json.dumps({"id": 0, "method": 7000}).encode()
    everyone = [str(n.broadcast_address) for n in nets]
    each = [str(h) for n in nets for h in n.hosts()]
    found: list[str] = []

    def hear(s: socket.socket, seconds: float) -> None:
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            s.settimeout(left)
            try:
                data, (ip, _) = s.recvfrom(4096)
                answer = json.loads(data).get("result")
            except TimeoutError:
                return
            except (OSError, ValueError, AttributeError):  # Windows reports "nobody there" for an earlier packet here
                continue
            if isinstance(answer, dict) and answer.get("sn") and ip not in found:
                found.append(ip)

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for n in range(rounds):
            for k, ip in enumerate(([known] if known else []) + everyone + (each if n else [])):
                try:
                    s.sendto(ask, (ip, port))
                except OSError:
                    pass  # no route to that network
                if k % 16 == 15:
                    hear(s, 0.03)  # a steady trickle, not a burst that Wi-Fi drops
            hear(s, listen)
            if found:
                return found
    return found


async def scan(nets: list[ipaddress.IPv4Network], port: int = 80, timeout: float = 1.5, at_once: int = 40) -> list[str]:
    """The fallback: look for the CC2's web server at every address."""
    gate = asyncio.Semaphore(at_once)

    async def one(ip: str) -> str | None:
        async with gate:
            return ip if await _open(ip, port, timeout) and await _is_printer(ip, port, timeout + 2) else None
    hosts = [str(h) for n in nets for h in n.hosts()]
    return [ip for ip in await asyncio.gather(*(one(h) for h in hosts)) if ip]


async def find(known: str = "") -> list[str]:
    """Addresses of CC2 printers. `known` is the address in use now: it is asked directly, too."""
    nets = networks()
    known = known.split(":")[0]
    found = await asyncio.to_thread(discover, nets, known)
    how = "discovery"
    if not found and known and await _is_printer(known, 80, 6):
        found, how = [known], "the known address"
    if not found:
        found, how = await scan(nets), "scan"
    print(f"find my printer: networks {', '.join(map(str, nets)) or 'none'}; {how} found {found or 'nothing'}")
    return found


def check(host: str, code: str, timeout: float = 8.0) -> dict:
    """{"name", "model"} of the printer, or a SetupError that says what to do."""
    if not HOST.fullmatch(host):
        raise SetupError("That does not look like a printer address. It looks like 192.168.1.50.")
    if not code:
        raise SetupError("Enter the access code shown on the printer.")
    try:
        info = PrinterHttp(host, code, timeout=timeout).system_info().get("system_info") or {}
    except PrinterHttpError as e:
        if e.status in (401, 403):
            raise SetupError("The printer refused the access code. Check the code, and that LAN Only is on.") from e
        if e.status is None:
            raise SetupError("No answer from the printer. Check that it is on and on the same network as this PC.") from e
        raise SetupError("Something answered, but it does not look like a Centauri Carbon 2.") from e
    except (OSError, ValueError) as e:
        raise SetupError("No answer from the printer. Check the address.") from e
    if not info.get("sn"):
        raise SetupError("Something answered, but it does not look like a Centauri Carbon 2.")
    return {"name": str(info.get("hostname") or ""), "model": str(info.get("machine_model") or "")}
