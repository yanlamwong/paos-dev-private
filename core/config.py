import os
from pathlib import Path
from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = APP_DIR / ".env"

load_dotenv(ENV_FILE)

DATABASE_URL = os.getenv("DATABASE_URL")
DOCUMENT_ROOT = os.getenv("DOCUMENT_ROOT", "/mnt/nas/finance")
DOWNLOAD_ROOT = os.getenv("DOWNLOAD_ROOT", "/mnt/downloads")
