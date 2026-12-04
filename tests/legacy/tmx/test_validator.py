"""2.x ``TMX.validator`` tests, ported to ``memoryserves.tmx.validator`` (step 08).

The module takes bytes instead of a file object, and ``rule_1_1_xml_compliance`` returns the
root element for ``rule_2_general_structure``."""

import pytest

from memoryserves.tmx import validator

SAMPLEDOC = r"""<?xml version="1.0"?>
<!-- Example of TMX document -->
<tmx version="1.4">
 <header
  creationtool="XYZTool"
  creationtoolversion="1.01-023"
  datatype="PlainText"
  segtype="sentence"
  adminlang="en-us"
  srclang="EN"
  o-tmf="ABCTransMem"
  creationdate="20020101T163812Z"
  creationid="ThomasJ"
  changedate="20020413T023401Z"
  changeid="Amity"
  o-encoding="iso-8859-1"
 >
  <note>This is a note at document level.</note>
  <prop type="RTFPreamble">{\rtf1\ansi\tag etc...{\fonttbl}</prop>
  <ude name="MacRoman" base="Macintosh">
   <map unicode="#xF8FF" code="#xF0" ent="Apple_logo" subst="[Apple]"/>
  </ude>
 </header>
 <body>
  <tu
   tuid="0001"
   datatype="Text"
   usagecount="2"
   lastusagedate="19970314T023401Z"
  >
   <note>Text of a note at the TU level.</note>
   <prop type="x-Domain">Computing</prop>
   <prop type="x-Project">P&#x00E6;gasus</prop>
   <tuv
    xml:lang="EN"
    creationdate="19970212T153400Z"
    creationid="BobW"
   >
    <seg>data (with a non-standard character: &#xF8FF;).</seg>
   </tuv>
   <tuv
    xml:lang="FR-CA"
    creationdate="19970309T021145Z"
    creationid="BobW"
    changedate="19970314T023401Z"
    changeid="ManonD"
   >
    <prop type="Origin">MT</prop>
    <seg>donn&#xE9;es (avec un caract&#xE8;re non standard: &#xF8FF;).</seg>
   </tuv>
  </tu>
  <tu
   tuid="0002"
   srclang="*all*"
  >
   <prop type="Domain">Cooking</prop>
   <tuv xml:lang="EN">
    <seg>menu</seg>
   </tuv>
   <tuv xml:lang="FR-CA">
    <seg>menu</seg>
   </tuv>
   <tuv xml:lang="FR-FR">
    <seg>menu</seg>
   </tuv>
  </tu>
 </body>
</tmx>"""

class TestSampleDoc:
    def test_validate_data(self):
        assert validator.validate_data(SAMPLEDOC.encode()), "Sample file should validate"

    def test_rule_1_1_xml_compliance(self):
        assert validator.rule_1_1_xml_compliance(SAMPLEDOC.encode()).tag == "tmx"

    def test_rule_1_2_character_encoding(self):
        assert validator.rule_1_2_character_encoding(SAMPLEDOC.encode()), "Sample file should validate"

    def test_rule_2_general_structure(self):
        assert validator.rule_2_general_structure(validator.rule_1_1_xml_compliance(SAMPLEDOC.encode()))


class TestRuleCharacterEncoding:
    def test_utf16(self):
        assert validator.rule_1_2_character_encoding(bytes([0xFF, 0xFE, 0x34, 0x02]))

    def test_utf8(self):
        assert validator.rule_1_2_character_encoding("日本語".encode())

    def test_sjis(self):
        with pytest.raises(validator.TmxValidationError):
            validator.rule_1_2_character_encoding("日本語".encode("sjis"))


def structure(body: str):
    text = f'''<?xml version="1.0"?>
    <!-- Example of TMX document -->
    {body}'''
    return validator.rule_2_general_structure(validator.rule_1_1_xml_compliance(text.encode()))


class TestRuleGeneralStructure:
    def test_basic(self):
        assert structure('<tmx version="1.4"><header></header><body></body></tmx>')

    @pytest.mark.parametrize("body", [
        "<not_tmx><header></header><body></body></not_tmx>",
        '<tmx version="1.4"><header></header><body></body><other></other></tmx>',
        '<tmx version="1.4"><not_header></not_header><body></body></tmx>',
        '<tmx version="1.4"><header></header><not_body></not_body></tmx>',
    ], ids=["no_root", "three_children", "no_header", "no_body"])
    def test_bad_structure(self, body):
        with pytest.raises(validator.TmxValidationError):
            structure(body)
