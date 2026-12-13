"""Streaming reader for the POST /uploads multipart body (parts: image, capture, signature).

The body is parsed as it arrives with python-multipart's streaming parser. The image part is
capped at 8 MB: as soon as it exceeds that, reading stops and `image_too_large` is set (the
service answers IMAGE_INVALID). Text parts are capped at 64 KB; duplicate parts are refused.
"""

from dataclasses import dataclass, field

from fastapi import Request
from python_multipart.exceptions import FormParserError
from python_multipart.multipart import MultipartParser, parse_options_header

from app.core.errors import AppError, ErrorCode
from app.services.images import MAX_IMAGE_BYTES

MAX_TEXT_PART_BYTES = 64 * 1024
PARTS = ("image", "capture", "signature")


@dataclass
class UploadForm:
    image: bytes | None = None
    capture: str | None = None
    signature: str | None = None
    image_too_large: bool = False


class _ImageTooLarge(Exception):
    pass


def _invalid(field_name: str, issue: str) -> AppError:
    return AppError(
        ErrorCode.VALIDATION_FAILED,
        "The request failed validation.",
        details=[{"field": field_name, "issue": issue}],
    )


@dataclass
class _State:
    form: UploadForm
    header_field: bytearray = field(default_factory=bytearray)
    header_value: bytearray = field(default_factory=bytearray)
    headers: dict[bytes, bytes] = field(default_factory=dict)
    name: str | None = None
    data: bytearray = field(default_factory=bytearray)
    seen: set[str] = field(default_factory=set)


def _parser(boundary: bytes, state: _State) -> MultipartParser:
    def on_part_begin() -> None:
        state.headers.clear()
        state.name = None
        state.data = bytearray()

    def on_header_field(data: bytes, start: int, end: int) -> None:
        state.header_field += data[start:end]

    def on_header_value(data: bytes, start: int, end: int) -> None:
        state.header_value += data[start:end]

    def on_header_end() -> None:
        state.headers[bytes(state.header_field).lower()] = bytes(state.header_value)
        state.header_field.clear()
        state.header_value.clear()

    def on_headers_finished() -> None:
        _, params = parse_options_header(state.headers.get(b"content-disposition", b""))
        raw_name = params.get(b"name", b"")
        state.name = raw_name.decode("utf-8", errors="replace") if raw_name else ""
        if state.name in state.seen:
            raise _invalid(state.name, "part sent more than once")
        state.seen.add(state.name)

    def on_part_data(data: bytes, start: int, end: int) -> None:
        state.data += data[start:end]
        limit = MAX_IMAGE_BYTES if state.name == "image" else MAX_TEXT_PART_BYTES
        if len(state.data) > limit:
            if state.name == "image":
                raise _ImageTooLarge
            raise _invalid(state.name or "body", "part too large")

    def on_part_end() -> None:
        if state.name == "image":
            state.form.image = bytes(state.data)
        elif state.name in ("capture", "signature"):
            try:
                text = bytes(state.data).decode("utf-8")
            except UnicodeDecodeError as exc:
                raise _invalid(state.name, "must be UTF-8 text") from exc
            setattr(state.form, state.name, text)

    callbacks = {
        "on_part_begin": on_part_begin,
        "on_header_field": on_header_field,
        "on_header_value": on_header_value,
        "on_header_end": on_header_end,
        "on_headers_finished": on_headers_finished,
        "on_part_data": on_part_data,
        "on_part_end": on_part_end,
    }
    return MultipartParser(boundary, callbacks)  # type: ignore[arg-type]  # TypedDict of callables


async def read_upload_form(request: Request) -> UploadForm:
    """Parse the multipart body with size caps. Raises VALIDATION_FAILED for a malformed body."""
    content_type, params = parse_options_header(request.headers.get("content-type", ""))
    boundary = params.get(b"boundary")
    if content_type != b"multipart/form-data" or not boundary:
        raise _invalid("body", "must be multipart/form-data with parts image, capture, signature")
    state = _State(form=UploadForm())
    parser = _parser(boundary, state)
    try:
        async for chunk in request.stream():
            parser.write(chunk)
        parser.finalize()
    except _ImageTooLarge:
        state.form.image_too_large = True  # stop reading; the rest of the body is not needed
    except FormParserError as exc:
        raise _invalid("body", "malformed multipart body") from exc
    return state.form
