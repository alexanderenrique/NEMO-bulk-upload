from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Type

from rest_framework import serializers


@dataclass
class ColumnSpec:
    """One spreadsheet column for an upload type."""

    title: str  # canonical / template header
    field: str  # serializer / model field name
    required: bool = True
    aliases: Sequence[str] = ()
    example: str = ""
    help_text: str = ""
    kind: str = "text"  # text | datetime | boolean | resolve
    resolver: Optional[str] = None  # key into resolve.RESOLVERS


@dataclass
class UploadType:
    slug: str
    title: str
    description: str
    add_permission: str  # e.g. NEMO.add_usageevent
    serializer_class: Type[serializers.Serializer]
    columns: List[ColumnSpec]
    confirm_template: str  # "This will create {count} tool usage charges..."
    success_template: str
    hidden_fields: Sequence[str] = ()
    extra_validate: Optional[Callable] = None  # (row_result, resolved, payload) -> None
    # Optional create hook: (serializer, operator) -> saved instance. When set, used
    # instead of serializer.save() (e.g. Rate.save_with_user for audit log).
    save_instance: Optional[Callable] = None
    # Optional identity for in-file duplicate detection: (resolved, payload) -> hashable key
    # or None. Rows with the same key get an error on Create check.
    identity_key: Optional[Callable] = None
    max_rows: int = 2000

    def all_titles_and_aliases(self) -> Dict[str, str]:
        """Map normalized header -> canonical title."""
        mapping = {}
        for col in self.columns:
            mapping[_norm(col.title)] = col.title
            for alias in col.aliases:
                mapping[_norm(alias)] = col.title
        return mapping

    def column_by_title(self, title: str) -> Optional[ColumnSpec]:
        for col in self.columns:
            if col.title == title:
                return col
        return None

    def required_columns(self) -> List[ColumnSpec]:
        return [c for c in self.columns if c.required]

    def has_project_column(self) -> bool:
        return any(c.field == "project" for c in self.columns)


def _norm(header: str) -> str:
    return " ".join((header or "").strip().lower().split())


_REGISTRY: Dict[str, UploadType] = {}


def register(upload_type: UploadType) -> UploadType:
    if upload_type.slug in _REGISTRY:
        raise ValueError(f"Upload type already registered: {upload_type.slug}")
    _REGISTRY[upload_type.slug] = upload_type
    return upload_type


def get_type(slug: str) -> Optional[UploadType]:
    return _REGISTRY.get(slug)


def list_types() -> List[UploadType]:
    return list(_REGISTRY.values())


def types_for_user(user) -> List[UploadType]:
    """Types the user may create (has add_<model>)."""
    return [t for t in list_types() if user.has_perm(t.add_permission)]
