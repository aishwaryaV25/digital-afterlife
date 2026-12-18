"""Read ZIP payloads with a limit on decoder output, including BZIP2 and raw LZMA."""

from __future__ import annotations

import bz2
import copy
import lzma
import sys
import zipfile
import zlib


def _lzma_decoder(stream: zipfile.ZipExtFile) -> lzma.LZMADecompressor:
    header = stream.read(9)
    if len(header) != 9 or int.from_bytes(header[2:4], "little") != 5:
        raise ValueError("Invalid ZIP LZMA properties.")
    options = lzma._decode_filter_properties(lzma.FILTER_LZMA1, header[4:])
    if options["dict_size"] > 16 * 1024 * 1024:
        raise ValueError("ZIP LZMA dictionary exceeds the memory limit.")
    return lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=[options])


def read_zip(archive: zipfile.ZipFile, entry: zipfile.ZipInfo, limit: int) -> bytes:
    info = copy.copy(entry)
    if info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        # ZipExtFile otherwise silently clips the payload at the size recorded in the directory.
        info.file_size = sys.maxsize
        with archive.open(info) as stream:
            stream.MIN_READ_SIZE = 1
            return stream.read(limit)

    # ZipExtFile's BZIP2 and LZMA readers don't pass a limit to their decoder.
    # Read compressed bytes via its checked local header, then verify the CRC on decoded bytes.
    info.compress_type = zipfile.ZIP_STORED
    info.file_size = info.compress_size
    del info.CRC
    with archive.open(info) as stream:
        decoder = bz2.BZ2Decompressor() if entry.compress_type == zipfile.ZIP_BZIP2 else _lzma_decoder(stream)
        output = bytearray()
        while not decoder.eof and len(output) < limit:
            block = b""
            if decoder.needs_input:
                block = stream.read(65536)
                if not block:
                    if entry.compress_type == zipfile.ZIP_BZIP2 or entry.flag_bits & 2:
                        raise ValueError("Incomplete compressed ZIP member.")
                    break  # ZIP LZMA permits omission of the end-of-stream marker.
            output.extend(decoder.decompress(block, max_length=limit - len(output)))
        if len(output) < limit and zlib.crc32(output) != entry.CRC:
            raise zipfile.BadZipFile("Invalid ZIP member checksum.")
        return bytes(output)
