import os
import uuid
import logging
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import urlparse
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename
from flask import current_app
from PIL import Image

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB in bytes


class ImageStorageService:
    """Service to handle recipe image uploads, validation, and deletion.

    Supports Azure Blob Storage with automatic fallback to local uploads/ in development.
    """

    def __init__(self, connection_string: Optional[str] = None, container_name: Optional[str] = None):
        self._connection_string = connection_string
        self._container_name = container_name

    @property
    def connection_string(self) -> Optional[str]:
        if self._connection_string:
            return self._connection_string
        if current_app:
            return current_app.config.get("AZURE_STORAGE_CONNECTION_STRING")
        return os.environ.get("AZURE_STORAGE_CONNECTION_STRING")

    @property
    def container_name(self) -> str:
        if self._container_name:
            return self._container_name
        if current_app:
            return current_app.config.get("AZURE_STORAGE_CONTAINER_NAME", "recipe-images")
        return os.environ.get("AZURE_STORAGE_CONTAINER_NAME", "recipe-images")

    @property
    def local_upload_folder(self) -> Path:
        if current_app:
            folder = Path(current_app.config.get("UPLOAD_FOLDER"))
        else:
            folder = Path(__file__).resolve().parent.parent / "static" / "uploads"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def is_azure_configured(self) -> bool:
        """Check if a valid Azure Blob Storage connection string is configured."""
        conn_str = self.connection_string
        return bool(conn_str and "DefaultEndpointsProtocol=" in conn_str)

    def validate_image_file(self, file_storage: FileStorage) -> Tuple[bool, Optional[str]]:
        """Validate uploaded file for extension, MIME content, and maximum file size (5MB)."""
        if not file_storage or not file_storage.filename:
            return False, "No file was selected."

        filename = file_storage.filename.lower()
        if "." not in filename:
            return False, "File lacks a valid image extension."

        ext = filename.rsplit(".", 1)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            return False, f"Unsupported file type (.{ext}). Allowed types are: {', '.join(sorted(ALLOWED_EXTENSIONS))}."

        # Check file size (max 5 MB)
        file_storage.seek(0, os.SEEK_END)
        size = file_storage.tell()
        file_storage.seek(0)

        if size > MAX_FILE_SIZE:
            return False, f"File size exceeds the 5 MB limit ({size / (1024 * 1024):.2f} MB)."

        if size == 0:
            return False, "Uploaded file is empty."

        # Verify image structure using Pillow
        try:
            image = Image.open(file_storage.stream)
            image.verify()
            file_storage.seek(0)
        except Exception as exc:
            file_storage.seek(0)
            logger.warning(f"Image integrity verification failed: {exc}")
            return False, "The uploaded file is not a valid image."

        return True, None

    def upload_image(self, file_storage: FileStorage) -> str:
        """Upload image to Azure Blob Storage or local storage fallback.

        Returns:
            The public URL or relative static path of the stored image.
        Raises:
            ValueError: If the file is invalid.
        """
        is_valid, error_msg = self.validate_image_file(file_storage)
        if not is_valid:
            raise ValueError(error_msg or "Invalid image file.")

        original_ext = file_storage.filename.rsplit(".", 1)[1].lower()
        unique_filename = f"{uuid.uuid4().hex}.{original_ext}"

        # Attempt Azure Blob Storage if configured
        if self.is_azure_configured():
            try:
                from azure.storage.blob import BlobServiceClient, ContentSettings

                blob_service = BlobServiceClient.from_connection_string(self.connection_string)
                container_client = blob_service.get_container_client(self.container_name)

                # Ensure container exists
                if not container_client.exists():
                    container_client.create_container(public_access="blob")

                blob_client = container_client.get_blob_client(unique_filename)

                mime_types = {
                    "jpg": "image/jpeg",
                    "jpeg": "image/jpeg",
                    "png": "image/png",
                    "webp": "image/webp",
                }
                content_type = mime_types.get(original_ext, "application/octet-stream")

                file_storage.seek(0)
                blob_client.upload_blob(
                    file_storage.stream,
                    overwrite=True,
                    content_settings=ContentSettings(content_type=content_type),
                )
                logger.info(f"Uploaded image to Azure Blob Storage: {blob_client.url}")
                return blob_client.url
            except Exception as exc:
                logger.error(
                    f"Azure Blob upload failed; falling back to local storage: {exc}",
                    exc_info=True,
                )
                file_storage.seek(0)

        # Local storage fallback
        dest_path = self.local_upload_folder / unique_filename
        file_storage.seek(0)
        file_storage.save(str(dest_path))
        logger.info(f"Saved image to local storage: {dest_path}")
        return f"/static/uploads/{unique_filename}"

    def delete_image(self, image_url: Optional[str]) -> bool:
        """Delete an image from either Azure Blob Storage or local storage."""
        if not image_url:
            return False

        try:
            # Check if this is an Azure Blob Storage URL
            if "blob.core.windows.net" in image_url:
                if not self.is_azure_configured():
                    logger.warning("Cannot delete Azure blob: connection string not configured.")
                    return False

                from azure.storage.blob import BlobServiceClient

                blob_service = BlobServiceClient.from_connection_string(self.connection_string)
                container_client = blob_service.get_container_client(self.container_name)

                # Parse blob name from URL path
                parsed = urlparse(image_url)
                # path is /<container>/<blob_name>
                blob_name = parsed.path.lstrip("/").split("/", 1)[-1]
                blob_client = container_client.get_blob_client(blob_name)

                if blob_client.exists():
                    blob_client.delete_blob()
                    logger.info(f"Deleted Azure blob: {blob_name}")
                    return True
                return False

            # Local file deletion
            if "/static/uploads/" in image_url:
                filename = image_url.split("/static/uploads/")[-1]
                safe_name = secure_filename(filename)
                local_file = self.local_upload_folder / safe_name
                if local_file.exists() and local_file.is_file():
                    local_file.unlink()
                    logger.info(f"Deleted local image file: {local_file}")
                    return True

            return False
        except Exception as exc:
            logger.error(f"Failed to delete image {image_url}: {exc}", exc_info=True)
            return False


# Singleton helper instance
storage_service = ImageStorageService()
