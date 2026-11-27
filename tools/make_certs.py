"""Generate the school's local CA and HTTPS certificate (fully offline)."""
import argparse
import datetime
import ipaddress
import json
import os
import socket
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def program_data():
    return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "SchoolResult"


def load_config(path=None):
    candidates = [
        path,
        os.environ.get("SCHOOLRESULT_CONFIG"),
        str(program_data() / "configuration.json"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            try:
                return json.loads(Path(candidate).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
    return {}


def local_addresses():
    addresses = {"127.0.0.1", "::1"}
    try:
        hostname = socket.gethostname()
        addresses.add(hostname)
        for info in socket.getaddrinfo(hostname, None):
            addresses.add(info[4][0])
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            addresses.add(sock.getsockname()[0])
    except OSError:
        pass
    return {
        value
        for value in addresses
        if value and not value.startswith("169.254.") and not value.endswith("%")
    }


def write_private(path, key):
    path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def build(cert_dir, hostname, force=False):
    cert_dir = Path(cert_dir)
    cert_dir.mkdir(parents=True, exist_ok=True)
    ca_cert_path = cert_dir / "schoolresult-ca.crt"
    ca_key_path = cert_dir / "schoolresult-ca.key"
    server_cert_path = cert_dir / "server.crt"
    server_key_path = cert_dir / "server.key"
    if all(p.is_file() for p in (ca_cert_path, ca_key_path, server_cert_path, server_key_path)) and not force:
        return {
            "created": False,
            "ca_cert": str(ca_cert_path),
            "server_cert": str(server_cert_path),
            "server_key": str(server_key_path),
        }

    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    ca_name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "SchoolResult"),
            x509.NameAttribute(NameOID.COMMON_NAME, "SchoolResult Local Certificate Authority"),
        ]
    )
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )

    names = {hostname, "schoolresult.local", "localhost"}
    dns_names = set()
    ip_addresses = {ipaddress.ip_address("127.0.0.1"), ipaddress.ip_address("::1")}
    for value in local_addresses():
        try:
            parsed = ipaddress.ip_address(value)
        except ValueError:
            dns_names.add(value)
            continue
        if parsed.version == 6 and parsed.is_link_local:
            continue
        ip_addresses.add(parsed)
    dns_names |= {name for name in names if name}
    san = [x509.DNSName(name) for name in sorted(dns_names)] + [
        x509.IPAddress(ip) for ip in sorted(ip_addresses, key=str)
    ]

    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server_cert = (
        x509.CertificateBuilder()
        .subject_name(
            x509.Name(
                [
                    x509.NameAttribute(NameOID.ORGANIZATION_NAME, "SchoolResult"),
                    x509.NameAttribute(NameOID.COMMON_NAME, hostname),
                ]
            )
        )
        .issuer_name(ca_name)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1095))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )

    write_private(ca_key_path, ca_key)
    ca_cert_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    write_private(server_key_path, server_key)
    server_cert_path.write_bytes(
        server_cert.public_bytes(serialization.Encoding.PEM)
        + ca_cert.public_bytes(serialization.Encoding.PEM)
    )
    return {
        "created": True,
        "ca_cert": str(ca_cert_path),
        "server_cert": str(server_cert_path),
        "server_key": str(server_key_path),
        "hostname": hostname,
        "dns_names": sorted(dns_names),
        "ip_addresses": sorted(str(ip) for ip in ip_addresses),
    }


def main():
    parser = argparse.ArgumentParser(description="Generate SchoolResult HTTPS certificates.")
    parser.add_argument("--cert-dir", default="")
    parser.add_argument("--hostname", default="")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    config = load_config()
    server = config.get("server", {})
    cert_dir = args.cert_dir or config.get("cert_dir") or str(program_data() / "certs")
    hostname = args.hostname or server.get("lan_hostname", "schoolresult.local")
    result = build(cert_dir, hostname, force=args.force)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
