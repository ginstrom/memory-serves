"""2.x mem_parser tests, ported to memoryserves.web.mem_parser (step 05).

2.x passed mocks with ``getchildren()`` (an lxml/ElementTree method removed in Python 3.9);
the port builds real ElementTree elements. ``creator`` is now read as ``created_by``.
"""

import io
import unittest
import xml.etree.ElementTree as ET

import pytest

from memoryserves.web import mem_parser


def element(**children):
    parent = ET.Element("record")
    for tag, text in children.items():
        ET.SubElement(parent, tag).text = text
    return parent


class TestE2D(unittest.TestCase):
    def test_empty(self):
        assert mem_parser.e2d(element()) == {}

    def test_unicode_child(self):
        assert mem_parser.e2d(element(source="日本語")) == {"source": "日本語"}

    def test_utf8_child(self):
        root = ET.fromstring("<record><source>text</source></record>".encode())
        assert mem_parser.e2d(root) == {"source": "text"}

    def test_empty_child(self):
        assert mem_parser.e2d(element(source=None)) == {"source": ""}

    def test_creator_is_created_by(self):
        assert mem_parser.e2d(element(creator="Ryan")) == {"created_by": "Ryan"}


def test_control_characters_are_tolerated():
    xml = b"<memory><records><record><source>a\x01b</source><trans>t</trans></record></records></memory>"
    root = mem_parser.get_root(io.BytesIO(xml))
    (record,) = mem_parser.get_records(root)
    assert mem_parser.record_fields(record)["source"] == "a\x01b"


def test_not_xml_is_a_memory_file_error():
    with pytest.raises(mem_parser.MemoryFileError):
        mem_parser.get_root(io.BytesIO(b"<memory><records>"))
