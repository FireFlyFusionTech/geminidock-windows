"""Small independent JSONL inputs, with byte-exact UTF-8 segments and a per-part receipt."""

import json
import re
import secrets
from pathlib import Path

from .contracts import DockError, encode
from .source import exclusion, read_source
from .workspace import check_names, reject_constant, sha

SIZES = (16, 32, 64)
MAX_PART = max(SIZES) * 1024
MAX_PARTS = 4
MAX_ROUND = MAX_PARTS + 1  # Keep room for a context request even at the largest base size.
HEX = re.compile(r"[0-9a-f]{64}")
ROW_KEYS = {"path", "sha256", "line", "column", "offset", "text"}


def unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def strict_json(data, code="INVALID_PACKET"):
    try:
        value = json.loads(
            data.decode("utf-8"), object_pairs_hook=unique, parse_constant=reject_constant
        )
        # Reject lone UTF-16 surrogates and floats that overflowed during parsing.
        encode(value).encode()
        return value
    except (ValueError, UnicodeError, RecursionError):
        raise DockError(code) from None


def record(obj):
    return (encode(obj) + "\n").encode()


def reticket(raw):
    """A supplement is a new round, unlike re-opening an existing pending round."""
    unpack(raw)
    return raw.rsplit(b"\n", 2)[0] + b"\n" + record({"ticket": secrets.token_hex(16)})


def _end(text, start, available):
    """Largest prefix that fits after JSON escaping. Prefer whole lines."""
    high = min(len(text), start + available)

    def fits(stop):
        return len(encode(text[start:stop]).encode()) - 2 <= available

    if fits(high):
        end = high
    else:
        low = start
        while low + 1 < high:
            mid = (low + high) // 2
            if fits(mid):
                low = mid
            else:
                high = mid
        end = low
    if end != len(text):
        newline = text.rfind("\n", start, end)
        if newline >= start:
            return newline + 1
    return end


def generate(source, part_kib=32):
    if part_kib not in SIZES:
        raise DockError("INVALID_PART_SIZE")
    check_names(source["files"])
    budget = part_kib * 1024 - len(record({"ticket": "0" * 32}))
    buf = bytearray()

    def finish():
        buf.extend(record({"ticket": secrets.token_hex(16)}))
        data = bytes(buf)
        buf.clear()
        return data

    for path, meta in source["files"].items():
        text, checksum, size = read_source(Path(source["root"]), path)
        if checksum != meta["sha256"] or size != meta["bytes"]:
            raise DockError("SOURCE_CHANGED")
        line, column, offset, start = 1, 0, 0, 0
        while True:
            row = dict(path=path, sha256=checksum, line=line, column=column, offset=offset, text="")
            free = budget - len(record(row))
            if free < 6:
                raise DockError("PATH_OVER_BUDGET")
            # Do not split a second file just to fill unused space.
            if buf and (
                size > free - len(buf) or len(record(dict(row, text=text))) > budget - len(buf)
            ):
                yield finish()
            end = _end(text, start, free - len(buf))
            piece = text[start:end]
            if not piece and text:
                raise DockError("PACKET_OVER_BUDGET")
            buf.extend(record(dict(row, text=piece)))
            if len(buf) > budget:
                raise DockError("PACKET_OVER_BUDGET")
            if end == len(text):
                break
            yield finish()
            line += piece.count("\n")
            column = len(piece.rsplit("\n", 1)[1]) if "\n" in piece else column + len(piece)
            offset += len(piece.encode())
            start = end
    if buf:
        yield finish()


def unpack(data):
    if len(data) > MAX_PART or not data.endswith(b"\n"):
        raise DockError("INVALID_PACKET")
    entries = [strict_json(row) for row in data[:-1].split(b"\n")]
    end = entries.pop()
    if (
        not entries
        or not isinstance(end, dict)
        or end.keys() != {"ticket"}
        or not isinstance(end["ticket"], str)
        or not re.fullmatch("[a-f0-9]{32}", end["ticket"])
    ):
        raise DockError("INVALID_PACKET")
    paths = []
    for row in entries:
        if (
            not isinstance(row, dict)
            or row.keys() != ROW_KEYS
            or any(not isinstance(row[k], str) for k in ("text", "path", "sha256"))
            or not HEX.fullmatch(row["sha256"])
            or any(type(row[k]) is not int or row[k] < 0 for k in ("offset", "line", "column"))
            or not row["line"]
            or "\0" in row["text"]
        ):
            raise DockError("INVALID_PACKET")
        paths.append(row["path"])
    check_names(paths)
    if any(exclusion(p) for p in paths):
        raise DockError("INVALID_PACKET")
    return entries, end["ticket"]


def reconstruct(data):
    """Only complete originals can serve as patch preimages, even at a batch boundary."""
    originals = {}
    for rows, _ in data:
        for row in rows:
            originals.setdefault(row["path"], []).append(row)
    result = {}
    for path, entries in originals.items():
        joined = bytearray()
        for row in entries:
            if row["offset"] != len(joined) or row["sha256"] != entries[0]["sha256"]:
                break
            joined.extend(row["text"].encode())
        else:
            if sha(joined) == entries[0]["sha256"]:
                result[path] = bytes(joined)
    return result
