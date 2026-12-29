"""The five kinds of file that people ask for, such as "photos"."""

from __future__ import annotations

from typing import Literal, get_args

from sqlalchemy import ColumnElement, and_, func, not_, or_

from .db import Version

Kind = Literal["photo", "video", "sound", "document", "table"]
KINDS: tuple[Kind, ...] = get_args(Kind)

# By how the name ends, because the registry has one media type for films and for sound in an MP4 file, and
# none at all for some others.
_ENDINGS: dict[Kind, str] = {
    "photo": "jpg jpeg png gif webp heic heif avif tif tiff bmp svg dng cr2 nef arw",
    "video": "mp4 m4v mov avi mkv webm wmv 3gp flv mpg mpeg ogv mts swf",
    "sound": "mp3 wav m4a m4b ogg oga opus flac aac wma amr aif aiff mid midi",
    "document": "pdf doc docx odt rtf txt md html htm epub ppt pptx odp pages tex",
    "table": "xls xlsx xlsm ods csv tsv numbers",
}
# For names that end in something else, or in nothing.
_TYPES: dict[Kind, tuple[str, ...]] = {
    "photo": ("image/%",),
    "video": ("video/%",),
    "sound": ("audio/%",),
    "document": ("application/pdf", "application/msword", "application/rtf", "text/plain", "text/html"),
    "table": ("text/csv", "text/tab-separated-values", "application/vnd.ms-excel"),
}


def _ends(kinds: tuple[Kind, ...]) -> ColumnElement[bool]:
    name = func.lower(Version.filename)
    return or_(*(name.like(f"%.{ending}") for kind in kinds for ending in _ENDINGS[kind].split()))


def is_kind(kind: Kind) -> ColumnElement[bool]:
    """Whether a version is a file of this kind."""
    by_type = or_(*(func.lower(Version.media_type).like(pattern) for pattern in _TYPES[kind]))
    return or_(_ends((kind,)), and_(by_type, not_(_ends(KINDS))))
