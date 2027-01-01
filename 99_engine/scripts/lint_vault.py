#!/usr/bin/env python3
"""Math Garden automated vault linter (Groups A-E: Encoding, Schema, DAG, Naming, Body, Git PR Guards)."""

from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
import sys
import urllib.parse
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import networkx as nx
from ruamel.yaml import YAML
from ruamel.yaml.constructor import DuplicateKeyError
from ruamel.yaml.error import YAMLError as RuamelYAMLError
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_registry as br
import new_note as nn

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC_REL = Path("99_engine/spec")
TEMPLATES_REL = Path("90_templates")
ASSETS_REL = Path("95_assets")
GENERATED_FILES = {"99_engine/registry.json", "ID_REGISTRY.md"}

ASSET_NAME_RE = re.compile(
    r"^(?P<id>(?:fnd|res|cas|mth|sss)-[0-9a-hjkmnpqrstvwxyz]{8})-[a-z0-9]+(?:-[a-z0-9]+)*\.(?:svg|png|webp)$"
)
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STRATEGY_A_RE = re.compile(r"^\[\[([^\[\]|#^/\\]+)\]\]$")
CALLOUT_RE = re.compile(
    r"^(?P<bq>(?:\s*>\s*)+)\[!(?P<ctype>[A-Za-z0-9_-]+)(?:\|(?P<meta>[^\]]*))?\](?P<fold>[+-])?(?:\s+(?P<title>.*))?$"
)
TRAIL_BULLET_RE = re.compile(r"^-\s+[^:\[\]]+:\s+\[\[([^\[\]|#^/\\]+)\]\]\s*$")
BULLET_LINE_RE = re.compile(r"^\s*[-*]\s+(.*)$")
MD_LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)]+)\)")
LATEX_CMD_RE = re.compile(r"(\\+)([A-Za-z]+)")
TIKZCD_RE = re.compile(r"(\\+)begin\s*\{\s*tikzcd\s*\}")

ALLOWED_KEYS_BY_TYPE: dict[str, set[str]] = {
    "axiom": {"id", "type", "domains", "aliases", "sources", "status"},
    "definition": {"id", "type", "domains", "aliases", "depends_on", "generalizes", "analogous_to", "sources", "status"},
    "result": {
        "id", "type", "role", "domains", "aliases",
        "statement_depends_on", "proofs", "witness", "generalizes", "analogous_to", "sources", "status",
    },
    "example": {"id", "type", "domains", "aliases", "instantiates", "sources", "status"},
    "counterexample": {"id", "type", "domains", "aliases", "refutes", "witness", "sharpens", "sources", "status"},
    "method": {"id", "type", "kind", "domains", "aliases", "depends_on", "sources", "status"},
    "source": {"id", "type", "source_kind", "author", "edition", "domains", "aliases"},
}

PROOF_KEYS = {"name", "primary", "depends_on", "methods", "sources"}
TOMBSTONE_KEYS = {"action", "merged_into", "split_into", "former_stem", "reason", "date"}

BANNED_LATEX_COMMANDS = {
    "R", "Z", "N", "Q", "C",
    "epsilon", "phi",
    "newcommand", "renewcommand", "DeclareMathOperator", "def",
}

TALL_LATEX_COMMANDS = {
    "sum", "prod", "int", "iint", "iiint", "oint",
    "lim", "liminf", "limsup",
    "frac", "dfrac", "tfrac", "binom", "dbinom",
    "bigsqcup", "bigcup", "bigcap", "bigoplus", "bigotimes", "coprod",
    "begin",
}

RELATION_COMMANDS = {
    "le", "ge", "leq", "geq", "ne", "neq", "sim", "equiv", "approx", "cong",
    "subseteq", "subset", "supseteq", "supset", "iff", "implies", "impliedby",
    "Longleftrightarrow", "Longrightarrow", "Longleftarrow",
}
IFF_COMMANDS = {"iff", "implies", "impliedby", "Longleftrightarrow", "Longrightarrow", "Longleftarrow"}


@dataclass
class Finding:
    severity: str  # "error" | "warning"
    code: str
    path: str
    line: int | None
    message: str


@dataclass
class LintReport:
    errors: list[Finding] = field(default_factory=list)
    warnings: list[Finding] = field(default_factory=list)
    notes_checked: int = 0
    atoms_checked: int = 0
    sources_checked: int = 0

    def add_error(self, code: str, path: str, message: str, line: int | None = None) -> None:
        self.errors.append(Finding("error", code, path, line, message))

    def add_warning(self, code: str, path: str, message: str, line: int | None = None) -> None:
        self.warnings.append(Finding("warning", code, path, line, message))

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "failed" if self.errors else ("warnings" if self.warnings else "ok"),
            "counts": {
                "notes": self.notes_checked,
                "atoms": self.atoms_checked,
                "sources": self.sources_checked,
                "errors": len(self.errors),
                "warnings": len(self.warnings),
            },
            "errors": [asdict(f) for f in self.errors],
            "warnings": [asdict(f) for f in self.warnings],
        }


def make_ruamel_yaml() -> YAML:
    ry = YAML(typ="rt")
    ry.allow_duplicate_keys = False
    ry.preserve_quotes = True
    return ry


def check_file_encoding(path: Path, rel_str: str, report: LintReport) -> str | None:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        report.add_error("A1_READ", rel_str, f"Unable to read file: {exc}")
        return None

    if raw.startswith(b"\xef\xbb\xbf"):
        report.add_error("A1_BOM", rel_str, "UTF-8 BOM detected; files must be UTF-8 without BOM.")
        raw = raw[3:]

    if b"\r" in raw:
        report.add_error("A1_CRLF", rel_str, "CRLF / CR line endings detected; files must use LF (\\n) only.")

    try:
        return raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        report.add_error("A1_ENCODING", rel_str, f"Invalid UTF-8 encoding: {exc}")
        return None


def load_specs(repo_root: Path, report: LintReport) -> dict[str, Any]:
    spec_dir = repo_root / SPEC_REL
    ry = make_ruamel_yaml()

    def load_spec_yaml(name: str) -> Any:
        p = spec_dir / name
        rel = (SPEC_REL / name).as_posix()
        if not p.exists():
            report.add_error("A1_MISSING_SPEC", rel, f"Required spec file missing: {rel}")
            return {}
        text = check_file_encoding(p, rel, report)
        if text is None:
            return {}
        try:
            return ry.load(text) or {}
        except (DuplicateKeyError, RuamelYAMLError) as exc:
            report.add_error("A1_SPEC_YAML", rel, f"Invalid or duplicate-key YAML in spec: {exc}")
            return {}

    domains_raw = load_spec_yaml("domains.yml")
    domains: set[str] = set()
    if isinstance(domains_raw, dict) and isinstance(domains_raw.get("domains"), list):
        for entry in domains_raw["domains"]:
            if isinstance(entry, dict) and "slug" in entry:
                domains.add(str(entry["slug"]))
            elif isinstance(entry, str):
                domains.add(entry)

    lenses_raw = load_spec_yaml("lenses.yml")
    lenses: set[str] = set()
    if isinstance(lenses_raw, dict) and isinstance(lenses_raw.get("pedagogical_lenses"), list):
        for entry in lenses_raw["pedagogical_lenses"]:
            if isinstance(entry, dict) and "slug" in entry:
                lenses.add(str(entry["slug"]))

    qualifiers = nn.collect_list_strings(load_spec_yaml("qualifiers.yml"))
    poly_raw = nn.collect_list_strings(load_spec_yaml("polysemous_terms.yml"))
    poly_lower = {s.lower() for s in poly_raw}
    poly_norm = {br.normalize_key(s) for s in poly_raw}

    tokens_raw = load_spec_yaml("tokens.yml")
    tokens: set[str] = set()
    token_patterns: list[re.Pattern[str]] = []
    if isinstance(tokens_raw, dict):
        for item in tokens_raw.get("allowed_tokens") or []:
            if isinstance(item, str):
                tokens.add(item)
        for pat in tokens_raw.get("allowed_patterns") or []:
            if isinstance(pat, str):
                try:
                    token_patterns.append(re.compile(pat))
                except re.error as exc:
                    report.add_error("C2_SPEC_REGEX", "99_engine/spec/tokens.yml", f"Invalid regex {pat!r}: {exc}")

    tombstones_raw = load_spec_yaml("tombstones.yml")

    return {
        "domains": domains,
        "lenses": lenses,
        "qualifiers": qualifiers,
        "poly_lower": poly_lower,
        "poly_norm": poly_norm,
        "tokens": tokens,
        "token_patterns": token_patterns,
        "tombstones_raw": tombstones_raw,
    }


def validate_tombstones_strict(tombstones_raw: Any, report: LintReport) -> None:
    rel = "99_engine/spec/tombstones.yml"
    if not isinstance(tombstones_raw, dict):
        return
    retired = tombstones_raw.get("retired_ids")
    if not isinstance(retired, dict):
        return
    for raw_id, entry in retired.items():
        tid = str(raw_id).strip()
        if not isinstance(entry, dict):
            continue
        extra = sorted(set(entry.keys()) - TOMBSTONE_KEYS)
        missing = sorted(TOMBSTONE_KEYS - set(entry.keys()))
        if extra:
            report.add_error("A3_TOMBSTONE_KEYS", rel, f"[{tid}]: unknown tombstone key(s): {extra}")
        if missing:
            report.add_error("A3_TOMBSTONE_KEYS", rel, f"[{tid}]: missing required tombstone key(s): {missing}")

        former = entry.get("former_stem")
        if not isinstance(former, str) or not former.strip():
            report.add_error("A3_TOMBSTONE_FIELD", rel, f"[{tid}]: 'former_stem' must be a non-empty string.")

        reason = entry.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            report.add_error("A3_TOMBSTONE_FIELD", rel, f"[{tid}]: 'reason' must be a non-empty string.")

        date_val = entry.get("date")
        if isinstance(date_val, datetime.date) and not isinstance(date_val, datetime.datetime):
            pass
        elif isinstance(date_val, str) and ISO_DATE_RE.match(date_val.strip()):
            try:
                datetime.date.fromisoformat(date_val.strip())
            except ValueError:
                report.add_error("A3_TOMBSTONE_DATE", rel, f"[{tid}]: invalid calendar date '{date_val}'.")
        else:
            report.add_error("A3_TOMBSTONE_DATE", rel, f"[{tid}]: 'date' must be YYYY-MM-DD (got {date_val!r}).")


def check_folder_parity_and_templates(repo_root: Path, report: LintReport) -> list[tuple[str, Path]]:
    # Check template encoding
    tpl_dir = repo_root / TEMPLATES_REL
    if tpl_dir.exists():
        for tpl in sorted(tpl_dir.glob("*.md"), key=lambda p: p.as_posix().lower()):
            check_file_encoding(tpl, tpl.relative_to(repo_root).as_posix(), report)

    valid_notes: list[tuple[str, Path]] = []
    scan_config = [
        ("atom", repo_root / "01_atoms", set(br.ATOM_FOLDER_TO_TYPE.keys())),
        ("source", repo_root / "02_sources", set(br.SOURCE_FOLDER_TO_KIND.keys())),
    ]

    for layer, base, allowed_subdirs in scan_config:
        if not base.exists():
            continue
        for item in sorted(base.rglob("*"), key=lambda p: p.as_posix().lower()):
            rel = item.relative_to(repo_root)
            rel_str = rel.as_posix()
            parts = rel.parts
            if item.is_dir():
                if len(parts) == 2:
                    if parts[1] not in allowed_subdirs:
                        report.add_error("A2_FOLDER", rel_str, f"Unrecognized {layer} subfolder '{parts[1]}'.")
                else:
                    report.add_error("A2_FOLDER", rel_str, "Nested sub-subfolders are forbidden inside 01_atoms/ and 02_sources/.")
                continue

            if item.name == ".gitkeep":
                continue

            if item.suffix.lower() != ".md":
                report.add_error("A2_STRAY_FILE", rel_str, "Non-Markdown stray file inside production note directory.")
                continue

            if len(parts) != 3 or parts[1] not in allowed_subdirs:
                report.add_error(
                    "A2_DEPTH",
                    rel_str,
                    "Notes must sit at exact depth 3 inside an approved 01_atoms/<type>/ or 02_sources/<kind>/ folder.",
                )
                continue

            valid_notes.append((layer, item))

    return valid_notes


def check_assets(repo_root: Path, live_notes: dict[str, Any], retired_ids: set[str], report: LintReport) -> set[str]:
    assets_dir = repo_root / ASSETS_REL
    valid_asset_names: set[str] = set()
    if not assets_dir.exists():
        return valid_asset_names

    for item in sorted(assets_dir.rglob("*"), key=lambda p: p.as_posix().lower()):
        rel_str = item.relative_to(repo_root).as_posix()
        if item.is_dir():
            report.add_error("A5_ASSET_SUBDIR", rel_str, "Subfolders are not allowed inside 95_assets/.")
            continue
        if item.name == ".gitkeep":
            continue
        if item.parent != assets_dir:
            continue

        m = ASSET_NAME_RE.match(item.name)
        if not m:
            report.add_error(
                "A5_ASSET_NAME",
                rel_str,
                "Asset filename must match '<live-id>-<kebab-slug>.(svg|png|webp)' (e.g., res-2n7x9c4b-diagram.svg).",
            )
            continue

        owner_id = m.group("id")
        if owner_id in retired_ids:
            report.add_error("A5_ASSET_RETIRED", rel_str, f"Asset references retired tombstone ID '{owner_id}'.")
            continue
        if owner_id not in live_notes:
            report.add_error("A5_ASSET_ORPHAN", rel_str, f"Asset references nonexistent note ID '{owner_id}'.")
            continue

        valid_asset_names.add(item.name)

    return valid_asset_names


def collect_quarantined_stems(repo_root: Path) -> set[str]:
    stems: set[str] = set()
    for folder in ("00_inbox", "03_sandbox"):
        base = repo_root / folder
        if not base.exists():
            continue
        for md in base.rglob("*.md"):
            stems.add(md.stem.lower())
    return stems


def parse_note_ruamel(text: str, rel_str: str, report: LintReport) -> tuple[dict[str, Any] | None, str, int]:
    match = br.FM_RE.match(text)
    if not match:
        report.add_error("B1_FRONTMATTER", rel_str, "Missing or malformed YAML frontmatter block ('---' ... '---').")
        return None, "", 0

    fm_text = match.group(1)
    fm_line_count = match.group(0).count("\n")
    body = text[match.end():]

    ry = make_ruamel_yaml()
    try:
        meta = ry.load(fm_text)
    except DuplicateKeyError as exc:
        report.add_error("B1_DUPLICATE_KEY", rel_str, f"Duplicate YAML key in frontmatter: {exc}")
        return None, body, fm_line_count
    except RuamelYAMLError as exc:
        report.add_error("B1_YAML_SYNTAX", rel_str, f"Invalid YAML frontmatter syntax: {exc}")
        return None, body, fm_line_count

    if not isinstance(meta, dict):
        report.add_error("B1_FRONTMATTER", rel_str, "YAML frontmatter must parse to a key-value mapping.")
        return None, body, fm_line_count

    return meta, body, fm_line_count


def validate_filename_and_aliases(
    stem: str,
    rel_str: str,
    layer: str,
    source_kind: str | None,
    aliases: list[str],
    specs: dict[str, Any],
    report: LintReport,
) -> None:
    if any(ord(c) < 0x20 or ord(c) > 0x7E for c in stem):
        report.add_error("C1_NON_ASCII", rel_str, "Filename stem must be strictly 7-bit printable ASCII.")
    if "'" in stem or "\u2019" in stem:
        report.add_error("C1_APOSTROPHE", rel_str, "Apostrophes are banned in filenames (Option 2b).")
    if not nn.ALLOWED_CHARS_RE.match(stem):
        report.add_error("C1_CHARS", rel_str, "Filename contains banned punctuation.")
    if stem != stem.strip() or "  " in stem:
        report.add_error("C1_SPACES", rel_str, "No leading, trailing, or consecutive spaces allowed in filename.")
    if stem.startswith("-") or stem.endswith("-") or "--" in stem:
        report.add_error("C1_HYPHENS", rel_str, "No leading, trailing, or consecutive hyphens allowed in filename.")
    if stem.lower() in nn.WINDOWS_RESERVED:
        report.add_error("C1_WIN_RESERVED", rel_str, f"'{stem}' is a reserved Windows device name.")

    max_len = 100 if layer == "source" else 80
    if len(stem) > max_len:
        report.add_error("C4_STEM_LEN", rel_str, f"Stem length {len(stem)} exceeds cap of {max_len} characters.")
    if len(rel_str) > 180:
        report.add_error("C4_PATH_LEN", rel_str, f"Relative path length {len(rel_str)} exceeds cap of 180 characters.")

    base_stem = stem
    paren_ok = True
    if "(" in stem or ")" in stem:
        m = re.match(r"^(.+) \(([^()]+)\)$", stem)
        if not m or "(" in m.group(1) or ")" in m.group(1):
            report.add_error(
                "C3_PARENS",
                rel_str,
                "Parentheses are reserved strictly for a single trailing '(<Qualifier>)' at the end of the stem.",
            )
            paren_ok = False
        else:
            base_stem, qualifier = m.group(1), m.group(2)
            if qualifier not in specs["qualifiers"]:
                report.add_error("C3_QUALIFIER", rel_str, f"Qualifier '({qualifier})' is not in 99_engine/spec/qualifiers.yml.")
    else:
        if layer == "atom":
            if stem.lower() in specs["poly_lower"] or br.normalize_key(stem) in specs["poly_norm"]:
                report.add_error(
                    "C3_POLYSEMOUS_STEM",
                    rel_str,
                    f"Bare stem '{stem}' is in 99_engine/spec/polysemous_terms.yml; append an approved trailing '(<Qualifier>)'.",
                )

    if paren_ok and nn.ALLOWED_CHARS_RE.match(stem) and "  " not in stem and stem == stem.strip():
        if layer == "source":
            if not base_stem.startswith("Source - "):
                report.add_error("C4_SOURCE_GRAMMAR", rel_str, "Source filenames must start with 'Source - '.")
            else:
                segments = base_stem.split(" - ")
                if len(segments) < 3 or any(not seg.strip() for seg in segments):
                    report.add_error(
                        "C4_SOURCE_GRAMMAR",
                        rel_str,
                        "Source filenames must follow 'Source - <Author/Term> - <Title>' (>= 3 non-empty segments).",
                    )
                else:
                    course_match = nn.COURSE_PREFIX_RE.match(base_stem)
                    if source_kind == "course" and course_match:
                        for seg in course_match.group(1).split(" - "):
                            for err in nn.validate_segment_title_case(seg, specs["tokens"], specs["token_patterns"]):
                                report.add_error("C2_TITLE_CASE", rel_str, err)
                    else:
                        for seg in segments:
                            for err in nn.validate_segment_title_case(seg, specs["tokens"], specs["token_patterns"]):
                                report.add_error("C2_TITLE_CASE", rel_str, err)
        else:
            if " - " in base_stem:
                report.add_error("C1_ATOM_DASH", rel_str, "Standalone ' - ' separator is reserved for Layer 2 source filenames.")
            else:
                for err in nn.validate_segment_title_case(base_stem, specs["tokens"], specs["token_patterns"]):
                    report.add_error("C2_TITLE_CASE", rel_str, err)

    # Alias checks
    seen_exact: set[str] = set()
    stem_norm = br.normalize_key(stem)
    for alias in aliases:
        if any(ord(c) < 0x20 for c in alias):
            report.add_error("C1_ALIAS_CTRL", rel_str, f"Alias {alias!r} contains forbidden control characters.")
        if alias in seen_exact:
            report.add_error("C1_DUPLICATE_ALIAS", rel_str, f"Duplicate exact alias '{alias}' in aliases list.")
        seen_exact.add(alias)

        ak = br.normalize_key(alias)
        if layer == "atom":
            if alias.lower() in specs["poly_lower"] or ak in specs["poly_norm"]:
                report.add_error(
                    "C3_POLYSEMOUS_ALIAS",
                    rel_str,
                    f"Standalone alias '{alias}' is banned in 99_engine/spec/polysemous_terms.yml.",
                )
        if ak == stem_norm:
            report.add_warning(
                "C4_REDUNDANT_ALIAS",
                rel_str,
                f"Alias '{alias}' normalizes identically to canonical stem '{stem}' and is redundant.",
            )


def validate_edge_array(
    raw_val: Any,
    field_label: str,
    allowed_target_types: set[str],
    note_id: str,
    rel_str: str,
    live_notes: dict[str, Any],
    by_stem: dict[str, str],
    by_stem_lower: dict[str, str],
    quarantined_stems: set[str],
    report: LintReport,
    warn_non_conjecture_result: bool = False,
    hint_method_field: bool = False,
) -> list[str]:
    if not isinstance(raw_val, list):
        report.add_error("B3_EDGE_LIST", rel_str, f"'{field_label}' must be a YAML list (use [] if empty).")
        return []

    resolved_ids: list[str] = []
    seen_targets: set[str] = set()

    for idx, item in enumerate(raw_val):
        loc = f"{field_label}[{idx}]"
        if not isinstance(item, str):
            report.add_error("B3_STRATEGY_A", rel_str, f"{loc}: must be a double-quoted bare wikilink string (\"[[Stem]]\").")
            continue
        if not isinstance(item, DoubleQuotedScalarString):
            report.add_error("B3_NOT_DOUBLE_QUOTED", rel_str, f"{loc}: Strategy A link '{item}' must use double quotes (\"[[Stem]]\").")

        m = STRATEGY_A_RE.match(item)
        if not m or m.group(1) != m.group(1).strip() or m.group(1).lower().endswith(".md"):
            report.add_error(
                "B3_STRATEGY_A",
                rel_str,
                f"{loc}: invalid Strategy A wikilink '{item}'; must be bare \"[[Canonical Stem]]\" with no pipes, #/^, .md, or paths.",
            )
            continue

        target_stem = m.group(1)
        if target_stem not in by_stem:
            if target_stem.lower() in quarantined_stems:
                report.add_error(
                    "D1_QUARANTINE",
                    rel_str,
                    f"{loc}: One-Way Quarantine violation — link '[[{target_stem}]]' points to a note in 00_inbox/ or 03_sandbox/.",
                )
            elif target_stem.lower() in by_stem_lower:
                actual = live_notes[by_stem_lower[target_stem.lower()]]["stem"]
                report.add_error(
                    "B3_CASE_MISMATCH",
                    rel_str,
                    f"{loc}: wikilink '[[{target_stem}]]' has wrong case; exact canonical stem is '[[{actual}]]'.",
                )
            else:
                report.add_error("B3_BROKEN_LINK", rel_str, f"{loc}: unresolved wikilink '[[{target_stem}]]'.")
            continue

        target_id = by_stem[target_stem]
        if target_id == note_id:
            report.add_error("B3_SELF_LOOP", rel_str, f"{loc}: note cannot reference itself ('[[{target_stem}]]').")
            continue
        if target_id in seen_targets:
            report.add_error("B3_DUPLICATE_EDGE", rel_str, f"{loc}: duplicate edge target '[[{target_stem}]]' in '{field_label}'.")
            continue
        seen_targets.add(target_id)

        target_entry = live_notes[target_id]
        target_type = target_entry["type"]
        if target_type not in allowed_target_types:
            extra_hint = " Move methods to 'proofs[].methods'." if (hint_method_field and target_type == "method") else ""
            report.add_error(
                "B4_TARGET_TYPE",
                rel_str,
                f"{loc}: '[[{target_stem}]]' has type '{target_type}', expected one of {sorted(allowed_target_types)}.{extra_hint}",
            )
            continue

        if warn_non_conjecture_result and target_type == "result" and target_entry.get("subtype") != "conjecture":
            report.add_warning(
                "B4_STATEMENT_RESULT",
                rel_str,
                f"{loc}: 'statement_depends_on' cites non-conjecture result '[[{target_stem}]]' (normally reserved for definitions/axioms).",
            )

        resolved_ids.append(target_id)

    return resolved_ids


def check_latex_expr(expr: str, line_no: int, is_display: bool, rel_str: str, report: LintReport) -> None:
    # D4: Banned custom macros & tikzcd (Hard Error)
    for m in TIKZCD_RE.finditer(expr):
        if len(m.group(1)) % 2 == 1:
            report.add_error(
                "D4_BANNED_LATEX",
                rel_str,
                "Banned '\\begin{tikzcd}' environment; store commutative diagrams as static SVGs in 95_assets/.",
                line_no,
            )

    found_tall: list[str] = []
    for m in LATEX_CMD_RE.finditer(expr):
        if len(m.group(1)) % 2 == 0:
            continue
        cmd = m.group(2)
        if cmd in BANNED_LATEX_COMMANDS:
            report.add_error(
                "D4_BANNED_LATEX",
                rel_str,
                f"Banned non-vanilla LaTeX macro '\\{cmd}' inside math expression.",
                line_no,
            )
        if not is_display and cmd in TALL_LATEX_COMMANDS:
            found_tall.append(cmd)

    if is_display:
        return

    # D5: Display-math readability warnings for inline $...$
    if found_tall:
        unique_tall = ", ".join(f"\\{c}" for c in sorted(set(found_tall)))
        report.add_warning(
            "D5_INLINE_TALL_MATH",
            rel_str,
            f"Tall operator/environment ({unique_tall}) inside inline $...$; move to centered $$...$$ on its own line.",
            line_no,
        )
        return

    stripped = expr.strip()
    # Estimate visual length by collapsing verbose LaTeX macros
    vis = re.sub(r"\\operatorname\{([^}]*)\}", r"\1", stripped)
    vis = re.sub(r"\\(?:mathbb|mathcal|mathfrak|mathrm|mathbf|mathsf|text)\{([^}]*)\}", r"\1", vis)
    vis = re.sub(r"\\(?:bigl|bigr|Bigl|Bigr|biggl|biggr|left|right|displaystyle|textstyle)\b", "", vis)
    vis = re.sub(r"\\[,;:! ]", "", vis)
    vis = re.sub(r"\\[A-Za-z]+", "xx", vis)
    vis = vis.replace("{", "").replace("}", "")
    vis = re.sub(r"\s+", " ", vis).strip()
    vis_len = len(vis)

    # Count top-level relation operators (ignoring simple subscripts like _{\ge 0})
    no_sub = re.sub(r"_\{[^}]*\}", "", stripped)
    rel_count = 0
    has_iff = False
    for m in LATEX_CMD_RE.finditer(no_sub):
        if len(m.group(1)) % 2 == 1:
            cmd = m.group(2)
            if cmd in RELATION_COMMANDS:
                rel_count += 1
            if cmd in IFF_COMMANDS:
                has_iff = True
    # Raw ASCII relation tokens (=, <, >) outside \command words
    no_cmds = re.sub(r"\\[A-Za-z]+", " ", no_sub)
    rel_count += len(re.findall(r"(?:<=|>=|!=|==|=|<|>)", no_cmds))

    if (rel_count >= 2 or has_iff) and vis_len > 24:
        report.add_warning(
            "D5_INLINE_LONG_MATH",
            rel_str,
            f"Chained inline relation/equivalence (visual ~{vis_len} chars); consider moving to centered $$...$$.",
            line_no,
        )
    elif vis_len > 36 or len(stripped) > 65:
        report.add_warning(
            "D5_INLINE_LONG_MATH",
            rel_str,
            f"Long inline math expression (visual ~{vis_len} chars, raw {len(stripped)} chars); consider centered $$...$$.",
            line_no,
        )


def check_wikilink_in_body(
    raw_inner: str,
    is_embed: bool,
    line_no: int,
    rel_str: str,
    live_notes: dict[str, Any],
    by_stem: dict[str, str],
    by_stem_lower: dict[str, str],
    quarantined_stems: set[str],
    valid_assets: set[str],
    report: LintReport,
) -> None:
    if "|" in raw_inner:
        target_part, display_part = raw_inner.split("|", 1)
    else:
        target_part, display_part = raw_inner, ""

    target_part = target_part.strip()

    # Check inline math inside piped display aliases (e.g., [[Alternating Group A4|$A_4$]])
    if "$" in display_part:
        i = 0
        while i < len(display_part):
            if display_part[i] == "\\" and i + 1 < len(display_part) and display_part[i + 1] == "$":
                i += 2
                continue
            if display_part[i] == "$":
                j = i + 1
                while j < len(display_part):
                    if display_part[j] == "\\" and j + 1 < len(display_part):
                        j += 2
                        continue
                    if display_part[j] == "$":
                        check_latex_expr(display_part[i + 1 : j], line_no, False, rel_str, report)
                        i = j
                        break
                    j += 1
            i += 1

    if is_embed and re.search(r"\.(?:svg|png|webp)$", target_part, re.IGNORECASE):
        if "/" in target_part or "\\" in target_part:
            clean_name = target_part.replace("\\", "/").split("/")[-1]
            if target_part.replace("\\", "/") != f"95_assets/{clean_name}":
                report.add_error("D1_BAD_EMBED", rel_str, f"Image embed '![[{raw_inner}]]' must reference a file in 95_assets/.", line_no)
                return
            target_part = clean_name
        if target_part not in valid_assets:
            report.add_error("D1_BROKEN_EMBED", rel_str, f"Image embed '![[{raw_inner}]]' does not match a valid file in 95_assets/.", line_no)
        return

    # Strip heading (#) or block (^) anchor
    note_target = re.split(r"[#^]", target_part, maxsplit=1)[0].strip()
    if note_target == "":
        return  # Same-note anchor (e.g. [[#Remarks]])

    norm_slashes = note_target.replace("\\", "/")
    lower_path = norm_slashes.lower()
    if (
        lower_path.startswith("00_inbox/")
        or lower_path.startswith("03_sandbox/")
        or "/00_inbox/" in lower_path
        or "/03_sandbox/" in lower_path
        or lower_path in {"00_inbox", "03_sandbox"}
    ):
        report.add_error("D1_QUARANTINE", rel_str, f"One-Way Quarantine violation: body link '[[{raw_inner}]]' points into inbox/sandbox.", line_no)
        return

    if "/" in norm_slashes or norm_slashes.lower().endswith(".md"):
        report.add_error(
            "D1_NON_BARE_LINK",
            rel_str,
            f"Body wikilink '[[{raw_inner}]]' must use bare canonical stem (no folder paths or .md extension).",
            line_no,
        )
        return

    if note_target not in by_stem:
        if note_target.lower() in quarantined_stems:
            report.add_error(
                "D1_QUARANTINE",
                rel_str,
                f"One-Way Quarantine violation: body link '[[{note_target}]]' points to a note in 00_inbox/ or 03_sandbox/.",
                line_no,
            )
        elif note_target.lower() in by_stem_lower:
            actual = live_notes[by_stem_lower[note_target.lower()]]["stem"]
            report.add_error(
                "D1_CASE_MISMATCH",
                rel_str,
                f"Body wikilink '[[{note_target}]]' has wrong case; canonical stem is '[[{actual}]]'.",
                line_no,
            )
        else:
            report.add_error("D1_BROKEN_LINK", rel_str, f"Unresolved body wikilink '[[{note_target}]]'.", line_no)


def scan_markdown_body(
    body: str,
    fm_line_count: int,
    rel_str: str,
    layer: str,
    note_type: str,
    role: str | None,
    status: str | None,
    top_source_ids: set[str],
    proof_source_id_lists: list[set[str]],
    live_notes: dict[str, Any],
    retired_ids: set[str],
    by_stem: dict[str, str],
    by_stem_lower: dict[str, str],
    quarantined_stems: set[str],
    valid_assets: set[str],
    specs: dict[str, Any],
    report: LintReport,
) -> list[str]:
    trail_atom_ids: list[str] = []
    body_proof_boxes: list[tuple[int, set[str]]] = []

    in_fence_char: str | None = None
    in_fence_len = 0
    in_display_math = False
    display_start_line = 0
    display_buf: list[str] = []

    lines = body.splitlines()
    for idx, line in enumerate(lines):
        line_no = fm_line_count + idx + 1
        unquoted = re.sub(r"^(?:\s*>\s*)+", "", line)
        stripped = unquoted.lstrip()

        fence_match = br.FENCE_RE.match(stripped)
        if in_fence_char is None:
            if fence_match:
                if in_display_math:
                    report.add_error("D4_UNCLOSED_MATH", rel_str, "Unclosed '$$' display math block before code fence.", display_start_line)
                    in_display_math = False
                    display_buf.clear()
                tok = fence_match.group(1)
                in_fence_char = tok[0]
                in_fence_len = len(tok)
                continue
        else:
            if stripped.startswith(in_fence_char * in_fence_len) and stripped.strip(in_fence_char).strip() == "":
                in_fence_char = None
                in_fence_len = 0
            continue

        # D2: Model B Callout header validation (only outside display math)
        if not in_display_math:
            cm = CALLOUT_RE.match(line)
            if cm:
                bq_depth = cm.group("bq").count(">")
                ctype = cm.group("ctype").lower()
                meta_raw = cm.group("meta")
                box_sids: set[str] = set()
                ped_lenses: list[str] = []

                if meta_raw is not None:
                    if not meta_raw.strip() or "," in meta_raw or meta_raw != meta_raw.strip() or "  " in meta_raw:
                        report.add_error(
                            "D2_CALLOUT_SYNTAX",
                            rel_str,
                            f"Malformed callout metadata '|{meta_raw}'; use lowercase space-separated tokens with no commas.",
                            line_no,
                        )
                    else:
                        meta_tokens = meta_raw.split(" ")
                        seen_toks: set[str] = set()
                        for tok in meta_tokens:
                            if tok != tok.lower():
                                report.add_error("D2_CALLOUT_SYNTAX", rel_str, f"Callout metadata token '{tok}' must be lowercase.", line_no)
                                continue
                            if tok in seen_toks:
                                report.add_error("D2_CALLOUT_DUP", rel_str, f"Duplicate callout metadata token '{tok}'.", line_no)
                                continue
                            seen_toks.add(tok)

                            if tok in specs["lenses"]:
                                ped_lenses.append(tok)
                            elif br.ID_RE.match(tok):
                                if not tok.startswith("sss-"):
                                    report.add_error("D2_CALLOUT_UNKNOWN_SOURCE", rel_str, f"Callout source tag '{tok}' must be a source (sss-*) ID.", line_no)
                                elif tok in retired_ids:
                                    report.add_error("D2_CALLOUT_UNKNOWN_SOURCE", rel_str, f"Callout references retired tombstone source ID '{tok}'.", line_no)
                                elif tok not in live_notes or live_notes[tok]["type"] != "source":
                                    report.add_error("D2_CALLOUT_UNKNOWN_SOURCE", rel_str, f"Callout references nonexistent source ID '{tok}'.", line_no)
                                else:
                                    box_sids.add(tok)
                                    if layer == "atom" and tok not in top_source_ids:
                                        report.add_error(
                                            "D2_CALLOUT_SOURCE_SYNC",
                                            rel_str,
                                            f"Callout cites source '{tok}' ({live_notes[tok]['stem']}) missing from YAML top-level 'sources:'.",
                                            line_no,
                                        )
                            else:
                                report.add_error(
                                    "D2_CALLOUT_UNKNOWN_TOKEN",
                                    rel_str,
                                    f"Unknown callout metadata token '{tok}' (not in 99_engine/spec/lenses.yml and not a live sss-* ID).",
                                    line_no,
                                )

                        if ped_lenses:
                            if ctype == "proof":
                                report.add_error("D2_LENS_ON_PROOF", rel_str, "Pedagogical lens tags are not allowed on [!proof] callouts; use [!remark|<lens>].", line_no)
                            elif ctype != "remark":
                                report.add_warning("D2_LENS_OUTSIDE_REMARK", rel_str, f"Pedagogical lens tag on [!{ctype}] will not render a CSS micro-pill (use [!remark|<lens>]).", line_no)
                            if len(ped_lenses) > 1:
                                report.add_warning("D2_MULTI_LENS", rel_str, "Multiple pedagogical lenses on one callout will not match single-lens CSS pills; split into separate [!remark|<lens>] boxes.", line_no)

                if bq_depth == 1 and ctype == "proof":
                    body_proof_boxes.append((line_no, box_sids))

        # D3: Layer 2 Source Trail grammar check (outside display math)
        if layer == "source" and not in_display_math:
            bm = BULLET_LINE_RE.match(line)
            if bm:
                if "[[" in bm.group(1):
                    tm = TRAIL_BULLET_RE.match(line.strip())
                    if not tm:
                        report.add_error(
                            "D3_TRAIL_GRAMMAR",
                            rel_str,
                            "Source trail bullets must follow exact grammar '- <Label>: [[Canonical Stem]]' (no pipes, #/^, or extra links).",
                            line_no,
                        )
                    else:
                        t_stem = tm.group(1)
                        if t_stem in by_stem:
                            tid = by_stem[t_stem]
                            if live_notes[tid]["layer"] != "atom":
                                report.add_error(
                                    "D3_TRAIL_TARGET",
                                    rel_str,
                                    f"Source trail target '[[{t_stem}]]' must be a Layer 1 atom (got type '{live_notes[tid]['type']}').",
                                    line_no,
                                )
                            else:
                                trail_atom_ids.append(tid)
                else:
                    report.add_warning(
                        "D3_TRAIL_UNLINKED_BULLET",
                        rel_str,
                        "Bullet inside 02_sources/ note has no [[Canonical Stem]] trail link.",
                        line_no,
                    )

        # Unified left-to-right scanner for code spans, math ($$...$$ and $...$), wikilinks, and Markdown links
        s = unquoted
        n = len(s)
        i = 0
        while i < n:
            if in_display_math:
                # Search for unescaped $$
                found_close = -1
                j = i
                while j < n - 1:
                    if s[j] == "\\":
                        j += 2
                        continue
                    if s[j] == "$" and s[j + 1] == "$":
                        found_close = j
                        break
                    j += 1
                if found_close != -1:
                    display_buf.append(s[i:found_close])
                    check_latex_expr("".join(display_buf), display_start_line, True, rel_str, report)
                    display_buf.clear()
                    in_display_math = False
                    i = found_close + 2
                else:
                    display_buf.append(s[i:] + "\n")
                    break
                continue

            ch = s[i]

            # Inline code span (`...`)
            if ch == "`":
                ticks = 1
                while i + ticks < n and s[i + ticks] == "`":
                    ticks += 1
                close_pos = s.find("`" * ticks, i + ticks)
                if close_pos != -1:
                    i = close_pos + ticks
                else:
                    i += ticks
                continue

            # Backslash escape in prose
            if ch == "\\" and i + 1 < n:
                i += 2
                continue

            # Display math opening $$
            if ch == "$" and i + 1 < n and s[i + 1] == "$":
                in_display_math = True
                display_start_line = line_no
                display_buf.clear()
                i += 2
                continue

            # Inline math $...$
            if ch == "$":
                if i + 1 < n and s[i + 1] != " ":
                    j = i + 1
                    close_pos = -1
                    while j < n:
                        if s[j] == "\\" and j + 1 < n:
                            j += 2
                            continue
                        if s[j] == "$":
                            if s[j - 1] != " ":
                                close_pos = j
                            break
                        j += 1
                    if close_pos != -1:
                        check_latex_expr(s[i + 1 : close_pos], line_no, False, rel_str, report)
                        i = close_pos + 1
                        continue
                i += 1
                continue

            # Embed ![[...]] or Wikilink [[...]]
            if (ch == "!" and i + 2 < n and s[i + 1 : i + 3] == "[[") or (ch == "[" and i + 1 < n and s[i + 1] == "["):
                is_embed = ch == "!"
                start = i + 3 if is_embed else i + 2
                close_pos = s.find("]]", start)
                if close_pos != -1:
                    inner = s[start:close_pos]
                    check_wikilink_in_body(
                        inner,
                        is_embed,
                        line_no,
                        rel_str,
                        live_notes,
                        by_stem,
                        by_stem_lower,
                        quarantined_stems,
                        valid_assets,
                        report,
                    )
                    i = close_pos + 2
                    continue

            # Standard Markdown link [text](url) quarantine firewall check
            if ch == "[":
                lm = MD_LINK_RE.match(s, i)
                if lm:
                    raw_url = lm.group(2).strip().split()[0].strip("<>")
                    decoded = urllib.parse.unquote(raw_url).replace("\\", "/").lower()
                    if not re.match(r"^(?:https?://|mailto:|#)", decoded):
                        if (
                            decoded.startswith("00_inbox/")
                            or decoded.startswith("03_sandbox/")
                            or "/00_inbox/" in decoded
                            or "/03_sandbox/" in decoded
                        ):
                            report.add_error(
                                "D1_QUARANTINE",
                                rel_str,
                                f"One-Way Quarantine violation: Markdown link '({raw_url})' points into inbox/sandbox.",
                                line_no,
                            )
                    i = lm.end()
                    continue

            i += 1

    if in_display_math:
        report.add_error("D4_UNCLOSED_MATH", rel_str, "Unclosed '$$' display math block at end of file.", display_start_line)

    # D2: Result proof-box count & per-proof source sync
    if note_type == "result":
        if role == "conjecture":
            if body_proof_boxes:
                report.add_error(
                    "D2_CONJECTURE_PROOF_BOX",
                    rel_str,
                    "Notes with 'role: conjecture' cannot contain '[!proof]' callout boxes.",
                    body_proof_boxes[0][0],
                )
        else:
            if len(body_proof_boxes) != len(proof_source_id_lists):
                msg = (
                    f"Proof count mismatch: YAML 'proofs[]' has {len(proof_source_id_lists)} entr(y/ies) "
                    f"but body has {len(body_proof_boxes)} top-level '[!proof]' callout box(es)."
                )
                if status in {"verified", "peer-reviewed"}:
                    report.add_error("D2_PROOF_BOX_COUNT", rel_str, msg)
                else:
                    report.add_warning("D2_PROOF_BOX_COUNT", rel_str, msg)

            for box_idx, (box_line, box_sids) in enumerate(body_proof_boxes):
                if box_idx < len(proof_source_id_lists):
                    allowed_sids = proof_source_id_lists[box_idx]
                    for sid in sorted(box_sids):
                        if sid not in allowed_sids:
                            report.add_error(
                                "D2_PROOF_SOURCE_SYNC",
                                rel_str,
                                f"Proof box #{box_idx + 1} cites source '{sid}' ({live_notes[sid]['stem']}) missing from YAML 'proofs[{box_idx}].sources'.",
                                box_line,
                            )

    return trail_atom_ids


def check_dag_and_hasse(
    G_primary: nx.DiGraph,
    G_fixed: nx.DiGraph,
    alt_proof_edges: list[tuple[str, int, list[str]]],
    hasse_lists: list[tuple[str, str, list[str]]],
    live_notes: dict[str, Any],
    report: LintReport,
) -> None:
    def fmt_node(nid: str) -> str:
        return f"{live_notes[nid]['stem']} ({nid})"

    def fmt_edge_chain(nodes: list[str], graph: nx.DiGraph) -> str:
        parts: list[str] = []
        for idx in range(len(nodes) - 1):
            u, v = nodes[idx], nodes[idx + 1]
            labels = sorted(graph[u][v].get("labels", {"depends_on"}))
            parts.append(f"{fmt_node(u)} --[{', '.join(labels)}]--> ")
        parts.append(fmt_node(nodes[-1]))
        return "".join(parts)

    primary_acyclic = nx.is_directed_acyclic_graph(G_primary)
    if not primary_acyclic:
        for scc in nx.strongly_connected_components(G_primary):
            if len(scc) > 1:
                sub = G_primary.subgraph(scc)
                cycle_edges = nx.find_cycle(sub)
                cycle_nodes = [u for u, _ in cycle_edges] + [cycle_edges[-1][1]]
                first_id = cycle_nodes[0]
                report.add_error(
                    "B7_PRIMARY_CYCLE",
                    live_notes[first_id]["path"],
                    f"Cycle detected in primary stratifying DAG: {fmt_edge_chain(cycle_nodes, G_primary)}",
                )

    # Fixed-backbone check for every alternate proof (primary: false)
    if nx.is_directed_acyclic_graph(G_fixed):
        for note_id, proof_idx, dep_ids in alt_proof_edges:
            for dep_id in dep_ids:
                if dep_id == note_id or (dep_id in G_fixed and note_id in G_fixed and nx.has_path(G_fixed, dep_id, note_id)):
                    back_path = [note_id] if dep_id == note_id else nx.shortest_path(G_fixed, dep_id, note_id)
                    chain_str = f"{fmt_node(note_id)} --[proofs[{proof_idx}].depends_on]--> {fmt_edge_chain(back_path, G_fixed)}"
                    report.add_error(
                        "B7_ALT_PROOF_CYCLE",
                        live_notes[note_id]["path"],
                        f"Alternate proof proofs[{proof_idx}] creates a cycle against the fixed structural backbone: {chain_str}",
                    )

    # Intra-list Hasse transitive redundancy warning (only when primary DAG is acyclic)
    if primary_acyclic:
        reachable: dict[str, set[str]] = {n: nx.descendants(G_primary, n) for n in G_primary.nodes()}
        for note_id, field_label, dep_ids in hasse_lists:
            if len(dep_ids) < 2:
                continue
            for d_i in dep_ids:
                for d_j in dep_ids:
                    if d_i != d_j and d_i in reachable.get(d_j, set()):
                        report.add_warning(
                            "B7_HASSE_REDUNDANT",
                            live_notes[note_id]["path"],
                            f"'{field_label}' lists '[[{live_notes[d_i]['stem']}]]', which is already implied transitively via '[[{live_notes[d_j]['stem']}]]'.",
                        )
                        break


def run_git_bytes(repo_root: Path, args: list[str], stdin_data: bytes | None = None) -> tuple[int, bytes, str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo_root,
        input=stdin_data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return proc.returncode, proc.stdout, proc.stderr.decode("utf-8", errors="replace").strip()


def check_git_pr_guards(
    repo_root: Path,
    base_ref: str,
    live_notes: dict[str, Any],
    current_tombstones: set[str],
    report: LintReport,
) -> None:
    rc, _, err = run_git_bytes(repo_root, ["rev-parse", "--verify", f"{base_ref}^{{commit}}"])
    if rc != 0:
        report.add_error(
            "E0_BASE_REF",
            ".git",
            f"Unable to resolve --base-ref '{base_ref}' ({err}). In GitHub Actions, ensure checkout uses fetch-depth: 0.",
        )
        return

    rc, mb_out, err = run_git_bytes(repo_root, ["merge-base", base_ref, "HEAD"])
    if rc != 0:
        report.add_error(
            "E0_BASE_REF",
            ".git",
            f"Unable to compute merge-base between '{base_ref}' and HEAD ({err}). Ensure full Git history is fetched.",
        )
        return
    merge_base = mb_out.decode("ascii", errors="replace").strip()

    # E1: Generated-File PR Guard
    rc, diff_out, err = run_git_bytes(repo_root, ["diff", "--name-only", "-z", merge_base])
    if rc != 0:
        report.add_error("E0_GIT_DIFF", ".git", f"git diff failed: {err}")
        return
    changed_paths = {p.decode("utf-8", errors="replace") for p in diff_out.split(b"\x00") if p}

    rc_u, unt_out, _ = run_git_bytes(repo_root, ["ls-files", "--others", "--exclude-standard", "-z"])
    if rc_u == 0:
        changed_paths |= {p.decode("utf-8", errors="replace") for p in unt_out.split(b"\x00") if p}

    for gen in sorted(GENERATED_FILES):
        if gen in changed_paths:
            report.add_error(
                "E1_GENERATED_FILE_EDITED",
                gen,
                f"Generated index '{gen}' must NEVER be hand-edited on a PR branch (Decision 3B; auto-rebuilt on main).",
            )

    # E2: Append-Only Tombstones Guard
    rc_t, base_tomb_bytes, _ = run_git_bytes(repo_root, ["show", f"{merge_base}:99_engine/spec/tombstones.yml"])
    if rc_t == 0:
        ry = make_ruamel_yaml()
        try:
            base_tomb = ry.load(base_tomb_bytes.decode("utf-8", errors="replace")) or {}
            base_retired = base_tomb.get("retired_ids") if isinstance(base_tomb, dict) else {}
            if isinstance(base_retired, dict):
                for raw_tid in sorted(base_retired.keys(), key=str):
                    tid = str(raw_tid).strip()
                    if tid not in current_tombstones:
                        report.add_error(
                            "E2_TOMBSTONE_DELETED",
                            "99_engine/spec/tombstones.yml",
                            f"Retired ID '{tid}' was deleted from tombstones.yml; tombstones are permanently append-only.",
                        )
        except RuamelYAMLError:
            pass

    # E3 & E4: Single-subprocess batch read of base-commit live IDs
    rc_ls, ls_out, err = run_git_bytes(repo_root, ["ls-tree", "-r", "-z", merge_base, "--", "01_atoms", "02_sources"])
    if rc_ls != 0:
        report.add_error("E0_GIT_TREE", ".git", f"git ls-tree failed: {err}")
        return

    blob_entries: list[tuple[str, str]] = []
    for rec in ls_out.split(b"\x00"):
        if not rec or b"\t" not in rec:
            continue
        meta_part, path_part = rec.split(b"\t", 1)
        rel_p = path_part.decode("utf-8", errors="replace")
        if not rel_p.lower().endswith(".md"):
            continue
        tokens = meta_part.decode("ascii", errors="replace").split()
        if len(tokens) >= 3 and tokens[1] == "blob":
            blob_entries.append((tokens[2], rel_p))

    base_live_ids: dict[str, str] = {}
    if blob_entries:
        stdin_payload = b"\n".join(sha.encode("ascii") for sha, _ in blob_entries) + b"\n"
        rc_cf, cf_out, err = run_git_bytes(repo_root, ["cat-file", "--batch"], stdin_data=stdin_payload)
        if rc_cf != 0:
            report.add_error("E0_GIT_BATCH", ".git", f"git cat-file --batch failed: {err}")
            return
        pos = 0
        ry = make_ruamel_yaml()
        for _, rel_p in blob_entries:
            nl = cf_out.find(b"\n", pos)
            if nl == -1:
                break
            hdr = cf_out[pos:nl].decode("ascii", errors="replace").split()
            pos = nl + 1
            if len(hdr) >= 3 and hdr[1] == "blob":
                size = int(hdr[2])
                raw_blob = cf_out[pos : pos + size]
                pos += size + 1
                text = raw_blob.decode("utf-8", errors="replace").lstrip("\ufeff").replace("\r\n", "\n")
                fm_m = br.FM_RE.match(text)
                if fm_m:
                    try:
                        bmeta = ry.load(fm_m.group(1))
                        if isinstance(bmeta, dict) and isinstance(bmeta.get("id"), str):
                            bid = bmeta["id"].strip()
                            if br.ID_RE.match(bid):
                                base_live_ids[bid] = rel_p
                    except RuamelYAMLError:
                        pass

    # E3: Frozen-ID Silent Deletion Guard
    for bid, bpath in sorted(base_live_ids.items()):
        if bid not in live_notes and bid not in current_tombstones:
            report.add_error(
                "E3_SILENT_ID_DELETE",
                bpath,
                f"Frozen ID '{bid}' existed at base ref '{base_ref}' but vanished without being recorded in 99_engine/spec/tombstones.yml.",
            )

    # E4: New-File Prefix-to-Type Lock (preserves Advisory Prefix Rule on pre-existing IDs)
    for nid, entry in sorted(live_notes.items()):
        if nid not in base_live_ids:
            expected_prefix = nn.TYPE_PREFIX[entry["type"]]
            actual_prefix = nid.split("-", 1)[0]
            if actual_prefix != expected_prefix:
                report.add_error(
                    "E4_NEW_PREFIX_MISMATCH",
                    entry["path"],
                    f"Newly added note ID '{nid}' has prefix '{actual_prefix}-' but YAML type '{entry['type']}' requires '{expected_prefix}-'.",
                )


def lint_vault(repo_root: Path = REPO_ROOT, base_ref: str | None = None) -> LintReport:
    report = LintReport()

    # Load & validate 6 spec rulebooks (UTF-8/LF + YAML + regexes)
    specs = load_specs(repo_root, report)

    # Build live in-memory registry directly from working tree (Decision 3B)
    registry, reg_errors = br.collect_registry(repo_root)
    for err in reg_errors:
        report.add_error("A3_REGISTRY", "99_engine/registry.json", err)

    live_notes: dict[str, Any] = registry["notes"]
    by_stem: dict[str, str] = registry["by_stem"]
    by_stem_lower: dict[str, str] = registry["by_stem_lower"]
    retired_ids: set[str] = set(registry["tombstones"].keys())

    # Strict tombstone schema/date validation
    validate_tombstones_strict(specs["tombstones_raw"], report)

    # Group A2 + template encoding
    note_files = check_folder_parity_and_templates(repo_root, report)

    # Group A5: 95_assets/
    valid_assets = check_assets(repo_root, live_notes, retired_ids, report)

    # Quarantine stems for D1
    quarantined_stems = collect_quarantined_stems(repo_root)

    # Graph containers for Group B7 & D3 bidirectional checks
    G_primary = nx.DiGraph()
    G_fixed = nx.DiGraph()
    for nid, entry in live_notes.items():
        if entry["type"] in {"axiom", "definition", "result", "method"}:
            G_primary.add_node(nid)
            G_fixed.add_node(nid)

    def add_graph_edge(g: nx.DiGraph, u: str, v: str, label: str) -> None:
        if g.has_edge(u, v):
            g[u][v]["labels"].add(label)
        else:
            g.add_edge(u, v, labels={label})

    alt_proof_edges: list[tuple[str, int, list[str]]] = []
    hasse_lists: list[tuple[str, str, list[str]]] = []
    atom_sources_map: dict[str, set[str]] = {}
    source_trails_map: dict[str, set[str]] = {}

    # Per-note deep validation (Groups A1, A4, B1-B7, C1-C4, D1-D5)
    for layer, md_path in note_files:
        rel_str = md_path.relative_to(repo_root).as_posix()
        text = check_file_encoding(md_path, rel_str, report)
        if text is None:
            continue

        report.notes_checked += 1
        if layer == "atom":
            report.atoms_checked += 1
        else:
            report.sources_checked += 1

        meta, body, fm_line_count = parse_note_ruamel(text, rel_str, report)
        if meta is None:
            continue

        subfolder = md_path.relative_to(repo_root).parts[1]
        expected_type = br.ATOM_FOLDER_TO_TYPE[subfolder] if layer == "atom" else "source"
        expected_source_kind = None if layer == "atom" else br.SOURCE_FOLDER_TO_KIND[subfolder]

        note_type = meta.get("type")
        if note_type != expected_type:
            # Already caught by collect_registry; skip type-specific matrix to prevent cascading noise
            continue

        # B1: Exact allowed-fields matrix
        allowed_keys = ALLOWED_KEYS_BY_TYPE[note_type]
        actual_keys = set(meta.keys())
        extra_keys = sorted(actual_keys - allowed_keys)
        missing_keys = sorted(allowed_keys - actual_keys)
        if extra_keys:
            report.add_error("B1_UNKNOWN_KEY", rel_str, f"Disallowed YAML key(s) for type '{note_type}': {extra_keys}")
        if missing_keys:
            report.add_error("B1_MISSING_KEY", rel_str, f"Missing required YAML key(s) for type '{note_type}': {missing_keys}")

        raw_id = meta.get("id")
        if not isinstance(raw_id, str) or raw_id.strip() not in live_notes:
            continue
        note_id = raw_id.strip()

        # A4: Local prefix advisory warning (skipped when --base-ref handles E4)
        if base_ref is None:
            expected_prefix = nn.TYPE_PREFIX[note_type]
            if note_id.split("-", 1)[0] != expected_prefix:
                report.add_warning(
                    "A4_PREFIX_MISMATCH",
                    rel_str,
                    f"ID '{note_id}' prefix does not match type '{note_type}' (expected '{expected_prefix}-'). Advisory only for upgraded notes.",
                )

        # B2: Enums & domains
        status: str | None = None
        if layer == "atom":
            raw_status = meta.get("status")
            if isinstance(raw_status, str) and raw_status in br.VALID_STATUSES:
                status = raw_status

        role: str | None = None
        if note_type == "result":
            raw_role = meta.get("role")
            if isinstance(raw_role, str) and raw_role in br.VALID_ROLES:
                role = raw_role

        source_kind: str | None = expected_source_kind
        if note_type == "source":
            author = meta.get("author")
            if not isinstance(author, str):
                report.add_error("B1_SCALAR_TYPE", rel_str, "'author' must be a string.")
            edition = meta.get("edition")
            if edition is None or isinstance(edition, bool) or not isinstance(edition, (str, int, float)):
                report.add_error("B1_SCALAR_TYPE", rel_str, "'edition' must be a string or number.")

        raw_domains = meta.get("domains")
        if not isinstance(raw_domains, list):
            report.add_error("B2_DOMAINS_LIST", rel_str, "'domains' must be a YAML list.")
            clean_domains: list[str] = []
        else:
            clean_domains = []
            seen_d: set[str] = set()
            for d in raw_domains:
                if not isinstance(d, str) or d not in specs["domains"]:
                    report.add_error("B2_DOMAIN_SLUG", rel_str, f"Invalid domain slug {d!r}; check 99_engine/spec/domains.yml.")
                elif d in seen_d:
                    report.add_error("B2_DUPLICATE_DOMAIN", rel_str, f"Duplicate domain slug '{d}'.")
                else:
                    seen_d.add(d)
                    clean_domains.append(d)
            if layer == "atom" and status in {"verified", "peer-reviewed"} and not clean_domains:
                report.add_error("B2_EMPTY_DOMAINS", rel_str, f"Notes with status '{status}' must declare at least one domain slug.")
            elif layer == "source" and not clean_domains:
                report.add_warning("B2_EMPTY_SOURCE_DOMAINS", rel_str, "Source note has empty 'domains: []'.")

        # Aliases type check + Group C naming & aliases
        raw_aliases = meta.get("aliases")
        clean_aliases: list[str] = []
        if not isinstance(raw_aliases, list):
            report.add_error("B1_ALIASES_LIST", rel_str, "'aliases' must be a YAML list (use [] if empty).")
        else:
            for item in raw_aliases:
                if isinstance(item, str) and item.strip():
                    clean_aliases.append(item.strip())

        validate_filename_and_aliases(md_path.stem, rel_str, layer, source_kind, clean_aliases, specs, report)

        # Group B3-B7: Typed edges
        top_source_ids: set[str] = set()
        if layer == "atom" and "sources" in meta:
            src_ids = validate_edge_array(
                meta.get("sources"), "sources", {"source"},
                note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
            )
            top_source_ids = set(src_ids)
            atom_sources_map[note_id] = top_source_ids

        proof_source_id_lists: list[set[str]] = []

        if note_type == "definition":
            if "depends_on" in meta:
                deps = validate_edge_array(
                    meta.get("depends_on"), "depends_on", {"axiom", "definition", "result"},
                    note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                )
                for tid in deps:
                    add_graph_edge(G_primary, note_id, tid, "depends_on")
                    add_graph_edge(G_fixed, note_id, tid, "depends_on")
                hasse_lists.append((note_id, "depends_on", deps))
            if "generalizes" in meta:
                validate_edge_array(
                    meta.get("generalizes"), "generalizes", {"definition"},
                    note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                )
            if "analogous_to" in meta:
                validate_edge_array(
                    meta.get("analogous_to"), "analogous_to", {"definition", "result"},
                    note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                )

        elif note_type == "method":
            if "depends_on" in meta:
                deps = validate_edge_array(
                    meta.get("depends_on"), "depends_on", {"axiom", "definition", "result", "method"},
                    note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                )
                for tid in deps:
                    add_graph_edge(G_primary, note_id, tid, "depends_on")
                    add_graph_edge(G_fixed, note_id, tid, "depends_on")
                hasse_lists.append((note_id, "depends_on", deps))

        elif note_type == "example":
            if "instantiates" in meta:
                validate_edge_array(
                    meta.get("instantiates"), "instantiates", {"definition"},
                    note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                )

        elif note_type == "counterexample":
            refutes = meta.get("refutes")
            if not isinstance(refutes, str):
                report.add_error("B6_REFUTES_TYPE", rel_str, "'refutes' must be a plain-text string.")
            else:
                if "\\" in refutes:
                    report.add_error("B6_REFUTES_LATEX", rel_str, "'refutes' must be plain text without raw LaTeX backslashes ('\\').")
                if status in {"verified", "peer-reviewed"} and not refutes.strip():
                    report.add_error("B6_EMPTY_REFUTES", rel_str, f"Counterexample with status '{status}' must have a non-empty 'refutes' claim.")
            if "witness" in meta:
                w_ids = validate_edge_array(
                    meta.get("witness"), "witness", {"example"},
                    note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                )
                if status in {"verified", "peer-reviewed"} and len(w_ids) < 1:
                    report.add_error(
                        "B6_VERIFIED_WITNESS",
                        rel_str,
                        f"Counterexample with status '{status}' must list at least 1 valid example in 'witness: []' (Decision 2).",
                    )
            if "sharpens" in meta:
                validate_edge_array(
                    meta.get("sharpens"), "sharpens", {"result"},
                    note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                )

        elif note_type == "result":
            if "statement_depends_on" in meta:
                sdeps = validate_edge_array(
                    meta.get("statement_depends_on"), "statement_depends_on", {"axiom", "definition", "result", "method"},
                    note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                    warn_non_conjecture_result=True,
                )
                for tid in sdeps:
                    add_graph_edge(G_primary, note_id, tid, "statement_depends_on")
                    add_graph_edge(G_fixed, note_id, tid, "statement_depends_on")
            if "witness" in meta:
                validate_edge_array(
                    meta.get("witness"), "witness", {"example"},
                    note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                )
            if "generalizes" in meta:
                validate_edge_array(
                    meta.get("generalizes"), "generalizes", {"result"},
                    note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                )
            if "analogous_to" in meta:
                validate_edge_array(
                    meta.get("analogous_to"), "analogous_to", {"definition", "result"},
                    note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                )

            raw_proofs = meta.get("proofs")
            if not isinstance(raw_proofs, list):
                report.add_error("B7_PROOFS_LIST", rel_str, "'proofs' must be a YAML list (use [] if empty).")
            elif role == "conjecture":
                if len(raw_proofs) > 0:
                    report.add_error("B7_CONJECTURE_PROOFS", rel_str, "Notes with 'role: conjecture' must have 'proofs: []'.")
            else:
                if status in {"verified", "peer-reviewed"} and len(raw_proofs) == 0:
                    report.add_error("B7_VERIFIED_NO_PROOF", rel_str, f"Non-conjecture result with status '{status}' requires >= 1 proof.")

                primary_count = 0
                seen_proof_names: set[str] = set()
                for p_idx, p_entry in enumerate(raw_proofs):
                    p_loc = f"proofs[{p_idx}]"
                    if not isinstance(p_entry, dict):
                        report.add_error("B7_PROOF_MAPPING", rel_str, f"{p_loc} must be a YAML mapping.")
                        proof_source_id_lists.append(set())
                        continue

                    p_extra = sorted(set(p_entry.keys()) - PROOF_KEYS)
                    p_missing = sorted(PROOF_KEYS - set(p_entry.keys()))
                    if p_extra:
                        report.add_error("B1_PROOF_KEYS", rel_str, f"{p_loc} has unknown key(s): {p_extra}")
                    if p_missing:
                        report.add_error("B1_PROOF_KEYS", rel_str, f"{p_loc} is missing required key(s): {p_missing}")

                    p_name = p_entry.get("name")
                    if not isinstance(p_name, str):
                        report.add_error("B7_PROOF_NAME", rel_str, f"{p_loc}.name must be a string.")
                    else:
                        cleaned_name = p_name.strip()
                        if status in {"verified", "peer-reviewed"} and not cleaned_name:
                            report.add_error("B7_EMPTY_PROOF_NAME", rel_str, f"{p_loc}.name cannot be empty when status is '{status}'.")
                        if cleaned_name:
                            if cleaned_name.lower() in seen_proof_names:
                                report.add_error("B7_DUPLICATE_PROOF_NAME", rel_str, f"{p_loc}.name '{cleaned_name}' is duplicated in this note.")
                            seen_proof_names.add(cleaned_name.lower())

                    p_primary = p_entry.get("primary")
                    if not isinstance(p_primary, bool):
                        report.add_error("B7_PRIMARY_BOOL", rel_str, f"{p_loc}.primary must be a boolean (true or false).")
                        is_primary = False
                    else:
                        is_primary = p_primary
                        if is_primary:
                            primary_count += 1

                    p_deps = validate_edge_array(
                        p_entry.get("depends_on"), f"{p_loc}.depends_on", {"axiom", "definition", "result"},
                        note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                        hint_method_field=True,
                    )
                    validate_edge_array(
                        p_entry.get("methods"), f"{p_loc}.methods", {"method"},
                        note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                    )
                    p_srcs = validate_edge_array(
                        p_entry.get("sources"), f"{p_loc}.sources", {"source"},
                        note_id, rel_str, live_notes, by_stem, by_stem_lower, quarantined_stems, report,
                    )
                    p_src_set = set(p_srcs)
                    proof_source_id_lists.append(p_src_set)

                    # B5: Option 2B Subset Rule
                    for sid in p_srcs:
                        if sid not in top_source_ids:
                            report.add_error(
                                "B5_PROOF_SOURCE_SUBSET",
                                rel_str,
                                f"{p_loc}.sources lists '[[{live_notes[sid]['stem']}]]' which is missing from top-level 'sources:' (Option 2B).",
                            )

                    if is_primary:
                        for tid in p_deps:
                            add_graph_edge(G_primary, note_id, tid, f"{p_loc}.depends_on")
                    else:
                        alt_proof_edges.append((note_id, p_idx, p_deps))

                    hasse_lists.append((note_id, f"{p_loc}.depends_on", p_deps))

                if len(raw_proofs) > 0 and primary_count != 1:
                    report.add_error(
                        "B7_PRIMARY_COUNT",
                        rel_str,
                        f"Expected exactly 1 proof with 'primary: true', found {primary_count}.",
                    )

        # Group D: Markdown body, callouts, trails, quarantine, LaTeX
        trail_ids = scan_markdown_body(
            body=body,
            fm_line_count=fm_line_count,
            rel_str=rel_str,
            layer=layer,
            note_type=note_type,
            role=role,
            status=status,
            top_source_ids=top_source_ids,
            proof_source_id_lists=proof_source_id_lists,
            live_notes=live_notes,
            retired_ids=retired_ids,
            by_stem=by_stem,
            by_stem_lower=by_stem_lower,
            quarantined_stems=quarantined_stems,
            valid_assets=valid_assets,
            specs=specs,
            report=report,
        )
        if layer == "source":
            source_trails_map[note_id] = set(trail_ids)

    # D3: Bidirectional Source <-> Atom soft warning
    for sid, indexed_atoms in sorted(source_trails_map.items()):
        for aid in sorted(indexed_atoms):
            if sid not in atom_sources_map.get(aid, set()):
                report.add_warning(
                    "D3_SOURCE_BACKLINK",
                    live_notes[aid]["path"],
                    f"Indexed by source '[[{live_notes[sid]['stem']}]]' but missing it in YAML 'sources:'.",
                )
    for aid, cited_sources in sorted(atom_sources_map.items()):
        for sid in sorted(cited_sources):
            if aid not in source_trails_map.get(sid, set()):
                report.add_warning(
                    "D3_SOURCE_BACKLINK",
                    live_notes[sid]["path"],
                    f"Atom '[[{live_notes[aid]['stem']}]]' cites this source in YAML 'sources:' but is not indexed in its trail.",
                )

    # Group B7: Global primary DAG acyclicity, alternate-proof backbone acyclicity, Hasse warnings
    check_dag_and_hasse(G_primary, G_fixed, alt_proof_edges, hasse_lists, live_notes, report)

    # Group E: Git PR Diff Guards (active when --base-ref is passed)
    if base_ref is not None:
        check_git_pr_guards(repo_root, base_ref, live_notes, retired_ids, report)

    return report


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Lint Math Garden vault against all Phase 1, 2, and 3 invariants.")
    p.add_argument("--base-ref", default=None, help="Git base ref (e.g., origin/main) to enable PR diff guards (Group E).")
    p.add_argument("--strict", action="store_true", help="Exit non-zero if any warnings are present.")
    p.add_argument("--json", action="store_true", help="Output machine-readable JSON findings.")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except OSError:
                pass

    args = build_parser().parse_args(argv)
    report = lint_vault(REPO_ROOT, base_ref=args.base_ref)

    failed = bool(report.errors) or (args.strict and bool(report.warnings))

    if args.json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    else:
        for f in report.errors:
            loc = f"{f.path}:{f.line}" if f.line is not None else f.path
            print(f"ERROR   [{f.code}] {loc}: {f.message}", file=sys.stderr)
        for f in report.warnings:
            loc = f"{f.path}:{f.line}" if f.line is not None else f.path
            print(f"WARNING [{f.code}] {loc}: {f.message}")

        summary = (
            f"Checked {report.notes_checked} note(s) "
            f"({report.atoms_checked} atoms, {report.sources_checked} sources): "
            f"{len(report.errors)} error(s), {len(report.warnings)} warning(s)."
        )
        if failed:
            print(f"FAILED: {summary}", file=sys.stderr)
        else:
            print(f"OK: {summary}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())