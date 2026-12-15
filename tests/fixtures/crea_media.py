"""Crea le immagini e il suono delle pagine di prova in ``pages/media/`` (solo libreria standard).

    python tests/fixtures/crea_media.py

I file creati sono nel repository: questo script serve solo a rifarli.
"""

from __future__ import annotations

import math
import struct
import wave
import zlib
from pathlib import Path

OUT = Path(__file__).parent / "pages" / "media"


def png(path: Path, width: int, height: int, color: tuple[int, int, int]) -> None:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    # Un riquadro più scuro nell'angolo, per vedere eventuali deformazioni.
    dark = tuple(c // 2 for c in color)
    rows = b"".join(
        b"\x00" + b"".join(bytes(dark if x < width // 4 and y < height // 4 else color) for x in range(width))
        for y in range(height)
    )
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def _lzw(pixels: list[int]) -> bytes:
    """Dati LZW senza compressione: un codice di azzeramento prima di ogni pixel (codici a 3 bit)."""
    clear, end, size = 4, 5, 3
    codes = [c for p in pixels for c in (clear, p)] + [end]
    bits = 0
    nbits = 0
    out = bytearray()
    for code in codes:
        bits |= code << nbits
        nbits += size
        while nbits >= 8:
            out.append(bits & 0xFF)
            bits >>= 8
            nbits -= 8
    if nbits:
        out.append(bits & 0xFF)
    blocks = b"".join(bytes([len(out[i:i + 255])]) + bytes(out[i:i + 255]) for i in range(0, len(out), 255))
    return bytes([2]) + blocks + b"\x00"


def gif(path: Path, frames: list[list[int]], side: int = 20) -> None:
    """GIF di ``side``×``side`` px; ogni fotogramma è un elenco di indici di colore (0-3)."""
    palette = bytes([255, 255, 255, 200, 30, 30, 30, 30, 200, 0, 0, 0])
    data = b"GIF89a" + struct.pack("<HHBBB", side, side, 0b10000001, 0, 0) + palette
    if len(frames) > 1:  # ripetizione infinita
        data += b"\x21\xFF\x0BNETSCAPE2.0\x03\x01\x00\x00\x00"
    for pixels in frames:
        data += b"\x21\xF9\x04\x04" + struct.pack("<H", 50) + b"\x00\x00"  # controllo grafico, 0,5 s
        data += b"\x2C" + struct.pack("<HHHHB", 0, 0, side, side, 0) + _lzw(pixels)
    path.write_bytes(data + b"\x3B")


def tone(path: Path, seconds: float = 1.0, rate: int = 8000, freq: float = 440.0) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / rate))) for i in range(int(seconds * rate))
        ))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    png(OUT / "piccola.png", 100, 100, (60, 140, 200))
    png(OUT / "grande.png", 800, 600, (60, 160, 90))
    png(OUT / "distanziatore.png", 1, 1, (255, 255, 255))
    n = 20 * 20
    gif(OUT / "animata.gif", [[1] * n, [2] * n])
    gif(OUT / "ferma.gif", [[1] * (n // 2) + [2] * (n // 2)])
    tone(OUT / "suono.wav")


if __name__ == "__main__":
    main()
