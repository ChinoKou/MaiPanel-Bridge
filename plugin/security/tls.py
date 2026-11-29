"""自签名 X.509 ECDSA TLS 证书生成、SAN 绑定与 SHA-256 指纹工具。"""

import base64
import datetime
import hashlib
import ipaddress
import os
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def format_short_fingerprint(fp_bytes: bytes) -> str:
    """将二进制指纹的前 8 字节格式化为冒号分隔的大写十六进制短指纹。"""
    if not fp_bytes:
        return ""
    return ":".join(f"{byte:02X}" for byte in fp_bytes[:8])


def device_public_key_short_fp(public_key_spki_b64: str) -> str:
    """计算客户端 SPKI 公钥 DER 的 SHA-256 短指纹。"""
    raw = base64.b64decode(public_key_spki_b64)
    digest = hashlib.sha256(raw).digest()[:8]
    return ":".join(f"{byte:02X}" for byte in digest)


def load_cert_sha256_fingerprint(cert_file: Path) -> bytes:
    """读取现有 PEM 证书文件并计算其 SHA-256 指纹字节。"""
    cert = x509.load_pem_x509_certificate(cert_file.read_bytes())
    return cert.fingerprint(hashes.SHA256())


def generate_self_signed_tls_cert(
    cert_file: Path,
    key_file: Path,
    *,
    overlay_ipv4: str,
    sni_host: str,
) -> bytes:
    """生成绑定指定 SNI 主机名与虚拟局域网 IPv4 的 ECDSA P-256 自签名证书并落盘，返回 SHA-256 指纹。"""
    private_key = ec.generate_private_key(ec.SECP256R1())
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "MaiPanel Bridge"),
            x509.NameAttribute(NameOID.COMMON_NAME, sni_host),
        ]
    )
    now = datetime.datetime.now(datetime.UTC)
    san_entries: list[x509.GeneralName] = [x509.DNSName(sni_host)]
    try:
        san_entries.append(x509.IPAddress(ipaddress.ip_address(overlay_ipv4)))
    except ValueError:
        pass
    san_entries.append(x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")))

    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(private_key, hashes.SHA256())
    )

    key_file.write_bytes(
        private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return cert.fingerprint(hashes.SHA256())
