"""Self-signed TLS certificate generation, fingerprinting and pinning material."""

from __future__ import annotations

import datetime
import hashlib
import ipaddress
import ssl
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from pocketdesk.fs_security import restrict_file
from pocketdesk.network import lan_addresses

CERT_COMMON_NAME = "PocketDesk LAN"
VALID_DAYS = 3650
LOCAL_ADDRESS = "127.0.0.1"


@dataclass(frozen=True)
class TLSMaterial:
    cert_path: Path
    key_path: Path
    fingerprint: str
    addresses: tuple[str, ...]


def private_addresses() -> tuple[str, ...]:
    """Return non-loopback LAN addresses of this machine (SECURITY.md §6)."""
    return lan_addresses()


def _fingerprint(cert: x509.Certificate) -> str:
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def _restrict(path: Path) -> None:
    """Owner-only permissions: 0600 on POSIX, an owner ACL on Windows."""
    restrict_file(path)


def _san_addresses(cert: x509.Certificate) -> set[str]:
    try:
        extension = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
    except x509.ExtensionNotFound:
        return set()
    return {str(value) for value in extension.value.get_values_for_type(x509.IPAddress)}


def _create(
    config_dir: Path, addresses: tuple[str, ...], server_name: str
) -> TLSMaterial:
    config_dir.mkdir(parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, CERT_COMMON_NAME)])
    now = datetime.datetime.now(datetime.UTC)
    san: list[x509.GeneralName] = [x509.DNSName("localhost"), x509.DNSName(server_name)]
    for value in (LOCAL_ADDRESS, *addresses):
        san.append(x509.IPAddress(ipaddress.ip_address(value)))

    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=VALID_DAYS))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .sign(key, hashes.SHA256())
    )

    cert_path = config_dir / "cert.pem"
    key_path = config_dir / "key.pem"
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    _restrict(cert_path)
    _restrict(key_path)
    return TLSMaterial(cert_path, key_path, _fingerprint(cert), addresses)


def load_or_create(
    config_dir: Path, addresses: tuple[str, ...], server_name: str
) -> TLSMaterial:
    """Load the cert, or regenerate it when its LAN addresses changed or it expired."""
    cert_path = config_dir / "cert.pem"
    key_path = config_dir / "key.pem"
    if cert_path.is_file() and key_path.is_file():
        try:
            cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
            now = datetime.datetime.now(datetime.UTC)
            # Keep the certificate until it expires. The phone pins the
            # fingerprint, not the address list, so a changed LAN/VPN address
            # must not force re-pairing.
            if cert.not_valid_after_utc > now:
                return TLSMaterial(
                    cert_path, key_path, _fingerprint(cert), tuple(addresses)
                )
        except (ValueError, OSError):
            pass
    return _create(config_dir, addresses, server_name)


def ssl_context(material: TLSMaterial) -> ssl.SSLContext:
    """Build the server SSL context from the generated material."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(material.cert_path), str(material.key_path))
    return context
