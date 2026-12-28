#!/usr/bin/env python3
"""Compile deterministic 99_engine/registry.json and ID_REGISTRY.md from 01_atoms/ and 02_sources/."""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
REGISTRY_JSON_REL = Path("99_engine/registry.json")
REGISTRY_MD_REL = Path("ID_REGISTRY.md")
TOMBSTONES_REL = Path("99_engine/spec/tombstones.yml")

ID_RE = re.compile(r"^(fnd|res|cas|mth|sss)-[0-9a-hjkmnpqrstvwxyz]{8}$")
FM_RE = re.compile(r"\A---\n(.*?)\n---(?:\n|\Z)", re.DOTALL)
FENCE_RE = re.compile(r"^(`{3,}|~{3,})")

ATOM_FOLDER_TO_TYPE = {
    "axioms": "axiom",
    "definitions": "definition",
    "results": "result",
    "examples": "example",
    "counterexamples": "counterexample",
    "methods": "method",
}

SOURCE_FOLDER_TO_KIND = {
    "books": "book",
    "courses": "course",
    "papers": "paper",
    "notes": "notes",
}

TYPE_ORDER = {
    "axiom": 0,
    "definition": 1,
    "result": 2,
    "example": 3,
    "counterexample": 4,
    "method": 5,
    "source": 6,
}

VALID_ROLES = {"theorem", "lemma", "proposition", "corollary", "conjecture"}
VALID_KINDS = {"proof-technique", "algorithm"}
VALID_STATUSES = {"draft", "verified", "peer-reviewed"}
VALID_TOMBSTONE_ACTIONS = {"merged", "split", "removed"}


def normalize_key(text: str) -> str:
    return re.sub(r"[\s-]+", "", text).lower()


def md_cell(text: str) -> str:
    return text.replace("\r", " ").replace("\n", " ").replace("|", "\\|").strip()


def coerce_scalar_str(value: Any, field_name: str, rel_str: str, errors: list[str]) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return str(value).strip()
    errors.append(f"{rel_str}: '{field_name}' must be a scalar string.")
    return ""


def parse_markdown_note(md_path: Path) -> tuple[dict[str, Any] | None, str, str | None]:
    try:
        raw = md_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, "", f"Failed to read UTF-8 file: {exc}"

    text = raw.lstrip("\ufeff").replace("\r\n", "\n")
    match = FM_RE.match(text)
    if not match:
        return None, "", "Missing or malformed YAML frontmatter block ('---' ... '---')."

    try:
        meta = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        return None, "", f"Invalid YAML syntax: {exc}"

    if not isinstance(meta, dict):
        return None, "", "YAML frontmatter must parse to a key-value mapping."

    body = text[match.end():]
    return meta, body, None


def extract_h1(body: str, fallback: str) -> str:
    in_fence_char: str | None = None
    in_fence_len = 0
    for line in body.splitlines():
        stripped = line.lstrip()
        fence_match = FENCE_RE.match(stripped)
        if in_fence_char is None:
            if fence_match:
                token = fence_match.group(1)
                in_fence_char = token[0]
                in_fence_len = len(token)
                continue
            if line.startswith("# "):
                heading = line[2:].strip()
                if heading:
                    return heading
        else:
            if stripped.startswith(in_fence_char * in_fence_len) and stripped.strip(in_fence_char).strip() == "":
                in_fence_char = None
                in_fence_len = 0
    return fallback


def parse_string_list(value: Any, field_name: str, rel_str: str, errors: list[str]) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        errors.append(f"{rel_str}: '{field_name}' must be a YAML list.")
        return []
    result: list[str] = []
    for idx, item in enumerate(value):
        if isinstance(item, str):
            cleaned = item.strip()
            if not cleaned:
                errors.append(f"{rel_str}: '{field_name}[{idx}]' cannot be empty.")
            else:
                result.append(cleaned)
        else:
            errors.append(f"{rel_str}: '{field_name}[{idx}]' must be a string.")
    return result


def load_and_validate_tombstones(
    repo_root: Path,
    live_notes: dict[str, dict[str, Any]],
    errors: list[str],
) -> dict[str, dict[str, Any]]:
    tombstones_path = repo_root / TOMBSTONES_REL
    if not tombstones_path.exists():
        return {}

    try:
        raw = yaml.safe_load(tombstones_path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        errors.append(f"{TOMBSTONES_REL.as_posix()}: failed to parse YAML ({exc}).")
        return {}

    if not isinstance(raw, dict):
        errors.append(f"{TOMBSTONES_REL.as_posix()}: top-level YAML must be a mapping.")
        return {}

    retired_raw = raw.get("retired_ids")
    if retired_raw is None:
        return {}
    if not isinstance(retired_raw, dict):
        errors.append(f"{TOMBSTONES_REL.as_posix()}: 'retired_ids' must be a YAML mapping.")
        return {}

    tombstones: dict[str, dict[str, Any]] = {}
    for raw_id in sorted(retired_raw.keys(), key=str):
        tid = str(raw_id).strip()
        entry = retired_raw[raw_id]
        prefix = f"{TOMBSTONES_REL.as_posix()} [{tid}]"

        if not ID_RE.match(tid):
            errors.append(f"{prefix}: invalid immutable ID format.")
            continue
        if tid in live_notes:
            errors.append(
                f"{prefix}: retired ID resurrected on live note '{live_notes[tid]['path']}'."
            )
            continue
        if not isinstance(entry, dict):
            errors.append(f"{prefix}: tombstone entry must be a mapping.")
            continue

        action = entry.get("action")
        if not isinstance(action, str) or action not in VALID_TOMBSTONE_ACTIONS:
            errors.append(f"{prefix}: 'action' must be one of {sorted(VALID_TOMBSTONE_ACTIONS)}.")
            continue

        merged_into = entry.get("merged_into")
        split_into = entry.get("split_into")
        if split_into is None:
            split_into = []

        if action == "merged":
            if not isinstance(merged_into, str) or merged_into not in live_notes:
                errors.append(f"{prefix}: action 'merged' requires 'merged_into' to reference a currently live ID.")
            if not isinstance(split_into, list) or len(split_into) > 0:
                errors.append(f"{prefix}: action 'merged' must have an empty 'split_into' list.")
        elif action == "split":
            if merged_into is not None:
                errors.append(f"{prefix}: action 'split' must set 'merged_into: null'.")
            if (
                not isinstance(split_into, list)
                or len(split_into) < 2
                or len(set(split_into)) != len(split_into)
                or any(not isinstance(x, str) or x not in live_notes for x in split_into)
            ):
                errors.append(f"{prefix}: action 'split' requires >= 2 distinct currently live IDs in 'split_into'.")
        elif action == "removed":
            if merged_into is not None:
                errors.append(f"{prefix}: action 'removed' must set 'merged_into: null'.")
            if not isinstance(split_into, list) or len(split_into) > 0:
                errors.append(f"{prefix}: action 'removed' must have an empty 'split_into' list.")

        tombstones[tid] = {
            "action": action,
            "merged_into": merged_into if isinstance(merged_into, str) else None,
            "split_into": [str(x) for x in split_into] if isinstance(split_into, list) else [],
            "former_stem": coerce_scalar_str(entry.get("former_stem"), "former_stem", prefix, errors),
            "reason": coerce_scalar_str(entry.get("reason"), "reason", prefix, errors),
            "date": coerce_scalar_str(entry.get("date"), "date", prefix, errors),
        }

    return tombstones


def collect_registry(repo_root: Path = REPO_ROOT) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    notes: dict[str, dict[str, Any]] = {}
    by_stem: dict[str, str] = {}
    by_stem_lower: dict[str, str] = {}
    by_normalized: dict[str, str] = {}
    normalized_origin: dict[str, str] = {}

    scan_roots = [
        ("atom", repo_root / "01_atoms"),
        ("source", repo_root / "02_sources"),
    ]

    all_files: list[tuple[str, Path]] = []
    for layer, base in scan_roots:
        if not base.exists():
            continue
        for md_path in sorted(base.rglob("*.md"), key=lambda p: p.as_posix().lower()):
            all_files.append((layer, md_path))

    for layer, md_path in all_files:
        rel_path = md_path.relative_to(repo_root)
        rel_str = rel_path.as_posix()
        parts = rel_path.parts

        if len(parts) != 3:
            errors.append(
                f"{rel_str}: notes must sit exactly inside 01_atoms/<type>/ or 02_sources/<kind>/ (no root or nested sub-subfolders)."
            )
            continue

        subfolder = parts[1]
        if layer == "atom":
            if subfolder not in ATOM_FOLDER_TO_TYPE:
                errors.append(f"{rel_str}: unrecognized atom subfolder '{subfolder}'.")
                continue
            expected_type = ATOM_FOLDER_TO_TYPE[subfolder]
            expected_source_kind = None
        else:
            if subfolder not in SOURCE_FOLDER_TO_KIND:
                errors.append(f"{rel_str}: unrecognized source subfolder '{subfolder}'.")
                continue
            expected_type = "source"
            expected_source_kind = SOURCE_FOLDER_TO_KIND[subfolder]

        meta, body, parse_err = parse_markdown_note(md_path)
        if parse_err or meta is None:
            errors.append(f"{rel_str}: {parse_err}")
            continue

        note_id = meta.get("id")
        if not isinstance(note_id, str) or not ID_RE.match(note_id.strip()):
            errors.append(f"{rel_str}: missing or invalid immutable 'id' ({note_id!r}).")
            continue
        note_id = note_id.strip()

        note_type = meta.get("type")
        if note_type != expected_type:
            errors.append(f"{rel_str}: YAML type '{note_type}' does not match folder '{subfolder}' (expected '{expected_type}').")
            continue

        subtype: str | None = None
        extra_fields: dict[str, Any] = {}
        if note_type == "result":
            role = meta.get("role")
            if not isinstance(role, str) or role not in VALID_ROLES:
                errors.append(f"{rel_str}: invalid 'role' ({role!r}); expected one of {sorted(VALID_ROLES)}.")
                continue
            subtype = role
            extra_fields["role"] = role
        elif note_type == "method":
            kind = meta.get("kind")
            if not isinstance(kind, str) or kind not in VALID_KINDS:
                errors.append(f"{rel_str}: invalid 'kind' ({kind!r}); expected one of {sorted(VALID_KINDS)}.")
                continue
            subtype = kind
            extra_fields["kind"] = kind
        elif note_type == "source":
            source_kind = meta.get("source_kind")
            if source_kind != expected_source_kind:
                errors.append(
                    f"{rel_str}: YAML source_kind '{source_kind}' does not match folder '{subfolder}' (expected '{expected_source_kind}')."
                )
                continue
            subtype = source_kind
            extra_fields["source_kind"] = source_kind
            extra_fields["author"] = coerce_scalar_str(meta.get("author"), "author", rel_str, errors)
            extra_fields["edition"] = coerce_scalar_str(meta.get("edition"), "edition", rel_str, errors)

        status: str | None = None
        if layer == "atom":
            raw_status = meta.get("status")
            if not isinstance(raw_status, str) or raw_status not in VALID_STATUSES:
                errors.append(f"{rel_str}: invalid 'status' ({raw_status!r}); expected one of {sorted(VALID_STATUSES)}.")
                continue
            status = raw_status

        domains = parse_string_list(meta.get("domains"), "domains", rel_str, errors)
        aliases = parse_string_list(meta.get("aliases"), "aliases", rel_str, errors)

        stem = md_path.stem
        stem_lower = stem.lower()
        norm_stem = normalize_key(stem)
        h1 = extract_h1(body, stem)

        if note_id in notes:
            errors.append(f"{rel_str}: duplicate immutable ID '{note_id}' (already used by '{notes[note_id]['path']}').")
            continue

        if stem_lower in by_stem_lower:
            other_id = by_stem_lower[stem_lower]
            errors.append(
                f"{rel_str}: case-insensitive stem collision with '{notes[other_id]['path']}'."
            )
            continue

        if norm_stem in by_normalized and by_normalized[norm_stem] != note_id:
            other_id = by_normalized[norm_stem]
            errors.append(
                f"{rel_str}: normalized stem '{norm_stem}' collides with {normalized_origin[norm_stem]} ({notes[other_id]['path']})."
            )
            continue

        alias_collision = False
        for alias in aliases:
            ak = normalize_key(alias)
            if ak in by_normalized and by_normalized[ak] != note_id:
                other_id = by_normalized[ak]
                errors.append(
                    f"{rel_str}: alias '{alias}' (normalized '{ak}') collides with {normalized_origin[ak]} ({notes[other_id]['path']})."
                )
                alias_collision = True
        if alias_collision:
            continue

        entry: dict[str, Any] = {
            "id": note_id,
            "layer": layer,
            "type": note_type,
            "subtype": subtype,
            "stem": stem,
            "h1": h1,
            "path": rel_str,
            "domains": domains,
            "aliases": aliases,
            "normalized_key": norm_stem,
        }
        if status is not None:
            entry["status"] = status
        entry.update(extra_fields)

        notes[note_id] = entry
        by_stem[stem] = note_id
        by_stem_lower[stem_lower] = note_id
        by_normalized[norm_stem] = note_id
        normalized_origin[norm_stem] = f"stem '{stem}'"

        for alias in aliases:
            ak = normalize_key(alias)
            if ak not in by_normalized:
                by_normalized[ak] = note_id
                normalized_origin[ak] = f"alias '{alias}'"

    tombstones = load_and_validate_tombstones(repo_root, notes, errors)

    by_type_counts = {t: 0 for t in TYPE_ORDER.keys()}
    atom_count = 0
    source_count = 0
    for entry in notes.values():
        by_type_counts[entry["type"]] += 1
        if entry["layer"] == "atom":
            atom_count += 1
        else:
            source_count += 1

    registry = {
        "schema_version": 1,
        "counts": {
            "total": len(notes),
            "atoms": atom_count,
            "sources": source_count,
            "tombstones": len(tombstones),
            "by_type": by_type_counts,
        },
        "notes": {k: notes[k] for k in sorted(notes.keys())},
        "by_stem": {k: by_stem[k] for k in sorted(by_stem.keys())},
        "by_stem_lower": {k: by_stem_lower[k] for k in sorted(by_stem_lower.keys())},
        "by_normalized": {k: by_normalized[k] for k in sorted(by_normalized.keys())},
        "tombstones": tombstones,
    }
    return registry, errors


def render_registry_json(registry: dict[str, Any]) -> str:
    return json.dumps(registry, indent=2, ensure_ascii=False) + "\n"


def render_registry_markdown(registry: dict[str, Any]) -> str:
    counts = registry["counts"]
    by_type = counts["by_type"]
    all_notes = list(registry["notes"].values())

    atoms = sorted(
        (n for n in all_notes if n["layer"] == "atom"),
        key=lambda n: (TYPE_ORDER[n["type"]], n["stem"].lower(), n["id"]),
    )
    sources = sorted(
        (n for n in all_notes if n["layer"] == "source"),
        key=lambda n: (str(n.get("source_kind") or ""), n["stem"].lower(), n["id"]),
    )
    tombstones: dict[str, dict[str, Any]] = registry["tombstones"]

    lines: list[str] = [
        "<!-- AUTO-GENERATED by 99_engine/scripts/build_registry.py — DO NOT EDIT MANUALLY -->",
        "",
        "# Math Garden — ID Registry",
        "",
        "## Summary",
        "",
        "| Category | Count |",
        "| :--- | ---: |",
        f"| Total Live Notes | {counts['total']} |",
        f"| Layer 1 — Atomic Notes (`01_atoms/`) | {counts['atoms']} |",
        f"| Layer 2 — Sources (`02_sources/`) | {counts['sources']} |",
        f"| Retired / Tombstoned IDs | {counts['tombstones']} |",
        "",
        "| `axiom` | `definition` | `result` | `example` | `counterexample` | `method` | `source` |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        (
            f"| {by_type['axiom']} | {by_type['definition']} | {by_type['result']} "
            f"| {by_type['example']} | {by_type['counterexample']} | {by_type['method']} "
            f"| {by_type['source']} |"
        ),
        "",
        "## Layer 1 — Atomic Notes (`01_atoms/`)",
        "",
    ]

    if not atoms:
        lines.append("_No atomic notes indexed yet._")
    else:
        lines.extend([
            "| ID | Type | Subtype | Canonical Stem | Display Title (H1) | Domains | Status | Path |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ])
        for n in atoms:
            subtype_str = f"`{n['subtype']}`" if n["subtype"] else "—"
            domains_str = ", ".join(f"`{d}`" for d in n["domains"]) if n["domains"] else "—"
            path_link = f"[{n['path']}](<{n['path']}>)"
            lines.append(
                f"| `{n['id']}` | `{n['type']}` | {subtype_str} "
                f"| {md_cell(n['stem'])} | {md_cell(n['h1'])} "
                f"| {domains_str} | `{n['status']}` | {path_link} |"
            )

    lines.extend([
        "",
        "## Layer 2 — Sources (`02_sources/`)",
        "",
    ])

    if not sources:
        lines.append("_No sources indexed yet._")
    else:
        lines.extend([
            "| ID | Kind | Canonical Stem | Author | Edition | Domains | Path |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ])
        for n in sources:
            author_str = md_cell(str(n.get("author") or "")) or "—"
            edition_str = md_cell(str(n.get("edition") or "")) or "—"
            domains_str = ", ".join(f"`{d}`" for d in n["domains"]) if n["domains"] else "—"
            path_link = f"[{n['path']}](<{n['path']}>)"
            lines.append(
                f"| `{n['id']}` | `{n['source_kind']}` | {md_cell(n['stem'])} "
                f"| {author_str} | {edition_str} | {domains_str} | {path_link} |"
            )

    if tombstones:
        lines.extend([
            "",
            "## Retired / Tombstoned IDs",
            "",
            "| Retired ID | Action | Target(s) | Former Stem | Reason | Date |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ])
        for tid, t in tombstones.items():
            if t["action"] == "merged" and t["merged_into"]:
                target_str = f"`{t['merged_into']}`"
            elif t["action"] == "split" and t["split_into"]:
                target_str = ", ".join(f"`{x}`" for x in t["split_into"])
            else:
                target_str = "—"
            lines.append(
                f"| `{tid}` | `{t['action']}` | {target_str} "
                f"| {md_cell(t['former_stem']) or '—'} | {md_cell(t['reason']) or '—'} "
                f"| {md_cell(t['date']) or '—'} |"
            )

    return "\n".join(lines) + "\n"


def write_utf8_lf(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Generate deterministic 99_engine/registry.json and ID_REGISTRY.md."
    )
    p.add_argument("--dry-run", action="store_true", help="Validate and compute counts without writing files.")
    p.add_argument("--check", action="store_true", help="Exit non-zero if committed registry files are missing or stale.")
    p.add_argument("--json", action="store_true", help="Print machine-readable summary JSON.")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except OSError:
                pass

    args = build_parser().parse_args(argv)
    registry, errors = collect_registry(REPO_ROOT)

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        print(f"FAILED: {len(errors)} registry error(s); no files were modified.", file=sys.stderr)
        return 1

    json_text = render_registry_json(registry)
    md_text = render_registry_markdown(registry)

    json_path = REPO_ROOT / REGISTRY_JSON_REL
    md_path = REPO_ROOT / REGISTRY_MD_REL

    if args.check:
        stale: list[str] = []
        for path, expected in ((json_path, json_text), (md_path, md_text)):
            if not path.exists():
                stale.append(f"{path.relative_to(REPO_ROOT).as_posix()} (missing)")
            else:
                current = path.read_text(encoding="utf-8").replace("\r\n", "\n")
                if current != expected:
                    stale.append(f"{path.relative_to(REPO_ROOT).as_posix()} (out of date)")
        if stale:
            for item in stale:
                print(f"STALE: {item}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps({"status": "up_to_date", "counts": registry["counts"]}, indent=2))
        else:
            print(f"OK: registry is up to date ({registry['counts']['total']} live notes).")
        return 0

    if not args.dry_run:
        write_utf8_lf(json_path, json_text)
        write_utf8_lf(md_path, md_text)

    if args.json:
        print(json.dumps({"status": "dry_run" if args.dry_run else "written", "counts": registry["counts"]}, indent=2))
    else:
        verb = "DRY RUN (no files written)" if args.dry_run else "BUILT"
        c = registry["counts"]
        print(
            f"{verb}: {c['total']} live notes ({c['atoms']} atoms, {c['sources']} sources, "
            f"{c['tombstones']} tombstones) -> {REGISTRY_JSON_REL.as_posix()} & {REGISTRY_MD_REL.as_posix()}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
