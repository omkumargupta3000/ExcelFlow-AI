"""Resolve only names from Excel's external-link manifest, never fetching targets."""

from io import BytesIO
from zipfile import ZipFile
from urllib.parse import unquote, urlsplit
from pathlib import PurePosixPath
from defusedxml import ElementTree as ET
import posixpath
import re

PACKAGE_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def workbook_basename(name):
    """Normalize a local upload name or a workbook's target to a safe basename.
    The result is a matching label, not a local or network path.
    """
    text = unquote(str(name)).replace("\\", "/")
    if "://" in text:
        text = urlsplit(text).path
    result = text.rsplit("/", 1)[-1]
    if (
        not result
        or len(result) > 160
        or not result.lower().endswith(".xlsx")
        or any(c in result for c in ("[", "]", "\x00", "!"))
    ):
        raise ValueError("External link target is not a supported .xlsx filename")
    return result


def _read_xml(z, name):
    member = z.getinfo(name)
    if member.file_size > 2 * 1024 * 1024:
        raise ValueError("Workbook relationship XML exceeds the safe size limit")
    return ET.fromstring(z.read(member))


def _relationships(z, name):
    return {
        item.get("Id"): item
        for item in _read_xml(z, name)
        if item.tag == PACKAGE_REL + "Relationship"
    }


def read_link_manifest(data):
    """Return {one-based external reference index: uploaded filename}.

    The externalLink parts and their destination relationships are read directly
    from the container. No external workbook cache, URL or path is used as data.
    Malformed/unsupported entries are omitted and fail closed when referenced.
    Input should have already passed the workbook archive safety checks.
    """
    result = {}
    with ZipFile(BytesIO(data)) as z:
        root = _read_xml(z, "xl/workbook.xml")
        refs = [
            e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "externalReference"
        ]
        if not refs:
            return result
        try:
            rels = _relationships(z, "xl/_rels/workbook.xml.rels")
        except KeyError:
            return result
        names = set(z.namelist())
        for i, ref in enumerate(refs, 1):
            try:
                rel = rels[ref.attrib[REL_NS + "id"]]
                if (
                    not rel.get("Type", "").endswith("/externalLink")
                    or rel.get("TargetMode") == "External"
                ):
                    continue
                target = rel.attrib["Target"]
                part = posixpath.normpath(
                    target.lstrip("/")
                    if target.startswith("/")
                    else posixpath.join("xl", target)
                )
                # Never dereference a path outside the archive's external-link parts.
                if (
                    not re.fullmatch(r"xl/externalLinks/externalLink[0-9]+\.xml", part)
                    or part not in names
                ):
                    continue
                external = _read_xml(z, part)
                book = next(
                    e
                    for e in external.iter()
                    if e.tag.rsplit("}", 1)[-1] == "externalBook"
                )
                relfile = str(
                    PurePosixPath(part).parent
                    / "_rels"
                    / (PurePosixPath(part).name + ".rels")
                )
                dest = _relationships(z, relfile)[book.attrib[REL_NS + "id"]]
                if (
                    not dest.get("Type", "").endswith("/externalLinkPath")
                    or dest.get("TargetMode") != "External"
                ):
                    continue
                result[str(i)] = workbook_basename(dest.attrib["Target"])
            except (KeyError, ValueError, StopIteration, ET.ParseError):
                continue
    return result
