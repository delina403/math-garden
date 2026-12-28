"""Initialize local Obsidian settings from the canonical Math Garden profile.

Copies or merges 99_engine/obsidian-profile/app.json into .obsidian/app.json
so Strategy A bare shortest [[Wikilinks]] are enforced without tracking
personal Obsidian UI preferences in Git.
"""

from pathlib import Path
import json


def main() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    canonical_path = repo_root / "99_engine" / "obsidian-profile" / "app.json"
    local_path = repo_root / ".obsidian" / "app.json"

    if not canonical_path.exists():
        raise FileNotFoundError(f"Canonical profile not found: {canonical_path}")

    canonical_settings = json.loads(canonical_path.read_text(encoding="utf-8"))

    if local_path.exists():
        local_settings = json.loads(local_path.read_text(encoding="utf-8"))
        action = "Merged canonical link settings into existing"
    else:
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_settings = {}
        action = "Created"

    local_settings.update(canonical_settings)

    local_path.write_text(
        json.dumps(local_settings, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"{action} {local_path.relative_to(repo_root)}:")
    for key, value in canonical_settings.items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
