"""Local Writer, Calc, Impress and sandboxed Pandoc conversions."""

from __future__ import annotations

import contextlib
import csv
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import zipfile
from pathlib import Path
from time import monotonic

from file_converter.errors import ConverterError

_WRITER = frozenset({"docx", "doc", "odt", "rtf", "txt"})
_SHEETS = frozenset({"xlsx", "xls", "ods", "csv", "tsv"})
_SLIDES = frozenset({"pptx", "ppt", "odp"})
_MARKUP = frozenset({"md", "rst", "org", "textile", "epub", "fb2"})
DOCUMENT_FORMATS = _WRITER | _SHEETS | _SLIDES | _MARKUP
DOCUMENT_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "odt": "application/vnd.oasis.opendocument.text",
    "rtf": "application/rtf",
    "txt": "text/plain",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "csv": "text/csv",
    "tsv": "text/tab-separated-values",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "ppt": "application/vnd.ms-powerpoint",
    "odp": "application/vnd.oasis.opendocument.presentation",
    "md": "text/markdown",
    "rst": "text/x-rst",
    "org": "text/org",
    "textile": "text/x-textile",
    "epub": "application/epub+zip",
    "fb2": "application/x-fictionbook+xml",
    "pdf": "application/pdf",
}

_OOXML = {"word/document.xml": "docx", "xl/workbook.xml": "xlsx", "ppt/presentation.xml": "pptx"}
_TEXT = frozenset({"md", "rst", "org", "textile", "txt", "csv", "tsv"})
_PANDOC_READERS = {"md": "gfm-raw_html-yaml_metadata_block", "epub": "epub-raw_html"}
_PANDOC_WRITERS = {"md": "gfm-raw_html", "txt": "plain"}
_DELIMITERS = {"csv": ",", "tsv": "\t"}
_TEXT_FILTER = "Text (encoded):UTF8,LF,,,"
_CSV_FILTER = "Text - txt - csv (StarCalc)"
# Keep linked resources, macros and DDE inactive even on a trusted local machine.
_PROFILE = """<oor:items xmlns:oor="http://openoffice.org/2001/registry">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting">
<prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop>
<prop oor:name="DisableActiveContent" oor:op="fuse"><value>true</value></prop>
<prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop>
</item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update">
<prop oor:name="Link" oor:op="fuse"><value>2</value></prop>
</item>
<item oor:path="/org.openoffice.Office.Calc/Content/Update">
<prop oor:name="Link" oor:op="fuse"><value>2</value></prop>
</item>
</oor:items>"""


def document_targets(source: str) -> frozenset[str]:
    if source in _SHEETS:
        group = _SHEETS
    elif source in _SLIDES:
        group = _SLIDES
    elif source in _WRITER or source in _MARKUP:
        group = _WRITER | _MARKUP
    else:
        return frozenset()
    return (group | {"pdf"}) - {source}


def _zip_document(path: Path) -> str | None:
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.NameToInfo
            if "[Content_Types].xml" in members and "_rels/.rels" in members:
                for name, fmt in _OOXML.items():
                    if name in members and members[name].file_size > 0:
                        return fmt
            if "mimetype" in members and members["mimetype"].file_size <= 128:
                mime = archive.read("mimetype").strip()
                for fmt in ("odt", "ods", "odp", "epub"):
                    marker = "META-INF/container.xml" if fmt == "epub" else "content.xml"
                    if marker in members and mime == DOCUMENT_TYPES[fmt].encode():
                        return fmt
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile):
        return None
    return None


def detect_document(path: Path, filename: str) -> str | None:
    """Identify packaged documents from their contents. Text dialects need an extension."""
    with path.open("rb") as stream:
        header = stream.read(4096)
    if header.startswith(b"PK\x03\x04"):
        return _zip_document(path)
    if header.startswith(b"{\\rtf"):
        return "rtf"
    if header.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") and len(header) >= 512:
        ext = Path(filename).suffix[1:].lower()
        return ext if ext in {"xls", "ppt", "doc"} else "doc"
    if re.match(rb"(?:\xef\xbb\xbf)?\s*(?:<\?xml[^>]+>\s*)?<(?:\w+:)?FictionBook\b", header):
        return "fb2"

    ext = Path(filename).suffix[1:].lower()
    if ext == "markdown":
        ext = "md"
    if ext not in _TEXT or not header:
        return None
    try:
        with path.open(encoding="utf-8-sig") as text:
            while chunk := text.read(65536):
                if re.search(r"[\x00-\x08\x0b\x0e-\x1f\x7f]", chunk):
                    return None
    except UnicodeDecodeError:
        return None
    return ext


def _sheet_import(path: Path, source: str, deadline: float, timeout_seconds: int) -> str:
    sep = _DELIMITERS[source]
    with path.open(encoding="utf-8-sig", newline="") as stream:
        if source == "csv":
            with contextlib.suppress(csv.Error):
                sep = csv.Sniffer().sniff(stream.read(8192), delimiters=",;\t|").delimiter
            stream.seek(0)
        # Keep identifiers with leading zeros or more significant digits than Calc supports.
        text_columns = set()
        try:
            for row_index, row in enumerate(csv.reader(stream, delimiter=sep)):
                if row_index % 1024 == 0 and monotonic() >= deadline:
                    raise ConverterError(
                        504, "document_timeout", {"timeout_seconds": timeout_seconds}
                    )
                for index, value in enumerate(row, start=1):
                    if re.match(r"[+-]?(?:0\d|\d{16})", value):
                        text_columns.add(index)
        except csv.Error as exc:
            raise ConverterError(415, "document_unreadable") from exc
    columns = "/".join(f"{i}/2" for i in sorted(text_columns))
    # Token 13 must be present. Older options otherwise evaluate formulas on import.
    options = "0,true,false,true,false,false,0,false,false,false"
    return f"{_CSV_FILTER}:{ord(sep)},34,76,1,{columns},{options}"


def _office_export(source: str, target: str, lossless: bool) -> str:
    if target in _DELIMITERS:
        delimiter = ord(_DELIMITERS[target])
        return f"{target}:{_CSV_FILTER}:{delimiter},34,76,1,,0,false,true,true,false"
    if target != "pdf":
        return target
    app = "calc" if source in _SHEETS else "impress" if source in _SLIDES else "writer"
    options = {
        "UseLosslessCompression": {"type": "boolean", "value": str(lossless).lower()},
        "Quality": {"type": "long", "value": "90"},
        "ReduceImageResolution": {"type": "boolean", "value": str(not lossless).lower()},
        "MaxImageResolution": {"type": "long", "value": "300"},
        "ExportBookmarks": {"type": "boolean", "value": "true"},
        "EmbedStandardFonts": {"type": "boolean", "value": "true"},
    }
    return f"pdf:{app}_pdf_Export:{json.dumps(options)}"


def _run(command: list[str], output: Path, deadline: float, timeout_seconds: int) -> None:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise ConverterError(504, "document_timeout", {"timeout_seconds": timeout_seconds})
    try:
        proc = subprocess.Popen(
            command,
            cwd=output.parent,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            # Put soffice and spawned children in their own group for clean timeout kills.
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        raise ConverterError(503, f"{command[0]}_missing") from exc
    try:
        returncode = proc.wait(timeout=remaining)
    except subprocess.TimeoutExpired as exc:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=5)
        raise ConverterError(504, "document_timeout", {"timeout_seconds": timeout_seconds}) from exc
    if returncode or not output.is_file() or not output.stat().st_size:
        raise ConverterError(415, "document_unreadable")


def convert_document(
    input_path: Path,
    source: str,
    target: str,
    output_path: Path,
    timeout_seconds: int,
    *,
    lossless: bool = False,
) -> None:
    """Use native Office filters for layout and Pandoc for markup and book readers."""
    if target not in document_targets(source):
        raise ConverterError(
            400,
            "invalid_conversion",
            {
                "source_format": source.upper(),
                "target_format": target.upper(),
                "allowed_targets": ", ".join(sorted(document_targets(source))),
            },
        )
    deadline = monotonic() + timeout_seconds
    with tempfile.TemporaryDirectory(dir=output_path.parent, prefix="document-") as tmp:
        work = Path(tmp).resolve()
        source_path = input_path.resolve()
        if source_path.suffix.lower() != f".{source}":
            source_path = work / f"source.{source}"
            shutil.copyfile(input_path, source_path)

        def office(path: Path, fmt: str, to: str) -> Path:
            profile = work / "profile"
            (profile / "user").mkdir(parents=True)
            (profile / "user/registrymodifications.xcu").write_text(_PROFILE, encoding="utf-8")
            command = [
                "soffice",
                "--headless",
                "--norestore",
                f"-env:UserInstallation={profile.as_uri()}",
            ]
            if fmt in _DELIMITERS:
                command.append(f"--infilter={_sheet_import(path, fmt, deadline, timeout_seconds)}")
            elif fmt == "txt":
                command.append(f"--infilter={_TEXT_FILTER}")
            command.extend(
                [
                    "--convert-to",
                    _office_export(fmt, to, lossless),
                    "--outdir",
                    str(work),
                    str(path),
                ]
            )
            result = work / f"{path.stem}.{to}"
            _run(command, result, deadline, timeout_seconds)
            return result

        def pandoc(path: Path, fmt: str, to: str) -> Path:
            reader = _PANDOC_READERS.get(fmt, fmt)
            writer = _PANDOC_WRITERS.get(to, to)
            command = ["pandoc", "--sandbox", "--wrap=none", "-f", reader, "-t", writer]
            if to == "rtf":
                command.append("--standalone")
            result = work / f"translated.{to}"
            _run([*command, "-o", str(result), str(path)], result, deadline, timeout_seconds)
            return result

        # Distribution builds of Pandoc cannot read DOCX/EPUB templates in sandbox mode.
        # Writer's text export can loop indefinitely on tables.
        if (
            target == "txt"
            or target in _MARKUP - {"epub"}
            or (source in _MARKUP and target == "rtf")
        ):
            if source in {"doc", "txt"}:
                source_path = office(source_path, source, "docx")
                source = "docx"
            converted = pandoc(source_path, source, target)
        else:
            if source in _MARKUP:
                source_path = pandoc(source_path, source, "rtf")
                source = "rtf"
            converted = office(source_path, source, target)
        converted.replace(output_path)
