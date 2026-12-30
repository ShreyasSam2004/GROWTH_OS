"""Pictures and videos from Google's Gemini API. One key covers both.

Every request costs money whether or not we receive the answer, so a request is repeated only when Google
certainly did not take it. Nothing is stored at Google (`store: false`), and the key travels in a header, never
in an address.
"""
import base64
import binascii
from typing import Any

from growthos.adapters.real import Real
from growthos.config import get_settings
from growthos.core.errors import ProviderError
from growthos.core.http import request_json

URL = "https://generativelanguage.googleapis.com/v1beta"
NAME = "Google AI"


class GoogleMedia(Real):
    def _head(self) -> dict[str, str]:
        return {"x-goog-api-key": self.c["api_key"]}

    def _make(self, model: str, prompt: str, wanted: dict[str, Any], timeout: float) -> bytes:
        r = request_json(NAME, "POST", f"{URL}/interactions", headers=self._head(), idempotent=False, timeout=timeout,
                         json={"model": model, "input": [{"type": "text", "text": prompt}], "response_format": wanted, "background": False, "store": False, "stream": False})
        for step in r.get("steps") or []:
            for part in (step.get("content") or []) if step.get("type") == "model_output" else []:
                if part.get("type") == wanted["type"] and part.get("data"):
                    try:
                        return base64.b64decode(part["data"], validate=True)
                    except binascii.Error as e:
                        raise ProviderError(f"{NAME} sent a damaged file", provider=NAME) from e
        what = "picture" if wanted["type"] == "image" else "video"
        raise ProviderError(f"{NAME} answered without a {what}. It does this when a description goes against its safety rules. Change the description and try again.", provider=NAME)

    def image(self, prompt: str, shape: str) -> bytes:
        return self._make(get_settings().google_image_model, prompt, {"type": "image", "mime_type": "image/jpeg", "aspect_ratio": shape, "image_size": "2K"}, 180)

    def video(self, prompt: str, seconds: int) -> bytes:
        return self._make(get_settings().google_video_model, prompt, {"type": "video", "aspect_ratio": "9:16", "duration": f"{seconds}s", "resolution": "720p"}, 600)

    def test(self) -> str:
        """Looks both models up, which is free. Only a real order shows whether billing is on."""
        s = get_settings()
        for model in (s.google_image_model, s.google_video_model):
            request_json(NAME, "GET", f"{URL}/models/{model}", headers=self._head())
        return "The key works. Google charges your Google account for each picture and video, so billing must be on there."
