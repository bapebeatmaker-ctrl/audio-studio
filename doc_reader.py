import os
import re
import zipfile
import tempfile
import xml.etree.ElementTree as ET

MAX_CHARS = 1_000_000

try:
    from charset_normalizer import from_bytes as _cn_from_bytes
except Exception:
    _cn_from_bytes = None
try:
    from bs4 import BeautifulSoup
except Exception:
    BeautifulSoup = None
try:
    from pypdf import PdfReader
except Exception:
    PdfReader = None
try:
    from pdfminer.high_level import extract_text as _pdfminer_extract
except Exception:
    _pdfminer_extract = None
try:
    from docx import Document
except Exception:
    Document = None
try:
    from striprtf.striprtf import rtf_to_text
except Exception:
    rtf_to_text = None
try:
    import olefile
except Exception:
    olefile = None
try:
    import mobi
except Exception:
    mobi = None
try:
    from odf.opendocument import load as _odf_load
    from odf import teletype as _odf_teletype
except Exception:
    _odf_load = None
try:
    import openpyxl
except Exception:
    openpyxl = None
try:
    import xlrd
except Exception:
    xlrd = None
try:
    from pptx import Presentation
except Exception:
    Presentation = None


def _decode_bytes(data: bytes) -> str:
    if not data:
        return ""
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            return data.decode("utf-16", errors="ignore")
        except Exception:
            pass
    if _cn_from_bytes is not None:
        try:
            best = _cn_from_bytes(data).best()
            if best is not None:
                return str(best)
        except Exception:
            pass
    for enc in ("utf-8-sig", "utf-8", "cp1251", "koi8-r", "cp866", "iso-8859-5", "latin-1"):
        try:
            txt = data.decode(enc)
            bad = sum(1 for c in txt[:4000] if c == "\ufffd" or (ord(c) < 9 and c not in "\n\r\t"))
            if bad < 40:
                return txt
        except Exception:
            continue
    return data.decode("utf-8", errors="ignore")


def _read_bytes(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def _read_txt(path: str) -> str:
    return _decode_bytes(_read_bytes(path))


def _has_lxml():
    try:
        import lxml  # noqa: F401
        return True
    except Exception:
        return False


def _html_to_text(html: str) -> str:
    if BeautifulSoup is not None:
        try:
            soup = BeautifulSoup(html, "lxml" if _has_lxml() else "html.parser")
            for tag in soup(["script", "style", "head", "nav", "footer"]):
                tag.decompose()
            txt = soup.get_text("\n")
            txt = re.sub(r"[ \t]+", " ", txt)
            txt = re.sub(r"\n\s*\n(\s*\n)+", "\n\n", txt)
            return txt.strip()
        except Exception:
            pass
    clean = re.sub(r"<style[^>]*>.*?</style>", " ", html, flags=re.S | re.I)
    clean = re.sub(r"<script[^>]*>.*?</script>", " ", clean, flags=re.S | re.I)
    clean = re.sub(r"</(p|div|h[1-6]|li|br|tr)>", "\n", clean, flags=re.I)
    clean = re.sub(r"<[^>]+>", " ", clean)
    clean = re.sub(r"[ \t]+", " ", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    return clean.strip()


def _read_docx(src) -> str:
    if Document is None:
        return _strings_fallback(_read_bytes(src) if isinstance(src, str) else src.read())
    doc = Document(src)
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for tbl in doc.tables:
        for row in tbl.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n\n".join(parts)


def _read_doc(path: str) -> str:
    data = _read_bytes(path)
    if olefile is not None:
        try:
            if olefile.isOleFile(path):
                ole = olefile.OleFileIO(path)
                try:
                    if ole.exists("WordDocument"):
                        raw = ole.openstream("WordDocument").read()
                        cand = []
                        for enc in ("utf-16-le", "cp1251"):
                            txt = raw.decode(enc, errors="ignore")
                            runs = re.findall(r"[\wА-Яа-яЁё ,.;:!?«»\"'()\-—–\n\r\t]{40,}", txt)
                            cand.append("\n".join(runs))
                        best = max(cand, key=len)
                        if len(best) > 200:
                            return re.sub(r"\n{3,}", "\n\n", best)
                finally:
                    ole.close()
        except Exception:
            pass
    return _strings_fallback(data)


def _read_pdf(path: str) -> str:
    pages = []
    if PdfReader is not None:
        try:
            reader = PdfReader(path)
            for page in reader.pages:
                txt = page.extract_text() or ""
                if txt.strip():
                    pages.append(txt)
        except Exception:
            pages = []
    if not pages and _pdfminer_extract is not None:
        try:
            txt = _pdfminer_extract(path)
            if txt and txt.strip():
                pages = [txt]
        except Exception:
            pass
    if not pages:
        return _strings_fallback(_read_bytes(path))
    return "\n\n".join(pages)


def _read_fb2_bytes(raw: bytes) -> str:
    try:
        root = ET.fromstring(raw.decode("utf-8", errors="ignore").encode("utf-8", errors="ignore"))
    except Exception:
        return _html_to_text(_decode_bytes(raw))
    paras = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag in ("p", "title", "subtitle", "v", "annotation"):
            txt = "".join(elem.itertext()).strip()
            if txt:
                paras.append(txt)
    return "\n\n".join(paras)


def _read_fb2(path: str) -> str:
    return _read_fb2_bytes(_read_bytes(path))


def _read_epub(src) -> str:
    texts = []
    with zipfile.ZipFile(src, "r") as zf:
        names = sorted(n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")))
        for name in names:
            clean = _html_to_text(zf.read(name).decode("utf-8", errors="ignore"))
            if clean:
                texts.append(clean)
    return "\n\n".join(texts)


def _read_mobi(path: str) -> str:
    if mobi is not None:
        try:
            tempdir, filepath = mobi.extract(path)
            try:
                if filepath.lower().endswith((".html", ".htm")):
                    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                        return _html_to_text(f.read())
                with open(filepath, "rb") as f:
                    return _decode_bytes(f.read())
            finally:
                try:
                    import shutil
                    shutil.rmtree(tempdir, ignore_errors=True)
                except Exception:
                    pass
        except Exception:
            pass
    return _strings_fallback(_read_bytes(path))


def _read_odt(src) -> str:
    if _odf_load is None:
        return _strings_fallback(_read_bytes(src) if isinstance(src, str) else src.read())
    doc = _odf_load(src)
    return _odf_teletype.extractText(doc.text)


def _read_xlsx(src) -> str:
    if openpyxl is None:
        return _strings_fallback(_read_bytes(src) if isinstance(src, str) else src.read())
    wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    rows = []
    for ws in wb.worksheets:
        rows.append(f"— {ws.title} —")
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) for c in row if c is not None and str(c).strip()]
            if cells:
                rows.append(" | ".join(cells))
    wb.close()
    return "\n".join(rows)


def _read_xls(path: str) -> str:
    if xlrd is None:
        return _strings_fallback(_read_bytes(path))
    book = xlrd.open_workbook(path)
    rows = []
    for sh in book.sheets():
        rows.append(f"— {sh.name} —")
        for r in range(sh.nrows):
            cells = [str(sh.cell_value(r, c)) for c in range(sh.ncols) if str(sh.cell_value(r, c)).strip()]
            if cells:
                rows.append(" | ".join(cells))
    return "\n".join(rows)


def _read_pptx(src) -> str:
    if Presentation is None:
        return _strings_fallback(_read_bytes(src) if isinstance(src, str) else src.read())
    prs = Presentation(src)
    out = []
    for i, slide in enumerate(prs.slides, 1):
        parts = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                t = shape.text_frame.text.strip()
                if t:
                    parts.append(t)
            if shape.has_table:
                for row in shape.table.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
        if parts:
            out.append(f"— Слайд {i} —\n" + "\n".join(parts))
    return "\n\n".join(out)


def _read_rtf(path: str) -> str:
    raw = _read_txt(path)
    if rtf_to_text is not None:
        try:
            return rtf_to_text(raw)
        except Exception:
            pass
    return re.sub(r"\\[a-z]+-?\d* ?|[{}]", "", raw)


def _strings_fallback(data: bytes) -> str:
    best = ""
    for enc in ("utf-16-le", "cp1251", "utf-8"):
        try:
            txt = data.decode(enc, errors="ignore")
        except Exception:
            continue
        runs = re.findall(r"[A-Za-zА-Яа-яЁё0-9 ,.;:!?«»\"'()\-—–\n\r\t]{60,}", txt)
        cand = "\n".join(runs)
        if len(cand) > len(best):
            best = cand
    return re.sub(r"\n{3,}", "\n\n", best).strip()


def _read_zip(path: str) -> str:
    import io
    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        low = [n.lower() for n in names]
        if any(n.endswith(".fb2") for n in low):
            n = names[low.index(next(n for n in low if n.endswith(".fb2")))]
            return _read_fb2_bytes(zf.read(n))
        if "mimetype" in low or any(n.endswith(".opf") for n in low):
            return _read_epub(path)
        if "word/document.xml" in low:
            return _read_docx(io.BytesIO(_read_bytes(path)))
        if "xl/workbook.xml" in low:
            return _read_xlsx(io.BytesIO(_read_bytes(path)))
        if "ppt/presentation.xml" in low:
            return _read_pptx(io.BytesIO(_read_bytes(path)))
        if "content.xml" in low:
            return _read_odt(io.BytesIO(_read_bytes(path)))
        texts = []
        for n in names:
            if n.lower().endswith((".txt", ".md", ".html", ".htm", ".xhtml", ".csv", ".srt")):
                texts.append(_html_to_text(_decode_bytes(zf.read(n))))
        if texts:
            return "\n\n".join(t for t in texts if t)
    return _strings_fallback(_read_bytes(path))


def load_document_text(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    data = None
    try:
        if ext == ".docx":
            text = _read_docx(path)
        elif ext == ".doc":
            text = _read_doc(path)
        elif ext == ".pdf":
            text = _read_pdf(path)
        elif ext == ".fb2":
            text = _read_fb2(path)
        elif ext == ".epub":
            text = _read_epub(path)
        elif ext in (".mobi", ".azw", ".azw3", ".prc"):
            text = _read_mobi(path)
        elif ext in (".odt", ".ott"):
            text = _read_odt(path)
        elif ext in (".xlsx", ".xlsm", ".ods"):
            text = _read_xlsx(path)
        elif ext == ".xls":
            text = _read_xls(path)
        elif ext in (".pptx", ".odp"):
            text = _read_pptx(path)
        elif ext == ".rtf":
            text = _read_rtf(path)
        elif ext in (".html", ".htm", ".xhtml", ".mht", ".mhtml", ".xml"):
            text = _html_to_text(_read_txt(path))
        elif ext == ".zip":
            text = _read_zip(path)
        else:
            data = _read_bytes(path)
            if data[:4] == b"PK\x03\x04":
                text = _read_zip(path)
            elif data[:5] == b"%PDF-":
                text = _read_pdf(path)
            elif data[:1] == b"{" and b"\\rtf" in data[:200]:
                text = _read_rtf(path)
            elif b"<html" in data[:2000].lower() or b"<!doctype html" in data[:2000].lower():
                text = _html_to_text(_decode_bytes(data))
            else:
                text = _decode_bytes(data)
                printable = sum(1 for c in text[:4000] if c.isprintable() or c in "\n\r\t")
                if printable < max(200, int(len(text[:4000]) * 0.7)):
                    text = _strings_fallback(data)
        if not text or not text.strip():
            text = _strings_fallback(data if data is not None else _read_bytes(path))
        return text[:MAX_CHARS]
    except Exception:
        try:
            return _strings_fallback(data if data is not None else _read_bytes(path))[:MAX_CHARS]
        except Exception:
            return ""


WORD_HEAD_RE = re.compile(
    r"^\s*(?:глава|часть|раздел|книга|том|акт|сцена|пролог|эпилог|введение|заключение|"
    r"предисловие|послесловие|chapter|part)\b[^\n]{0,70}$",
    re.IGNORECASE | re.MULTILINE,
)
NUM_HEAD_RE = re.compile(
    r"^\s*(?:[IVXLCDM]{1,7}|[0-9]{1,3})\s*(?:[.)]\s*[^\n]{1,60})?$",
    re.MULTILINE,
)
_ROMAN = {'I': 1, 'V': 5, 'X': 10, 'L': 50, 'C': 100, 'D': 500, 'M': 1000}


def _head_number(line: str):
    m = re.match(r"\s*([0-9]{1,3}|[IVXLCDM]{1,7})", line)
    if not m:
        return None
    tok = m.group(1)
    if tok.isdigit():
        return int(tok)
    val, prev = 0, 0
    for ch in reversed(tok):
        v = _ROMAN.get(ch, 0)
        val += -v if v < prev else v
        prev = v
    return val or None


def _filter_heads(src: str):
    """Отсеивает списки и оглавления: главы = изолированные заголовки с большим телом."""
    cands = []
    for m in WORD_HEAD_RE.finditer(src):
        cands.append((m.start(), m.end(), True, None))
    for m in NUM_HEAD_RE.finditer(src):
        cands.append((m.start(), m.end(), False, _head_number(m.group(0))))
    cands.sort(key=lambda c: c[0])
    bodies = []
    for i, (s, e, is_word, num) in enumerate(cands):
        nxt = cands[i + 1][0] if i + 1 < len(cands) else len(src)
        bodies.append(nxt - e)

    drop = set()
    # Оглавление: серия словесных заголовков с крошечными телами.
    run = []
    for i, (s, e, is_word, num) in enumerate(cands):
        if is_word and bodies[i] < 300:
            run.append(i)
        else:
            if len(run) >= 4:
                drop.update(run)
            run = []
    if len(run) >= 4:
        drop.update(run)
    # Нумерованный список: последовательные 1,2,3… с короткими телами.
    run = []
    for i, (s, e, is_word, num) in enumerate(cands):
        if not is_word and num is not None and bodies[i] < 1500:
            if run and num == cands[run[-1]][3] + 1:
                run.append(i)
            else:
                if len(run) >= 3:
                    drop.update(run)
                run = [i]
        else:
            if len(run) >= 3:
                drop.update(run)
            run = []
    if len(run) >= 3:
        drop.update(run)

    kept = []
    for i, (s, e, is_word, num) in enumerate(cands):
        if i in drop:
            continue
        if is_word:
            if bodies[i] >= 250:
                kept.append((s, e))
        else:
            isolated = s == 0 or src[max(0, s - 2):s] == "\n\n" or src[s - 1:s] == "\n" and src[max(0, s - 2):s - 1] == "\n"
            if bodies[i] >= 900 and isolated:
                kept.append((s, e))
    return kept


def split_into_chapters(text: str) -> list[dict]:
    src = (text or "")[:MAX_CHARS]
    if not src.strip():
        return []
    heads = _filter_heads(src)
    chapters = []
    if len(heads) >= 2:
        if heads[0][0] > 120:
            intro = src[:heads[0][0]].strip()
            if intro:
                chapters.append({"title": "Начало", "text": intro, "start": 0})
        for idx, (s, e) in enumerate(heads):
            end = heads[idx + 1][0] if idx + 1 < len(heads) else len(src)
            chunk = src[s:end].strip()
            title = re.sub(r"\s+", " ", src[s:e]).strip(" .:-")
            if len(title) > 36:
                title = title[:35].rstrip() + "…"
            if chunk:
                chapters.append({"title": title or f"Глава {idx + 1}", "text": chunk, "start": s})
        if chapters:
            return chapters

    if len(src) > 6500:
        target = 5500
        pos = 0
        idx = 1
        while pos < len(src):
            end = min(len(src), pos + target)
            if end < len(src):
                cut = src.rfind("\n\n", pos + 2000, end + 1200)
                if cut == -1:
                    cut = src.rfind(". ", pos + 2000, end + 800)
                if cut != -1:
                    end = cut + 1
            chunk = src[pos:end].strip()
            if chunk:
                if idx == 1:
                    title = "Начало"
                elif end >= len(src):
                    title = "Конец"
                else:
                    title = f"Глава {idx - 1}"
                chapters.append({"title": title, "text": chunk, "start": pos})
                idx += 1
            pos = end
        return chapters
    return []
