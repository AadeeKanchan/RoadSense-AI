import hashlib
import shutil
import uuid
from io import BytesIO
from pathlib import Path
import cv2
from flask import current_app
from PIL import Image, UnidentifiedImageError
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename


class FileValidationError(ValueError):
    pass


def allowed_extension(filename: str) -> str:
    cleaned = secure_filename(filename or "")
    if "." not in cleaned:
        raise FileValidationError("File must include a valid image extension (.jpg, .jpeg, .png, .webp).")
    ext = cleaned.rsplit(".", 1)[1].lower()
    allowed = current_app.config.get("ALLOWED_EXTENSIONS", {"jpg", "jpeg", "png", "webp"})
    if ext not in allowed:
        raise FileValidationError(
            f"Unsupported file format '.{ext}'. Allowed formats: {', '.join(sorted(allowed))}."
        )
    return ext


def allowed_video_extension(filename: str) -> str:
    cleaned = secure_filename(filename or "")
    if "." not in cleaned:
        raise FileValidationError("Video file must include a valid extension (.mp4, .mov, .webm).")
    ext = cleaned.rsplit(".", 1)[1].lower()
    allowed = current_app.config.get("ALLOWED_VIDEO_EXTENSIONS", {"mp4", "mov", "webm"})
    if ext not in allowed:
        raise FileValidationError(
            f"Unsupported video format '.{ext}'. Allowed formats: {', '.join(sorted(allowed))}."
        )
    return ext


def validate_and_save_image(file_storage: FileStorage | None, target_dir: Path, prefix: str = "img") -> tuple[str, Path, tuple[int, int]]:
    if file_storage is None or not file_storage.filename:
        raise FileValidationError("No image file provided.")

    ext = allowed_extension(file_storage.filename)
    raw_bytes = file_storage.read()
    max_mb = int(current_app.config.get("MAX_UPLOAD_MB", 10))
    max_bytes = max_mb * 1024 * 1024
    if not raw_bytes:
        raise FileValidationError("Uploaded image file is empty.")
    if len(raw_bytes) > max_bytes:
        raise FileValidationError(f"Image exceeds maximum upload size of {max_mb} MB.")

    # Decode and verify actual image bytes via Pillow
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            img.verify()
        with Image.open(BytesIO(raw_bytes)) as img:
            width, height = img.size
            img_format = (img.format or "").lower()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise FileValidationError("Uploaded file could not be decoded as a valid image.") from exc

    if img_format not in {"jpeg", "png", "webp"}:
        raise FileValidationError("Image content format is not a supported JPEG, PNG, or WEBP image.")

    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = f"{prefix}_{uuid.uuid4().hex}.{ext}"
    dest_path = (target_dir / safe_name).resolve()
    if dest_path.parent != target_dir.resolve():
        raise FileValidationError("Invalid upload destination path.")

    dest_path.write_bytes(raw_bytes)
    return safe_name, dest_path, (width, height)


def _decode_fourcc(fourcc_int: int) -> str:
    chars = []
    for i in range(4):
        ch = (fourcc_int >> (8 * i)) & 0xFF
        if 32 <= ch <= 126:
            chars.append(chr(ch))
    return "".join(chars).strip()


def _verify_video_magic_bytes(video_path: Path, ext: str) -> None:
    with video_path.open("rb") as f:
        header = f.read(128)
    if len(header) < 12:
        raise FileValidationError("Uploaded video file is too small or truncated.")

    if ext == "webm":
        if not header.startswith(b"\x1a\x45\xdf\xa3"):
            raise FileValidationError("File content does not match a valid WebM (EBML) container.")
        lower = header.lower()
        if b"webm" not in lower and b"matroska" not in lower:
            raise FileValidationError("EBML stream does not identify as WebM media.")
    elif ext in {"mp4", "mov"}:
        if header.startswith(b"\x1a\x45\xdf\xa3"):
            raise FileValidationError(f"WebM stream uploaded with .{ext} extension; format mismatch.")
        box_type = header[4:8]
        if box_type not in {b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"}:
            raise FileValidationError(
                f"File header does not match a valid {ext.upper()} media container."
            )


def _probe_video_file(video_path: Path) -> dict:
    max_duration = float(current_app.config.get("MAX_VIDEO_DURATION_SECONDS", 300.0))
    min_w = int(current_app.config.get("MIN_VIDEO_WIDTH", 160))
    min_h = int(current_app.config.get("MIN_VIDEO_HEIGHT", 120))
    max_w = int(current_app.config.get("MAX_VIDEO_WIDTH", 3840))
    max_h = int(current_app.config.get("MAX_VIDEO_HEIGHT", 2160))

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        cap.release()
        raise FileValidationError("Video could not be opened; container or codec is unsupported.")

    try:
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fourcc_int = int(cap.get(cv2.CAP_PROP_FOURCC) or 0)
        codec = _decode_fourcc(fourcc_int) or "unknown"

        ok, first_frame = cap.read()
        if not ok or first_frame is None or first_frame.size == 0:
            raise FileValidationError("Video contains no decodable frames or is corrupted.")

        fh, fw = first_frame.shape[:2]
        if width <= 0 or height <= 0:
            width, height = int(fw), int(fh)

        if width < min_w or height < min_h:
            raise FileValidationError(
                f"Video resolution {width}x{height} is below the minimum {min_w}x{min_h}."
            )
        if width > max_w or height > max_h:
            raise FileValidationError(
                f"Video resolution {width}x{height} exceeds the maximum {max_w}x{max_h}."
            )

        if fps <= 0.0 or fps > 240.0:
            fps = 30.0

        if frame_count > 0:
            duration_seconds = round(frame_count / fps, 2)
        else:
            # Fallback scan for streams (e.g. WebM) without header frame counts
            scanned = 1
            last_ms = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
            hard_cap_frames = int((max_duration + 2.0) * fps) + 10
            while scanned <= hard_cap_frames:
                grabbed = cap.grab()
                if not grabbed:
                    break
                scanned += 1
                pos_ms = float(cap.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
                if pos_ms > last_ms:
                    last_ms = pos_ms
            frame_count = scanned
            duration_seconds = round(max(last_ms / 1000.0, scanned / fps), 2)

        if frame_count <= 0 or duration_seconds <= 0.0:
            raise FileValidationError("Uploaded video is empty (0 frames).")
        if duration_seconds > max_duration:
            raise FileValidationError(
                f"Video duration ({duration_seconds:.1f}s) exceeds maximum allowed limit of {max_duration:.0f}s."
            )

        return {
            "width": width,
            "height": height,
            "fps": round(fps, 3),
            "total_frames": frame_count,
            "duration_seconds": duration_seconds,
            "codec": codec,
        }
    finally:
        cap.release()


def validate_and_save_video(
    file_storage: FileStorage | None, target_dir: Path, prefix: str = "vid"
) -> tuple[str, Path, dict]:
    if file_storage is None or not file_storage.filename:
        raise FileValidationError("No video file provided.")

    ext = allowed_video_extension(file_storage.filename)
    max_mb = int(current_app.config.get("MAX_VIDEO_UPLOAD_MB", 150))
    max_bytes = max_mb * 1024 * 1024

    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = f"{prefix}_{uuid.uuid4().hex}.{ext}"
    dest_path = (target_dir / safe_name).resolve()
    if dest_path.parent != target_dir.resolve():
        raise FileValidationError("Invalid upload destination path.")

    total_written = 0
    chunk_size = 1024 * 1024
    hasher = hashlib.sha256()
    try:
        try:
            file_storage.stream.seek(0)
        except Exception:
            pass
        with dest_path.open("wb") as out:
            while True:
                chunk = file_storage.stream.read(chunk_size)
                if not chunk:
                    break
                total_written += len(chunk)
                if total_written > max_bytes:
                    raise FileValidationError(
                        f"Video exceeds maximum upload size of {max_mb} MB."
                    )
                hasher.update(chunk)
                out.write(chunk)

        if total_written == 0:
            raise FileValidationError("Uploaded video file is empty.")

        _verify_video_magic_bytes(dest_path, ext)
        meta = _probe_video_file(dest_path)
        meta["file_size_bytes"] = total_written
        meta["file_hash"] = hasher.hexdigest()
        meta["original_filename"] = secure_filename(file_storage.filename or "") or safe_name
        return safe_name, dest_path, meta
    except Exception:
        dest_path.unlink(missing_ok=True)
        raise


def validate_and_save_gpx(
    file_storage: FileStorage | None, target_dir: Path, prefix: str = "track"
) -> tuple[str, Path, bytes]:
    if file_storage is None or not file_storage.filename:
        raise FileValidationError("No GPX file provided.")
    cleaned = secure_filename(file_storage.filename or "")
    if not cleaned.lower().endswith(".gpx"):
        raise FileValidationError("Track file must use the .gpx extension.")
    raw_bytes = file_storage.read()
    if not raw_bytes:
        raise FileValidationError("Uploaded GPX file is empty.")
    if len(raw_bytes) > 5 * 1024 * 1024:
        raise FileValidationError("GPX track file exceeds the 5 MB limit.")

    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = f"{prefix}_{uuid.uuid4().hex}.gpx"
    dest_path = (target_dir / safe_name).resolve()
    if dest_path.parent != target_dir.resolve():
        raise FileValidationError("Invalid GPX upload destination path.")
    dest_path.write_bytes(raw_bytes)
    return safe_name, dest_path, raw_bytes


def resolve_safe_upload_path(base_dir: Path, filename: str) -> Path | None:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    candidate = (base_dir / filename).resolve()
    base_resolved = base_dir.resolve()
    if candidate.parent != base_resolved or not candidate.is_file():
        return None
    return candidate


def resolve_safe_nested_path(base_dir: Path, rel_path: str) -> Path | None:
    """Resolve a safe relative file path under base_dir without directory traversal."""
    if not rel_path or "\\" in rel_path or ".." in rel_path or rel_path.startswith("/"):
        return None
    base_resolved = base_dir.resolve()
    candidate = (base_resolved / rel_path).resolve()
    try:
        candidate.relative_to(base_resolved)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def remove_directory_tree(path: Path) -> None:
    if path.exists() and path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
