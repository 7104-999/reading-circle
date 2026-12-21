"""Extract local reading material. No script execution or external resource fetching."""
import json
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


class BookError(Exception):
    """An import problem the reader can act on."""


_CHAPTER = re.compile(
    r"^(?:第\s*[零〇一二三四五六七八九十百千万两壹贰叁肆伍陆柒捌玖拾\d]+\s*[章节回卷部篇幕集]"
    r"|序章|序言|前言|楔子|引言|尾声|后记|尾聲|後記|終章|终章"
    r"|(?:chapter|part|book)\s+(?:[0-9]+|[ivxlcdm]+))(?=$|[\s:：、.．—-])", re.I)
_MD = re.compile(r"^#{1,6}\s+(.+)$")


def _decode(raw):
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        return raw.decode("utf-16")
    if b'\0' in raw[:8192]:
        raise BookError("内容不是可读文本，请导出为 UTF-8 文件。")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Many Big5 byte pairs are also valid in GB18030. Prefer the reading
        # with common Chinese words and punctuation over private-use symbols.
        candidates = []
        for encoding in ("gb18030", "big5hkscs"):
            try:
                candidates.append(raw.decode(encoding))
            except UnicodeDecodeError:
                pass
        if not candidates:
            raise BookError("无法识别文字编码，请另存为 UTF-8 后重试。")
        def score(s):
            return sum(c in "的了一是我他她你在不有這这人和也個个第章上下中到就說说那麼么。！、，：「」" for c in s[:10000])
        return max(candidates, key=score)


def _sections(lines, default="正文", detect=True):
    sections, paragraphs, title = [], [], None
    for text, heading in lines:
        text = text.strip()
        if not text:
            continue
        if heading or (detect and len(text) <= 80 and _CHAPTER.match(text)):
            if paragraphs:
                sections.append({"title": title or default, "paragraphs": paragraphs})
                paragraphs = []
            elif title:
                # A list of future chapter names must not become the title
                # shown to the reader on the first page.
                sections.append({"title": default, "paragraphs": [title]})
            title = text
        else:
            paragraphs.append(text)
    if paragraphs:
        sections.append({"title": title or default, "paragraphs": paragraphs})
    elif title:
        sections.append({"title": default, "paragraphs": [title]})
    return sections


def _plain(path):
    def lines():
        for line in _decode(path.read_bytes()).splitlines():
            match = _MD.match(line.strip())
            yield (match[1], True) if match else (line, False)
    return _sections(lines())


class _HTML(HTMLParser):
    _blocks = set("p div li blockquote ul ol br hr tr td th section article pre dt dd figure figcaption".split())
    _headings = set("h1 h2 h3 h4 h5 h6".split())
    _omit = set("script style noscript svg nav iframe template object audio video".split())
    _void = set("br hr img link meta source input area base col embed param track wbr".split())

    def __init__(self, data):
        super().__init__()
        self.title, self.lines, self.buf = "", [], []
        self.skip = []
        self.heading = self.in_title = False
        self.feed(_decode(data))
        self.close()
        self.flush()

    def flush(self):
        line = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        if line:
            self.lines.append((line, self.heading))
        self.buf.clear()

    def handle_starttag(self, tag, attrs):
        tag = tag.split(":")[-1]
        attrs = dict(attrs)
        if (self.skip or tag in self._omit or "hidden" in attrs or
                attrs.get("aria-hidden") == "true" or attrs.get("epub:type") == "pagebreak"):
            if tag not in self._void:
                self.skip.append(tag)
        elif tag == "title":
            self.in_title = True
        elif tag in self._blocks or tag in self._headings:
            self.flush()
            self.heading = tag in self._headings

    def handle_endtag(self, tag):
        tag = tag.split(":")[-1]
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
        elif tag == "title":
            self.in_title = False
        elif tag in self._blocks or tag in self._headings:
            self.flush()
            self.heading = False

    def handle_data(self, data):
        if self.skip:
            return
        if self.in_title:
            self.title += data
        else:
            self.buf.append(data)


class _Archive:
    """Read only named book entries in memory, never unpack arbitrary paths."""
    def __init__(self, archive):
        self.archive = archive
        self.remaining = 256 * 1024 * 1024

    def read(self, name):
        member = self.archive.getinfo(name)
        self.remaining -= member.file_size
        if self.remaining < 0 or member.file_size > 64 * 1024 * 1024:
            raise BookError("书中文字文件过大，请分卷导入。")
        if member.flag_bits & 1:
            raise BookError("文件已加密，请提供可直接阅读的版本。")
        return self.archive.read(member)

    def xml(self, name):
        raw = self.read(name)
        if b"<!ENTITY" in raw.replace(b'\0', b''):
            raise BookError("不支持自定义 XML 实体，请重新导出电子书。")
        return ET.fromstring(raw)


def _epub(path):
    with zipfile.ZipFile(path) as archive:
        book = _Archive(archive)
        container = book.xml("META-INF/container.xml")
        root = container.find(".//{*}rootfile")
        if root is None:
            raise BookError("EPUB 缺少目录索引。")
        opf = root.attrib["full-path"]
        package = book.xml(opf)
        title = package.findtext("{*}metadata/{*}title", "").strip()
        items = {i.get("id"): i for i in package.findall("{*}manifest/{*}item")}
        sections = []
        for ref in package.findall("{*}spine/{*}itemref"):
            item = items.get(ref.get("idref"))
            if item is None or "nav" in item.get("properties", "").split():
                continue
            uri = urlsplit(item.get("href", ""))
            if uri.scheme or uri.netloc:
                continue
            name = posixpath.normpath(posixpath.join(posixpath.dirname(opf), unquote(uri.path)))
            if name.startswith(("/", "../")):
                continue
            if "html" not in item.get("media-type", "") and not name.lower().endswith((".htm", ".html", ".xhtml")):
                continue
            try:
                page = _HTML(book.read(name))
            except BookError as exc:
                if "META-INF/encryption.xml" in archive.namelist():
                    raise BookError("EPUB 含加密内容，请提供可直接阅读的版本。") from exc
                raise
            sections.extend(_sections(page.lines, page.title.strip() or f"第 {len(sections)+1} 节"))
        return title or path.stem, sections


def _docx(path):
    with zipfile.ZipFile(path) as archive:
        doc = _Archive(archive).xml("word/document.xml")
    def lines():
        for para in doc.iterfind(".//{*}p"):
            style = para.find("{*}pPr/{*}pStyle")
            name = "" if style is None else next(iter(style.attrib.values()), "")
            heading = bool(re.match(r"(Heading|标题)\s*\d+$", name, re.I))
            words = []
            for node in para.iter():
                tag = node.tag.split('}')[-1]
                if tag == "t":
                    words.append(node.text or "")
                elif tag in {"tab", "br", "cr"}:
                    words.append(" ")
            yield "".join(words), heading
    return _sections(lines())


# Use the built-in PDFKit framework when macOS has no Python PDF package.
_PDFKIT = """
ObjC.import('PDFKit');
function run(argv) {
    const d = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));
    if (!d || d.isNil()) throw new Error('Invalid PDF');
    if (d.isLocked) return 'null';
    const pages = [];
    for (let i = 0; i < d.pageCount; i++)
        pages.push(ObjC.unwrap(d.pageAtIndex(i).string) || '');
    return JSON.stringify(pages);
}
"""


def _run(args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          stdin=subprocess.DEVNULL, check=True, timeout=120).stdout


def _pdf_pages(path):
    try:
        from pypdf import PdfReader
    except ImportError:
        if sys.platform == "darwin":
            return json.loads(_run(["/usr/bin/osascript", "-l", "JavaScript", "-e", _PDFKIT, str(path)]))
        if shutil.which("pdftotext"):
            return _run(["pdftotext", "-enc", "UTF-8", str(path), "-"]).decode().split("\f")
        raise BookError("读取 PDF 需要 pypdf（python3 -m pip install pypdf）或 pdftotext。")
    try:
        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            return None
        return [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:
        raise BookError("无法读取 PDF，请检查文件、密码或换用文本版。") from exc


def _pdf(path):
    sections = []
    pages = _pdf_pages(path)
    if pages is None:
        raise BookError("PDF 需要密码，请提供可直接阅读的版本。")
    for page, text in enumerate(pages, 1):
        # Keep physical PDF page numbers even for books with image-only covers.
        lines = ((line, False) for line in text.splitlines())
        sections.extend(_sections(lines, f"第 {page} 页", detect=False))
    if not sections:
        raise BookError("PDF 未提取到文字，扫描件需先做 OCR。")
    return sections


def _calibre(path):
    app = shutil.which("ebook-convert")
    if not app and Path("/Applications/calibre.app/Contents/MacOS/ebook-convert").is_file():
        app = "/Applications/calibre.app/Contents/MacOS/ebook-convert"
    if not app:
        raise BookError("此格式需要 Calibre 的 ebook-convert，或请改用未加密的 EPUB。")
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory) / "converted.epub"
        _run([app, str(path), str(target)])
        return _epub(target)


def load_book(path):
    """Return {'title': str, 'sections': [{'title': str, 'paragraphs': [str]}]}."""
    try:
        path = Path(path).expanduser().absolute()
        if not path.is_file():
            raise BookError("找不到电子书，请确认文件路径和读取权限。")
        title = path.stem
        ext = path.suffix.lower()
        if ext == ".epub":
            title, sections = _epub(path)
        elif ext in {".txt", ".md", ".markdown"}:
            sections = _plain(path)
        elif ext in {".htm", ".html", ".xhtml"}:
            page = _HTML(path.read_bytes())
            title = page.title.strip() or path.stem
            sections = _sections(page.lines)
        elif ext == ".docx":
            sections = _docx(path)
        elif ext == ".pdf":
            sections = _pdf(path)
        elif ext in {".mobi", ".azw", ".azw3"}:
            title, sections = _calibre(path)
        else:
            raise BookError("请提供 EPUB、TXT、Markdown、DOCX、HTML、文本 PDF 或可用 Calibre 转换的 MOBI/AZW/AZW3。")
        if not sections:
            raise BookError("未找到正文，请提供可复制文字的电子书。")
        return {"title": title, "sections": sections}
    except BookError:
        raise
    except (OSError, ValueError, LookupError, RuntimeError, ET.ParseError, zipfile.BadZipFile, zlib.error,
            subprocess.SubprocessError, AssertionError, EOFError) as exc:
        raise BookError("读取失败，请检查格式、加密状态或更换可读版本。") from exc
