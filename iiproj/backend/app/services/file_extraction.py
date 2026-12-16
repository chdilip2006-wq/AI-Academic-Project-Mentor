"""Extract bounded, plain-text context from common project attachments."""
from pathlib import Path
import csv
import io
import base64

MAX_EXTRACTED_CHARS = 24000
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
TEXT_EXTENSIONS = {
    ".txt", ".md", ".rst", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".html", ".htm", ".css", ".js", ".jsx",
    ".ts", ".tsx", ".py", ".java", ".c", ".h", ".cpp", ".cs", ".go", ".rs", ".php", ".rb", ".sh", ".sql",
    ".yaml", ".yml", ".toml", ".ini", ".env", ".log", ".gradle", ".properties", ".kt", ".swift", ".dart",
}


def _limit(text):
    cleaned = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    return cleaned[:MAX_EXTRACTED_CHARS]


def extract_text(filename, content):
    """Return (text, status); arbitrary files can be stored even when their format is not readable here."""
    suffix = Path(filename).suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return "", "vision"
    try:
        if suffix in TEXT_EXTENSIONS:
            text = content.decode("utf-8-sig")
            if suffix in {".csv", ".tsv"}:
                delimiter = "\t" if suffix == ".tsv" else ","
                text = "\n".join(delimiter.join(row) for row in csv.reader(io.StringIO(text), delimiter=delimiter))
            return _limit(text), "ready"
        if suffix == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(content))
            return _limit("\n\n".join(page.extract_text() or "" for page in reader.pages)), "ready"
        if suffix == ".docx":
            from docx import Document
            doc = Document(io.BytesIO(content))
            paragraphs = [p.text for p in doc.paragraphs]
            for table in doc.tables:
                paragraphs.extend(" | ".join(cell.text for cell in row.cells) for row in table.rows)
            return _limit("\n".join(paragraphs)), "ready"
        if suffix == ".pptx":
            from pptx import Presentation
            presentation = Presentation(io.BytesIO(content))
            slides = []
            for number, slide in enumerate(presentation.slides, 1):
                lines = [shape.text for shape in slide.shapes if getattr(shape, "has_text_frame", False) and shape.text.strip()]
                slides.append(f"Slide {number}:\n" + "\n".join(lines))
            return _limit("\n\n".join(slides)), "ready"
        if suffix in {".xlsx", ".xlsm"}:
            from openpyxl import load_workbook
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            sheets = []
            for sheet in workbook.worksheets:
                lines = [" | ".join(str(value) if value is not None else "" for value in row) for row in sheet.iter_rows(values_only=True)]
                sheets.append(f"Sheet: {sheet.title}\n" + "\n".join(lines))
            return _limit("\n\n".join(sheets)), "ready"
    except UnicodeDecodeError:
        return "", "unsupported"
    except Exception:
        return "", "unreadable"
    return "", "unsupported"


def image_for_model(filename, content):
    """Resize/compress common raster images before creating a bounded vision request."""
    if Path(filename).suffix.lower() not in IMAGE_EXTENSIONS:
        return None
    try:
        from PIL import Image, ImageOps
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(content)))
        image.thumbnail((1600, 1600))
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=82, optimize=True)
        encoded = base64.b64encode(output.getvalue()).decode("ascii")
        return {"mimeType": "image/jpeg", "base64": encoded}
    except Exception:
        return None
