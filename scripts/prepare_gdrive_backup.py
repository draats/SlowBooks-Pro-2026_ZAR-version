"""Create a dated ZIP archive of The Oil Jar's SlowBooks database and latest backup
for upload to Google Drive ('The Oil Jar / Updates').

Outputs the full path to the created ZIP file on the last line of stdout.
"""

from datetime import datetime
import os
from pathlib import Path
import tempfile
import zipfile


def main() -> None:
    local_app_data = Path(os.environ.get("LOCALAPPDATA", r"C:\Users\user\AppData\Local"))
    sb_data = local_app_data / "SlowBooksPro" / "data"
    companies_dir = sb_data / "companies"
    backups_dir = sb_data / "backups"

    if not sb_data.exists():
        raise SystemExit(f"SlowBooks data directory not found: {sb_data}")

    out_dir = Path(tempfile.gettempdir()) / "slowbooks_gdrive_backup"
    out_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    zip_path = out_dir / f"SlowBooks_TheOilJar_{stamp}.zip"

    files_added = []
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. Include company database files + keyring + companies.json
        for name in ("the-oil-jar.db", "the-oil-jar.db-wal", "the-oil-jar.db-shm", "the-oil-jar.db.keyring"):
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
                (p for p in backups_dir.iterdir() if p.is_file() and p.name.startswith("the-oil-jar_")),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if db_backups:
                latest = db_backups[0]
                zf.write(latest, arcname=f"backups/{latest.name}")
                files_added.append(f"backups/{latest.name}")

    if not files_added:
        raise SystemExit("No SlowBooks database or backup files found to archive.")

    print(f"Packed {len(files_added)} file(s) ({zip_path.stat().st_size:,} bytes)")
    print(str(zip_path))


if __name__ == "__main__":
    main()
