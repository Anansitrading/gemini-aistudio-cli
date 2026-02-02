"""
Google AI Studio API Client.

Uses the Gemini API with API key authentication.
Supports video upload and multimodal generation.
"""

import json
import mimetypes
import time
import os
from pathlib import Path
from typing import Optional, Generator
from dataclasses import dataclass

import httpx

# API endpoints
GEMINI_API = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_UPLOAD_API = f"{GEMINI_API}/files"
AISTUDIO_URL = "https://aistudio.google.com"

# API key - can be overridden by environment variable
DEFAULT_API_KEY = os.environ.get("GEMINI_API_KEY", "")

# Supported video formats
VIDEO_MIMETYPES = {
    ".mp4": "video/mp4",
    ".mpeg": "video/mpeg",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".flv": "video/x-flv",
    ".wmv": "video/x-ms-wmv",
    ".3gp": "video/3gpp",
}

# Model name mapping
MODEL_MAPPING = {
    "gemini-2.0-flash": "models/gemini-2.0-flash",
    "gemini-1.5-pro": "models/gemini-1.5-pro-002",
    "gemini-1.5-flash": "models/gemini-1.5-flash-002",
    "gemini-3-flash": "models/gemini-3-flash-preview",
}


@dataclass
class UploadedFile:
    """Represents an uploaded file in AI Studio."""
    name: str
    uri: str
    display_name: str
    mime_type: str
    size_bytes: int
    state: str
    video_metadata: Optional[dict] = None

    @property
    def is_ready(self) -> bool:
        return self.state == "ACTIVE"

    @property
    def is_processing(self) -> bool:
        return self.state == "PROCESSING"


class AIStudioClient:
    """
    Client for Google AI Studio internal APIs.

    Uses cookie-based auth for browser-level rate limits.
    """

    def __init__(self, timeout: float = 300.0):
        self.timeout = timeout
        self._client: Optional[httpx.Client] = None
        self._auth: Optional[dict] = None

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                timeout=httpx.Timeout(self.timeout, connect=30.0),
                follow_redirects=True,
            )
        return self._client

    @property
    def auth(self) -> dict:
        if self._auth is None:
            self._auth = load_auth()
        return self._auth

    def _compute_sapisidhash(self, origin: str = AISTUDIO_URL) -> str:
        """Compute SAPISIDHASH for Google API auth."""
        sapisid = self.auth.get("sapisid", "")
        if not sapisid:
            return ""

        timestamp = int(time.time())
        data = f"{timestamp} {sapisid} {origin}"
        hash_value = hashlib.sha1(data.encode()).hexdigest()
        return f"{timestamp}_{hash_value}"

    def _alkali_headers(self) -> dict:
        """Headers for Alkali (AI Studio internal) API."""
        sapisidhash = self._compute_sapisidhash()
        api_key = self.auth.get("api_key", DEFAULT_API_KEY)

        auth_header = f"SAPISIDHASH {sapisidhash}"
        auth_header += f" SAPISID1PHASH {sapisidhash} SAPISID3PHASH {sapisidhash}"

        return {
            "Cookie": self.auth["cookies"],
            "Authorization": auth_header,
            "Content-Type": "application/json+protobuf",
            "X-Goog-Api-Key": api_key,
            "X-User-Agent": "grpc-web-javascript/0.1",
            "X-Goog-AuthUser": "0",
            "Origin": AISTUDIO_URL,
            "Referer": f"{AISTUDIO_URL}/",
        }

    def _get_model_name(self, model: str) -> str:
        """Convert short model name to full model path."""
        if model.startswith("models/"):
            return model
        return MODEL_MAPPING.get(model, f"models/{model}")

    # =========================================================================
    # File Upload (using internal upload mechanism)
    # =========================================================================

    def upload_file(
        self,
        file_path: str,
        display_name: Optional[str] = None,
        mime_type: Optional[str] = None,
    ) -> UploadedFile:
        """Upload a file to Google AI Studio."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")

        if mime_type is None:
            ext = path.suffix.lower()
            mime_type = VIDEO_MIMETYPES.get(ext)
            if mime_type is None:
                mime_type, _ = mimetypes.guess_type(str(path))
            if mime_type is None:
                mime_type = "application/octet-stream"

        if display_name is None:
            display_name = path.name

        file_size = path.stat().st_size
        print(f"Uploading {display_name} ({file_size / 1024 / 1024:.1f} MB)...")

        # Use the Alkali UploadFile endpoint
        url = f"{ALKALI_API}/$rpc/google.internal.alkali.applications.makersuite.v1.MakerSuiteService/UploadFile"

        # Read file content
        with open(path, "rb") as f:
            file_data = f.read()

        # Alkali uses a specific format for file upload
        # First, we need to initiate the upload via the API
        init_payload = json.dumps([display_name, mime_type, file_size])

        response = self.client.post(
            url,
            headers=self._alkali_headers(),
            content=init_payload,
        )

        if response.status_code == 401:
            raise AuthenticationError("Session expired. Run: gemini-cli auth")

        # If direct upload doesn't work, try resumable upload
        if response.status_code != 200:
            return self._upload_file_resumable(path, display_name, mime_type, file_size)

        result = response.json()

        return UploadedFile(
            name=result[0] if isinstance(result, list) else result.get("name", ""),
            uri=result[1] if isinstance(result, list) and len(result) > 1 else "",
            display_name=display_name,
            mime_type=mime_type,
            size_bytes=file_size,
            state="PROCESSING",
        )

    def _upload_file_resumable(
        self,
        path: Path,
        display_name: str,
        mime_type: str,
        file_size: int,
    ) -> UploadedFile:
        """Upload file using resumable upload protocol."""
        # Initialize resumable upload
        init_url = f"{GEMINI_UPLOAD_API}?uploadType=resumable"

        # Get access token first
        token = self._get_access_token()

        init_headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(file_size),
            "X-Goog-Upload-Header-Content-Type": mime_type,
        }

        init_body = {"file": {"displayName": display_name}}

        init_response = self.client.post(
            init_url,
            headers=init_headers,
            json=init_body,
        )

        if init_response.status_code not in (200, 201):
            raise UploadError(f"Failed to init upload: {init_response.text}")

        upload_url = init_response.headers.get("X-Goog-Upload-URL")
        if not upload_url:
            raise UploadError("No upload URL returned")

        # Upload file data
        with open(path, "rb") as f:
            file_data = f.read()

        upload_headers = {
            "Content-Length": str(file_size),
            "X-Goog-Upload-Offset": "0",
            "X-Goog-Upload-Command": "upload, finalize",
        }

        upload_response = self.client.post(
            upload_url,
            headers=upload_headers,
            content=file_data,
        )

        if upload_response.status_code not in (200, 201):
            raise UploadError(f"Upload failed: {upload_response.text}")

        result = upload_response.json()
        file_info = result.get("file", result)

        return UploadedFile(
            name=file_info.get("name", ""),
            uri=file_info.get("uri", ""),
            display_name=file_info.get("displayName", display_name),
            mime_type=file_info.get("mimeType", mime_type),
            size_bytes=int(file_info.get("sizeBytes", file_size)),
            state=file_info.get("state", "PROCESSING"),
            video_metadata=file_info.get("videoMetadata"),
        )

    def _get_access_token(self) -> str:
        """Get OAuth access token for file uploads."""
        url = f"{ALKALI_API}/$rpc/google.internal.alkali.applications.makersuite.v1.MakerSuiteService/GenerateAccessToken"

        response = self.client.post(
            url,
            headers=self._alkali_headers(),
            content='["users/me"]',
        )

        if response.status_code == 401:
            raise AuthenticationError("Session expired. Run: gemini-cli auth")

        response.raise_for_status()
        data = response.json()

        if isinstance(data, list) and len(data) > 0:
            return data[0]

        raise AuthenticationError("Failed to get access token")

    def _get_waa_token(self) -> Optional[str]:
        """Get Web Attestation API token for session validation."""
        url = f"{WAA_API}/$rpc/google.internal.waa.v1.Waa/Create"

        # Use WAA-specific API key
        headers = self._alkali_headers()
        headers["X-Goog-Api-Key"] = WAA_API_KEY

        try:
            response = self.client.post(
                url,
                headers=headers,
                content=json.dumps([WAA_SESSION_ID]),
            )

            if response.status_code != 200:
                return None

            data = response.json()
            # Response format: [null, "<token>"]
            if isinstance(data, list) and len(data) > 1 and data[1]:
                return data[1]

        except Exception:
            pass

        return None

    def wait_for_file_processing(
        self,
        file: UploadedFile,
        timeout: float = 600.0,
        poll_interval: float = 5.0,
    ) -> UploadedFile:
        """Wait for a file to finish processing."""
        if file.is_ready:
            return file

        print("Waiting for video processing...")
        start_time = time.time()

        while True:
            elapsed = time.time() - start_time
            if elapsed > timeout:
                raise TimeoutError(f"Processing timed out after {timeout}s")

            updated = self.get_file(file.name)

            if updated.is_ready:
                print(f"✓ Video ready ({elapsed:.0f}s)")
                return updated

            if updated.state == "FAILED":
                raise UploadError(f"Processing failed: {file.name}")

            print(f"  Processing... ({elapsed:.0f}s)")
            time.sleep(poll_interval)

    def get_file(self, file_name: str) -> UploadedFile:
        """Get file status by name."""
        url = f"{ALKALI_API}/$rpc/google.internal.alkali.applications.makersuite.v1.MakerSuiteService/GetFile"

        payload = json.dumps([file_name])

        response = self.client.post(
            url,
            headers=self._alkali_headers(),
            content=payload,
        )

        if response.status_code == 401:
            raise AuthenticationError("Session expired. Run: gemini-cli auth")

        response.raise_for_status()
        result = response.json()

        # Parse protobuf-style response
        if isinstance(result, list):
            return UploadedFile(
                name=result[0] if len(result) > 0 else file_name,
                uri=result[1] if len(result) > 1 else "",
                display_name=result[2] if len(result) > 2 else "",
                mime_type=result[3] if len(result) > 3 else "",
                size_bytes=int(result[4]) if len(result) > 4 else 0,
                state=result[5] if len(result) > 5 else "UNKNOWN",
            )

        return UploadedFile(
            name=file_name, uri="", display_name="",
            mime_type="", size_bytes=0, state="UNKNOWN"
        )

    def list_files(self, page_size: int = 100) -> list[UploadedFile]:
        """List all uploaded files."""
        url = f"{ALKALI_API}/$rpc/google.internal.alkali.applications.makersuite.v1.MakerSuiteService/ListFiles"

        response = self.client.post(
            url,
            headers=self._alkali_headers(),
            content=json.dumps([page_size]),
        )

        if response.status_code == 401:
            raise AuthenticationError("Session expired. Run: gemini-cli auth")

        response.raise_for_status()
        result = response.json()

        files = []
        if isinstance(result, list) and len(result) > 0:
            for f in result[0] if isinstance(result[0], list) else []:
                if isinstance(f, list):
                    files.append(UploadedFile(
                        name=f[0] if len(f) > 0 else "",
                        uri=f[1] if len(f) > 1 else "",
                        display_name=f[2] if len(f) > 2 else "",
                        mime_type=f[3] if len(f) > 3 else "",
                        size_bytes=int(f[4]) if len(f) > 4 else 0,
                        state=f[5] if len(f) > 5 else "UNKNOWN",
                    ))

        return files

    def delete_file(self, file_name: str) -> bool:
        """Delete an uploaded file."""
        url = f"{ALKALI_API}/$rpc/google.internal.alkali.applications.makersuite.v1.MakerSuiteService/DeleteFile"

        response = self.client.post(
            url,
            headers=self._alkali_headers(),
            content=json.dumps([file_name]),
        )

        return response.status_code in (200, 204)

    # =========================================================================
    # Generation (using Alkali internal API)
    # =========================================================================

    def generate(
        self,
        prompt: str,
        file: Optional[UploadedFile] = None,
        file_uri: Optional[str] = None,
        model: str = "gemini-2.0-flash",
        system_instruction: Optional[str] = None,
        temperature: float = 1.0,
        max_output_tokens: int = 8192,
    ) -> str:
        """Generate content with optional video input."""
        url = f"{ALKALI_API}/$rpc/google.internal.alkali.applications.makersuite.v1.MakerSuiteService/GenerateContent"

        model_name = self._get_model_name(model)

        # Build content parts in Alkali protobuf format
        parts = []

        # Add file reference if provided
        uri = file.uri if file else file_uri
        if uri:
            mime_type = file.mime_type if file else "video/mp4"
            # File part format: [null, null, null, [mime_type, uri]]
            parts.append([None, None, None, [mime_type, uri]])

        # Add text part: [null, "text content"]
        parts.append([None, prompt])

        # Build message: [[parts], "user"]
        messages = [[[parts], "user"]]

        # Generation config (simplified)
        # Format: [null, null, null, max_tokens, top_k, temperature, ...]
        gen_config = [None, None, None, max_output_tokens, 1, temperature, 64]

        # Build full payload matching browser format
        # Format: [model, messages, safety_settings, gen_config]
        # Note: Browser includes additional parameters but they may be optional
        payload = [
            model_name,
            messages,
            [[None, None, 7, 5], [None, None, 8, 5], [None, None, 9, 5], [None, None, 10, 5]],  # Safety settings
            gen_config,
        ]

        # Build headers with additional browser-like headers
        headers = self._alkali_headers()
        # Add the x-goog-ext header (base64-encoded protobuf with "RDE" region code)
        headers["X-Goog-Ext-519733851-Bin"] = "CAASA1JERRgBMAE4BEAA"

        response = self.client.post(
            url,
            headers=headers,
            content=json.dumps(payload),
        )

        if response.status_code == 401:
            raise AuthenticationError("Session expired. Run: gemini-cli auth")

        if response.status_code == 403:
            raise AuthenticationError(
                f"Permission denied (403). This may be due to session token issues. "
                f"Try running: gemini-cli auth"
            )

        response.raise_for_status()
        result = response.json()

        # Parse protobuf-style response
        # Response format: [[[[[[[[null, "text"]], "model"]]]...]]
        try:
            text = result[0][0][0][0][0][0][0][1]
            return text
        except (IndexError, TypeError):
            # Try alternative parsing
            return self._extract_text_from_response(result)

    def _extract_text_from_response(self, result) -> str:
        """Extract text from various response formats."""
        def find_text(obj, depth=0):
            if depth > 20:
                return None
            if isinstance(obj, str) and len(obj) > 0 and obj not in ["user", "model"]:
                return obj
            if isinstance(obj, list):
                for item in obj:
                    found = find_text(item, depth + 1)
                    if found:
                        return found
            return None

        text = find_text(result)
        if text:
            return text
        raise GenerationError("Could not parse response")

    def generate_stream(
        self,
        prompt: str,
        file: Optional[UploadedFile] = None,
        file_uri: Optional[str] = None,
        model: str = "gemini-2.0-flash",
        system_instruction: Optional[str] = None,
        temperature: float = 1.0,
        max_output_tokens: int = 8192,
    ) -> Generator[str, None, None]:
        """Generate content with streaming (falls back to non-streaming for now)."""
        # The Alkali API doesn't seem to support SSE streaming the same way
        # For now, yield the full response at once
        result = self.generate(
            prompt=prompt,
            file=file,
            file_uri=file_uri,
            model=model,
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )
        yield result

    def analyze_video(
        self,
        video_path: str,
        prompt: str,
        model: str = "gemini-2.0-flash",
        stream: bool = True,
    ) -> str | Generator[str, None, None]:
        """Upload and analyze a video with a prompt."""
        uploaded = self.upload_file(video_path)
        ready_file = self.wait_for_file_processing(uploaded)

        if stream:
            return self.generate_stream(prompt, file=ready_file, model=model)
        else:
            return self.generate(prompt, file=ready_file, model=model)

    def close(self):
        if self._client:
            self._client.close()
            self._client = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


# Exceptions
class GeminiCLIError(Exception):
    pass

class AuthenticationError(GeminiCLIError):
    pass

class UploadError(GeminiCLIError):
    pass

class GenerationError(GeminiCLIError):
    pass
