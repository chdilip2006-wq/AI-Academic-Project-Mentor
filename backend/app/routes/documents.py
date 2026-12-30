from flask import Blueprint, current_app, g, jsonify, request, send_file
from io import BytesIO
from pathlib import Path
import re
from urllib.request import urlopen
from ..agents.groq import generate_json, friendly_failure
from ..extensions import db
from ..middleware.auth import require_auth
from ..middleware.rate_limit import rate_limit
from ..services.store import now, project_for_user
from ..utils.validation import json_body
from ..services.storage import store_content, delete_stored_file, signed_download
from ..services.document_formatting import professional_document_title, professionalize_document
from ..services.file_extraction import extract_text

bp = Blueprint("documents", __name__)
DOCUMENT_TYPES = {"synopsis", "problem-statement", "objectives", "literature-review-outline", "methodology", "system-requirements", "progress-report", "final-report-outline"}


def public_metadata(record, document_id):
    return {key: record[key] for key in ("projectId", "type", "title", "filename", "contentType", "size", "createdAt", "extractionStatus") if key in record} | {"id": document_id}


def _read_markdown_document(record):
    if record.get("type") == "supporting-file" or Path(record.get("filename", "")).suffix.lower() not in {".md", ".txt"}:
        raise ValueError("Preview and Word/PDF export are available for saved text documents.")
    root = Path(current_app.config["LOCAL_UPLOAD_DIR"]).resolve()
    if record.get("storageProvider") == "local":
        path = Path(record.get("storagePath", "")).resolve()
        if root not in path.parents or not path.is_file():
            raise FileNotFoundError("The saved document file could not be found.")
        content = path.read_bytes()
    elif record.get("storageProvider") == "cloudinary":
        with urlopen(signed_download(record), timeout=20) as response:
            content = response.read(10 * 1024 * 1024 + 1)
    else:
        raise FileNotFoundError("The saved document file could not be found.")
    if len(content) > 10 * 1024 * 1024:
        raise ValueError("The saved document is too large to preview or export.")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("This document is not saved as readable text.") from error


def _word_document(title, content):
    from docx import Document
    from docx.shared import Inches, Pt
    document = Document()
    section = document.sections[0]
    section.top_margin = section.bottom_margin = Inches(0.75)
    document.add_heading(title, level=0)
    for line in content.splitlines():
        value = line.strip()
        if not value:
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)$", value)
        bullet = re.match(r"^[-*+]\s+(.+)$", value)
        numbered = re.match(r"^\d+[.)]\s+(.+)$", value)
        if heading:
            document.add_heading(heading.group(2).strip("# "), level=min(len(heading.group(1)), 3))
        elif bullet:
            document.add_paragraph(bullet.group(1), style="List Bullet")
        elif numbered:
            document.add_paragraph(numbered.group(1), style="List Number")
        else:
            paragraph = document.add_paragraph()
            parts = re.split(r"(\*\*.+?\*\*|`[^`]+`)", value)
            for part in parts:
                if part.startswith("**") and part.endswith("**"):
                    paragraph.add_run(part[2:-2]).bold = True
                elif part.startswith("`") and part.endswith("`"):
                    paragraph.add_run(part[1:-1]).font.name = "Consolas"
                else:
                    paragraph.add_run(part.replace("*", ""))
    for style_name in ("Normal", "Title", "Heading 1", "Heading 2", "Heading 3"):
        document.styles[style_name].font.name = "Aptos"
    document.styles["Normal"].font.size = Pt(10)
    output = BytesIO()
    document.save(output)
    output.seek(0)
    return output


def _pdf_document(title, content):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    from xml.sax.saxutils import escape

    output = BytesIO()
    styles = getSampleStyleSheet()
    body = ParagraphStyle("DocumentBody", parent=styles["BodyText"], fontName="Helvetica", fontSize=10, leading=14, alignment=TA_LEFT, spaceAfter=7)
    heading_styles = {
        1: ParagraphStyle("DocH1", parent=styles["Heading1"], fontSize=18, leading=22, textColor=colors.HexColor("#203653"), spaceBefore=12, spaceAfter=8),
        2: ParagraphStyle("DocH2", parent=styles["Heading2"], fontSize=14, leading=18, textColor=colors.HexColor("#203653"), spaceBefore=10, spaceAfter=6),
        3: ParagraphStyle("DocH3", parent=styles["Heading3"], fontSize=12, leading=16, spaceBefore=8, spaceAfter=5),
    }
    story = [Paragraph(escape(title), styles["Title"]), Spacer(1, 8 * mm)]
    for line in content.splitlines():
        value = line.strip()
        if not value:
            story.append(Spacer(1, 3 * mm)); continue
        heading = re.match(r"^(#{1,6})\s+(.+)$", value)
        bullet = re.match(r"^[-*+]\s+(.+)$", value)
        numbered = re.match(r"^(\d+)[.)]\s+(.+)$", value)
        if heading:
            level = min(len(heading.group(1)), 3)
            story.append(Paragraph(escape(heading.group(2).strip("# ")), heading_styles[level]))
        else:
            text = escape(bullet.group(1) if bullet else numbered.group(2) if numbered else value)
            text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
            text = re.sub(r"(?<!\*)\*([^*]+)\*", r"<i>\1</i>", text)
            if bullet: text = "&#8226;&nbsp; " + text
            elif numbered: text = escape(numbered.group(1)) + ".&nbsp; " + text
            story.append(Paragraph(text, body))
    SimpleDocTemplate(output, pagesize=A4, rightMargin=20 * mm, leftMargin=20 * mm, topMargin=18 * mm, bottomMargin=18 * mm, title=title).build(story)
    output.seek(0)
    return output


def _load_owned_document(project_id, document_id):
    project_for_user(project_id, g.user)
    snap = db.collection("generatedDocuments").document(document_id).get()
    record = snap.to_dict() if snap.exists else {}
    if record.get("projectId") != project_id:
        return None, None
    content = _read_markdown_document(record)
    if record.get("type") != "supporting-file":
        formatted_title, content = professionalize_document(record.get("title"), content, record.get("type"))
        record = {**record, "title": formatted_title}
    return record, content


@bp.post("/projects/<project_id>/documents")
@rate_limit(15, 3600)
@require_auth("student")
def generate_document(project_id):
    _, project = project_for_user(project_id, g.user, write=True)
    data = json_body(["type"])
    doc_type = data["type"]
    if doc_type not in DOCUMENT_TYPES:
        return jsonify({"error": "Choose a supported document type."}), 400
    updates = list(db.collection("progressUpdates").where("projectId", "==", project_id).stream()) if doc_type == "progress-report" else []
    try:
        result = generate_json("You are an academic document writer. Return only the requested document itself in professional academic style, with a clear title, useful section headings, concise paragraphs and lists where appropriate. Do not include greetings, chatty introductions, offers of help, or conversational sign-offs. Use only supplied facts. Never invent findings, experimental data, citations or references. Mark missing facts as [To be completed by student]. Return JSON with title and content in Markdown.", {"documentType": doc_type, "project": project, "progressUpdates": [u.to_dict() for u in updates]}, usage_context={"projectId": project_id, "ownerId": project.get("ownerId"), "agent": "document_generator"})
    except Exception as error:
        return jsonify({"error": friendly_failure(error, "document generator")}), 503
    if not isinstance(result, dict):
        return jsonify({"error": "The document generator returned an invalid result. Please retry."}), 502
    content = result.get("content")
    if not isinstance(content, str) or not content.strip():
        return jsonify({"error": "The document generator returned an invalid result. Please retry."}), 502
    title, content = professionalize_document(result.get("title"), content, doc_type)
    try:
        stored = store_content(f"{doc_type}-{int(now().timestamp())}.md", content.encode("utf-8"), "text/markdown; charset=utf-8")
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    ref = db.collection("generatedDocuments").document()
    record = {"projectId": project_id, "ownerId": g.user["uid"], "type": doc_type, "title": title, **stored, "createdAt": now()}
    ref.set(record)
    return jsonify({"document": {**public_metadata(record, ref.id), "preview": content}}), 201


@bp.get("/projects/<project_id>/documents")
@require_auth("student", "faculty")
def list_documents(project_id):
    project_for_user(project_id, g.user, write=True)
    query = db.collection("generatedDocuments").where("projectId", "==", project_id)
    if g.user["role"] == "student": query = query.where("ownerId", "==", g.user["uid"])
    docs = query.stream()
    documents = []
    for doc in docs:
        record = doc.to_dict()
        if record.get("type") != "supporting-file":
            record["title"] = professional_document_title(record.get("title"), record.get("type"))
        documents.append(public_metadata(record, doc.id))
    return jsonify({"documents": documents})


@bp.get("/projects/<project_id>/documents/<document_id>/preview")
@require_auth("student", "faculty")
def preview_document(project_id, document_id):
    try:
        record, content = _load_owned_document(project_id, document_id)
    except ValueError as error:
        return jsonify({"error": str(error)}), 415
    except FileNotFoundError as error:
        return jsonify({"error": str(error)}), 404
    except Exception as error:
        current_app.logger.exception("Document preview failed project_id=%s document_id=%s.", project_id, document_id)
        return jsonify({"error": "The document preview could not be loaded."}), 503
    if record is None:
        return jsonify({"error": "Document not found."}), 404
    return jsonify({"id": document_id, "title": record.get("title", "Project document"), "preview": content})


@bp.get("/projects/<project_id>/documents/<document_id>/export")
@require_auth("student", "faculty")
def export_document(project_id, document_id):
    export_format = request.args.get("format", "").lower()
    if export_format not in {"docx", "pdf"}:
        return jsonify({"error": "Choose Word (.docx) or PDF format."}), 400
    try:
        record, content = _load_owned_document(project_id, document_id)
    except ValueError as error:
        return jsonify({"error": str(error)}), 415
    except FileNotFoundError as error:
        return jsonify({"error": str(error)}), 404
    except Exception as error:
        current_app.logger.exception("Document export source could not be loaded project_id=%s document_id=%s.", project_id, document_id)
        return jsonify({"error": "The saved document could not be loaded for export."}), 503
    if record is None:
        return jsonify({"error": "Document not found."}), 404
    title = str(record.get("title") or "project-document")[:180]
    try:
        if export_format == "docx":
            file_object = _word_document(title, content)
            mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        else:
            file_object = _pdf_document(title, content)
            mime = "application/pdf"
    except Exception as error:
        current_app.logger.exception("Document export failed project_id=%s document_id=%s format=%s.", project_id, document_id, export_format)
        return jsonify({"error": "The document could not be converted. Please try again."}), 503
    safe_title = re.sub(r"[^A-Za-z0-9._-]+", "-", title).strip("-._") or "project-document"
    return send_file(file_object, mimetype=mime, as_attachment=True, download_name=f"{safe_title}.{export_format}")


@bp.get("/projects/<project_id>/documents/<document_id>/download")
@require_auth("student", "faculty")
def download_document(project_id, document_id):
    project_for_user(project_id, g.user)
    snap = db.collection("generatedDocuments").document(document_id).get()
    if not snap.exists or snap.to_dict().get("projectId") != project_id:
        return jsonify({"error": "Document not found."}), 404
    record = snap.to_dict()
    if record.get("storageProvider") == "cloudinary":
        try: return jsonify({"downloadUrl": signed_download(record), "expiresInSeconds": 3600})
        except Exception as error:
            current_app.logger.warning("Cloudinary signed download failed: %s", type(error).__name__)
            return jsonify({"error": "The document download link could not be created."}), 503
    return jsonify({"downloadUrl": f"/api/projects/{project_id}/documents/{document_id}/content", "expiresInSeconds": 3600})


@bp.get("/projects/<project_id>/documents/<document_id>/content")
@require_auth("student", "faculty")
def local_document_content(project_id, document_id):
    from flask import send_file
    from pathlib import Path
    project_for_user(project_id, g.user)
    snap = db.collection("generatedDocuments").document(document_id).get()
    record = snap.to_dict() if snap.exists else {}
    if record.get("projectId") != project_id or record.get("storageProvider") != "local":
        return jsonify({"error": "Document not found."}), 404
    path = Path(record.get("storagePath", "")).resolve()
    root = Path(current_app.config["LOCAL_UPLOAD_DIR"]).resolve()
    if root not in path.parents or not path.is_file(): return jsonify({"error": "Document not found."}), 404
    return send_file(path, mimetype=record.get("contentType", "application/octet-stream"), as_attachment=True, download_name=record.get("filename", "document"))


@bp.post("/projects/<project_id>/files")
@rate_limit(30, 3600)
@require_auth("student")
def upload_project_file(project_id):
    project_for_user(project_id, g.user, write=True)
    uploaded = request.files.get("file")
    if not uploaded: return jsonify({"error": "Choose a file to upload."}), 400
    content = uploaded.read(10 * 1024 * 1024 + 1)
    try:
        stored = store_content(uploaded.filename or "upload", content, uploaded.mimetype or "application/octet-stream")
        extracted, extraction_status = extract_text(uploaded.filename or "upload", content)
    except ValueError as error: return jsonify({"error": str(error)}), 400
    record = {"projectId": project_id, "ownerId": g.user["uid"], "type": "supporting-file", "extractedText": extracted, "extractionStatus": extraction_status, **stored, "createdAt": now()}
    ref = db.collection("generatedDocuments").document(); ref.set(record)
    return jsonify({"document": public_metadata(record, ref.id)}), 201


@bp.delete("/projects/<project_id>/documents/<document_id>")
@require_auth("student")
def delete_document(project_id, document_id):
    project_for_user(project_id, g.user, write=True)
    ref = db.collection("generatedDocuments").document(document_id)
    snap = ref.get(); record = snap.to_dict() if snap.exists else {}
    if record.get("projectId") != project_id or record.get("ownerId") != g.user["uid"]:
        return jsonify({"error": "Document not found."}), 404
    try: delete_stored_file(record)
    except Exception as error:
        current_app.logger.warning("Stored file deletion failed: %s", type(error).__name__)
        return jsonify({"error": "The file could not be deleted from storage."}), 503
    ref.delete()
    return jsonify({"message": "Document deleted."})
