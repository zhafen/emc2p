"""Pictures made by an outside image model, over plain HTTPS with an API key.

`OpenAIImages` (ChatGPT's GPT Image) and `GeminiImages` (Nano Banana) share
one small interface, `ImageMaker`: a prompt and optional reference pictures
in, one `Picture` out. Every call costs money, so nothing here is retried.

The key is read from the environment (OPENAI_API_KEY or GEMINI_API_KEY) at
each call, and is never stored, logged or shown in an error. Where a network
proxy adds the key to requests itself, pass ``key_from_proxy=True``: with no
variable set, a harmless placeholder is then sent for the proxy to replace.

Components
----------
- how: How is a prompt turned into a picture by an outside service?
- how_parent: creative.CreativeProcess.picture
"""

from __future__ import annotations

import base64
import binascii
import http.client
import json
import os
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

PLACEHOLDER_KEY = "placeholder-key-added-by-proxy"
MIME_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
SUFFIXES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}

Post = Callable[[str, dict, dict], tuple[int, bytes]]


class ImageError(ValueError):
    """No picture was made; the message says why, without the key.

    Components
    ----------
    - how: How is a missing key, a refusal or a failed request told apart from other faults?
    - how_parent: ImageMaker.make
    """


@dataclass(frozen=True)
class Picture:
    """One made picture, with what made it.

    Components
    ----------
    - how: How is a picture's origin kept together with the bytes?
    - how_parent: ImageMaker.make
    """

    data: bytes
    mime_type: str
    provider: str
    model: str
    prompt: str

    def save(self, folder: Path | str, stem: str) -> Path:
        """Write the picture into ``folder`` as ``stem``, or ``stem-2`` etc. if taken: paid work is never overwritten.

        Components
        ----------
        - how: How is a picture written to disk without losing an earlier one?
        """
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        n = 1
        while True:
            path = folder / f"{stem}{'' if n == 1 else f'-{n}'}{SUFFIXES.get(self.mime_type, '.img')}"
            try:
                with path.open("xb") as f:
                    f.write(self.data)
                return path
            except FileExistsError:
                n += 1


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects, so the key only ever goes to the provider's own host."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def https_post(url: str, headers: dict, body: dict, timeout: float = 300) -> tuple[int, bytes]:
    """POST ``body`` as JSON, once, and return the status and the reply's bytes.

    Components
    ----------
    - how: How is one request sent, without retries or redirects?
    - how_parent: ImageMaker.make
    """
    request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class ImageMaker(ABC):
    """Makes one picture from a prompt with one provider's model.

    Subclasses give the provider's names and `request`/`read`, the shapes of
    its request and reply. ``post`` can be swapped for a fake in tests.

    Components
    ----------
    - how: How are different image services called the same way?
    """

    provider: ClassVar[str]
    key_variable: ClassVar[str]
    default_model: ClassVar[str]
    max_references: ClassVar[int]

    def __init__(self, model: str | None = None, *, key_from_proxy: bool = False, post: Post = https_post) -> None:
        self.model = model or self.default_model
        self.key_from_proxy = key_from_proxy
        self.post = post

    @abstractmethod
    def request(self, key: str, prompt: str, references: list[tuple[str, str]]) -> tuple[str, dict, dict]:
        """Return the url, headers and body asking for one picture; references are (mime type, base64) pairs."""

    @abstractmethod
    def read(self, reply: dict) -> tuple[str, str] | None:
        """Return the reply's picture as (mime type, base64), or None if it holds none."""

    def key(self) -> str:
        """The key from the environment, or the placeholder where a proxy adds the real one.

        Components
        ----------
        - how: How is the right to use a paid service supplied without a written copy?
        """
        key = os.environ.get(self.key_variable, "").strip()
        if key:
            return key
        if self.key_from_proxy:
            return PLACEHOLDER_KEY
        raise ImageError(f"no key for {self.provider}: set {self.key_variable} in the environment, or pass "
                         "key_from_proxy=True where a network proxy adds the key")

    def make(self, prompt: str, references: Sequence[Path | str] = ()) -> Picture:
        """Ask for one picture, once; ImageError if there is no key, the request fails or the model refuses.

        ``references`` are png, jpeg or webp files for the model to follow;
        they are sent to the provider.

        Components
        ----------
        - how: How is one picture asked for and checked?
        """
        if not prompt.strip():
            raise ImageError("the prompt is empty")
        if len(references) > self.max_references:
            raise ImageError(f"{self.provider} takes at most {self.max_references} reference pictures")
        files = [Path(r) for r in references]
        bad = [str(f) for f in files if f.suffix.lower() not in MIME_TYPES or not f.is_file()]
        if bad:
            raise ImageError(f"not a png, jpeg or webp file: {', '.join(bad)}")
        encoded = [(MIME_TYPES[f.suffix.lower()], base64.b64encode(f.read_bytes()).decode()) for f in files]
        key = self.key()
        try:
            status, raw = self.post(*self.request(key, prompt, encoded))
        except urllib.error.URLError as e:
            raise ImageError(f"{self.provider} could not be reached: {self._clean(e.reason, key)}") from None
        except (OSError, http.client.HTTPException) as e:
            raise ImageError(f"{self.provider} did not answer (the picture may still have been charged): "
                             f"{self._clean(e, key)}") from None
        try:
            reply = json.loads(raw)
        except ValueError:
            reply = {}
        if isinstance(reply, list) and reply:  # Gemini wraps some errors in a list
            reply = reply[0]
        if status in (401, 403):  # the reply may quote part of the key, so it is left out
            raise ImageError(f"{self.provider} did not accept the key (HTTP {status}): check {self.key_variable}, "
                             f"and that the account may use {self.model}")
        if status != 200 or not isinstance(reply, dict):
            raise ImageError(f"{self.provider} failed (HTTP {status}): {self._clean(self._reason(reply, raw), key)}")
        found = self.read(reply)
        if found is None:
            raise ImageError(f"{self.provider} answered without a picture, which usually means that it refused the "
                             f"prompt: {self._clean(self._reason(reply, b''), key) or 'no reason given'}")
        try:
            data = base64.b64decode(found[1], validate=True)
        except (binascii.Error, ValueError):
            raise ImageError(f"{self.provider} sent a picture that can't be decoded") from None
        return Picture(data, found[0], self.provider, self.model, prompt)

    def _reason(self, reply: Any, raw: bytes) -> str:
        """The provider's own explanation, wherever the reply holds it."""
        reply = reply if isinstance(reply, dict) else {}
        steps = [s for s in reply.get("steps") or [] if s.get("type") == "model_output"]
        said = [e.get("message") for e in [reply.get("error"), *(reply.get("errors") or []),
                                           *(s.get("error") for s in steps)] if isinstance(e, dict)]
        said += [c.get("text") for s in steps for c in s.get("content") or [] if c.get("type") == "text"]
        return "; ".join(t for t in said if t) or raw.decode(errors="replace")

    @staticmethod
    def _clean(text: Any, key: str) -> str:
        """The text cut to a line, without the key."""
        return str(text).replace(key, "[key]")[:300]


class OpenAIImages(ImageMaker):
    """ChatGPT's GPT Image, through OpenAI's image endpoints; ``quality`` sets most of the price.

    https://developers.openai.com/api/reference/resources/images

    Components
    ----------
    - how: How is a picture asked of ChatGPT?
    """

    provider = "openai"
    key_variable = "OPENAI_API_KEY"
    default_model = "gpt-image-2.6-flare"
    max_references = 16

    def __init__(self, model: str | None = None, *, quality: str = "medium", size: str = "1024x1024",
                 **kwargs: Any) -> None:
        super().__init__(model, **kwargs)
        self.quality, self.size = quality, size

    def request(self, key, prompt, references):
        body = {"model": self.model, "prompt": prompt, "n": 1, "quality": self.quality, "size": self.size,
                "output_format": "png"}
        if references:
            body["images"] = [{"image_url": f"data:{mime};base64,{data}"} for mime, data in references]
        return (f"https://api.openai.com/v1/images/{'edits' if references else 'generations'}",
                {"Authorization": f"Bearer {key}"}, body)

    def read(self, reply):
        data = next((d["b64_json"] for d in reply.get("data") or [] if d.get("b64_json")), None)
        return data and ("image/png", data)


class GeminiImages(ImageMaker):
    """Gemini's Nano Banana, through the Interactions API; ``store: false`` asks Google not to keep the exchange.

    https://ai.google.dev/gemini-api/docs/image-generation

    Components
    ----------
    - how: How is a picture asked of Gemini Nano Banana?
    """

    provider = "gemini"
    key_variable = "GEMINI_API_KEY"
    default_model = "gemini-nano-banana-2.1"
    max_references = 14

    def __init__(self, model: str | None = None, *, size: str = "1K", aspect_ratio: str = "1:1",
                 **kwargs: Any) -> None:
        super().__init__(model, **kwargs)
        self.size, self.aspect_ratio = size, aspect_ratio

    def request(self, key, prompt, references):
        content = [{"type": "text", "text": prompt},
                   *({"type": "image", "mime_type": mime, "data": data} for mime, data in references)]
        body = {"model": self.model, "input": content, "store": False,
                "response_format": {"type": "image", "mime_type": "image/png", "image_size": self.size,
                                    "aspect_ratio": self.aspect_ratio}}
        return "https://generativelanguage.googleapis.com/v1beta/interactions", {"x-goog-api-key": key}, body

    def read(self, reply):
        content = [c for s in reply.get("steps") or [] if s.get("type") == "model_output"
                   for c in s.get("content") or []]
        image = next((c for c in reversed(content) if c.get("type") == "image" and c.get("data")), None)
        return image and (image.get("mime_type") or "image/png", image["data"])
