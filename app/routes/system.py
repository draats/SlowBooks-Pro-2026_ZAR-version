# ============================================================================
# System info + update check
#
# /api/system tells the frontend what it's running (version, desktop mode);
# /api/system/update-check compares against the published latest.json on
# dl.slowbookspro.com on desktop installs. There is no setting that turns
# it off: an install that never asks never learns of the next release.
#
# The check is proxied through the backend (not fetched from the browser)
# so the manifest host needs no CORS relationship with the app, and it is
# strictly best-effort: offline, DNS failure, bad JSON — anything at all —
# just means "no update available". Never an error in the user's face.
# ============================================================================

import os
import platform
import re
import sys
import threading
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app import __version__, __zar_release__, build_info
from app.database import get_db
from app.services import app_update

router = APIRouter(prefix="/api/system", tags=["system"])

# South African (ZAR) fork releases API (never auto-overwrite with the US build).
LATEST_URL = "https://api.github.com/repos/draats/SlowBooks-Pro-2026_ZAR-version/releases/latest"
_CHECK_TTL_SECONDS = 12 * 60 * 60

# South African (ZAR) fork metadata — desktop installs check the ZAR fork's
# GitHub Releases so friends running SlowBooksPro-ZAR-Setup-x64.exe are
# notified directly whenever a new zar-v* release is published.
ZAR_EDITION = "ZA"
ZAR_FORK_REPO = "draats/SlowBooks-Pro-2026_ZAR-version"
ZAR_FORK_REPO_URL = f"https://github.com/{ZAR_FORK_REPO}"
ZAR_RELEASES_API_URL = LATEST_URL
ZAR_RELEASES_URL = f"{ZAR_FORK_REPO_URL}/releases"
ZAR_FORK_BRANCH = "za-localization"
UPSTREAM_RELEASES_URL = "https://github.com/VonHoltenCodes/SlowBooks-Pro-2026/releases"

_ZAR_TAG_RE = re.compile(
    r"^(?:zar-)?v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-_.]?r(\d+))?",
    re.IGNORECASE,
)

# Process-lifetime cache: the desktop app runs for a session at a time, so
# one real fetch per half-day is plenty.
_cache: dict = {"at": 0.0, "result": None}

_NO_UPDATE = {"update_available": False}


def _is_desktop() -> bool:
    return os.environ.get("SLOWBOOKS_DESKTOP") == "1"


def _update_check_enabled() -> bool:
    """On for every desktop install, so an install on an old version hears
    about the new one. No setting turns it off."""
    return _is_desktop()


def _is_server_mode() -> bool:
    """True when the launcher is serving beyond loopback (--serve-lan)."""
    return os.environ.get("SLOWBOOKS_SERVER_MODE") == "1"


def _parse(v) -> tuple:
    """'2.1.0' (or 'v2.1.0') → (2, 1, 0) for comparison."""
    out = []
    for chunk in str(v).strip().lstrip("vV").split("."):
        digits = ""
        for ch in chunk:
            if ch.isdigit():
                digits += ch
            else:
                break
        out.append(int(digits) if digits else 0)
    return tuple(out)


def is_newer(remote: str, local: str) -> bool:
    return _parse(remote) > _parse(local)


def _parse_zar_tag(tag: str) -> tuple[int, int, int, int]:
    """Parse 'zar-v2.32.4-r3' or '2.32.4' → (2, 32, 4, 3) for ZAR release checks."""
    m = _ZAR_TAG_RE.match(str(tag or "").strip())
    if not m:
        return (0, 0, 0, 0)
    return tuple(int(g) if g else 0 for g in m.groups())


def is_newer_zar(remote_tag: str, local_version: str, local_zar_release: int) -> bool:
    """True when a GitHub ZAR release tag is strictly newer than this build."""
    remote_tuple = _parse_zar_tag(remote_tag)
    if remote_tuple == (0, 0, 0, 0):
        return False
    base = _parse(local_version)
    local_tuple = (
        base[0] if len(base) > 0 else 0,
        base[1] if len(base) > 1 else 0,
        base[2] if len(base) > 2 else 0,
        int(local_zar_release or 0),
    )
    return remote_tuple > local_tuple


def _pick_installer_asset(assets) -> str:
    """Find the Windows ZAR .exe installer URL in a GitHub Release's assets."""
    if not isinstance(assets, list):
        return ""
    fallback_exe = ""
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name", "") or "")
        url = str(asset.get("browser_download_url", "") or "").strip()
        if not url:
            continue
        lower = name.lower()
        if lower.endswith(".exe") and "zar" in lower:
            return url
        if lower.endswith(".exe") and not fallback_exe:
            fallback_exe = url
    return fallback_exe


def _this_macos() -> str:
    """The running macOS version ("15.1"), or "" anywhere else."""
    if sys.platform != "darwin":
        return ""
    return platform.mac_ver()[0] or ""


def runs_here(data: dict) -> bool:
    """Whether the published release can run on this machine. latest.json
    may name the lowest macOS it runs on (`macos_minimum`); a Mac below it
    is not offered an update it could not open. Anywhere else, or with no
    minimum named, every release runs."""
    minimum = str(data.get("macos_minimum", "") or "").strip()
    here = _this_macos()
    if not minimum or not here:
        return True
    return _parse(here) >= _parse(minimum)


@router.get("")
async def system_info():
    # The build identity (#816): About shows <version>+<sha>, the same
    # string the smoke test and Contact support's diagnostics carry.
    sha = build_info.build_sha()
    return {
        "version": __version__,
        "zar_release": __zar_release__,
        "zar_tag": f"zar-v{__version__}-r{__zar_release__}",
        "commit": sha,
        "build_version": build_info.version_string(__version__, sha or ""),
        "desktop": _is_desktop(),
        "server_mode": _is_server_mode(),
        "update_check_enabled": _update_check_enabled(),
        "edition": ZAR_EDITION,
        "zar_fork": True,
        "fork_repo_url": ZAR_FORK_REPO_URL,
        "fork_branch": ZAR_FORK_BRANCH,
        "releases_url": ZAR_RELEASES_URL,
        # Settings offers "Install updates from inside the app" only when the
        # upstream installer is appropriate; disabled on the ZAR fork so it
        # never replaces a ZAR install with the US binary (#765).
        "in_app_update_offered": False,
    }


def _in_app_update_offered() -> bool:
    return app_update.offered(_is_desktop(), _is_server_mode())


INSTALL_SETTING = "install_updates_in_app"


def _signed_in_admin(request: Request) -> bool:
    """An administrator signed in to SlowBooks Pro: never an API token, the
    AI assistant's included, whatever role it carries."""
    from app.routes._roles import is_admin

    if getattr(getattr(request, "state", None), "token_principal", None):
        return False
    return is_admin(request)


def _setting_on(db: Session) -> bool:
    from app.services.settings_service import get_setting_raw

    return (get_setting_raw(db, INSTALL_SETTING) or "false") == "true"


@router.get("/update-check")
async def update_check(request: Request, db: Session = Depends(get_db)):
    # Only a desktop install asks; the browser-only development server
    # never makes the request, whichever way it is reached.
    if not _update_check_enabled():
        return _NO_UPDATE
    result = dict(await _checked())
    installers = result.pop("installers", ())
    if result.get("update_available"):
        # Update now (#765): the setting is on, this computer's installer is
        # listed, and the one asking is an administrator signed in here.
        result["in_app_update"] = bool(
            _in_app_update_offered()
            and app_update.platform_key() in installers
            and _signed_in_admin(request)
            and _setting_on(db)
        )
    return result


async def _checked() -> dict:
    now = time.monotonic()
    if _cache["result"] is not None and now - _cache["at"] < _CHECK_TTL_SECONDS:
        return _cache["result"]

    result = _NO_UPDATE
    try:
        async with httpx.AsyncClient(timeout=6) as client:
            resp = await client.get(
                LATEST_URL,
                headers={
                    "Accept": "application/vnd.github+json",
                    "User-Agent": f"SlowBooksPro-ZAR/{__version__}-r{__zar_release__}",
                },
            )
            resp.raise_for_status()
            data = resp.json()
        # Primary path: GitHub Releases API payload for the ZAR fork
        # (e.g. {"tag_name": "zar-v2.32.4-r4", "html_url": "...", "assets": [...]})
        tag_name = str(data.get("tag_name", "") or "").strip()
        if tag_name and not data.get("draft"):
            html_url = str(data.get("html_url", "") or "").strip() or ZAR_RELEASES_URL
            installer_url = _pick_installer_asset(data.get("assets"))
            if is_newer_zar(tag_name, __version__, __zar_release__) and runs_here(data):
                result = {
                    "update_available": True,
                    "update_source": "zar_release",
                    "latest_version": tag_name,
                    "release_name": str(data.get("name", "") or tag_name).strip(),
                    "download_url": installer_url or html_url,
                    "installer_url": installer_url,
                    "notes_url": html_url,
                    "release_notes_url": html_url,
                    "zar_fork": True,
                    "fork_repo_url": ZAR_FORK_REPO_URL,
                    "fork_branch": ZAR_FORK_BRANCH,
                }
        else:
            # Compatibility path: simple latest.json manifest ({"version", "download_url"})
            remote = str(data.get("version", "")).strip()
            download_url = app_update.download_page(data)
            if (
                app_update.is_version(remote)
                and str(data.get("download_url", "")).strip()
                and is_newer(remote, __version__)
                and runs_here(data)
            ):
                notes_url = app_update.safe_link(data.get("notes_url"))
                tag = remote if remote.lower().startswith("v") else f"v{remote}"
                result = {
                    "update_available": True,
                    "update_source": "upstream_manifest",
                    "latest_version": remote,
                    "download_url": download_url,
                    "notes_url": notes_url,
                    "zar_fork": True,
                    "fork_repo_url": ZAR_FORK_REPO_URL,
                    "fork_branch": ZAR_FORK_BRANCH,
                    "release_notes_url": notes_url or f"{UPSTREAM_RELEASES_URL}/tag/{tag}",
                }
    except Exception:  # noqa: BLE001 — best-effort by design (see header)
        result = _NO_UPDATE

    _cache["at"] = now
    _cache["result"] = result
    return result


# ---------------------------------------------------------------------------
# Update now (#765): download, verify and open the installer. The route takes
# no address, path or checksum from the browser: it reads the manifest
# itself (app/services/app_update.py).
# ---------------------------------------------------------------------------


def _require_update_allowed(request: Request, db: Session) -> None:
    if not _signed_in_admin(request):
        raise HTTPException(
            status_code=403,
            detail="Only an administrator signed in to SlowBooks Pro can install an update.",
        )
    if not _in_app_update_offered():
        raise HTTPException(
            status_code=403,
            detail="Updates are installed from inside the app only in the "
            "SlowBooks Pro desktop app on Windows and macOS.",
        )
    if not _setting_on(db):
        raise HTTPException(
            status_code=403,
            detail="Installing updates from inside the app is off. An "
            "administrator can turn it on under Settings, Users and security, Updates.",
        )


def _record(job: app_update.Job) -> None:
    """The audit row: who, from which version, to which, and how it ended."""
    from app.database import SessionLocal
    from app.services.audit import log_event

    db = SessionLocal()
    try:
        db.info["acting_username"] = job.who
        log_event(
            db,
            table_name="app_updates",
            record_id=0,
            action="INSTALL",
            new_values={
                "from_version": job.from_version,
                "to_version": job.to_version,
                "result": app_update.result_words(job),
            },
            source="admin",
        )
        db.commit()
    finally:
        db.close()


def _work(job: app_update.Job, plat: str) -> None:
    app_update.run(job, plat=plat, record=_record)


@router.post("/app-update/start")
def start_app_update(request: Request, db: Session = Depends(get_db)):
    _require_update_allowed(request, db)
    who = request.session.get("username") or "operator"
    job = app_update.claim(who)
    if job is None:
        raise HTTPException(status_code=409, detail="An update is already under way.")
    threading.Thread(
        target=_work,
        args=(job, app_update.platform_key()),
        name="slowbooks-app-update",
        daemon=True,
    ).start()
    return job.public()


@router.get("/app-update/status")
def app_update_status(request: Request, db: Session = Depends(get_db)):
    _require_update_allowed(request, db)
    job = app_update.current()
    return job.public() if job is not None else {"state": "idle"}


@router.post("/app-update/cancel")
def cancel_app_update(request: Request, db: Session = Depends(get_db)):
    _require_update_allowed(request, db)
    job = app_update.current()
    if job is not None and job.state not in app_update.DONE_STATES:
        job.cancel.set()
    return job.public() if job is not None else {"state": "idle"}
