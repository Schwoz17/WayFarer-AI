"""Make a self-signed HTTPS certificate for the laptop (no openssl needed).

Phone browsers only allow the camera and microphone on HTTPS (or localhost),
so the server must be served over HTTPS on the hotspot address.

    python scripts/make_cert.py                   # auto-detect the laptop's LAN IPs
    python scripts/make_cert.py --ip 192.168.137.1 --ip 10.0.0.5

Writes certs/cert.pem and certs/key.pem. Re-run it if the hotspot IP changes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import ipaddress
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CERT_DIR = ROOT / "certs"

# Windows Mobile Hotspot always uses this address for the laptop; Android/iOS
# hotspots usually hand out 192.168.43.x / 172.20.10.x, which auto-detect finds.
ALWAYS_IPS = ["127.0.0.1", "192.168.137.1"]


def local_ips() -> list[str]:
    ips: set[str] = set()
    try:
        _, _, addrs = socket.gethostbyname_ex(socket.gethostname())
        ips.update(addrs)
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    # Address of the default route (no packet is actually sent).
    for probe in ("10.255.255.255", "192.168.255.255"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((probe, 1))
            ips.add(s.getsockname()[0])
            s.close()
        except OSError:
            pass
    return sorted(ip for ip in ips if not ip.startswith("169.254."))


def make_cert(ips: list[str], out_dir: Path = CERT_DIR, days: int = 365) -> tuple[Path, Path]:
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError:
        sys.exit("The 'cryptography' package is missing: pip install cryptography")

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Wayfarer AI laptop"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Wayfarer AI (self-signed)")])
    hostname = socket.gethostname()
    sans: list[x509.GeneralName] = [x509.DNSName("localhost"), x509.DNSName(hostname)]
    seen = set()
    for ip in ips:
        if ip in seen:
            continue
        seen.add(ip)
        sans.append(x509.IPAddress(ipaddress.ip_address(ip)))
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName(sans), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    out_dir.mkdir(parents=True, exist_ok=True)
    cert_path, key_path = out_dir / "cert.pem", out_dir / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                           serialization.PrivateFormat.TraditionalOpenSSL,
                                           serialization.NoEncryption()))
    return cert_path, key_path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ip", action="append", default=[], help="extra IP address to include (repeatable)")
    ap.add_argument("--out", default=str(CERT_DIR))
    args = ap.parse_args()
    for ip in args.ip:
        ipaddress.ip_address(ip)  # validate
    ips = ALWAYS_IPS + local_ips() + args.ip
    cert_path, key_path = make_cert(ips, Path(args.out))
    print(f"Wrote {cert_path}\n      {key_path}")
    print("Certificate is valid for:", ", ".join(dict.fromkeys(ips)))
    print("Open https://<one of those IPs>:8443 on the phone and accept the warning "
          "(Advanced -> Proceed).")


if __name__ == "__main__":
    main()
