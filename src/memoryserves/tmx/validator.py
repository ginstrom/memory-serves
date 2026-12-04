"""Checks TMX bytes against the three rules 2.1.3's ``TMX/validator.py`` implemented (the rest of
that module is the TMX 1.4 text, as docstrings): well-formed XML, Unicode text, and a ``<tmx>``
root holding exactly a ``<header>`` and a ``<body>``."""

import codecs
import xml.etree.ElementTree as ET


class TmxValidationError(Exception):
    pass


def rule_1_1_xml_compliance(data: bytes) -> ET.Element:
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise TmxValidationError(f"1.1. XML Compliance -- {exc}") from exc


def rule_1_2_character_encoding(data: bytes) -> bool:
    """UTF-16 (with a BOM), UTF-8 or ASCII."""
    try:
        if data.startswith(codecs.BOM_UTF16):
            data[len(codecs.BOM_UTF16):].decode("utf-16")
        else:
            data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TmxValidationError(f"1.2. Character Encoding -- {exc}") from exc
    return True


def rule_2_general_structure(root: ET.Element) -> bool:
    problems = []
    if root.tag != "tmx":
        problems.append(f"Root tag should be tmx but is {root.tag}")
    elif [child.tag for child in root] != ["header", "body"]:
        problems.append(f"Root should hold header and body, but holds {[child.tag for child in root]}")
    if problems:
        raise TmxValidationError("2. General Structure -- " + "; ".join(problems))
    return True


def validate_data(data: bytes) -> bool:
    """True, or ``TmxValidationError`` naming the rule that failed."""
    root = rule_1_1_xml_compliance(data)
    rule_1_2_character_encoding(data)
    rule_2_general_structure(root)
    return True
