#!/usr/bin/env python3
"""Create a new Math Garden note with a secure Crockford Base32 ID and Phase 2 guardrails."""

from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC_DIR = REPO_ROOT / "99_engine" / "spec"
TEMPLATES_DIR = REPO_ROOT / "90_templates"
SCAN_DIRS = [REPO_ROOT / "00_inbox", REPO_ROOT / "01_atoms", REPO_ROOT / "02_sources"]

CROCKFORD_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
ID_RE = re.compile(r"^(fnd|res|cas|mth|sss)-[0-9a-hjkmnpqrstvwxyz]{8}$")

TYPE_PREFIX = {
    "axiom": "fnd",
    "definition": "fnd",
    "result": "res",
    "example": "cas",
    "counterexample": "cas",
    "method": "mth",
    "source": "sss",
}

ATOM_SUBFOLDER = {
    "axiom": "axioms",
    "definition": "definitions",
    "result": "results",
    "example": "examples",
    "counterexample": "counterexamples",
    "method": "methods",
}

SOURCE_SUBFOLDER = {
    "book": "books",
    "course": "courses",
    "paper": "papers",
    "notes": "notes",
}

VALID_ROLES = ("theorem", "lemma", "proposition", "corollary", "conjecture")
VALID_KINDS = ("proof-technique", "algorithm")
VALID_SOURCE_KINDS = ("book", "course", "paper", "notes")

STOPLIST = {
    "a", "an", "the", "and", "but", "for", "nor", "or", "so", "yet",
    "as", "at", "by", "from", "in", "into", "of", "on", "onto", "over",
    "per", "to", "up", "via", "with",
}

WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *{f"com{i}" for i in range(1, 10)},
    *{f"lpt{i}" for i in range(1, 10)},
}

COURSE_PREFIX_RE = re.compile(r"^Source - [A-Za-z]+ [0-9]{4} - [A-Z]{2,6} [0-9A-Z]+ (.+)$")
ALLOWED_CHARS_RE = re.compile(r"^[A-Za-z0-9 ()-]+$")


def normalize_key(text: str) -> str:
    return re.sub(r"[\s-]+", "", text).lower()


def load_yaml_file(path: Path) -> Any:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def collect_list_strings(obj: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(obj, list):
        for item in obj:
            if isinstance(item, str):
                found.add(item)
            else:
                found.update(collect_list_strings(item))
    elif isinstance(obj, dict):
        for val in obj.values():
            found.update(collect_list_strings(val))
    return found


def load_specs() -> dict[str, Any]:
    domains_raw = load_yaml_file(SPEC_DIR / "domains.yml")
    domains: set[str] = set()
    if isinstance(domains_raw, dict) and isinstance(domains_raw.get("domains"), list):
        for entry in domains_raw["domains"]:
            if isinstance(entry, dict) and "slug" in entry:
                domains.add(str(entry["slug"]))
            elif isinstance(entry, str):
                domains.add(entry)

    qualifiers = collect_list_strings(load_yaml_file(SPEC_DIR / "qualifiers.yml"))
    polysemous = {s.lower() for s in collect_list_strings(load_yaml_file(SPEC_DIR / "polysemous_terms.yml"))}

    tokens_raw = load_yaml_file(SPEC_DIR / "tokens.yml")
    tokens: set[str] = set()
    token_patterns: list[re.Pattern[str]] = []
    if isinstance(tokens_raw, dict):
        for item in tokens_raw.get("allowed_tokens") or []:
            if isinstance(item, str):
                tokens.add(item)
        for pat in tokens_raw.get("allowed_patterns") or []:
            if isinstance(pat, str):
                token_patterns.append(re.compile(pat))

    tombstones_raw = load_yaml_file(SPEC_DIR / "tombstones.yml")
    retired_ids: set[str] = set()
    if isinstance(tombstones_raw, dict):
        raw_retired = tombstones_raw.get("retired_ids")
        if isinstance(raw_retired, dict):
            retired_ids = {str(k) for k in raw_retired.keys()}
        elif isinstance(raw_retired, list):
            retired_ids = {str(item) for item in raw_retired}

    return {
        "domains": domains,
        "qualifiers": qualifiers,
        "polysemous": polysemous,
        "tokens": tokens,
        "token_patterns": token_patterns,
        "retired_ids": retired_ids,
    }


def extract_frontmatter(md_path: Path) -> dict[str, Any]:
    try:
        text = md_path.read_text(encoding="utf-8").lstrip("\ufeff").replace("\r\n", "\n")
    except OSError:
        return {}
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end == -1:
        return {}
    try:
        meta = yaml.safe_load(text[4:end])
    except yaml.YAMLError:
        return {}
    return meta if isinstance(meta, dict) else {}


def scan_existing_vault() -> tuple[set[str], dict[str, Path], dict[str, Path], dict[str, Path]]:
    used_ids: set[str] = set()
    stems_lower: dict[str, Path] = {}
    norm_stems: dict[str, Path] = {}
    norm_aliases: dict[str, Path] = {}

    for base in SCAN_DIRS:
        if not base.exists():
            continue
        for md_path in base.rglob("*.md"):
            stems_lower[md_path.stem.lower()] = md_path
            norm_stems[normalize_key(md_path.stem)] = md_path
            meta = extract_frontmatter(md_path)
            note_id = meta.get("id")
            if isinstance(note_id, str) and note_id.strip():
                used_ids.add(note_id.strip())
            aliases = meta.get("aliases")
            if isinstance(aliases, list):
                for alias in aliases:
                    if isinstance(alias, str) and alias.strip():
                        norm_aliases[normalize_key(alias)] = md_path

    return used_ids, stems_lower, norm_stems, norm_aliases


def mint_id(note_type: str, blocked_ids: set[str]) -> str:
    prefix = TYPE_PREFIX[note_type]
    for _ in range(1000):
        suffix = "".join(secrets.choice(CROCKFORD_ALPHABET) for _ in range(8))
        candidate = f"{prefix}-{suffix}"
        if candidate not in blocked_ids and ID_RE.match(candidate):
            return candidate
    raise RuntimeError("Failed to generate a unique Crockford Base32 ID.")


def check_word_title_case(
    word: str,
    must_cap: bool,
    exempt_tokens: set[str],
    exempt_patterns: list[re.Pattern[str]],
) -> str | None:
    if not word:
        return "empty token"
    if word == "-":
        return "standalone hyphen is not allowed"
    if word in exempt_tokens or word.isdigit():
        return None
    if any(pat.match(word) for pat in exempt_patterns):
        return None

    if "-" in word:
        parts = word.split("-")
        if any(not p for p in parts):
            return f"malformed hyphenation in '{word}'"
        for idx, part in enumerate(parts):
            part_must_cap = must_cap or idx > 0
            err = check_word_title_case(part, part_must_cap, exempt_tokens, exempt_patterns)
            if err:
                return f"hyphenated component '{part}' in '{word}' ({err})"
        return None

    if not word.isalpha():
        return f"unexpected alphanumeric token '{word}' (add to 99_engine/spec/tokens.yml if intentional)"

    lower = word.lower()
    if must_cap or lower not in STOPLIST:
        expected = lower[0].upper() + lower[1:]
    else:
        expected = lower

    if word != expected:
        return f"expected '{expected}', got '{word}'"
    return None


def validate_segment_title_case(
    segment: str,
    exempt_tokens: set[str],
    exempt_patterns: list[re.Pattern[str]],
) -> list[str]:
    errors: list[str] = []
    words = segment.split(" ")
    for idx, word in enumerate(words):
        must_cap = idx == 0 or idx == len(words) - 1
        err = check_word_title_case(word, must_cap, exempt_tokens, exempt_patterns)
        if err:
            errors.append(f"Title Case violation on '{word}': {err}")
    return errors


def validate_stem(
    stem: str,
    note_type: str,
    source_kind: str | None,
    rel_path: Path,
    specs: dict[str, Any],
    existing_stems: dict[str, Path],
    existing_norm_stems: dict[str, Path],
    existing_norm_aliases: dict[str, Path],
) -> list[str]:
    errors: list[str] = []

    if not stem:
        return ["Title cannot be empty."]

    if any(ord(c) < 0x20 or ord(c) > 0x7E for c in stem):
        errors.append("Filename stem must be strictly 7-bit printable ASCII.")

    if "'" in stem or "\u2019" in stem:
        errors.append("Apostrophes are banned in filenames (Option 2b). Use --h1 for possessive display typography.")

    if not ALLOWED_CHARS_RE.match(stem):
        errors.append("Filename contains banned punctuation. Allowed: A-Z, a-z, 0-9, space, hyphen (-), trailing (Qualifier).")

    if stem != stem.strip() or "  " in stem:
        errors.append("No leading, trailing, or consecutive spaces allowed.")

    if stem.startswith("-") or stem.endswith("-") or "--" in stem:
        errors.append("No leading, trailing, or consecutive hyphens allowed.")

    if stem.lower() in WINDOWS_RESERVED:
        errors.append(f"'{stem}' is a reserved Windows device name.")

    max_len = 100 if note_type == "source" else 80
    if len(stem) > max_len:
        errors.append(f"Stem length {len(stem)} exceeds cap of {max_len} characters.")

    rel_str = rel_path.as_posix()
    if len(rel_str) > 180:
        errors.append(f"Relative path length {len(rel_str)} exceeds cap of 180 characters.")

    if stem.lower() in existing_stems:
        conflict = existing_stems[stem.lower()].relative_to(REPO_ROOT).as_posix()
        errors.append(f"Case-insensitive filename collision with existing note: {conflict}")
    else:
        nk = normalize_key(stem)
        if nk in existing_norm_stems:
            conflict = existing_norm_stems[nk].relative_to(REPO_ROOT).as_posix()
            errors.append(f"Normalized stem collision with existing note: {conflict}")
        elif nk in existing_norm_aliases:
            conflict = existing_norm_aliases[nk].relative_to(REPO_ROOT).as_posix()
            errors.append(f"Normalized stem collides with an existing alias in: {conflict}")

    # Trailing qualifier check
    base_stem = stem
    if "(" in stem or ")" in stem:
        m = re.match(r"^(.+) \(([^()]+)\)$", stem)
        if not m or "(" in m.group(1) or ")" in m.group(1):
            errors.append("Parentheses are reserved strictly for a single trailing '(<Qualifier>)' at the end of the stem.")
        else:
            base_stem, qualifier = m.group(1), m.group(2)
            if qualifier not in specs["qualifiers"]:
                errors.append(f"Qualifier '({qualifier})' is not in 99_engine/spec/qualifiers.yml.")
    else:
        if stem.lower() in specs["polysemous"]:
            errors.append(
                f"Bare stem '{stem}' is in 99_engine/spec/polysemous_terms.yml; append an approved trailing '(<Qualifier>)'."
            )

    if errors:
        return errors

    # Source prefix & Title Case validation
    if note_type == "source":
        if not base_stem.startswith("Source - "):
            errors.append("Source filenames must start with 'Source - '.")
            return errors
        segments = base_stem.split(" - ")
        if len(segments) < 3 or any(not seg.strip() for seg in segments):
            errors.append("Source filenames must follow 'Source - <Author/Term> - <Title>' (at least 3 non-empty segments).")
            return errors
        course_match = COURSE_PREFIX_RE.match(base_stem)
        if source_kind == "course" and course_match:
            for seg in course_match.group(1).split(" - "):
                errors.extend(validate_segment_title_case(seg, specs["tokens"], specs["token_patterns"]))
        else:
            for seg in segments:
                errors.extend(validate_segment_title_case(seg, specs["tokens"], specs["token_patterns"]))
    else:
        if " - " in base_stem:
            errors.append("Standalone ' - ' separator is reserved for Layer 2 source filenames.")
            return errors
        errors.extend(validate_segment_title_case(base_stem, specs["tokens"], specs["token_patterns"]))

    return errors


def select_template(note_type: str, role: str | None, kind: str | None) -> Path:
    if note_type == "result":
        return TEMPLATES_DIR / ("tpl-conjecture.md" if role == "conjecture" else "tpl-result.md")
    if note_type == "method":
        return TEMPLATES_DIR / ("tpl-method-algorithm.md" if kind == "algorithm" else "tpl-method-technique.md")
    return TEMPLATES_DIR / f"tpl-{note_type}.md"


def target_relative_path(note_type: str, source_kind: str | None, stem: str, inbox: bool) -> Path:
    filename = f"{stem}.md"
    if inbox:
        return Path("00_inbox") / filename
    if note_type == "source":
        assert source_kind is not None
        return Path("02_sources") / SOURCE_SUBFOLDER[source_kind] / filename
    return Path("01_atoms") / ATOM_SUBFOLDER[note_type] / filename


def render_template(
    template_path: Path,
    note_id: str,
    h1_title: str,
    note_type: str,
    role: str | None,
    source_kind: str | None,
    domains: list[str],
    aliases: list[str],
    author: str,
    edition: str,
) -> str:
    text = template_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    text = text.replace("{{id}}", note_id).replace("{{title}}", h1_title)

    if note_type == "result" and role and role != "conjecture":
        text = text.replace("role: theorem\n", f"role: {role}\n", 1)

    if note_type == "source" and source_kind:
        text = text.replace("source_kind: book\n", f"source_kind: {source_kind}\n", 1)
        if author:
            text = text.replace('author: ""\n', f"author: {json.dumps(author, ensure_ascii=False)}\n", 1)
        if edition:
            text = text.replace('edition: ""\n', f"edition: {json.dumps(edition, ensure_ascii=False)}\n", 1)

    if domains:
        domain_str = ", ".join(domains)
        text = text.replace("domains: []\n", f"domains: [{domain_str}]\n", 1)

    if aliases:
        alias_lines = "\n".join(f"  - {json.dumps(a, ensure_ascii=False)}" for a in aliases)
        text = text.replace("aliases: []\n", f"aliases:\n{alias_lines}\n", 1)

    if not text.endswith("\n"):
        text += "\n"
    return text


def parse_domains(raw_domains: list[str] | None, allowed_domains: set[str]) -> list[str]:
    if not raw_domains:
        return []
    parsed: list[str] = []
    for chunk in raw_domains:
        for slug in chunk.split(","):
            s = slug.strip()
            if s and s not in parsed:
                parsed.append(s)
    bad = [d for d in parsed if d not in allowed_domains]
    if bad:
        raise ValueError(f"Unknown domain slug(s): {', '.join(bad)}. Check 99_engine/spec/domains.yml.")
    return parsed


def validate_single_line(label: str, value: str) -> str | None:
    if any(ord(c) < 0x20 for c in value):
        return f"{label} cannot contain newlines or control characters."
    return None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Create a new Math Garden note with a secure Crockford Base32 ID and Phase 2 checks."
    )
    p.add_argument("--type", required=True, choices=list(TYPE_PREFIX.keys()), help="YAML note type.")
    p.add_argument("--title", required=True, help="Canonical 7-bit ASCII filename stem (without .md).")
    p.add_argument("--h1", default="", help="Optional rich Markdown H1 title (defaults to --title).")
    p.add_argument("--role", choices=VALID_ROLES, help="For --type result only (default: theorem).")
    p.add_argument("--kind", choices=VALID_KINDS, help="For --type method only (default: proof-technique).")
    p.add_argument("--source-kind", choices=VALID_SOURCE_KINDS, help="For --type source only (default: book).")
    p.add_argument("--domains", nargs="+", help="One or more domain slugs from domains.yml (space or comma separated).")
    p.add_argument("--alias", action="append", default=[], help="Optional display alias (repeatable).")
    p.add_argument("--author", default="", help="For --type source only.")
    p.add_argument("--edition", default="", help="For --type source only (edition, term, or year).")
    p.add_argument("--inbox", action="store_true", help="Create the draft inside 00_inbox/ instead of 01_atoms/ or 02_sources/.")
    p.add_argument("--dry-run", action="store_true", help="Validate and preview without writing any file.")
    p.add_argument("--json", action="store_true", help="Print machine-readable JSON output for agents/scripts.")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except OSError:
                pass

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.role and args.type != "result":
        parser.error("--role is only valid when --type is 'result'.")
    if args.kind and args.type != "method":
        parser.error("--kind is only valid when --type is 'method'.")
    if (args.source_kind or args.author or args.edition) and args.type != "source":
        parser.error("--source-kind, --author, and --edition are only valid when --type is 'source'.")

    for label, val in (("--title", args.title), ("--h1", args.h1), ("--author", args.author), ("--edition", args.edition)):
        err = validate_single_line(label, val)
        if err:
            print(f"ERROR: {err}", file=sys.stderr)
            return 1

    role = args.role or ("theorem" if args.type == "result" else None)
    kind = args.kind or ("proof-technique" if args.type == "method" else None)
    source_kind = args.source_kind or ("book" if args.type == "source" else None)

    specs = load_specs()
    try:
        domains = parse_domains(args.domains, specs["domains"])
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    used_ids, existing_stems, existing_norm_stems, existing_norm_aliases = scan_existing_vault()
    rel_path = target_relative_path(args.type, source_kind, args.title, args.inbox)
    errors = validate_stem(
        args.title,
        args.type,
        source_kind,
        rel_path,
        specs,
        existing_stems,
        existing_norm_stems,
        existing_norm_aliases,
    )
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1

    stem_norm = normalize_key(args.title)
    clean_aliases: list[str] = []
    seen_alias_norms: set[str] = set()
    for raw_alias in args.alias:
        err = validate_single_line("--alias", raw_alias)
        if err:
            print(f"ERROR: {err}", file=sys.stderr)
            return 1
        alias = raw_alias.strip()
        if not alias:
            print("ERROR: Empty --alias is not allowed.", file=sys.stderr)
            return 1
        if alias.lower() in specs["polysemous"]:
            print(
                f"ERROR: Alias '{alias}' is banned as a standalone entry in 99_engine/spec/polysemous_terms.yml.",
                file=sys.stderr,
            )
            return 1
        ak = normalize_key(alias)
        if ak == stem_norm:
            print(f"ERROR: Alias '{alias}' is redundant with the canonical stem '{args.title}'.", file=sys.stderr)
            return 1
        if ak in seen_alias_norms:
            continue
        if ak in existing_norm_stems:
            conflict = existing_norm_stems[ak].relative_to(REPO_ROOT).as_posix()
            print(f"ERROR: Alias '{alias}' collides with existing stem in: {conflict}", file=sys.stderr)
            return 1
        if ak in existing_norm_aliases:
            conflict = existing_norm_aliases[ak].relative_to(REPO_ROOT).as_posix()
            print(f"ERROR: Alias '{alias}' collides with existing alias in: {conflict}", file=sys.stderr)
            return 1
        seen_alias_norms.add(ak)
        clean_aliases.append(alias)

    template_path = select_template(args.type, role, kind)
    if not template_path.exists():
        print(f"ERROR: Missing template file: {template_path}", file=sys.stderr)
        return 1

    out_path = REPO_ROOT / rel_path
    if not args.dry_run and out_path.exists():
        print(f"ERROR: Refusing to overwrite existing file: {rel_path.as_posix()}", file=sys.stderr)
        return 1

    note_id = mint_id(args.type, used_ids | specs["retired_ids"])
    h1_title = args.h1.strip() if args.h1.strip() else args.title
    content = render_template(
        template_path=template_path,
        note_id=note_id,
        h1_title=h1_title,
        note_type=args.type,
        role=role,
        source_kind=source_kind,
        domains=domains,
        aliases=clean_aliases,
        author=args.author.strip(),
        edition=args.edition.strip(),
    )

    if not args.dry_run:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)

    payload = {
        "id": note_id,
        "type": args.type,
        "stem": args.title,
        "path": rel_path.as_posix(),
        "template": template_path.name,
        "dry_run": args.dry_run,
    }

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        status = "DRY RUN (no file written)" if args.dry_run else "CREATED"
        print(f"{status}: {rel_path.as_posix()}  [{note_id}]  (template: {template_path.name})")
        if args.dry_run:
            print("-" * 50)
            print(content, end="")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
