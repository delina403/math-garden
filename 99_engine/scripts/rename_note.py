#!/usr/bin/env python3
"""Atomically rename a Math Garden note by immutable ID across YAML edges and Markdown bodies."""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedSeq
from ruamel.yaml.constructor import DuplicateKeyError
from ruamel.yaml.error import YAMLError as RuamelYAMLError
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_registry as br
import lint_vault as lv
import new_note as nn

REPO_ROOT = Path(__file__).resolve().parents[2]
FM_SPLIT_RE = re.compile(r"\A---\n(.*?)\n---(\n|\Z)", re.DOTALL)
IMAGE_EXT_RE = re.compile(r"\.(?:svg|png|webp)$", re.IGNORECASE)

TOP_LEVEL_EDGE_FIELDS = (
    "depends_on",
    "statement_depends_on",
    "witness",
    "sharpens",
    "instantiates",
    "generalizes",
    "analogous_to",
    "sources",
)
PROOF_EDGE_FIELDS = ("depends_on", "methods", "sources")


@dataclass
class FileChangeSummary:
    path: str
    yaml_links_updated: int = 0
    body_links_updated: int = 0
    aliases_updated: bool = False
    h1_updated: bool = False


@dataclass
class RenameResult:
    ok: bool
    dry_run: bool
    note_id: str
    layer: str = ""
    note_type: str = ""
    old_stem: str = ""
    new_stem: str = ""
    old_path: str = ""
    new_path: str = ""
    alias_added: bool = False
    alias_skipped_reason: str | None = None
    removed_redundant_aliases: list[str] = field(default_factory=list)
    current_h1: str = ""
    h1_updated: bool = False
    h1_needs_review: bool = False
    h1_review_message: str | None = None
    files_modified: list[FileChangeSummary] = field(default_factory=list)
    total_yaml_links_updated: int = 0
    total_body_links_updated: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def make_ruamel_yaml() -> YAML:
    ry = YAML(typ="rt")
    ry.allow_duplicate_keys = False
    ry.preserve_quotes = True
    ry.width = 4096
    ry.indent(mapping=2, sequence=4, offset=2)
    return ry


def normalize_for_h1_check(text: str) -> str:
    cleaned = re.sub(r"['\u2019]s\b", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"['\u2019$_]", "", cleaned)
    return br.normalize_key(cleaned)


def h1_references_old_stem(h1: str, old_stem: str, layer: str) -> bool:
    if not h1.strip():
        return False
    if h1.strip().lower() == old_stem.lower():
        return True
    if normalize_for_h1_check(h1) == normalize_for_h1_check(old_stem):
        return True
    if old_stem.lower() in h1.lower():
        return True
    if layer == "source" and old_stem.startswith("Source - "):
        segments = [seg.strip() for seg in old_stem.split(" - ")[1:] if len(seg.strip()) >= 3]
        if any(seg.lower() in h1.lower() for seg in segments):
            return True
    return False


def replace_h1_in_body(body: str, new_h1: str) -> tuple[str, bool]:
    in_fence_char: str | None = None
    in_fence_len = 0
    lines = body.splitlines(keepends=True)
    for idx, line in enumerate(lines):
        stripped = line.lstrip()
        fence_match = br.FENCE_RE.match(stripped)
        if in_fence_char is None:
            if fence_match:
                tok = fence_match.group(1)
                in_fence_char = tok[0]
                in_fence_len = len(tok)
                continue
            if line.startswith("# "):
                eol = "\n" if line.endswith("\n") else ""
                lines[idx] = f"# {new_h1}{eol}"
                return "".join(lines), True
        else:
            if stripped.startswith(in_fence_char * in_fence_len) and stripped.strip(in_fence_char).strip() == "":
                in_fence_char = None
                in_fence_len = 0
    return body, False


def rewrite_body_wikilinks(
    body: str,
    old_stem: str,
    new_stem: str,
    rel_str: str,
    warnings: list[str],
) -> tuple[str, int]:
    """Rewrite [[Old Stem]], [[Old Stem|Display]], [[Old Stem#Heading]], ![[Old Stem#Sec]] outside code & math."""
    in_fence_char: str | None = None
    in_fence_len = 0
    in_display_math = False
    updates = 0
    out_lines: list[str] = []

    for line_idx, line in enumerate(body.splitlines(keepends=True), start=1):
        unquoted = re.sub(r"^(?:\s*>\s*)+", "", line)
        stripped = unquoted.lstrip()

        fence_match = br.FENCE_RE.match(stripped)
        if in_fence_char is None:
            if not in_display_math and fence_match:
                tok = fence_match.group(1)
                in_fence_char = tok[0]
                in_fence_len = len(tok)
                out_lines.append(line)
                continue
        else:
            if stripped.startswith(in_fence_char * in_fence_len) and stripped.strip(in_fence_char).strip() == "":
                in_fence_char = None
                in_fence_len = 0
            out_lines.append(line)
            continue

        # Walk line character-by-character preserving exact whitespace, quotes, and line endings
        parts: list[str] = []
        n = len(line)
        i = 0
        while i < n:
            if in_display_math:
                found_close = -1
                j = i
                while j < n - 1:
                    if line[j] == "\\":
                        j += 2
                        continue
                    if line[j] == "$" and line[j + 1] == "$":
                        found_close = j
                        break
                    j += 1
                if found_close != -1:
                    parts.append(line[i : found_close + 2])
                    in_display_math = False
                    i = found_close + 2
                else:
                    parts.append(line[i:])
                    break
                continue

            ch = line[i]

            # Inline code span (`...`)
            if ch == "`":
                ticks = 1
                while i + ticks < n and line[i + ticks] == "`":
                    ticks += 1
                close_pos = line.find("`" * ticks, i + ticks)
                if close_pos != -1:
                    parts.append(line[i : close_pos + ticks])
                    i = close_pos + ticks
                else:
                    parts.append(line[i : i + ticks])
                    i += ticks
                continue

            # Backslash escape
            if ch == "\\" and i + 1 < n:
                parts.append(line[i : i + 2])
                i += 2
                continue

            # Display math opening $$
            if ch == "$" and i + 1 < n and line[i + 1] == "$":
                parts.append("$$")
                in_display_math = True
                i += 2
                continue

            # Inline math $...$
            if ch == "$":
                if i + 1 < n and line[i + 1] != " ":
                    j = i + 1
                    close_pos = -1
                    while j < n:
                        if line[j] == "\\" and j + 1 < n:
                            j += 2
                            continue
                        if line[j] == "$":
                            if line[j - 1] != " ":
                                close_pos = j
                            break
                        j += 1
                    if close_pos != -1:
                        parts.append(line[i : close_pos + 1])
                        i = close_pos + 1
                        continue
                parts.append(ch)
                i += 1
                continue

            # Embed ![[...]] or Wikilink [[...]]
            if (ch == "!" and i + 2 < n and line[i + 1 : i + 3] == "[[") or (ch == "[" and i + 1 < n and line[i + 1] == "["):
                is_embed = ch == "!"
                prefix = "![[" if is_embed else "[["
                start = i + len(prefix)
                close_pos = line.find("]]", start)
                if close_pos != -1:
                    inner = line[start:close_pos]
                    if "|" in inner:
                        target_and_anchor, pipe_rest = inner.split("|", 1)
                        pipe_suffix = "|" + pipe_rest
                    else:
                        target_and_anchor, pipe_suffix = inner, ""

                    anchor_match = re.search(r"[#^]", target_and_anchor)
                    if anchor_match:
                        raw_target = target_and_anchor[: anchor_match.start()]
                        anchor_suffix = target_and_anchor[anchor_match.start() :]
                    else:
                        raw_target = target_and_anchor
                        anchor_suffix = ""

                    stripped_target = raw_target.strip()
                    if is_embed and IMAGE_EXT_RE.search(stripped_target):
                        parts.append(line[i : close_pos + 2])
                    elif stripped_target == old_stem:
                        parts.append(f"{prefix}{new_stem}{anchor_suffix}{pipe_suffix}]]")
                        updates += 1
                    else:
                        if stripped_target.lower() == old_stem.lower():
                            warnings.append(
                                f"{rel_str} (body line {line_idx}): skipped case-mismatched wikilink '{prefix}{inner}]]' (exact stem was '{old_stem}')."
                            )
                        parts.append(line[i : close_pos + 2])
                    i = close_pos + 2
                    continue

            parts.append(ch)
            i += 1

        out_lines.append("".join(parts))

    return "".join(out_lines), updates


def update_yaml_edge_list(
    seq: Any,
    old_stem: str,
    new_stem: str,
    field_label: str,
    rel_str: str,
    warnings: list[str],
) -> int:
    if not isinstance(seq, list):
        return 0
    old_link = f"[[{old_stem}]]"
    old_link_lower = old_link.lower()
    updated = 0
    for idx, item in enumerate(seq):
        if isinstance(item, str):
            if item == old_link:
                seq[idx] = DoubleQuotedScalarString(f"[[{new_stem}]]")
                updated += 1
            elif item.lower() == old_link_lower:
                warnings.append(
                    f"{rel_str}: skipped case-mismatched YAML link {item!r} in '{field_label}[{idx}]'."
                )
    return updated


def validate_new_stem(
    new_stem: str,
    old_stem: str,
    note_id: str,
    layer: str,
    source_kind: str | None,
    new_rel_path: Path,
    repo_root: Path,
    registry: dict[str, Any],
    specs: dict[str, Any],
    warnings: list[str],
) -> list[str]:
    errors: list[str] = []

    ctrl_err = nn.validate_single_line("--to", new_stem)
    if ctrl_err:
        return [ctrl_err]

    if not new_stem:
        return ["New stem (--to) cannot be empty."]

    if new_stem == old_stem:
        return [f"New stem '{new_stem}' is identical to the current stem."]

    if any(ord(c) < 0x20 or ord(c) > 0x7E for c in new_stem):
        errors.append("Filename stem must be strictly 7-bit printable ASCII.")

    if "'" in new_stem or "\u2019" in new_stem:
        errors.append("Apostrophes are banned in filenames (Option 2b). Use --h1 for possessive display typography.")

    if not nn.ALLOWED_CHARS_RE.match(new_stem):
        errors.append("Filename contains banned punctuation. Allowed: A-Z, a-z, 0-9, space, hyphen (-), trailing (Qualifier).")

    if new_stem != new_stem.strip() or "  " in new_stem:
        errors.append("No leading, trailing, or consecutive spaces allowed.")

    if new_stem.startswith("-") or new_stem.endswith("-") or "--" in new_stem:
        errors.append("No leading, trailing, or consecutive hyphens allowed.")

    if new_stem.lower() in nn.WINDOWS_RESERVED:
        errors.append(f"'{new_stem}' is a reserved Windows device name.")

    max_len = 100 if layer == "source" else 80
    if len(new_stem) > max_len:
        errors.append(f"Stem length {len(new_stem)} exceeds cap of {max_len} characters.")

    new_rel_str = new_rel_path.as_posix()
    if len(new_rel_str) > 180:
        errors.append(f"Relative path length {len(new_rel_str)} exceeds cap of 180 characters.")

    # Trailing qualifier & polysemy checks
    base_stem = new_stem
    paren_ok = True
    if "(" in new_stem or ")" in new_stem:
        m = re.match(r"^(.+) \(([^()]+)\)$", new_stem)
        if not m or "(" in m.group(1) or ")" in m.group(1):
            errors.append("Parentheses are reserved strictly for a single trailing '(<Qualifier>)' at the end of the stem.")
            paren_ok = False
        else:
            base_stem, qualifier = m.group(1), m.group(2)
            if qualifier not in specs["qualifiers"]:
                errors.append(f"Qualifier '({qualifier})' is not in 99_engine/spec/qualifiers.yml.")
    else:
        if layer == "atom":
            if new_stem.lower() in specs["poly_lower"] or br.normalize_key(new_stem) in specs["poly_norm"]:
                errors.append(
                    f"Bare stem '{new_stem}' is in 99_engine/spec/polysemous_terms.yml; append an approved trailing '(<Qualifier>)'."
                )

    if paren_ok and nn.ALLOWED_CHARS_RE.match(new_stem) and "  " not in new_stem and new_stem == new_stem.strip():
        if layer == "source":
            if not base_stem.startswith("Source - "):
                errors.append("Source filenames must start with 'Source - '.")
            else:
                segments = base_stem.split(" - ")
                if len(segments) < 3 or any(not seg.strip() for seg in segments):
                    errors.append("Source filenames must follow 'Source - <Author/Term> - <Title>' (>= 3 non-empty segments).")
                else:
                    course_match = nn.COURSE_PREFIX_RE.match(base_stem)
                    if source_kind == "course" and course_match:
                        for seg in course_match.group(1).split(" - "):
                            errors.extend(nn.validate_segment_title_case(seg, specs["tokens"], specs["token_patterns"]))
                    else:
                        for seg in segments:
                            errors.extend(nn.validate_segment_title_case(seg, specs["tokens"], specs["token_patterns"]))
        else:
            if " - " in base_stem:
                errors.append("Standalone ' - ' separator is reserved for Layer 2 source filenames.")
            else:
                errors.extend(nn.validate_segment_title_case(base_stem, specs["tokens"], specs["token_patterns"]))

    # Cross-note collisions across 01_atoms/ and 02_sources/ (excluding note_id itself)
    new_lower = new_stem.lower()
    new_norm = br.normalize_key(new_stem)
    for other_id, other in registry["notes"].items():
        if other_id == note_id:
            continue
        if other["stem"].lower() == new_lower:
            errors.append(f"Case-insensitive filename collision with existing note '{other['path']}' ({other_id}).")
        elif other["normalized_key"] == new_norm:
            errors.append(f"Normalized stem '{new_norm}' collides with stem '{other['stem']}' ({other['path']}).")
        else:
            for alias in other.get("aliases", []):
                if br.normalize_key(alias) == new_norm:
                    errors.append(f"Normalized stem '{new_norm}' collides with alias '{alias}' in '{other['path']}'.")
                    break

    # Obsidian shortest-path collision check against 00_inbox/ (Hard Error) & 03_sandbox/ (Warning)
    inbox_dir = repo_root / "00_inbox"
    if inbox_dir.exists():
        for md in sorted(inbox_dir.rglob("*.md"), key=lambda p: p.as_posix().lower()):
            if md.stem.lower() == new_lower or br.normalize_key(md.stem) == new_norm:
                errors.append(
                    f"Shortest-link collision with quarantined draft '{md.relative_to(repo_root).as_posix()}' in 00_inbox/."
                )

    sandbox_dir = repo_root / "03_sandbox"
    if sandbox_dir.exists():
        for md in sorted(sandbox_dir.rglob("*.md"), key=lambda p: p.as_posix().lower()):
            if md.stem.lower() == new_lower:
                warnings.append(
                    f"A personal scratchpad with the same filename exists in '{md.relative_to(repo_root).as_posix()}'."
                )

    # Filesystem overwrite guard (allowing Windows NTFS case-only renames)
    new_abs_path = repo_root / new_rel_path
    if old_stem.lower() != new_lower and new_abs_path.exists():
        errors.append(f"Refusing to overwrite existing file on disk: '{new_rel_str}'.")

    return errors


def find_inbox_id_location(repo_root: Path, note_id: str) -> str | None:
    inbox_dir = repo_root / "00_inbox"
    if not inbox_dir.exists():
        return None
    for md in sorted(inbox_dir.rglob("*.md"), key=lambda p: p.as_posix().lower()):
        meta, _, err = br.parse_markdown_note(md)
        if not err and isinstance(meta, dict) and str(meta.get("id", "")).strip() == note_id:
            return md.relative_to(repo_root).as_posix()
    return None


def rename_note(
    note_id: str,
    new_stem: str,
    repo_root: Path = REPO_ROOT,
    new_h1: str = "",
    add_alias: bool = False,
    dry_run: bool = False,
) -> RenameResult:
    note_id = note_id.strip()
    new_h1_clean = new_h1.strip()
    result = RenameResult(ok=False, dry_run=dry_run, note_id=note_id, new_stem=new_stem)

    if new_h1:
        h1_err = nn.validate_single_line("--h1", new_h1)
        if h1_err:
            result.errors.append(h1_err)
            return result

    if not br.ID_RE.match(note_id):
        result.errors.append(f"Invalid immutable ID format: {note_id!r}.")
        return result

    # Stage 1: Pre-flight specs + live registry
    spec_report = lv.LintReport()
    specs = lv.load_specs(repo_root, spec_report)
    if spec_report.errors:
        result.errors.extend(f"[{f.code}] {f.path}: {f.message}" for f in spec_report.errors)
        return result

    registry, reg_errors = br.collect_registry(repo_root)
    if reg_errors:
        result.errors.append("Vault registry has errors; fix existing vault corruption before renaming.")
        result.errors.extend(reg_errors)
        return result

    if note_id in registry["tombstones"]:
        result.errors.append(f"ID '{note_id}' is permanently retired in 99_engine/spec/tombstones.yml and cannot be renamed.")
        return result

    if note_id not in registry["notes"]:
        inbox_loc = find_inbox_id_location(repo_root, note_id)
        if inbox_loc:
            result.errors.append(
                f"ID '{note_id}' belongs to quarantined draft '{inbox_loc}' in 00_inbox/ (rename drafts directly before promoting)."
            )
        else:
            result.errors.append(f"No live note found with ID '{note_id}' in 01_atoms/ or 02_sources/.")
        return result

    target_entry = registry["notes"][note_id]
    old_stem = target_entry["stem"]
    layer = target_entry["layer"]
    note_type = target_entry["type"]
    source_kind = target_entry.get("source_kind")
    old_rel_path = Path(target_entry["path"])
    new_rel_path = old_rel_path.with_name(f"{new_stem}.md")
    old_abs_path = repo_root / old_rel_path
    new_abs_path = repo_root / new_rel_path

    result.layer = layer
    result.note_type = note_type
    result.old_stem = old_stem
    result.old_path = old_rel_path.as_posix()
    result.new_path = new_rel_path.as_posix()

    stem_errors = validate_new_stem(
        new_stem=new_stem,
        old_stem=old_stem,
        note_id=note_id,
        layer=layer,
        source_kind=source_kind,
        new_rel_path=new_rel_path,
        repo_root=repo_root,
        registry=registry,
        specs=specs,
        warnings=result.warnings,
    )
    if stem_errors:
        result.errors.extend(stem_errors)
        return result

    # Stage 2: Build complete in-memory rewrite plan across 01_atoms/, 02_sources/, 00_inbox/, 03_sandbox/
    scan_dirs = [
        (True, repo_root / "01_atoms"),
        (True, repo_root / "02_sources"),
        (False, repo_root / "00_inbox"),
        (False, repo_root / "03_sandbox"),
    ]
    all_md_files: list[tuple[bool, Path]] = []
    for is_prod, base in scan_dirs:
        if not base.exists():
            continue
        for md in sorted(base.rglob("*.md"), key=lambda p: p.as_posix().lower()):
            all_md_files.append((is_prod, md))

    ry = make_ruamel_yaml()
    planned_writes: dict[Path, str] = {}
    snapshots: dict[Path, bytes] = {}
    change_summaries: list[FileChangeSummary] = []

    for is_prod, md_path in all_md_files:
        rel_str = md_path.relative_to(repo_root).as_posix()
        is_target = md_path.resolve() == old_abs_path.resolve()

        try:
            raw_bytes = md_path.read_bytes()
        except OSError as exc:
            if is_prod:
                result.errors.append(f"{rel_str}: unable to read file ({exc}).")
                return result
            result.warnings.append(f"{rel_str}: skipped unreadable scratchpad ({exc}).")
            continue

        if is_prod and raw_bytes.startswith(b"\xef\xbb\xbf"):
            result.errors.append(f"{rel_str}: UTF-8 BOM detected; clean encoding before renaming.")
            return result

        try:
            text = raw_bytes.decode("utf-8").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError as exc:
            if is_prod:
                result.errors.append(f"{rel_str}: invalid UTF-8 ({exc}).")
                return result
            result.warnings.append(f"{rel_str}: skipped non-UTF-8 scratchpad.")
            continue

        fm_match = FM_SPLIT_RE.match(text)
        meta: Any = None
        after_delim = ""
        body = text
        has_valid_fm = False

        if fm_match:
            fm_text = fm_match.group(1)
            after_delim = fm_match.group(2)
            body = text[fm_match.end() :]
            try:
                loaded = ry.load(fm_text)
                if isinstance(loaded, dict):
                    meta = loaded
                    has_valid_fm = True
                elif is_prod:
                    result.errors.append(f"{rel_str}: YAML frontmatter must be a mapping.")
                    return result
            except (DuplicateKeyError, RuamelYAMLError) as exc:
                if is_prod:
                    result.errors.append(f"{rel_str}: invalid/duplicate-key YAML frontmatter ({exc}).")
                    return result
                result.warnings.append(f"{rel_str}: malformed YAML in draft/scratchpad; updating Markdown body only.")
        elif is_prod:
            result.errors.append(f"{rel_str}: missing YAML frontmatter block.")
            return result

        yaml_links_updated = 0
        aliases_updated = False

        if has_valid_fm and meta is not None:
            for field_name in TOP_LEVEL_EDGE_FIELDS:
                if field_name in meta:
                    yaml_links_updated += update_yaml_edge_list(
                        meta[field_name], old_stem, new_stem, field_name, rel_str, result.warnings
                    )

            proofs = meta.get("proofs")
            if isinstance(proofs, list):
                for p_idx, p_entry in enumerate(proofs):
                    if isinstance(p_entry, dict):
                        for p_field in PROOF_EDGE_FIELDS:
                            if p_field in p_entry:
                                yaml_links_updated += update_yaml_edge_list(
                                    p_entry[p_field],
                                    old_stem,
                                    new_stem,
                                    f"proofs[{p_idx}].{p_field}",
                                    rel_str,
                                    result.warnings,
                                )

            if is_target:
                aliases_val = meta.get("aliases")
                if not isinstance(aliases_val, list):
                    aliases_seq = CommentedSeq()
                    aliases_seq.fa.set_flow_style()
                    meta["aliases"] = aliases_seq
                else:
                    aliases_seq = aliases_val

                # 1. Strip any existing alias that now normalizes identically to new_stem
                new_norm = br.normalize_key(new_stem)
                to_remove_indices: list[int] = []
                for idx, a in enumerate(aliases_seq):
                    if isinstance(a, str) and br.normalize_key(a) == new_norm:
                        to_remove_indices.append(idx)
                        result.removed_redundant_aliases.append(a)
                for idx in reversed(to_remove_indices):
                    del aliases_seq[idx]
                    aliases_updated = True

                # 2. Optional --add-alias with polysemy & redundancy shields
                if add_alias:
                    old_norm = br.normalize_key(old_stem)
                    existing_lower = {a.strip().lower() for a in aliases_seq if isinstance(a, str)}
                    if old_norm == new_norm:
                        result.alias_skipped_reason = "redundant (normalizes identically to new stem)"
                    elif layer == "atom" and (old_stem.lower() in specs["poly_lower"] or old_norm in specs["poly_norm"]):
                        result.alias_skipped_reason = "banned by 99_engine/spec/polysemous_terms.yml"
                        result.warnings.append(
                            f"Skipped --add-alias for '{old_stem}': banned bare term in 99_engine/spec/polysemous_terms.yml."
                        )
                    elif old_stem.lower() in existing_lower:
                        result.alias_skipped_reason = "already present in aliases"
                    else:
                        aliases_seq.append(DoubleQuotedScalarString(old_stem))
                        if hasattr(aliases_seq, "fa"):
                            aliases_seq.fa.set_block_style()
                        aliases_updated = True
                        result.alias_added = True

                if aliases_updated and len(aliases_seq) == 0 and hasattr(aliases_seq, "fa"):
                    aliases_seq.fa.set_flow_style()

        new_body, body_links_updated = rewrite_body_wikilinks(body, old_stem, new_stem, rel_str, result.warnings)

        h1_updated = False
        if is_target:
            extracted_h1 = br.extract_h1(new_body, "")
            if new_h1_clean:
                updated_body, replaced = replace_h1_in_body(new_body, new_h1_clean)
                if replaced:
                    new_body = updated_body
                    h1_updated = True
                    result.h1_updated = True
                    result.current_h1 = new_h1_clean
                else:
                    result.current_h1 = extracted_h1
                    result.warnings.append(f"{rel_str}: --h1 was provided, but no '# ' H1 heading line was found in body.")
            else:
                result.current_h1 = extracted_h1
                if h1_references_old_stem(extracted_h1, old_stem, layer):
                    result.h1_needs_review = True
                    result.h1_review_message = (
                        f"# H1 is still '{extracted_h1}' (preserved by default to protect rich typography; "
                        f"review or re-run/edit if you want to update it)."
                    )

        yaml_changed = yaml_links_updated > 0 or aliases_updated
        body_changed = body_links_updated > 0 or h1_updated

        if yaml_changed or body_changed:
            if yaml_changed and has_valid_fm and fm_match is not None:
                buf = io.StringIO()
                ry.dump(meta, buf)
                dumped_fm = buf.getvalue().rstrip("\n")
                new_text = f"---\n{dumped_fm}\n---{after_delim}{new_body}"
            elif fm_match is not None:
                new_text = f"{fm_match.group(0)}{new_body}"
            else:
                new_text = new_body

            dest_path = new_abs_path if is_target else md_path
            planned_writes[dest_path] = new_text
            snapshots[md_path] = raw_bytes
            change_summaries.append(
                FileChangeSummary(
                    path=new_rel_path.as_posix() if is_target else rel_str,
                    yaml_links_updated=yaml_links_updated,
                    body_links_updated=body_links_updated,
                    aliases_updated=aliases_updated,
                    h1_updated=h1_updated,
                )
            )
            result.total_yaml_links_updated += yaml_links_updated
            result.total_body_links_updated += body_links_updated
        elif is_target:
            snapshots[old_abs_path] = raw_bytes

    result.files_modified = change_summaries

    # Stage 3: Dry-run exit (zero disk writes)
    if dry_run:
        result.ok = True
        return result

    # Stage 4: Atomic execution with full rollback on any OS failure
    case_only = old_stem.lower() == new_stem.lower()
    tmp_path = old_abs_path.with_name(f".__mg_rename_{note_id}__.md")
    renamed_to_tmp = False
    renamed_to_new = False
    written_files: list[Path] = []

    try:
        if case_only:
            old_abs_path.rename(tmp_path)
            renamed_to_tmp = True
            tmp_path.rename(new_abs_path)
            renamed_to_tmp = False
            renamed_to_new = True
        else:
            old_abs_path.rename(new_abs_path)
            renamed_to_new = True

        for dest_path, content in planned_writes.items():
            with dest_path.open("w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
            written_files.append(dest_path)

    except Exception as exc:
        # Roll back all modified files and revert filename
        for p in written_files:
            if p == new_abs_path:
                continue
            if p in snapshots:
                try:
                    p.write_bytes(snapshots[p])
                except OSError:
                    pass
        try:
            if renamed_to_new and new_abs_path.exists():
                if case_only:
                    new_abs_path.rename(tmp_path)
                    tmp_path.rename(old_abs_path)
                else:
                    new_abs_path.rename(old_abs_path)
            elif renamed_to_tmp and tmp_path.exists():
                tmp_path.rename(old_abs_path)
            if old_abs_path in snapshots:
                old_abs_path.write_bytes(snapshots[old_abs_path])
        except OSError as rb_exc:
            result.errors.append(f"Rollback error: {rb_exc}")

        result.errors.append(f"Atomic rename failed and was rolled back: {exc}")
        return result

    result.ok = True
    return result


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Safely rename a Math Garden note by immutable ID across YAML edges and Markdown bodies."
    )
    p.add_argument("--id", required=True, dest="note_id", help="Immutable note ID (e.g., res-2n7x9c4b).")
    p.add_argument("--to", required=True, dest="new_stem", help="New canonical 7-bit ASCII filename stem (without .md).")
    p.add_argument("--h1", default="", help="Optional new rich Markdown # H1 display title for the renamed note.")
    p.add_argument("--add-alias", action="store_true", help="Add old stem to target note's YAML aliases (subject to polysemy shield).")
    p.add_argument("--dry-run", action="store_true", help="Preview exact rename plan without modifying any files.")
    p.add_argument("--json", action="store_true", help="Print machine-readable JSON result.")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except OSError:
                pass

    args = build_parser().parse_args(argv)
    res = rename_note(
        note_id=args.note_id,
        new_stem=args.new_stem,
        repo_root=REPO_ROOT,
        new_h1=args.h1,
        add_alias=args.add_alias,
        dry_run=args.dry_run,
    )

    if args.json:
        print(json.dumps(res.to_dict(), indent=2, ensure_ascii=False))
    else:
        for err in res.errors:
            print(f"ERROR: {err}", file=sys.stderr)
        for warn in res.warnings:
            print(f"WARNING: {warn}")

        if not res.ok:
            print("FAILED: no files were modified.", file=sys.stderr)
            return 1

        verb = "DRY RUN (no files modified)" if res.dry_run else "RENAMED"
        print(f"{verb}: [{res.note_id}] {res.old_path} -> {res.new_path}")
        print(
            f"  Links updated: {res.total_yaml_links_updated} YAML edge(s), "
            f"{res.total_body_links_updated} Markdown body link(s) across {len(res.files_modified)} file(s)."
        )
        for fc in res.files_modified:
            details: list[str] = []
            if fc.yaml_links_updated:
                details.append(f"{fc.yaml_links_updated} YAML")
            if fc.body_links_updated:
                details.append(f"{fc.body_links_updated} body")
            if fc.aliases_updated:
                details.append("aliases")
            if fc.h1_updated:
                details.append("H1")
            print(f"    - {fc.path} ({', '.join(details)})")

        if res.alias_added:
            print(f"  Alias added: '{res.old_stem}'")
        elif res.alias_skipped_reason:
            print(f"  Alias skipped: {res.alias_skipped_reason}")
        if res.removed_redundant_aliases:
            print(f"  Removed now-redundant alias(es): {res.removed_redundant_aliases}")

        if res.h1_updated:
            print(f"  H1 updated: '# {res.current_h1}'")
        elif res.h1_needs_review and res.h1_review_message:
            print(f"  H1 REVIEW FLAG: {res.h1_review_message}")

        if not res.dry_run:
            print("  Reminder: 99_engine/registry.json and ID_REGISTRY.md were intentionally left untouched (Decision 3B).")
            print("  Next check: python 99_engine/scripts/lint_vault.py --strict")

    return 0 if res.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())