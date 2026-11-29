"""面向二维码 Alphanumeric 模式的 Base45 紧凑文本编解码器。"""

_BASE45_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
_BASE45_INDEX: dict[str, int] = {ch: idx for idx, ch in enumerate(_BASE45_ALPHABET)}


def base45_encode(data: bytes) -> str:
    """将字节序列编码为紧凑文本。"""
    out: list[str] = []
    idx = 0
    total = len(data)
    while idx < total:
        if idx + 1 < total:
            value = (data[idx] << 8) | data[idx + 1]
            c = value % 45
            value //= 45
            d = value % 45
            e = value // 45
            out.append(_BASE45_ALPHABET[c])
            out.append(_BASE45_ALPHABET[d])
            out.append(_BASE45_ALPHABET[e])
            idx += 2
        else:
            value = data[idx]
            c = value % 45
            d = value // 45
            out.append(_BASE45_ALPHABET[c])
            out.append(_BASE45_ALPHABET[d])
            idx += 1
    return "".join(out)


def base45_decode(text: str) -> bytes:
    """将紧凑文本解码为字节序列。"""
    cleaned = text.strip()
    if len(cleaned) % 3 == 1:
        raise ValueError("编码长度无效")
    out = bytearray()
    idx = 0
    total = len(cleaned)
    while idx < total:
        if idx + 2 < total:
            c = _BASE45_INDEX.get(cleaned[idx])
            d = _BASE45_INDEX.get(cleaned[idx + 1])
            e = _BASE45_INDEX.get(cleaned[idx + 2])
            if c is None or d is None or e is None:
                raise ValueError("包含非法字符")
            value = c + d * 45 + e * 2025
            if value > 0xFFFF:
                raise ValueError("数值超出范围")
            out.append((value >> 8) & 0xFF)
            out.append(value & 0xFF)
            idx += 3
        else:
            c = _BASE45_INDEX.get(cleaned[idx])
            d = _BASE45_INDEX.get(cleaned[idx + 1])
            if c is None or d is None:
                raise ValueError("包含非法字符")
            value = c + d * 45
            if value > 0xFF:
                raise ValueError("数值超出范围")
            out.append(value)
            idx += 2
    return bytes(out)
