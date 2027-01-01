"""Clean-room zero-OCCT ISO 10303-21 (STEP) static linter, entity-graph auditor & structural diff.

Pure Python standard library (zero OCCT / build123d dependency). Designed to run in
lightweight CI sandboxes and pre-kernel pipelines to catch corrupted STEP exports,
syntax regressions, broken entity references, unit drift, open shells, and structural
deltas across revisions.

Clean-room design synthesis:
- ISO 10303-21 Part 21 framing, syntax & duplicate/dangling `#id` diagnostics with
  `line:col` caret context (inspired by `IfcOpenShell/step-file-parser` patterns).
- Fail-closed confidence budget (`checked`, `not_checked`, `assumptions`), explicit
  `gate_method_version`, and structured exit codes `0 / 1 / 2` (inspired by
  `sunnyday-technologies/CADCLAW` honesty toolchain).
- Directed B-Rep & assembly entity-graph reachability (`MANIFOLD_SOLID_BREP` ->
  `CLOSED_SHELL` -> `ADVANCED_FACE`, plus `PRODUCT` / `NEXT_ASSEMBLY_USAGE_OCCURRENCE`)
  for offline 3D-to-2D BOM reconciliation and revision diffing.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass, field
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Literal, Sequence

GATE_METHOD_VERSION = "step_static_lint/v1.0"

Severity = Literal["error", "warning", "advisory"]

_REF_RE = re.compile(r"#(\d+)")
_ENTITY_ASSIGN_RE = re.compile(r"^\s*#(\d+)\s*=\s*(.+)$", re.DOTALL)
_SIMPLE_TYPE_RE = re.compile(r"^([A-Z][A-Z0-9_]*)\s*\((.*)\)\s*$", re.DOTALL)
_COMPLEX_TYPES_RE = re.compile(r"([A-Z][A-Z0-9_]*)\s*\(")
_NON_FINITE_RE = re.compile(r"(?<![A-Z0-9_'.])(?:NAN|INF|INFINITY)(?![A-Z0-9_'])", re.IGNORECASE)
_DOUBLE_COMMA_RE = re.compile(r",\s*,")
_UNCERTAINTY_RE = re.compile(
    r"LENGTH_MEASURE\s*\(\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*\)"
)
_FIRST_TWO_STRINGS_RE = re.compile(r"'((?:''|[^'])*)'\s*,\s*'((?:''|[^'])*)'")

_ANALYTIC_SURFACES = (
    "PLANE",
    "CYLINDRICAL_SURFACE",
    "CONICAL_SURFACE",
    "TOROIDAL_SURFACE",
    "SPHERICAL_SURFACE",
    "B_SPLINE_SURFACE",
    "B_SPLINE_SURFACE_WITH_KNOTS",
    "SURFACE_OF_REVOLUTION",
    "SURFACE_OF_LINEAR_EXTRUSION",
)


@dataclass(frozen=True)
class StepFinding:
    rule: str
    severity: Severity
    message: str
    line: int | None = None
    col: int | None = None
    entity_id: int | None = None
    caret_context: str | None = None


@dataclass(frozen=True)
class ConfidenceBudget:
    checked: list[str] = field(default_factory=list)
    not_checked: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class StepEntity:
    entity_id: int
    entity_types: tuple[str, ...]
    refs: tuple[int, ...]
    line: int
    col: int


@dataclass
class StepSummary:
    schema: str = "UNKNOWN"
    application_protocol: str = "UNKNOWN"
    length_unit: str = "unspecified"
    uncertainty_value: float | None = None
    total_entities: int = 0
    manifold_solid_brep_count: int = 0
    brep_with_voids_count: int = 0
    closed_shell_count: int = 0
    open_shell_count: int = 0
    advanced_face_count: int = 0
    product_count: int = 0
    assembly_occurrence_count: int = 0
    product_names: list[str] = field(default_factory=list)
    surface_breakdown: dict[str, int] = field(default_factory=dict)
    top_entity_types: dict[str, int] = field(default_factory=dict)


@dataclass
class StepLintReport:
    path: str
    sha256: str
    gate_method_version: str
    passed: bool
    exit_code: int
    error_count: int
    warning_count: int
    advisory_count: int
    summary: StepSummary
    findings: list[StepFinding] = field(default_factory=list)
    metric_errors: list[str] = field(default_factory=list)
    confidence_budget: ConfidenceBudget = field(default_factory=ConfidenceBudget)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StepDiffReport:
    before_path: str
    after_path: str
    before_sha256: str
    after_sha256: str
    gate_method_version: str
    changed: bool
    schema_before: str
    schema_after: str
    length_unit_before: str
    length_unit_after: str
    deltas: dict[str, int] = field(default_factory=dict)
    surface_deltas: dict[str, int] = field(default_factory=dict)
    product_names_added: list[str] = field(default_factory=list)
    product_names_removed: list[str] = field(default_factory=list)
    before_passed: bool = True
    after_passed: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _format_caret(lines: Sequence[str], line: int, col: int) -> str | None:
    if line < 1 or line > len(lines):
        return None
    raw = lines[line - 1].rstrip("\r\n")
    clipped = raw[:120]
    pointer_col = max(1, min(col, len(clipped) + 1))
    return f"L{line}: {clipped}\n{' ' * (len(f'L{line}: ') + pointer_col - 1)}^"


def _strip_comments_preserve_lines(text: str) -> tuple[str, list[StepFinding]]:
    """Remove ISO 10303-21 `/* ... */` comments outside single-quoted strings.

    Replaces removed comment characters with spaces (preserving `\n`) so all
    downstream line and column offsets remain exact.
    """
    out: list[str] = []
    findings: list[StepFinding] = []
    n = len(text)
    i = 0
    in_string = False
    line = 1
    col = 1

    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if ch == "'":
                if i + 1 < n and text[i + 1] == "'":
                    out.append("'")
                    i += 2
                    col += 2
                    continue
                in_string = False
            if ch == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1
            continue

        if ch == "'":
            in_string = True
            out.append(ch)
            i += 1
            col += 1
            continue

        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            start_line, start_col = line, col
            out.append("  ")
            i += 2
            col += 2
            closed = False
            while i < n:
                c2 = text[i]
                if c2 == "*" and i + 1 < n and text[i + 1] == "/":
                    out.append("  ")
                    i += 2
                    col += 2
                    closed = True
                    break
                if c2 == "\n":
                    out.append("\n")
                    line += 1
                    col = 1
                else:
                    out.append(" ")
                    col += 1
                i += 1
            if not closed:
                findings.append(
                    StepFinding(
                        rule="unclosed-comment",
                        severity="error",
                        message="Unclosed /* ... */ block comment in STEP file.",
                        line=start_line,
                        col=start_col,
                    )
                )
            continue

        out.append(ch)
        if ch == "\n":
            line += 1
            col = 1
        else:
            col += 1
        i += 1

    if in_string:
        findings.append(
            StepFinding(
                rule="unclosed-string",
                severity="error",
                message="Unclosed single-quoted string literal in STEP file.",
                line=line,
                col=col,
            )
        )
    return "".join(out), findings


def _strip_quoted_strings(stmt: str) -> str:
    """Replace single-quoted string contents with empty quotes `''` for safe syntax checks."""
    out: list[str] = []
    n = len(stmt)
    i = 0
    while i < n:
        ch = stmt[i]
        if ch == "'":
            out.append("''")
            i += 1
            while i < n:
                if stmt[i] == "'":
                    if i + 1 < n and stmt[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _iter_statements(cleaned: str) -> list[tuple[str, int, int]]:
    """Split cleaned Part 21 text into `(statement, start_line, start_col)` tuples."""
    stmts: list[tuple[str, int, int]] = []
    buf: list[str] = []
    n = len(cleaned)
    i = 0
    in_string = False
    line = 1
    col = 1
    stmt_line = 1
    stmt_col = 1
    has_non_ws = False

    while i < n:
        ch = cleaned[i]
        if not has_non_ws and not ch.isspace():
            stmt_line = line
            stmt_col = col
            has_non_ws = True

        if in_string:
            buf.append(ch)
            if ch == "'":
                if i + 1 < n and cleaned[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    col += 2
                    continue
                in_string = False
            if ch == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1
            continue

        if ch == "'":
            in_string = True
            buf.append(ch)
            i += 1
            col += 1
            continue

        if ch == ";":
            raw_stmt = "".join(buf).strip()
            stmts.append((raw_stmt, stmt_line, stmt_col))
            buf.clear()
            has_non_ws = False
            i += 1
            col += 1
            continue

        buf.append(ch)
        if ch == "\n":
            line += 1
            col = 1
        else:
            col += 1
        i += 1

    trailing = "".join(buf).strip()
    if trailing:
        stmts.append((trailing, stmt_line, stmt_col))
    return stmts


def _detect_ap(schema_text: str) -> str:
    upper = schema_text.upper()
    if "AP242" in upper or "242" in upper:
        return "AP242"
    if "AUTOMOTIVE_DESIGN" in upper or "214" in upper:
        return "AP214"
    if "CONFIG_CONTROL_DESIGN" in upper or "203" in upper:
        return "AP203"
    if "IFC" in upper:
        return "IFC"
    return "OTHER"


def _detect_length_unit(entity_types: tuple[str, ...], stripped_rhs: str) -> str | None:
    if "LENGTH_UNIT" not in entity_types and "SI_UNIT" not in entity_types:
        return None
    upper = stripped_rhs.upper()
    if "LENGTH_UNIT" in entity_types:
        if "SI_UNIT" in upper:
            if ".MILLI." in upper and ".METRE." in upper:
                return "mm"
            if ".CENTI." in upper and ".METRE." in upper:
                return "cm"
            if ".MICRO." in upper and ".METRE." in upper:
                return "um"
            if ".METRE." in upper:
                return "m"
        if "CONVERSION_BASED_UNIT" in upper:
            return "imperial_or_custom"
    return None


def _parse_product_name(raw_rhs: str) -> str | None:
    m = _FIRST_TWO_STRINGS_RE.search(raw_rhs)
    if not m:
        return None
    pid = m.group(1).replace("''", "'").strip()
    pname = m.group(2).replace("''", "'").strip()
    return pname or pid or None


def lint_step_text(
    text: str,
    *,
    path_label: str = "<memory>",
    expected_unit: str | None = None,
    require_solid: bool = True,
    forbid_open_shells: bool = False,
    expected_solid_count: int | None = None,
    expected_product_names: Sequence[str] | None = None,
    max_dangling_findings: int = 25,
) -> StepLintReport:
    """Run clean-room static ISO 10303-21 syntax, graph & topology checks on STEP text."""
    sha256 = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()
    raw_lines = text.splitlines()
    findings: list[StepFinding] = []
    metric_errors: list[str] = []
    summary = StepSummary()

    checked_rules = [
        "part21_framing",
        "part21_syntax_delimiters",
        "duplicate_entity_id",
        "dangling_entity_reference",
        "directed_brep_reachability",
        "length_unit_declaration",
        "solid_and_shell_topology_counts",
    ]
    if expected_unit is not None:
        checked_rules.append("expected_unit_match")
    if expected_solid_count is not None:
        checked_rules.append("expected_solid_count_match")
    if expected_product_names is not None:
        checked_rules.append("expected_product_names_match")

    budget = ConfidenceBudget(
        checked=checked_rules,
        not_checked=[
            "occt_brep_boolean_interference_volume",
            "occt_exact_mass_and_volume_properties",
            "occt_surface_self_intersection",
            "express_schema_attribute_cardinality",
        ],
        assumptions=[
            "Static Part 21 entity-graph validation cannot substitute for full OCCT B-Rep kernel geometry checks.",
            "Solid/shell counts reflect explicit MANIFOLD_SOLID_BREP / BREP_WITH_VOIDS / CLOSED_SHELL entities in DATA.",
        ],
    )

    try:
        cleaned, comment_findings = _strip_comments_preserve_lines(text)
        for cf in comment_findings:
            findings.append(
                StepFinding(
                    rule=cf.rule,
                    severity=cf.severity,
                    message=cf.message,
                    line=cf.line,
                    col=cf.col,
                    caret_context=_format_caret(raw_lines, cf.line or 1, cf.col or 1),
                )
            )

        stmts = _iter_statements(cleaned)
        if not stmts:
            findings.append(
                StepFinding(
                    rule="empty-file",
                    severity="error",
                    message="STEP file contains no ISO 10303-21 statements.",
                    line=1,
                    col=1,
                )
            )
            return _finalize_report(path_label, sha256, summary, findings, metric_errors, budget)

        # Framing state machine
        saw_iso_header = False
        saw_header_sec = False
        saw_data_sec = False
        saw_iso_footer = False
        section: Literal["PRE", "HEADER", "BETWEEN", "DATA", "POST"] = "PRE"

        entities: dict[int, StepEntity] = {}
        type_counts: Counter[str] = Counter()
        surface_counts: Counter[str] = Counter()
        length_units_found: list[str] = []
        product_names: list[str] = []

        for stmt, line, col in stmts:
            upper = stmt.upper()
            if not stmt:
                findings.append(
                    StepFinding(
                        rule="double-semicolon",
                        severity="error",
                        message="Empty statement / stray double semicolon ';;' detected.",
                        line=line,
                        col=col,
                        caret_context=_format_caret(raw_lines, line, col),
                    )
                )
                continue

            # Validate the section boundaries before changing parser state.
            if upper in {"HEADER", "DATA", "END-ISO-10303-21"} and section in {"HEADER", "DATA"}:
                findings.append(StepFinding("missing-endsec", "error", f"{section} missing ENDSEC before {upper}", line, col))
            if upper == "ENDSEC" and section not in {"HEADER", "DATA"}:
                findings.append(StepFinding("unexpected-endsec", "error", "ENDSEC outside a section", line, col))

            if upper == "ISO-10303-21":
                saw_iso_header = True
                continue
            if upper == "HEADER":
                saw_header_sec = True
                section = "HEADER"
                continue
            if upper == "DATA":
                saw_data_sec = True
                section = "DATA"
                continue
            if upper == "ENDSEC":
                if section == "HEADER":
                    section = "BETWEEN"
                elif section == "DATA":
                    section = "POST"
                continue
            if upper == "END-ISO-10303-21":
                saw_iso_footer = True
                section = "POST"
                continue

            if section == "HEADER":
                if upper.startswith("FILE_SCHEMA"):
                    m_schema = re.search(r"'((?:''|[^'])*)'", stmt)
                    if m_schema:
                        summary.schema = m_schema.group(1).replace("''", "'").strip()
                        summary.application_protocol = _detect_ap(summary.schema)
                continue

            if section != "DATA":
                findings.append(
                    StepFinding(
                        rule="stray-statement",
                        severity="warning",
                        message=f"Unexpected statement outside HEADER/DATA section: {stmt[:60]!r}",
                        line=line,
                        col=col,
                        caret_context=_format_caret(raw_lines, line, col),
                    )
                )
                continue

            # DATA section entity parsing
            m_ent = _ENTITY_ASSIGN_RE.match(stmt)
            if not m_ent:
                findings.append(
                    StepFinding(
                        rule="malformed-entity",
                        severity="error",
                        message=f"Statement in DATA section is not a valid '#id = ENTITY(...)' assignment.",
                        line=line,
                        col=col,
                        caret_context=_format_caret(raw_lines, line, col),
                    )
                )
                continue

            eid = int(m_ent.group(1))
            raw_rhs = m_ent.group(2).strip()
            stripped_rhs = _strip_quoted_strings(raw_rhs)

            # Delimiter & numeric sanity checks on stripped RHS
            if stripped_rhs.count("(") != stripped_rhs.count(")"):
                findings.append(
                    StepFinding(
                        rule="unbalanced-parens",
                        severity="error",
                        message=f"Unbalanced parentheses in entity #{eid}.",
                        line=line,
                        col=col,
                        entity_id=eid,
                        caret_context=_format_caret(raw_lines, line, col),
                    )
                )
            if _DOUBLE_COMMA_RE.search(stripped_rhs):
                findings.append(
                    StepFinding(
                        rule="double-comma",
                        severity="error",
                        message=f"Empty argument (double comma ',,') in entity #{eid}.",
                        line=line,
                        col=col,
                        entity_id=eid,
                        caret_context=_format_caret(raw_lines, line, col),
                    )
                )
            if _NON_FINITE_RE.search(stripped_rhs):
                findings.append(
                    StepFinding(
                        rule="non-finite-number",
                        severity="error",
                        message=f"Non-finite numeric literal (NaN/Inf) in entity #{eid}.",
                        line=line,
                        col=col,
                        entity_id=eid,
                        caret_context=_format_caret(raw_lines, line, col),
                    )
                )

            # Extract entity type(s): simple TYPE(...) vs complex ( TYPE1(...) TYPE2(...) )
            entity_types: tuple[str, ...]
            m_simple = _SIMPLE_TYPE_RE.match(stripped_rhs)
            if m_simple:
                entity_types = (m_simple.group(1).upper(),)
            elif stripped_rhs.startswith("(") and stripped_rhs.endswith(")"):
                found_types = [t.upper() for t in _COMPLEX_TYPES_RE.findall(stripped_rhs)]
                entity_types = tuple(dict.fromkeys(found_types)) if found_types else ("COMPLEX_ENTITY",)
            else:
                entity_types = ("UNKNOWN",)
                findings.append(
                    StepFinding(
                        rule="malformed-entity",
                        severity="error",
                        message=f"Cannot parse entity constructor for #{eid}.",
                        line=line,
                        col=col,
                        entity_id=eid,
                        caret_context=_format_caret(raw_lines, line, col),
                    )
                )

            refs = tuple(int(r) for r in _REF_RE.findall(stripped_rhs))
            if eid in refs:
                findings.append(
                    StepFinding(
                        rule="self-reference",
                        severity="error",
                        message=f"Entity #{eid} references itself directly.",
                        line=line,
                        col=col,
                        entity_id=eid,
                        caret_context=_format_caret(raw_lines, line, col),
                    )
                )

            if eid in entities:
                prev = entities[eid]
                findings.append(
                    StepFinding(
                        rule="duplicate-entity-id",
                        severity="error",
                        message=f"Duplicate entity instance #{eid} (first defined at line {prev.line}).",
                        line=line,
                        col=col,
                        entity_id=eid,
                        caret_context=_format_caret(raw_lines, line, col),
                    )
                )
            else:
                entities[eid] = StepEntity(
                    entity_id=eid,
                    entity_types=entity_types,
                    refs=refs,
                    line=line,
                    col=col,
                )

            for et in entity_types:
                type_counts[et] += 1
                if et in _ANALYTIC_SURFACES:
                    surface_counts[et] += 1

            detected_unit = _detect_length_unit(entity_types, stripped_rhs)
            if detected_unit is not None:
                length_units_found.append(detected_unit)

            if "UNCERTAINTY_MEASURE_WITH_UNIT" in entity_types and summary.uncertainty_value is None:
                m_unc = _UNCERTAINTY_RE.search(stripped_rhs)
                if m_unc:
                    try:
                        summary.uncertainty_value = float(m_unc.group(1))
                    except ValueError:
                        pass

            if "PRODUCT" in entity_types:
                pname = _parse_product_name(raw_rhs)
                if pname:
                    product_names.append(pname)

        # Framing checks
        if not saw_iso_header:
            findings.append(
                StepFinding(
                    rule="missing-iso-header",
                    severity="error",
                    message="Missing required 'ISO-10303-21;' opening header.",
                    line=1,
                    col=1,
                )
            )
        if not saw_header_sec:
            findings.append(
                StepFinding(
                    rule="missing-header-section",
                    severity="error",
                    message="Missing required 'HEADER;' section.",
                    line=1,
                    col=1,
                )
            )
        if not saw_data_sec:
            findings.append(
                StepFinding(
                    rule="missing-data-section",
                    severity="error",
                    message="Missing required 'DATA;' section.",
                    line=1,
                    col=1,
                )
            )
        if not saw_iso_footer:
            findings.append(
                StepFinding(
                    rule="missing-iso-footer",
                    severity="error",
                    message="Missing required 'END-ISO-10303-21;' closing footer.",
                    line=len(raw_lines) or 1,
                    col=1,
                )
            )

        # Directed graph integrity: dangling #ref detection
        dangling_total = 0
        for ent in entities.values():
            for ref in ent.refs:
                if ref not in entities:
                    dangling_total += 1
                    if dangling_total <= max_dangling_findings:
                        findings.append(
                            StepFinding(
                                rule="dangling-reference",
                                severity="error",
                                message=f"Entity #{ent.entity_id} ({'/'.join(ent.entity_types)}) references undefined #{ref}.",
                                line=ent.line,
                                col=ent.col,
                                entity_id=ent.entity_id,
                                caret_context=_format_caret(raw_lines, ent.line, ent.col),
                            )
                        )
        if dangling_total > max_dangling_findings:
            findings.append(
                StepFinding(
                    rule="dangling-reference",
                    severity="error",
                    message=f"... plus {dangling_total - max_dangling_findings} additional dangling references omitted.",
                )
            )

        # Populate summary metrics
        summary.total_entities = len(entities)
        summary.manifold_solid_brep_count = type_counts.get("MANIFOLD_SOLID_BREP", 0)
        summary.brep_with_voids_count = type_counts.get("BREP_WITH_VOIDS", 0)
        summary.closed_shell_count = type_counts.get("CLOSED_SHELL", 0)
        summary.open_shell_count = type_counts.get("OPEN_SHELL", 0)
        summary.advanced_face_count = type_counts.get("ADVANCED_FACE", 0)
        summary.product_count = type_counts.get("PRODUCT", 0)
        summary.assembly_occurrence_count = type_counts.get("NEXT_ASSEMBLY_USAGE_OCCURRENCE", 0)
        summary.product_names = sorted(set(product_names))
        summary.surface_breakdown = dict(sorted(surface_counts.items()))
        summary.top_entity_types = dict(type_counts.most_common(12))

        if length_units_found:
            summary.length_unit = Counter(length_units_found).most_common(1)[0][0]
            if len(set(length_units_found)) > 1:
                findings.append(
                    StepFinding(
                        rule="mixed-length-units",
                        severity="warning",
                        message=f"Multiple length unit declarations detected: {sorted(set(length_units_found))}.",
                    )
                )
        else:
            findings.append(
                StepFinding(
                    rule="missing-length-unit",
                    severity="warning",
                    message="No explicit LENGTH_UNIT / SI_UNIT declaration found in DATA section.",
                )
            )

        if expected_unit is not None and summary.length_unit != expected_unit:
            findings.append(
                StepFinding(
                    rule="unit-mismatch",
                    severity="error",
                    message=f"Expected length unit '{expected_unit}', found '{summary.length_unit}'.",
                )
            )

        # Directed B-Rep reachability checks
        total_solids = summary.manifold_solid_brep_count + summary.brep_with_voids_count
        if require_solid and total_solids == 0:
            findings.append(
                StepFinding(
                    rule="zero-solids",
                    severity="error",
                    message="STEP file contains zero MANIFOLD_SOLID_BREP / BREP_WITH_VOIDS entities.",
                )
            )

        if summary.open_shell_count > 0:
            findings.append(
                StepFinding(
                    rule="open-shell-present",
                    severity="error" if forbid_open_shells else "warning",
                    message=f"STEP file contains {summary.open_shell_count} OPEN_SHELL entit(y/ies) (non-watertight surface geometry).",
                )
            )

        for ent in entities.values():
            if "MANIFOLD_SOLID_BREP" in ent.entity_types or "BREP_WITH_VOIDS" in ent.entity_types:
                has_closed_shell = any(
                    ref in entities and "CLOSED_SHELL" in entities[ref].entity_types
                    for ref in ent.refs
                )
                if not has_closed_shell:
                    findings.append(
                        StepFinding(
                            rule="solid-without-closed-shell",
                            severity="error",
                            message=f"Solid #{ent.entity_id} does not reference any CLOSED_SHELL entity.",
                            line=ent.line,
                            col=ent.col,
                            entity_id=ent.entity_id,
                        )
                    )
            if "CLOSED_SHELL" in ent.entity_types:
                has_face = any(
                    ref in entities and "ADVANCED_FACE" in entities[ref].entity_types
                    for ref in ent.refs
                )
                if not has_face:
                    findings.append(
                        StepFinding(
                            rule="empty-closed-shell",
                            severity="error",
                            message=f"CLOSED_SHELL #{ent.entity_id} references zero ADVANCED_FACE entities.",
                            line=ent.line,
                            col=ent.col,
                            entity_id=ent.entity_id,
                        )
                    )

        # Optional 3D-to-2D BOM / spec reconciliation gates
        if expected_solid_count is not None and total_solids != expected_solid_count:
            findings.append(
                StepFinding(
                    rule="expected-solid-count-mismatch",
                    severity="error",
                    message=f"Expected {expected_solid_count} solid(s), found {total_solids}.",
                )
            )
        if expected_product_names is not None:
            missing_names = sorted(set(expected_product_names) - set(summary.product_names))
            if missing_names:
                findings.append(
                    StepFinding(
                        rule="expected-product-missing",
                        severity="error",
                        message=f"Expected PRODUCT name(s) missing from STEP: {missing_names}.",
                    )
                )

    except Exception as exc:  # fail-closed metric_errors channel
        metric_errors.append(f"{type(exc).__name__}: {exc}")

    return _finalize_report(path_label, sha256, summary, findings, metric_errors, budget)


def _finalize_report(
    path_label: str,
    sha256: str,
    summary: StepSummary,
    findings: list[StepFinding],
    metric_errors: list[str],
    budget: ConfidenceBudget,
) -> StepLintReport:
    error_count = sum(1 for f in findings if f.severity == "error")
    warning_count = sum(1 for f in findings if f.severity == "warning")
    advisory_count = sum(1 for f in findings if f.severity == "advisory")
    passed = error_count == 0 and len(metric_errors) == 0 and len(budget.checked) >= 1
    if not passed:
        exit_code = 1
    elif warning_count > 0:
        exit_code = 2
    else:
        exit_code = 0

    return StepLintReport(
        path=path_label,
        sha256=sha256,
        gate_method_version=GATE_METHOD_VERSION,
        passed=passed,
        exit_code=exit_code,
        error_count=error_count,
        warning_count=warning_count,
        advisory_count=advisory_count,
        summary=summary,
        findings=findings,
        metric_errors=metric_errors,
        confidence_budget=budget,
    )


def lint_step_file(
    path: str | Path,
    *,
    expected_unit: str | None = None,
    require_solid: bool = True,
    forbid_open_shells: bool = False,
    expected_solid_count: int | None = None,
    expected_product_names: Sequence[str] | None = None,
) -> StepLintReport:
    """Load and statically lint a `.step` / `.stp` file from disk."""
    p = Path(path)
    text = p.read_text(encoding="utf-8", errors="replace")
    return lint_step_text(
        text,
        path_label=str(p),
        expected_unit=expected_unit,
        require_solid=require_solid,
        forbid_open_shells=forbid_open_shells,
        expected_solid_count=expected_solid_count,
        expected_product_names=expected_product_names,
    )


def diff_step_files(before_path: str | Path, after_path: str | Path) -> StepDiffReport:
    """Compute structural topology, surface-type, unit & product deltas between two STEP files."""
    r_before = lint_step_file(before_path, require_solid=False)
    r_after = lint_step_file(after_path, require_solid=False)
    sb, sa = r_before.summary, r_after.summary

    deltas = {
        "total_entities": sa.total_entities - sb.total_entities,
        "solids": (sa.manifold_solid_brep_count + sa.brep_with_voids_count)
        - (sb.manifold_solid_brep_count + sb.brep_with_voids_count),
        "closed_shells": sa.closed_shell_count - sb.closed_shell_count,
        "open_shells": sa.open_shell_count - sb.open_shell_count,
        "advanced_faces": sa.advanced_face_count - sb.advanced_face_count,
        "products": sa.product_count - sb.product_count,
        "assembly_occurrences": sa.assembly_occurrence_count - sb.assembly_occurrence_count,
    }

    all_surfaces = sorted(set(sb.surface_breakdown) | set(sa.surface_breakdown))
    surface_deltas = {
        k: sa.surface_breakdown.get(k, 0) - sb.surface_breakdown.get(k, 0)
        for k in all_surfaces
        if sa.surface_breakdown.get(k, 0) != sb.surface_breakdown.get(k, 0)
    }

    set_before = set(sb.product_names)
    set_after = set(sa.product_names)
    added = sorted(set_after - set_before)
    removed = sorted(set_before - set_after)

    changed = (
        r_before.sha256 != r_after.sha256
        and (
            any(v != 0 for v in deltas.values())
            or bool(surface_deltas)
            or bool(added)
            or bool(removed)
            or sb.schema != sa.schema
            or sb.length_unit != sa.length_unit
        )
    )

    return StepDiffReport(
        before_path=str(before_path),
        after_path=str(after_path),
        before_sha256=r_before.sha256,
        after_sha256=r_after.sha256,
        gate_method_version=GATE_METHOD_VERSION,
        changed=changed,
        schema_before=sb.schema,
        schema_after=sa.schema,
        length_unit_before=sb.length_unit,
        length_unit_after=sa.length_unit,
        deltas=deltas,
        surface_deltas=surface_deltas,
        product_names_added=added,
        product_names_removed=removed,
        before_passed=r_before.passed,
        after_passed=r_after.passed,
    )


def _build_cli() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="step_static_lint",
        description="Zero-OCCT ISO 10303-21 STEP static linter & structural diff.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_lint = sub.add_parser("lint", help="Lint a single STEP file.")
    p_lint.add_argument("step_file", type=Path)
    p_lint.add_argument("--expected-unit", default=None, help="Expected unit (e.g. mm, m).")
    p_lint.add_argument("--expected-solids", type=int, default=None)
    p_lint.add_argument("--allow-zero-solids", action="store_true")
    p_lint.add_argument("--forbid-open-shells", action="store_true")
    p_lint.add_argument("--json", action="store_true", dest="as_json")

    p_diff = sub.add_parser("diff", help="Diff two STEP revisions structurally.")
    p_diff.add_argument("before", type=Path)
    p_diff.add_argument("after", type=Path)
    p_diff.add_argument("--json", action="store_true", dest="as_json")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_cli().parse_args(argv)
    if args.command == "lint":
        report = lint_step_file(
            args.step_file,
            expected_unit=args.expected_unit,
            require_solid=not args.allow_zero_solids,
            forbid_open_shells=args.forbid_open_shells,
            expected_solid_count=args.expected_solids,
        )
        if args.as_json:
            print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
        else:
            status = "PASS" if report.passed else "FAIL"
            print(
                f"[{status}] {report.path} | {report.summary.application_protocol} | "
                f"unit={report.summary.length_unit} | entities={report.summary.total_entities} | "
                f"solids={report.summary.manifold_solid_brep_count + report.summary.brep_with_voids_count} | "
                f"faces={report.summary.advanced_face_count} | errors={report.error_count} warnings={report.warning_count}"
            )
            for f in report.findings:
                loc = f"L{f.line}:{f.col} " if f.line else ""
                print(f"  - [{f.severity.upper()}] {f.rule}: {loc}{f.message}")
        return report.exit_code

    diff_rep = diff_step_files(args.before, args.after)
    if args.as_json:
        print(json.dumps(diff_rep.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(
            f"[DIFF] {diff_rep.before_path} -> {diff_rep.after_path} | changed={diff_rep.changed} | "
            f"deltas={diff_rep.deltas} | surfaces={diff_rep.surface_deltas}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
