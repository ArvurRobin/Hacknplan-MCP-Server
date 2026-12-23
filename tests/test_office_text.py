"""Tests for reading Office documents, harmful and damaged ones included."""

from __future__ import annotations

import random
import unittest
from unittest import mock

from hacknplan_mcp import file_reader
from hacknplan_mcp.errors import UnreadableFileError
from hacknplan_mcp.file_reader import read_text
from hacknplan_mcp.office_text import MAX_TEXT_LENGTH, read_office_file
from tests.documents import SHEET_ENTRY, excel, paragraph, word, zip_archive

MEGABYTE = 1024 * 1024


class HarmlessDocuments(unittest.TestCase):
    """Normal documents open, and nothing in them gets lost."""

    def test_word_with_table(self):
        row = "".join(
            f"<w:tc>{paragraph(text)}</w:tc>" for text in ("Sword", "12", "rare")
        )
        content = f"{paragraph('Grüße')}<w:tbl><w:tr>{row}</w:tr></w:tbl>"
        content += paragraph("The end")
        self.assertEqual(read_text(word(content)), "Grüße\nSword | 12 | rare\nThe end")

    def test_excel(self):
        rows = (
            '<row><c r="A1" t="s"><v>1</v></c><c r="D1"><v>7</v></c></row>'
            '<row><c r="B2" t="inlineStr"><is><t>inline</t></is></c></row>'
            '<row><c r="A3" t="s"><v>0</v></c></row>'
        )
        text = read_text(excel(rows, "<si><t>first</t></si><si><t>second</t></si>"))
        lines = ["--- Sheet Weapons ---", "second |  |  | 7", " | inline", "first"]
        self.assertEqual(text.split("\n")[1:], lines)

    def test_excel_without_cell_references(self):
        rows = "<row><c><v>1</v></c><c><v>2</v></c></row>"
        self.assertTrue(read_text(excel(rows)).endswith("\n1 | 2"))

    def test_last_column_of_excel(self):
        rows = '<row><c r="XFD1"><v>1</v></c></row>'
        self.assertTrue(read_text(excel(rows)).endswith("| 1"))

    def test_powerpoint_slides_are_in_order(self):
        slide = '<p:sld xmlns:p="p" xmlns:a="a"><a:p><a:t>{}</a:t></a:p></p:sld>'
        files = {"ppt/presentation.xml": "<p/>"}
        for number in (10, 2, 1):
            files[f"ppt/slides/slide{number}.xml"] = slide.format(f"Text {number}")
        text = read_text(zip_archive(files))
        self.assertEqual(text.split("\n")[1::2], ["Text 1", "Text 2", "Text 10"])

    def test_opendocument(self):
        xml = '<o:c xmlns:o="o" xmlns:t="t"><t:h>Title</t:h><t:p>Text</t:p></o:c>'
        self.assertEqual(read_text(zip_archive({"content.xml": xml})), "Title\nText")

    def test_ordinary_zip_is_listed(self):
        text = read_text(zip_archive({"map.txt": "abc"}))
        self.assertEqual(text, "A zip archive with 1 files:\n- map.txt (3 bytes)")

    def test_large_workbook(self):
        """100,000 rows open, but only the first million characters are returned."""
        rows = "".join(
            f'<row><c r="A{number}" t="s"><v>{number}</v></c></row>'
            for number in range(100_000)
        )
        texts = "".join(f"<si><t>Item number {n}</t></si>" for n in range(100_000))
        text = read_text(excel(rows, texts))
        self.assertIn("\nItem number 40000\n", text)
        self.assertTrue(text.endswith("[The rest of this document was left out.]"))


class DamagedDocuments(unittest.TestCase):
    """Damaged documents lead to an explanation, never to an unexpected error."""

    def test_reference_to_a_missing_text(self):
        for value in ("9", "-1"):
            rows = f'<row><c t="s"><v>{value}</v></c><c><v>5</v></c></row>'
            text = read_text(excel(rows, "<si><t>only one</t></si>"))
            self.assertTrue(text.endswith("\n | 5"), text)

    def test_reference_that_is_no_number(self):
        with self.assertRaisesRegex(UnreadableFileError, "damaged"):
            read_text(excel('<row><c t="s"><v>x</v></c></row>'))

    def test_damaged_bytes(self):
        """Change random bytes. The document opens or is refused, nothing else."""
        generator = random.Random(1)
        rows = '<row><c r="A1" t="s"><v>0</v></c></row>'
        originals = [
            word(paragraph("Some text") * 50),
            excel(rows, "<si><t>first</t></si>"),
        ]
        refused = 0
        for attempt in range(3000):
            data = bytearray(originals[attempt % 2])
            for _ in range(generator.randint(1, 5)):
                data[generator.randrange(len(data))] = generator.randrange(256)
            try:
                read_office_file(bytes(data))
            except UnreadableFileError:
                refused += 1
        self.assertGreater(refused, 100)


class HarmfulDocuments(unittest.TestCase):
    """Documents that try to use up all memory or time are stopped."""

    def test_impossible_columns(self):
        for reference in ("XFE1", "ZZZZZZ1", "Z" * 30 + "1"):
            rows = f'<row><c r="{reference}"><v>1</v></c></row>'
            with self.assertRaisesRegex(UnreadableFileError, "damaged"):
                read_text(excel(rows))

    def test_doctype_is_refused(self):
        doctype = '<!DOCTYPE x [<!ENTITY a "expanded">]>'
        long_comment = f"<!--{'x' * 100_000}-->"
        documents = {
            "plain": word(paragraph("&a;"), doctype),
            "behind a long comment": word(paragraph("&a;"), long_comment + doctype),
            "UTF-16": word(paragraph("&a;"), doctype, "utf-16"),
        }
        for name, data in documents.items():
            with self.subTest(name):
                with self.assertRaisesRegex(UnreadableFileError, "DOCTYPE"):
                    read_text(data)

    def test_one_endless_text_is_cut_off_or_refused(self):
        data = word(paragraph("a" * (99 * MEGABYTE)))
        try:
            self.assertLess(len(read_text(data)), MAX_TEXT_LENGTH + 100)
        except UnreadableFileError as error:
            self.assertIn("too large", str(error))

    def test_too_much_content_is_refused(self):
        with self.assertRaisesRegex(UnreadableFileError, "too large"):
            read_text(word(paragraph("a" * (101 * MEGABYTE))))

    def test_memory_limit(self):
        """Elements that are open at the same time can't be forgotten early."""
        with self.assertRaisesRegex(UnreadableFileError, "too large"):
            read_text(word("<w:x/>" * (30 * MEGABYTE // 6)))

    def test_time_limit(self):
        sheets = SHEET_ENTRY * 1000
        data = excel("<row/>" * 500_000, sheets=sheets)
        with mock.patch.object(file_reader, "CONVERSION_TIMEOUT", 2):
            with self.assertRaisesRegex(UnreadableFileError, "too long"):
                read_text(data)


if __name__ == "__main__":
    unittest.main()
