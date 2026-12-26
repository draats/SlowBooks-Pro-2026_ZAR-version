"""Create a dated ZIP archive of a SlowBooks company database and its latest
backup for off-site upload (e.g. Google Drive).

Outputs the full path to the created ZIP file on the last line of stdout.
"""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import zipfile


def _detect_company_slug(sb_data: Path, companies_dir: Path) -> str:
    """Resolve the active/first company slug from companies.json or companies/*.db."""
    companies_json = sb_data / "companies.json"
    if companies_json.exists():
        try:
            data = json.loads(companies_json.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        active = data.get("active") if isinstance(data, dict) else None
        if isinstance(active, str) and active.strip():
            return active.strip()
        items = data.get("companies") if isinstance(data, dict) else None
        if isinstance(items, list):
            for entry in items:
                if not isinstance(entry, dict):
                    continue
                for key in ("slug", "id"):
                    val = entry.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip()
                filename = entry.get("file") or entry.get("db")
                if isinstance(filename, str) and filename.strip():
                    return Path(filename.strip()).stem
    if companies_dir.exists():
        dbs = sorted(p for p in companies_dir.glob("*.db") if p.is_file())
        if dbs:
            return dbs[0].stem
    raise SystemExit(
        "Could not detect a SlowBooks company database. "
        "Pass --company <slug> or set SLOWBOOKS_COMPANY_SLUG."
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Archive a SlowBooks company database and latest backup to a ZIP file."
    )
    parser.add_argument(
        "--company",
        default=os.environ.get("SLOWBOOKS_COMPANY_SLUG", "").strip(),
        help="Company database slug (without .db). Auto-detected when omitted.",
    )
    args = parser.parse_args()

    local_app_data = Path(
        os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
    )
    sb_data = local_app_data / "SlowBooksPro" / "data"
    companies_dir = sb_data / "companies"
    backups_dir = sb_data / "backups"

    if not sb_data.exists():
        raise SystemExit(f"SlowBooks data directory not found: {sb_data}")

    slug = args.company or _detect_company_slug(sb_data, companies_dir)
    if Path(slug).name != slug or "/" in slug or "\\" in slug:
        raise SystemExit(f"Invalid company slug: {slug!r}")

    out_dir = Path(tempfile.gettempdir()) / "slowbooks_gdrive_backup"
    out_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    zip_path = out_dir / f"SlowBooks_{slug}_{stamp}.zip"

    files_added = []
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. Include company database files + keyring + companies.json
        for name in (
            f"{slug}.db",
            f"{slug}.db-wal",
            f"{slug}.db-shm",
            f"{slug}.db.keyring",
        ):
            src = companies_dir / name
            if src.exists():
                zf.write(src, arcname=f"companies/{name}")
                files_added.append(f"companies/{name}")

        companies_json = sb_data / "companies.json"
        if companies_json.exists():
            zf.write(companies_json, arcname="companies.json")
            files_added.append("companies.json")

        # 2. Include the most recent SlowBooks backup file if present
        if backups_dir.exists():
            db_backups = sorted(
                (
                    p
                    for p in backups_dir.iterdir()
                    if p.is_file() and p.name.startswith(f"{slug}_")
                ),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if db_backups:
                latest = db_backups[0]
                zf.write(latest, arcname=f"backups/{latest.name}")
                files_added.append(f"backups/{latest.name}")

    if not files_added:
        raise SystemExit(
            f"No SlowBooks database or backup files found for company '{slug}'."
        )

    print(f"Packed {len(files_added)} file(s) ({zip_path.stat().st_size:,} bytes)")
    print(str(zip_path))


if __name__ == "__main__":
    main()
