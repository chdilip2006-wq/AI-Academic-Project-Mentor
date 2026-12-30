import re

DOCUMENT_TITLES = {
    "synopsis": "Project Synopsis",
    "problem-statement": "Problem Statement",
    "objectives": "Project Objectives",
    "literature-review-outline": "Literature Review Outline",
    "methodology": "Proposed Methodology",
    "system-requirements": "System Requirements",
    "progress-report": "Project Progress Report",
    "final-report-outline": "Final Report Outline",
}

CONVERSATION_START = re.compile(r"^(?:sure[,! ]+|certainly[,! ]+|of course[,! ]+|here(?:'|’)?s\s+|here is\s+|i(?:'|’)?ve prepared\s+)", re.IGNORECASE)
CONVERSATION_END = re.compile(r"(?i)\s*(?:feel free to let me know|let me know if you(?:'|’)?d like|i hope this helps).*$")

def _list_items(value):
    value = value.strip()
    value = re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+)", "", value)
    parts = re.split(r"\s+(?:[-*+]\s+|\d+[.)]\s+)", value)
    return [re.sub(r"\s+", " ", part).strip(" -*\t") for part in parts if part.strip(" -*\t")]


def professional_report_title(value):
    title = re.sub(r"\\([*_#`.-])", r"\1", str(value or "")).strip(" #*")
    match = re.search(r"\bMilestone\s+(\d+)\b.*?[-\u2013\u2014]\s*([^:]+?)\s*:?$", title, re.IGNORECASE)
    if match:
        subject = match.group(2).strip(" .:-")
        if subject:
            return f"Milestone {match.group(1)} Report - {subject}"
    return title or "Project Progress Report"


def professionalize_progress_report(content):
    """Turn a mentor-style report reply into clean Markdown for preview and export."""
    text = str(content or "")
    text = re.sub(r"\\([*_#`.-])", r"\1", text)
    text = re.sub(r"(?i)\s*(?:feel free to let me know|let me know if you(?:'|’)?d like).*$", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    field_pattern = re.compile(
        r"(?:\*\*)?(Title|Status|Key Deliverables|Completed Tasks|Challenges Overcome|Challenges|Next Steps)(?:\*\*)?\s*:\s*",
        re.IGNORECASE,
    )
    matches = list(field_pattern.finditer(text))
    fields = {}
    for index, match in enumerate(matches):
        key = match.group(1).lower()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        fields[key] = text[match.end():end].strip(" \t-*: ")
    if len(fields) < 2 or "title" not in fields:
        return None, content

    subject = re.sub(r"[*#]+", "", fields.get("title", "Project Progress")).strip(" .:;-" ) or "Project Progress"
    milestone = re.search(r"\bMilestone\s+(\d+)\b", text, re.IGNORECASE)
    week = re.search(r"\bWeek\s*(\d+)\b|\(week\s*(\d+)\)", text, re.IGNORECASE)
    milestone_number = milestone.group(1) if milestone else None
    week_number = next((value for value in week.groups() if value), None) if week else None
    title = f"Milestone {milestone_number} Report - {subject}" if milestone_number else f"Project Progress Report - {subject}"

    status = fields.get("status", "Not specified")
    lines = [f"# {title}"]
    if week_number:
        lines.append(f"**Reporting period:** Week {week_number}")
    lines.extend([f"**Status:** {status}", "", "## Executive Summary"])
    period = f"Week {week_number}" if week_number else "the reported period"
    if milestone_number:
        lines.append(f"This report summarizes Milestone {milestone_number}, {subject}, for {period}. The recorded status is {status}.")
    else:
        lines.append(f"This report summarizes {subject}. The recorded status is {status}.")

    sections = (
        ("key deliverables", "Key Deliverables"),
        ("completed tasks", "Completed Tasks"),
        ("challenges overcome", "Challenges and Mitigations"),
        ("challenges", "Challenges"),
        ("next steps", "Next Steps"),
    )
    for key, heading in sections:
        value = fields.get(key)
        if not value:
            continue
        items = _list_items(value)
        if items:
            lines.extend(["", f"## {heading}"])
            lines.extend(f"- {item}" for item in items)
    return title, "\n".join(lines).strip() + "\n"


def professional_document_title(title, document_type):
    value = re.sub(r"\\([*_#`.-])", r"\1", str(title or "")).strip(" #*\t\r\n")
    value = re.sub(r"\s+", " ", value)
    if document_type == "progress-report":
        cleaned = professional_report_title(value)
        if cleaned and not CONVERSATION_START.match(cleaned):
            return cleaned[:180]
    if not value or CONVERSATION_START.match(value) or value.lower() in {"mock project document", "project document"}:
        value = DOCUMENT_TITLES.get(document_type, "Project Document")
    return value[:180]


def professionalize_document(title, content, document_type):
    """Normalize generated and saved document text for polished preview and exports."""
    original = str(content or "")
    if document_type == "progress-report":
        report_title, report_content = professionalize_progress_report(original)
        if report_title:
            return report_title, report_content

    title = professional_document_title(title, document_type)
    text = re.sub(r"\\([*_#`.-])", r"\1", original).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(?m)^\s*```[^\n]*\n?", "", text)
    text = text.replace("```", "")
    text = CONVERSATION_END.sub("", text).strip()
    text = re.sub(r"\n[ \t]+", "\n", text)

    if CONVERSATION_START.match(text):
        section_start = re.search(r"(?m)(?:^\s*#{1,6}\s+|^\s*\*\*[^*]+\*\*\s*:?)", text)
        if section_start and section_start.start() > 0:
            text = text[section_start.start():].strip()
        else:
            text = re.sub(r"^(?:sure[,! ]+|certainly[,! ]+|of course[,! ]+|here(?:'|’)?s\s+|here is\s+|i(?:'|’)?ve prepared\s+)[^.!?]*[.!?]\s*", "", text, flags=re.IGNORECASE).strip()

    lines = []
    for line in text.splitlines():
        value = line.strip()
        if not value:
            if lines and lines[-1] != "": lines.append("")
            continue
        if re.match(r"^\*\*Title\*\*\s*:", value, re.IGNORECASE):
            continue
        heading = re.match(r"^\*\*([^*]+)\*\*\s*:?[ \t]*$", value)
        if heading:
            value = f"## {heading.group(1).strip().rstrip(':')}"
        elif re.match(r"^#{1,6}\s+", value):
            value = re.sub(r"^#{4,6}\s+", "### ", value)
        lines.append(value)
    text = "\n".join(lines).strip()

    if not text:
        text = "Content to be completed."
    first_line = text.splitlines()[0].strip()
    first_heading = re.sub(r"^#{1,6}\s+", "", first_line).strip()
    if first_line.startswith("#") and first_heading.casefold() == title.casefold():
        text = "\n".join(text.splitlines()[1:]).lstrip()
    elif first_line.startswith("#") and first_heading.casefold() in {DOCUMENT_TITLES.get(document_type, "").casefold(), "document"}:
        text = "\n".join(text.splitlines()[1:]).lstrip()
    elif re.match(r"^#\s+", first_line):
        text = re.sub(r"^#\s+", "## ", text, count=1)

    return title, f"# {title}\n\n{text.strip()}\n"
