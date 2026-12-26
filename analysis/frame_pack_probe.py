"""Lossless PNG archive codec shared by the formal and retrospective tools."""
import os
import json
import hashlib
import struct
import zlib
import collections
import re
from pathlib import Path

os.environ.update(OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1")
import numpy as np
import zstandard as zs

PNG = b'\x89PNG\r\n\x1a\n'
MAGIC = b'P1PROBE1'
U = struct.Struct('>I')
ENC = zs.ZstdCompressor(level=5, write_checksum=True, threads=0)
DEC = zs.ZstdDecompressor()
SPAN = 16
LIMIT = 512 * 1024**2


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def data(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NOATIME), 'rb') as f:
        return f.read()


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def chunk(kind, value):
    return U.pack(len(value)) + kind + value + U.pack(zlib.crc32(kind + value))


def unpack_png(png):
    # Only canonical non-interlaced 640 x 640 RGB8 or grayscale16. Anything
    # else falls back to an intact PNG when encoding.
    if png[:8] != PNG or png[12:16] != b'IHDR' or len(png) < 57:
        return None
    ihdr = png[16:29]
    shape = struct.unpack('>IIBBBBB', ihdr)
    if shape not in ((640, 640, 8, 2, 0, 0, 0), (640, 640, 16, 0, 0, 0, 0)):
        return None
    parts = []
    pos = 33
    while pos < len(png) - 12:
        size = U.unpack_from(png, pos)[0]
        if png[pos+4:pos+8] != b'IDAT' or size > 65536:
            return None
        parts.append(png[pos+8:pos+8+size])
        pos += size + 12
    try:
        raw = zlib.decompress(b''.join(parts))
    except zlib.error:
        return None
    if len(raw) != 640 * (1 + 640 * (3 if shape[2] == 8 else 2)):
        return None
    return ihdr, raw


def make_png(header, raw):
    co = zlib.compressobj(6, zlib.DEFLATED, 15, 9, zlib.Z_FILTERED)
    stream = co.compress(raw) + co.flush()
    parts = [chunk(b'IDAT', stream[i:i+65536]) for i in range(0, len(stream), 65536)]
    return PNG + chunk(b'IHDR', header) + b''.join(parts) + chunk(b'IEND', b'')


def xor(left, right):
    require(len(left) == len(right), 'delta shape')
    return np.bitwise_xor(np.frombuffer(left, np.uint8), np.frombuffer(right, np.uint8)).tobytes()


def stream_id(name):
    if name.startswith('frames/'):
        return re.sub(r'^frame_\d+_', '', Path(name).name)
    return 'call/' + Path(name).name


def encode(records, blobs, temporal):
    # Archive stores every path, mode, nanosecond timestamp, size, digest and dependency.
    # A delta always references an earlier item in the same formal run.
    seen, previous = {}, {}
    index, payload = [], bytearray()
    stats = collections.Counter()
    for i, (meta, png) in enumerate(zip(records, blobs)):
        name, _, _, size, h = meta
        mode, ref, part = 'K', -1, png
        if h in seen:
            ref = seen[h]
            require(blobs[ref] == png, 'same digest, different bytes')
            mode, part = 'D', b''
        else:
            seen[h] = i
            if temporal:
                key = stream_id(name)
                entry = unpack_png(png)
                if entry is None:
                    previous.pop(key, None)
                    stats['unsupported'] += 1
                else:
                    ihdr, raw = entry
                    depth = 0
                    if key in previous:
                        j, old_header, old_raw, old_depth = previous[key]
                        if old_header == ihdr and old_depth < SPAN - 1:
                            candidate = ENC.compress(xor(old_raw, raw))
                            if len(candidate) < size:
                                if make_png(ihdr, raw) == png:
                                    mode, ref, part, depth = 'X', j, candidate, old_depth + 1
                                else:
                                    stats['mismatch'] += 1
                            else:
                                stats['oversize'] += 1
                    previous[key] = (i, ihdr, raw, depth)
        stats[mode] += 1
        stats['bytes_' + mode] += size
        index.append(meta + [mode, ref, len(part)])
        payload += part
    info = dict(index=index, zlib=zlib.ZLIB_RUNTIME_VERSION, zstd=zs.__version__, span=SPAN)
    tiny = ENC.compress(json.dumps(info, separators=(',', ':')).encode('utf8'))
    return MAGIC + U.pack(len(tiny)) + tiny + payload, stats, len(tiny) + 12


def decode(path, digest):
    # Decoder sees only the closed, reopened package and expected package digest.
    b = data(path)
    require(sha(b) == digest and b.startswith(MAGIC), 'package checksum or signature')
    off = U.unpack_from(b, 8)[0] + 12
    info = json.loads(DEC.decompress(b[12:off]))
    require(info['zlib'] == zlib.ZLIB_RUNTIME_VERSION, 'recheck deflater before changing runtime')
    pixels = {}
    files, contents = [], []
    for i, rec in enumerate(info['index']):
        name, perm, stamp, size, h, mode, j, n = rec
        part = b[off:off+n]
        off += n
        require(len(part) == n, 'truncated')
        if mode == 'D':
            require(0 <= j < i and not n, 'bad duplicate')
            png = contents[j]
        elif mode == 'K':
            png = part
        elif mode == 'X':
            require(0 <= j < i, 'bad delta')
            ihdr, base = pixels.pop(j) if j in pixels else unpack_png(contents[j])
            raw = xor(base, DEC.decompress(part))
            png = make_png(ihdr, raw)
            pixels[i] = (ihdr, raw)
        else:
            raise ValueError('unknown mode')
        require(len(png) == size and sha(png) == h, name)
        files.append([name, perm, stamp, size, h])
        contents.append(png)
    require(off == len(b), 'trailing data')
    return files, contents
