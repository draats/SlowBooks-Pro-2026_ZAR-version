# Single source of truth for the application version: app/main.py reports
# it on the FastAPI app and /health, /api/system serves it to the frontend
# footer, and the Windows release workflow parses it for the installer.
__version__ = "2.32.4"

# South African (ZAR) fork release revision, incremented whenever a new
# GitHub Release tag (zar-v<__version__>-r<__zar_release__>) is published so
# installed desktop apps automatically detect newer ZAR builds.
__zar_release__ = 3
