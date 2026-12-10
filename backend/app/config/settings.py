import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]  # backend/
ROOT_DIR = BASE_DIR.parent

load_dotenv(ROOT_DIR / ".env")
load_dotenv(BASE_DIR / ".env")


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "roadsense-dev-secret-change-in-production")
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL", f"sqlite:///{(BASE_DIR / 'instance' / 'roadsense.db').as_posix()}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "10"))
    MAX_VIDEO_UPLOAD_MB = int(os.getenv("MAX_VIDEO_UPLOAD_MB", "150"))
    MAX_CONTENT_LENGTH = max(MAX_UPLOAD_MB, MAX_VIDEO_UPLOAD_MB) * 1024 * 1024
    ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
    ALLOWED_VIDEO_EXTENSIONS = {"mp4", "mov", "webm"}

    MAX_VIDEO_DURATION_SECONDS = float(os.getenv("MAX_VIDEO_DURATION_SECONDS", "300"))
    MAX_VIDEO_WIDTH = int(os.getenv("MAX_VIDEO_WIDTH", "3840"))
    MAX_VIDEO_HEIGHT = int(os.getenv("MAX_VIDEO_HEIGHT", "2160"))
    MIN_VIDEO_WIDTH = int(os.getenv("MIN_VIDEO_WIDTH", "160"))
    MIN_VIDEO_HEIGHT = int(os.getenv("MIN_VIDEO_HEIGHT", "120"))
    DEFAULT_VIDEO_SAMPLE_INTERVAL_SEC = float(
        os.getenv("DEFAULT_VIDEO_SAMPLE_INTERVAL_SEC", "1.0")
    )
    VIDEO_FRAME_SIMILARITY_THRESHOLD = float(
        os.getenv("VIDEO_FRAME_SIMILARITY_THRESHOLD", "0.985")
    )

    UPLOAD_FOLDER = BASE_DIR / "uploads"
    OBSERVATIONS_UPLOAD_DIR = UPLOAD_FOLDER / "observations"
    REPAIRS_UPLOAD_DIR = UPLOAD_FOLDER / "repairs"
    VIDEOS_UPLOAD_DIR = UPLOAD_FOLDER / "videos"
    VIDEO_FRAMES_UPLOAD_DIR = UPLOAD_FOLDER / "video_frames"
    MODEL_WEIGHTS_DIR = Path(
        os.getenv("MODEL_WEIGHTS_DIR", str(BASE_DIR / "model_weights"))
    )
    if not MODEL_WEIGHTS_DIR.is_absolute():
        MODEL_WEIGHTS_DIR = BASE_DIR / MODEL_WEIGHTS_DIR

    DEFAULT_MODEL_WEIGHTS = os.getenv(
        "DEFAULT_MODEL_WEIGHTS", "pothole_segmentation_best.pt"
    )
    CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.25"))

    CORS_ORIGINS = [
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",")
        if origin.strip()
    ]

    TOKEN_EXPIRY_SECONDS = int(os.getenv("TOKEN_EXPIRY_SECONDS", str(60 * 60 * 24)))
