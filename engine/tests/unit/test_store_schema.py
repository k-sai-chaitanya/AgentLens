"""The Phase 8 schema invariants: tenancy on every table, and runs keyed by content (ADR 0003)."""

from __future__ import annotations

from sqlalchemy import CheckConstraint, UniqueConstraint

from agentlens.store.models import Base

EXPECTED_TABLES = {
    "audit_log",
    "calibrations",
    "citations",
    "conversations",
    "evaluation_runs",
    "findings",
    "labels",
    "organizations",
    "rejected_findings",
    "reviews",
    "run_conversations",
    "source_connections",
    "turns",
}


def _unique_columns(table_name: str) -> set[tuple[str, ...]]:
    table = Base.metadata.tables[table_name]
    found = {
        tuple(column.name for column in constraint.columns)
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    found.update(
        tuple(column.name for column in index.columns)
        for index in table.indexes
        if index.unique
    )
    return found


def _check_names(table_name: str) -> set[str]:
    return {
        str(constraint.name)
        for constraint in Base.metadata.tables[table_name].constraints
        if isinstance(constraint, CheckConstraint)
    }


def test_schema_has_exactly_the_planned_tables() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_every_table_carries_a_non_nullable_organization_id() -> None:
    for name, table in Base.metadata.tables.items():
        column = table.c.get("organization_id")
        assert column is not None, f"{name} has no organization_id"
        assert not column.nullable, f"{name}.organization_id is nullable"
        if not column.primary_key:
            targets = {fk.target_fullname for fk in column.foreign_keys}
            assert "organizations.organization_id" in targets, (
                f"{name}.organization_id does not reference organizations"
            )


def test_every_table_has_a_primary_key() -> None:
    for name, table in Base.metadata.tables.items():
        assert len(table.primary_key.columns) > 0, f"{name} has no primary key"


def test_organization_key_is_the_tenant_column() -> None:
    organizations = Base.metadata.tables["organizations"]
    assert [column.name for column in organizations.primary_key.columns] == ["organization_id"]


def test_runs_are_unique_per_organization_by_content_key() -> None:
    assert ("organization_id", "run_key") in _unique_columns("evaluation_runs")
    assert "supersedes_run_key" in Base.metadata.tables["evaluation_runs"].c


def test_conversations_are_deduplicated_by_content_hash() -> None:
    assert ("organization_id", "content_hash") in _unique_columns("conversations")


def test_turns_are_unique_by_conversation_and_index() -> None:
    assert ("conversation_id", "index") in _unique_columns("turns")


def test_one_finding_per_metric_per_conversation_per_run() -> None:
    for table in ("findings", "rejected_findings", "reviews"):
        assert ("run_id", "conversation_id", "metric_id") in _unique_columns(table), table


def test_citations_belong_to_exactly_one_finding() -> None:
    assert "ck_citations_one_parent" in _check_names("citations")


def test_enum_like_columns_are_constrained() -> None:
    assert "ck_turns_role" in _check_names("turns")
    assert "ck_evaluation_runs_status" in _check_names("evaluation_runs")
    assert "ck_reviews_status" in _check_names("reviews")
