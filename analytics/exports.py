"""CSV and PDF report generation from analytics data."""
import csv

import pymupdf
from django.http import HttpResponse

from documents.models import Document


def _fmt_seconds(value):
    return "" if value is None else f"{value:.2f}"


def summary_sections(stats, *, admin=False):
    o = stats["overview"]
    sections = [{
        "heading": "Overview",
        "columns": ["Metric", "Value"],
        "rows": [
            ["Documents uploaded", o["total"]], ["Completed", o["completed"]],
            ["Requires review", o["review"]], ["Failed", o["failed"]], ["Pending / in progress", o["pending"]],
            ["Success rate (%)", "" if o["success_rate"] is None else o["success_rate"]],
            ["Average processing time (s)", _fmt_seconds(o["avg_duration"])],
        ],
    }]
    if admin:
        sections[0]["rows"] += [
            ["Registered users", stats["users_total"]], ["New users in range", stats["users_new"]],
            ["Average OCR time (s)", _fmt_seconds(stats["avg_ocr_duration"])],
            ["Workflow executions", stats["workflow_total"]],
        ]
    sections.append({"heading": "Documents per day", "columns": ["Day", "Uploaded", "Processed", "Failed"],
                     "rows": [[d, u, p, f] for d, u, p, f in zip(
                         stats["labels"], stats["uploads_series"], stats["processed_series"], stats["failed_series"])]})
    for key, heading in (("by_category", "By category"), ("by_file_type", "By file type"), ("by_status", "By status")):
        sections.append({"heading": heading, "columns": ["Name", "Documents"],
                         "rows": [[i["label"], i["value"]] for i in stats[key]]})
    if admin:
        sections.append({"heading": "Failing file types", "columns": ["File type", "Failed jobs"],
                         "rows": [[i["label"], i["value"]] for i in stats["failing_types"]]})
        sections.append({"heading": "Workflow executions by status", "columns": ["Status", "Executions"],
                         "rows": [[i["label"], i["value"]] for i in stats["workflow_status"]]})
        sections.append({"heading": "Most active users", "columns": ["User", "Documents"],
                         "rows": [[i["label"], i["value"]] for i in stats["top_users"]]})
    return sections


def _safe_csv(value):
    """Neutralize spreadsheet formula injection."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") and not text.lstrip("-").replace(".", "").isdigit() else text


def summary_csv(title, r, sections, filename):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
    writer = csv.writer(response)
    writer.writerow([title])
    writer.writerow([f"Period: {r.label}"])
    for section in sections:
        writer.writerow([])
        writer.writerow([section["heading"]])
        writer.writerow(section["columns"])
        for row in section["rows"]:
            writer.writerow([_safe_csv(c) for c in row])
    return response


def documents_csv(queryset, filename, *, include_owner=False):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
    writer = csv.writer(response)
    header = ["Filename", "Type", "Size (bytes)", "Category", "Status", "Uploaded", "Pages",
              "OCR used", "Processing time (s)", "Document date"]
    if include_owner:
        header.insert(0, "Owner")
    writer.writerow(header)
    for d in queryset.select_related("category", "owner").iterator():
        row = [_safe_csv(d.original_filename), d.file_type, d.size, d.category.name if d.category else "",
               d.get_status_display(), d.uploaded_at.strftime("%Y-%m-%d %H:%M"), d.page_count,
               "yes" if d.ocr_used else "no", _fmt_seconds(d.processing_duration),
               d.document_date.isoformat() if d.document_date else ""]
        if include_owner:
            row.insert(0, d.owner.username)
        writer.writerow(row)
    return response


class _Pdf:
    W, H, M = 595, 842, 40

    def __init__(self):
        self.doc = pymupdf.open()
        self._page()

    def _page(self):
        self.page = self.doc.new_page(width=self.W, height=self.H)
        self.y = self.M + 8

    @staticmethod
    def _clean(text):
        return str(text).encode("latin-1", "replace").decode("latin-1")

    def _ensure(self, height):
        if self.y + height > self.H - self.M:
            self._page()

    def text(self, value, size=10, bold=False):
        self._ensure(size * 1.8)
        self.page.insert_text((self.M, self.y), self._clean(value), fontsize=size,
                              fontname="hebo" if bold else "helv")
        self.y += size * 1.7

    def table(self, columns, rows):
        width = (self.W - 2 * self.M) / len(columns)
        font = "helv"

        def draw(cells, bold=False):
            self._ensure(16)
            for i, cell in enumerate(cells):
                text = self._clean(cell)
                while text and pymupdf.get_text_length(text, fontname="hebo" if bold else font, fontsize=8.5) > width - 8:
                    text = text[:-2]
                self.page.insert_text((self.M + i * width, self.y), text, fontsize=8.5,
                                      fontname="hebo" if bold else font)
            self.y += 13

        draw(columns, bold=True)
        self.page.draw_line((self.M, self.y - 10), (self.W - self.M, self.y - 10), color=(0.8, 0.8, 0.8), width=0.5)
        for row in rows:
            draw(row)
        if not rows:
            draw(["(no data)"])
        self.y += 8

    def bytes(self):
        return self.doc.tobytes()


def summary_pdf(title, r, sections, filename):
    pdf = _Pdf()
    pdf.text(title, size=17, bold=True)
    pdf.text(f"Period: {r.label}", size=10)
    pdf.y += 8
    for section in sections:
        pdf.text(section["heading"], size=12, bold=True)
        pdf.table(section["columns"], section["rows"])
    response = HttpResponse(pdf.bytes(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}.pdf"'
    return response
