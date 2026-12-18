"""Formats are read from bytes, not believed from names."""

from __future__ import annotations

import zipfile

import pytest

from afterlife.formats import identify
from afterlife.formats.identify import identifier

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000000000500"
    "01a5f645400000000049454e44ae426082"
)


def check(tmp_path, data, name):
    (tmp_path / "upload").write_bytes(data)
    return identifier().identify(tmp_path / "upload", name)


def test_signature_beats_a_misleading_name(tmp_path):
    found = check(tmp_path, PNG, "holiday.docx")
    assert (found.media_type, found.basis) == ("image/png", "signature")
    assert found.puid in {"fmt/11", "fmt/12", "fmt/13"}
    assert found.risk.level == "low" and "NARA" in found.risk.source


def test_plain_text_falls_back_to_the_extension(tmp_path):
    found = check(tmp_path, b"a,b\n1,2\n", "readings.csv")
    assert (found.puid, found.basis) == ("x-fmt/18", "extension")


def test_unknown_bytes_are_called_unknown(tmp_path):
    found = check(tmp_path, b"\x00\x01\x02 nothing in particular", "mystery.qqq")
    assert (found.puid, found.risk, found.basis) == (None, None, "none")


def test_legacy_word_document_carries_a_migration_plan():
    risk = identify.risk_for("fmt/40")
    assert risk.action == "Transform" and "ODT" in risk.plan


def test_word_documents_are_recognised_inside_their_zip(tmp_path):
    with zipfile.ZipFile(tmp_path / "upload", "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types><Override PartName="/word/document.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        )
        archive.writestr("word/document.xml", "<w:document/>")
    assert identifier().identify(tmp_path / "upload", "letter.docx").puid == "fmt/412"


def test_a_decompression_bomb_is_never_inflated(tmp_path, monkeypatch):
    with zipfile.ZipFile(tmp_path / "upload", "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", b"\0" * (identify.MAX_MEMBER + 1))

    def refuse(*_args, **_kwargs):
        raise AssertionError("the archive was opened")

    monkeypatch.setattr("fido.fido.ZipPackage", refuse)
    assert identifier().identify(tmp_path / "upload", "bomb.docx").puid == "x-fmt/263"


@pytest.mark.parametrize("data", [b"PK\x03\x04garbage", b"\xd0\xcf\x11\xe0garbage", b"PK", b"%PDF-"])
def test_damaged_containers_do_not_raise(tmp_path, data):
    assert check(tmp_path, data, "broken.bin").media_type
