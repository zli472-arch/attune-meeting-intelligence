"""Read one RGB pixel from a non-interlaced 8-bit PNG using only the standard library."""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path


def read_pixel(path: Path, x: int, y: int) -> tuple[int, int, int]:
    payload = path.read_bytes()
    if payload[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a PNG file")
    cursor = 8
    idat = bytearray()
    width = height = color_type = bit_depth = interlace = 0
    while cursor < len(payload):
        length = struct.unpack(">I", payload[cursor : cursor + 4])[0]
        chunk_type = payload[cursor + 4 : cursor + 8]
        data = payload[cursor + 8 : cursor + 8 + length]
        cursor += 12 + length
        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", data)
        elif chunk_type == b"IDAT":
            idat.extend(data)
        elif chunk_type == b"IEND":
            break
    if bit_depth != 8 or color_type not in (2, 6) or interlace:
        raise ValueError("Only non-interlaced 8-bit RGB/RGBA PNGs are supported")
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError("Pixel is outside the image")

    channels = 3 if color_type == 2 else 4
    stride = width * channels
    decoded = zlib.decompress(bytes(idat))
    previous = bytearray(stride)
    offset = 0
    for row_index in range(height):
        filter_type = decoded[offset]
        raw = decoded[offset + 1 : offset + 1 + stride]
        offset += stride + 1
        row = bytearray(stride)
        for index, value in enumerate(raw):
            left = row[index - channels] if index >= channels else 0
            up = previous[index]
            upper_left = previous[index - channels] if index >= channels else 0
            if filter_type == 0:
                predictor = 0
            elif filter_type == 1:
                predictor = left
            elif filter_type == 2:
                predictor = up
            elif filter_type == 3:
                predictor = (left + up) // 2
            elif filter_type == 4:
                predictor = _paeth(left, up, upper_left)
            else:
                raise ValueError(f"Unsupported PNG filter {filter_type}")
            row[index] = (value + predictor) & 0xFF
        if row_index == y:
            start = x * channels
            return row[start], row[start + 1], row[start + 2]
        previous = row
    raise ValueError("Pixel was not decoded")


def _paeth(left: int, up: int, upper_left: int) -> int:
    estimate = left + up - upper_left
    left_distance = abs(estimate - left)
    up_distance = abs(estimate - up)
    upper_left_distance = abs(estimate - upper_left)
    if left_distance <= up_distance and left_distance <= upper_left_distance:
        return left
    if up_distance <= upper_left_distance:
        return up
    return upper_left


if __name__ == "__main__":
    print(",".join(str(value) for value in read_pixel(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]))))
