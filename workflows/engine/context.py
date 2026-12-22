import re
from dataclasses import dataclass, field

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


class ActionError(Exception):
    """An action could not be completed (message is shown in the execution log)."""


@dataclass
class Ctx:
    document: object
    workflow: object
    execution: object = None
    dry_run: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def extracted_data(self):
        extracted = getattr(self.document, "extracted", None)
        return extracted.data if extracted else {}

    def render(self, template):
        """Safe `{placeholder}` substitution (no attribute access)."""
        values = {
            "filename": self.document.original_filename,
            "title": self.document.display_title,
            "category": self.document.category.name if self.document.category else "Uncategorized",
            "status": self.document.get_status_display(),
        }
        values.update({k: str(v) for k, v in self.extracted_data.items() if isinstance(v, (str, int, float))})
        return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template or "")
