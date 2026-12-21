"""Run with python3 -m unittest discover -s tests, no book downloads needed."""
import importlib.util
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ebook import BookError, load_book


def make_pdf(message):
    """Build a two-page PDF with a blank cover and one optional text line."""
    stream = b"BT /F1 12 Tf 40 120 Td (" + message + b") Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 2 /Kids [3 0 R 4 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources <<>> >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Contents 5 0 R "
        b"/Resources << /Font << /F1 6 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (number, obj)
    xref = len(pdf)
    pdf += b"xref\n0 7\n0000000000 65535 f \n"
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return pdf + b"trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref


class BookTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_text_encodings_and_sections(self):
        for encoding in ("utf-8-sig", "utf-16", "gb18030", "big5"):
            with self.subTest(encoding=encoding):
                path = self.root / "水岸.TXT"
                path.write_bytes("第一章 風\r\n\r\n三月。\n他回家了。\n第二章 雨\n夜。".encode(encoding))
                self.assertEqual(load_book(str(path)), {
                    "title": "水岸",
                    "sections": [
                        {"title": "第一章 風", "paragraphs": ["三月。", "他回家了。"]},
                        {"title": "第二章 雨", "paragraphs": ["夜。"]},
                    ],
                })

    def test_markdown(self):
        path = self.root / "story.md"
        path.write_text("扉页\n# 海\n潮起\n\n## 岸\n潮落", encoding="utf-8")
        self.assertEqual([s["paragraphs"] for s in load_book(path)["sections"]],
                         [["扉页"], ["潮起"], ["潮落"]])

    def test_consecutive_headings_do_not_expose_following_titles(self):
        path = self.root / "chapters.txt"
        path.write_text("第一章 天亮\n第二章 离别\n第一章 天亮\n太阳出来了。", encoding="utf-8")
        first = load_book(path)["sections"][0]
        self.assertEqual(first, {"title": "正文", "paragraphs": ["第一章 天亮"]})

    def test_html_text_only(self):
        path = self.root / "story.html"
        path.write_text("""<title>夏</title><nav>目录</nav>
            <h1>八月</h1><p hidden>别读</p><p>风<em>雨</em>&amp;雷<br>电</p>
            <script>alert(1)</script><style>body {}</style>""", encoding="utf-8")
        self.assertEqual(load_book(path), {"title": "夏", "sections": [
            {"title": "八月", "paragraphs": ["风雨&雷", "电"]}]})

    def test_epub_spine_instead_of_file_or_manifest_order(self):
        path = self.root / "story.epub"
        with zipfile.ZipFile(path, "w") as book:
            book.writestr("META-INF/container.xml", """
              <container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
                <rootfiles><rootfile full-path="OEBPS/books/content.opf"/></rootfiles>
              </container>""")
            book.writestr("OEBPS/books/content.opf", """
              <package xmlns="http://www.idpf.org/2007/opf">
                <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>五月</dc:title></metadata>
                <manifest>
                  <item id="a" href="../end.xhtml" media-type="application/xhtml+xml"/>
                  <item id="b" href="../first%20day.xhtml#p" media-type="application/xhtml+xml"/>
                  <item id="n" href="../nav.xhtml" properties="nav"/>
                  <item id="e" href="https://example.invalid/foreign.xhtml"/>
                </manifest>
                <spine><itemref idref="n"/><itemref idref="b"/><itemref idref="e"/><itemref idref="a"/></spine>
              </package>""")
            book.writestr("OEBPS/end.xhtml", "<h2>告别</h2><p>他走了。</p>")
            book.writestr("OEBPS/first day.xhtml", "<h2>见面</h2><p>她来了。</p>")
            book.writestr("OEBPS/nav.xhtml", "<p>目录</p>")
        self.assertEqual(load_book(path), {"title": "五月", "sections": [
            {"title": "见面", "paragraphs": ["她来了。"]}, {"title": "告别", "paragraphs": ["他走了。"]}]})

    def test_docx_spans_and_table(self):
        path = self.root / "example.docx"
        with zipfile.ZipFile(path, "w") as book:
            book.writestr("word/document.xml", """
                <w:document xmlns:w="urn:word"><w:body>
                <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>海边</w:t></w:r></w:p>
                <w:p><w:r><w:t>清</w:t></w:r><w:r><w:t>晨。</w:t></w:r></w:p>
                <w:tbl><w:tr><w:tc><w:p><w:r><w:t>海浪。</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
                </w:body></w:document>""")
        self.assertEqual(load_book(path)["sections"], [{"title": "海边", "paragraphs": ["清晨。", "海浪。"]}])

    @unittest.skipUnless(sys.platform == "darwin" or importlib.util.find_spec("pypdf")
                         or shutil.which("pdftotext"), "No PDF text extractor")
    def test_pdf_page_numbers_and_empty_pdf(self):
        path = self.root / "海 滩.pdf"
        path.write_bytes(make_pdf(b"Morning!"))
        self.assertEqual(load_book(path)["sections"], [{"title": "第 2 页", "paragraphs": ["Morning!"]}])
        path.write_bytes(make_pdf(b""))
        with self.assertRaisesRegex(BookError, "OCR"):
            load_book(path)

    def test_import_errors(self):
        with self.assertRaises(BookError):
            load_book(self.root / "missing.txt")
        for suffix in ("txt", "epub", "docx", "unknown"):
            path = self.root / ("bad." + suffix)
            path.write_bytes(b"")
            with self.assertRaises(BookError):
                load_book(path)
        path = self.root / "bad.epub"
        with zipfile.ZipFile(path, "w") as book:
            book.writestr("META-INF/container.xml", "<!DOCTYPE hi [<!ENTITY x 'test'>]><hi>&x;</hi>")
        with self.assertRaises(BookError):
            load_book(path)

    def test_mobi_requires_calibre(self):
        path = self.root / "book.mobi"
        path.touch()
        with mock.patch("ebook.shutil.which", return_value=None), mock.patch.object(
                Path, "is_file", lambda p: p == path):
            with self.assertRaisesRegex(BookError, "Calibre"):
                load_book(path)


if __name__ == "__main__":
    unittest.main()
