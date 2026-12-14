import os
import re
import zipfile
import xml.etree.ElementTree as ET
from pypdf import PdfReader
from docx import Document
from striprtf.striprtf import rtf_to_text

MAX_CHARS = 1_000_000

def _read_txt(path: str) -> str:
    for enc in ("utf-8", "utf-8-sig", "cp1251", "latin-1"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except Exception:
            continue
    with open(path, "rb") as f:
        return f.read().decode("utf-8", errors="ignore")

def _read_docx(path: str) -> str:
    doc = Document(path)
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for tbl in doc.tables:
        for row in tbl.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n\n".join(parts)

def _read_pdf(path: str) -> str:
    reader = PdfReader(path)
    pages = []
    for page in reader.pages:
        txt = page.extract_text() or ""
        if txt.strip():
            pages.append(txt)
    return "\n\n".join(pages)

def _read_fb2(path: str) -> str:
    raw = _read_txt(path)
    root = ET.fromstring(raw.encode("utf-8", errors="ignore"))
    paras = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag in ("p", "title", "subtitle", "v"):
            txt = "".join(elem.itertext()).strip()
            if txt:
                paras.append(txt)
    return "\n\n".join(paras)

def _read_epub(path: str) -> str:
    texts = []
    with zipfile.ZipFile(path, "r") as zf:
        names = sorted(n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")))
        for name in names:
            html = zf.read(name).decode("utf-8", errors="ignore")
            clean = re.sub(r"<style[^>]*>.*?</style>", " ", html, flags=re.S | re.I)
            clean = re.sub(r"<script[^>]*>.*?</script>", " ", clean, flags=re.S | re.I)
            clean = re.sub(r"</(p|div|h[1-6]|li|br)>", "\n", clean, flags=re.I)
            clean = re.sub(r"<[^>]+>", " ", clean)
            clean = re.sub(r"[ \t]+", " ", clean)
            clean = re.sub(r"\n{3,}", "\n\n", clean).strip()
            if clean:
                texts.append(clean)
    return "\n\n".join(texts)

def load_document_text(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        text = _read_docx(path)
    elif ext == ".pdf":
        text = _read_pdf(path)
    elif ext == ".fb2":
        text = _read_fb2(path)
    elif ext == ".epub":
        text = _read_epub(path)
    elif ext == ".rtf":
        text = rtf_to_text(_read_txt(path))
    else:
        text = _read_txt(path)
    return text[:MAX_CHARS]

CHAPTER_RE = re.compile(
    r"^\s*(?:глава|часть|раздел|книга|том|акт|сцена|пролог|эпилог|введение|заключение|предисловие|послесловие|chapter|part)\b[^\n]{0,70}$"
    r"|^\s*(?:[IVXLCDM]{1,7}|[0-9]{1,3})\s*(?:[.)]\s*[^\n]{1,60})?$",
    re.IGNORECASE | re.MULTILINE,
)

def split_into_chapters(text: str) -> list[dict]:
    """Разбивает текст на главы. Возвращает список {'title': str, 'text': str, 'start': int}."""
    src = (text or "")[:MAX_CHARS]
    if not src.strip():
        return []

    matches = list(CHAPTER_RE.finditer(src))
    chapters = []

    if len(matches) >= 2:
        if matches[0].start() > 120:
            intro = src[:matches[0].start()].strip()
            if intro:
                chapters.append({"title": "Начало", "text": intro, "start": 0})
        for idx, m in enumerate(matches):
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(src)
            chunk = src[m.start():end].strip()
            title = re.sub(r"\s+", " ", m.group(0)).strip(" .:-")
            if len(title) > 36:
                title = title[:35].rstrip() + "…"
            if chunk:
                chapters.append({"title": title or f"Глава {idx + 1}", "text": chunk, "start": m.start()})
        if chapters:
            chapters[-1]["title"] = chapters[-1]["title"] if any(
                k in chapters[-1]["title"].lower() for k in ("эпилог", "конец", "заключ")
            ) else chapters[-1]["title"]
            return chapters

    # Если явных заголовков нет, но текст длинный (> 6500 символов) — делим по абзацам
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
