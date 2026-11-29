"""纯 Python 二维码编码与矢量/位图渲染器（纠错等级 L，Alphanumeric 模式）。"""

import base64
import struct
import zlib

_ALNUM_TABLE = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
_ALNUM_INDEX: dict[str, int] = {ch: idx for idx, ch in enumerate(_ALNUM_TABLE)}

# (version): (total_codewords, ec_per_block, group1_blocks, group1_data, group2_blocks, group2_data)
# ISO/IEC 18004 Table 9 — ECC Level L, Versions 1..20
_ECC_L_SPEC: dict[int, tuple[int, int, int, int, int, int]] = {
    1: (26, 7, 1, 19, 0, 0),
    2: (44, 10, 1, 34, 0, 0),
    3: (70, 15, 1, 55, 0, 0),
    4: (100, 20, 1, 80, 0, 0),
    5: (134, 26, 1, 108, 0, 0),
    6: (172, 18, 2, 68, 0, 0),
    7: (196, 20, 2, 78, 0, 0),
    8: (242, 24, 2, 97, 0, 0),
    9: (292, 30, 2, 116, 0, 0),
    10: (346, 18, 2, 68, 2, 69),
    11: (404, 20, 4, 81, 0, 0),
    12: (466, 24, 2, 92, 2, 93),
    13: (532, 26, 4, 107, 0, 0),
    14: (581, 30, 3, 115, 1, 116),
    15: (655, 22, 5, 87, 1, 88),
    16: (733, 24, 5, 98, 1, 99),
    17: (815, 28, 1, 107, 5, 108),
    18: (901, 30, 5, 120, 1, 121),
    19: (991, 28, 3, 113, 4, 114),
    20: (1085, 28, 3, 107, 5, 108),
}

_ALIGNMENT_LOCATIONS: dict[int, tuple[int, ...]] = {
    1: (),
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
    10: (6, 28, 50),
    11: (6, 30, 54),
    12: (6, 32, 58),
    13: (6, 34, 62),
    14: (6, 26, 46, 66),
    15: (6, 26, 48, 70),
    16: (6, 26, 50, 74),
    17: (6, 30, 54, 78),
    18: (6, 30, 56, 82),
    19: (6, 30, 58, 86),
    20: (6, 34, 62, 90),
}

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        root = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, root)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        factor = rem[i]
        if factor != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], factor)
    return rem[len(data) :]


def _append_bits(bits: list[int], value: int, length: int) -> None:
    for shift in range(length - 1, -1, -1):
        bits.append((value >> shift) & 1)


def _encode_data_codewords(text: str) -> tuple[int, list[int]]:
    is_alnum = all(ch in _ALNUM_INDEX for ch in text)
    raw_bytes = text.encode("utf-8")

    for version in range(1, 21):
        _, _, g1_b, g1_d, g2_b, g2_d = _ECC_L_SPEC[version]
        total_data_cw = g1_b * g1_d + g2_b * g2_d
        cap_bits = total_data_cw * 8
        bits: list[int] = []
        if is_alnum:
            count_bits = 9 if version <= 9 else 11
            _append_bits(bits, 0b0010, 4)
            _append_bits(bits, len(text), count_bits)
            idx = 0
            while idx + 1 < len(text):
                value = _ALNUM_INDEX[text[idx]] * 45 + _ALNUM_INDEX[text[idx + 1]]
                _append_bits(bits, value, 11)
                idx += 2
            if idx < len(text):
                _append_bits(bits, _ALNUM_INDEX[text[idx]], 6)
        else:
            count_bits = 8 if version <= 9 else 16
            _append_bits(bits, 0b0100, 4)
            _append_bits(bits, len(raw_bytes), count_bits)
            for byte_val in raw_bytes:
                _append_bits(bits, byte_val, 8)
        if len(bits) <= cap_bits:
            term = min(4, cap_bits - len(bits))
            _append_bits(bits, 0, term)
            while len(bits) % 8 != 0:
                bits.append(0)
            codewords = [sum(bits[i + j] << (7 - j) for j in range(8)) for i in range(0, len(bits), 8)]
            pad_cycle = (0xEC, 0x11)
            pad_idx = 0
            while len(codewords) < total_data_cw:
                codewords.append(pad_cycle[pad_idx])
                pad_idx ^= 1
            return version, codewords
    raise ValueError("待编码文本超出二维码容量上限")


def _interleave_codewords(version: int, data_cw: list[int]) -> list[int]:
    _, ec_len, g1_b, g1_d, g2_b, g2_d = _ECC_L_SPEC[version]
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    pos = 0
    for _ in range(g1_b):
        blk = data_cw[pos : pos + g1_d]
        pos += g1_d
        data_blocks.append(blk)
        ec_blocks.append(_rs_remainder(blk, ec_len))
    for _ in range(g2_b):
        blk = data_cw[pos : pos + g2_d]
        pos += g2_d
        data_blocks.append(blk)
        ec_blocks.append(_rs_remainder(blk, ec_len))

    result: list[int] = []
    max_data = max(len(b) for b in data_blocks)
    for i in range(max_data):
        for blk in data_blocks:
            if i < len(blk):
                result.append(blk[i])
    for i in range(ec_len):
        for blk in ec_blocks:
            result.append(blk[i])
    return result


def _format_bits(mask: int) -> int:
    data = (0b01 << 3) | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ (0x537 if (rem >> 9) & 1 else 0)
    return ((data << 10) | rem) ^ 0x5412


def _version_bits(version: int) -> int:
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ (0x1F25 if (rem >> 11) & 1 else 0)
    return (version << 12) | rem


def _build_base_matrix(version: int) -> tuple[list[list[int]], list[list[bool]]]:
    size = version * 4 + 17
    modules = [[0] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(x: int, y: int, dark: bool) -> None:
        if 0 <= x < size and 0 <= y < size:
            modules[y][x] = 1 if dark else 0
            is_func[y][x] = True

    for i in range(size):
        set_func(6, i, i % 2 == 0)
        set_func(i, 6, i % 2 == 0)

    for fx, fy in ((3, 3), (size - 4, 3), (3, size - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                dist = max(abs(dx), abs(dy))
                set_func(fx + dx, fy + dy, dist != 2 and dist != 4)

    centers = _ALIGNMENT_LOCATIONS[version]
    for cy in centers:
        for cx in centers:
            if (
                (cx == centers[0] and cy == centers[0])
                or (cx == centers[0] and cy == centers[-1])
                or (cx == centers[-1] and cy == centers[0])
            ):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    set_func(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)

    for i in range(9):
        if i != 6:
            set_func(8, i, False)
            set_func(i, 8, False)
    for i in range(8):
        set_func(size - 1 - i, 8, False)
        set_func(8, size - 1 - i, False)
    set_func(8, size - 8, True)

    if version >= 7:
        vbits = _version_bits(version)
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            a = size - 11 + (i % 3)
            b = i // 3
            set_func(a, b, bit)
            set_func(b, a, bit)

    return modules, is_func


def _place_codewords(modules: list[list[int]], is_func: list[list[bool]], codewords: list[int]) -> None:
    size = len(modules)
    bit_index = 0
    total_bits = len(codewords) * 8
    upward = True
    right = size - 1
    while right >= 1:
        if right == 6:
            right -= 1
        for vert in range(size):
            y = (size - 1 - vert) if upward else vert
            for dx in (0, -1):
                x = right + dx
                if not is_func[y][x]:
                    dark = 0
                    if bit_index < total_bits:
                        dark = (codewords[bit_index >> 3] >> (7 - (bit_index & 7))) & 1
                        bit_index += 1
                    modules[y][x] = dark
        upward = not upward
        right -= 2


def _apply_format(modules: list[list[int]], mask: int) -> None:
    size = len(modules)
    bits = _format_bits(mask)
    for i in range(6):
        modules[8][i] = (bits >> (14 - i)) & 1
    modules[8][7] = (bits >> 8) & 1
    modules[8][8] = (bits >> 7) & 1
    modules[7][8] = (bits >> 6) & 1
    for i in range(6):
        modules[5 - i][8] = (bits >> (5 - i)) & 1
    for i in range(7):
        modules[size - 1 - i][8] = (bits >> (14 - i)) & 1
    for i in range(8):
        modules[8][size - 8 + i] = (bits >> (7 - i)) & 1
    modules[size - 8][8] = 1


def _mask_condition(mask: int, x: int, y: int) -> bool:
    if mask == 0:
        return (x + y) % 2 == 0
    if mask == 1:
        return y % 2 == 0
    if mask == 2:
        return x % 3 == 0
    if mask == 3:
        return (x + y) % 3 == 0
    if mask == 4:
        return ((y // 2) + (x // 3)) % 2 == 0
    if mask == 5:
        return ((x * y) % 2) + ((x * y) % 3) == 0
    if mask == 6:
        return (((x * y) % 2) + ((x * y) % 3)) % 2 == 0
    return (((x + y) % 2) + ((x * y) % 3)) % 2 == 0


def _penalty_score(modules: list[list[int]]) -> int:
    size = len(modules)
    score = 0
    pattern_a = [1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0]
    pattern_b = [0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1]
    for is_col in (False, True):
        for i in range(size):
            line = [modules[j][i] for j in range(size)] if is_col else modules[i]
            run_color = line[0]
            run_len = 1
            for value in line[1:]:
                if value == run_color:
                    run_len += 1
                else:
                    if run_len >= 5:
                        score += run_len - 2
                    run_color = value
                    run_len = 1
            if run_len >= 5:
                score += run_len - 2
            for k in range(size - 10):
                segment = line[k : k + 11]
                if segment == pattern_a or segment == pattern_b:
                    score += 40
    for y in range(size - 1):
        row0 = modules[y]
        row1 = modules[y + 1]
        for x in range(size - 1):
            total = row0[x] + row0[x + 1] + row1[x] + row1[x + 1]
            if total == 0 or total == 4:
                score += 3
    dark_count = sum(sum(row) for row in modules)
    total_cells = size * size
    ratio_diff = abs(dark_count * 20 - total_cells * 10) // total_cells
    score += ratio_diff * 10
    return score


def encode_qr_matrix(text: str) -> list[list[bool]]:
    """将文本编码为标准二维码布尔矩阵。"""
    version, data_cw = _encode_data_codewords(text)
    full_cw = _interleave_codewords(version, data_cw)
    base, is_func = _build_base_matrix(version)
    _place_codewords(base, is_func, full_cw)
    size = len(base)

    best_score = 10**9
    best_matrix: list[list[int]] = base
    for mask in range(8):
        cand = [row[:] for row in base]
        for y in range(size):
            for x in range(size):
                if not is_func[y][x] and _mask_condition(mask, x, y):
                    cand[y][x] ^= 1
        _apply_format(cand, mask)
        sc = _penalty_score(cand)
        if sc < best_score:
            best_score = sc
            best_matrix = cand
    return [[bool(cell) for cell in row] for row in best_matrix]


def render_qr_svg(text: str, quiet: int = 4) -> str:
    """将文本渲染为静态矢量二维码 SVG 字符串。"""
    matrix = encode_qr_matrix(text)
    size = len(matrix)
    dim = size + quiet * 2
    parts: list[str] = []
    for y, row in enumerate(matrix):
        x = 0
        while x < size:
            if row[x]:
                start = x
                while x < size and row[x]:
                    x += 1
                width = x - start
                parts.append(f"M{start + quiet},{y + quiet}h{width}v1h-{width}z")
            else:
                x += 1
    path_data = "".join(parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'shape-rendering="crispEdges">'
        f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>'
        f'<path d="{path_data}" fill="#141816"/></svg>'
    )


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def render_qr_png_data_url(text: str, quiet: int = 4, scale: int = 6) -> str:
    """将文本渲染为标准 PNG data URL。"""
    matrix = encode_qr_matrix(text)
    size = len(matrix)
    dim = (size + quiet * 2) * scale

    rows = bytearray()
    white_row = bytes([255] * dim)
    for _ in range(quiet * scale):
        rows.append(0)
        rows.extend(white_row)

    quiet_px = bytes([255] * (quiet * scale))
    dark_px = bytes([20] * scale)
    light_px = bytes([255] * scale)
    for row in matrix:
        line = bytearray(quiet_px)
        for cell in row:
            line.extend(dark_px if cell else light_px)
        line.extend(quiet_px)
        row_bytes = bytes(line)
        for _ in range(scale):
            rows.append(0)
            rows.extend(row_bytes)

    for _ in range(quiet * scale):
        rows.append(0)
        rows.extend(white_row)

    ihdr = struct.pack(">IIBBBBB", dim, dim, 8, 0, 0, 0, 0)
    compressed = zlib.compress(bytes(rows), level=6)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", compressed) + _png_chunk(b"IEND", b"")
    )
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
