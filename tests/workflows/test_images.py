"""Tests for pictures from outside image models: requests, replies and failures through a fake HTTP layer.

Components
----------
- how: How is asking an outside service for a picture checked without paying for one?
- how_parent: emc2p_workflow_tests
"""

import base64
import json
from urllib.error import URLError

import pytest

from emc2p.workflows import CreativeProcess, GeminiImages, ImageError, OpenAIImages
from emc2p.workflows.images import PLACEHOLDER_KEY

PNG = b"\x89PNG fake"
B64 = base64.b64encode(PNG).decode()
GOOD = {OpenAIImages: {"data": [{"b64_json": B64}]},
        GeminiImages: {"status": "completed", "steps": [
            {"type": "thought"},
            {"type": "model_output", "content": [{"type": "text", "text": "Here."},
                                                 {"type": "image", "mime_type": "image/jpeg", "data": B64}]}]}}
REFUSED = {OpenAIImages: (400, {"error": {"code": "moderation_blocked", "message": "Rejected by safety."}}),
           GeminiImages: (200, {"steps": [{"type": "model_output",
                                           "content": [{"type": "text", "text": "Rejected by safety."}]}]})}
both = pytest.mark.parametrize("maker", [OpenAIImages, GeminiImages])


class FakePost:
    """Records each request and gives the replies in turn, the last one repeated."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, url, headers, body):
        self.calls.append((url, headers, body))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply[0], reply[1] if isinstance(reply[1], bytes) else json.dumps(reply[1]).encode()


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "secret-1")
    monkeypatch.setenv("GEMINI_API_KEY", "secret-1")


def test_openai_request_and_picture(tmp_path):
    post = FakePost((200, GOOD[OpenAIImages]))
    made = OpenAIImages(post=post).make("a cat")
    url, headers, body = post.calls[0]
    assert url == "https://api.openai.com/v1/images/generations" and headers == {"Authorization": "Bearer secret-1"}
    assert body["prompt"] == "a cat" and body["model"] == made.model == "gpt-image-2.6-flare" and body["n"] == 1
    assert (made.data, made.mime_type, made.provider, made.prompt) == (PNG, "image/png", "openai", "a cat")
    (tmp_path / "ref.jpg").write_bytes(PNG)
    OpenAIImages("other", post=post).make("a cat", [tmp_path / "ref.jpg"])
    url, _, body = post.calls[1]
    assert url.endswith("/v1/images/edits") and body["model"] == "other"
    assert body["images"] == [{"image_url": f"data:image/jpeg;base64,{B64}"}]


def test_gemini_request_and_picture(tmp_path):
    post = FakePost((200, GOOD[GeminiImages]))
    (tmp_path / "ref.png").write_bytes(PNG)
    made = GeminiImages(post=post).make("a cat", [tmp_path / "ref.png"])
    url, headers, body = post.calls[0]
    assert url == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert headers["x-goog-api-key"] == "secret-1" and body["store"] is False
    assert body["input"] == [{"type": "text", "text": "a cat"}, {"type": "image", "mime_type": "image/png", "data": B64}]
    assert body["response_format"]["type"] == "image"
    assert (made.data, made.mime_type, made.model) == (PNG, "image/jpeg", "gemini-nano-banana-2.1")


@both
def test_key_comes_from_the_environment_or_a_proxy_only_when_told(maker, monkeypatch):
    monkeypatch.delenv(maker.key_variable)
    post = FakePost((200, GOOD[maker]))
    with pytest.raises(ImageError, match=maker.key_variable):
        maker(post=post).make("a cat")
    assert not post.calls
    maker(post=post, key_from_proxy=True).make("a cat")
    assert PLACEHOLDER_KEY in str(post.calls[0][1])


@both
@pytest.mark.parametrize("reply, says", [
    ("refused", "Rejected by safety"),
    ((401, {"error": {"message": "Incorrect key: secret-1"}}), "did not accept the key"),
    ((429, {"error": {"message": "Quota of secret-1 used up"}}), r"429.*\[key\] used up"),
    ((400, [{"error": {"message": "Key not valid."}}]), r"\): Key not valid\.$"),
    (URLError("blocked"), "could not be reached: blocked"),
    ((500, b"<html>oops"), "500.*oops"),
    ((200, b"not json"), "without a picture"),
    (TimeoutError("timed out"), "may still have been charged"),
])
def test_failures_are_clear_keyless_and_never_retried(maker, reply, says):
    post = FakePost(REFUSED[maker] if reply == "refused" else reply)
    with pytest.raises(ImageError, match=says) as e:
        maker(post=post).make("a cat")
    assert "secret-1" not in str(e.value) and len(post.calls) == 1


@both
def test_bad_input_is_refused_before_anything_is_sent(maker, tmp_path):
    post = FakePost((200, GOOD[maker]))
    (tmp_path / "notes.txt").write_text("private")
    for prompt, refs in [(" ", []), ("a cat", [tmp_path / "notes.txt"]), ("a cat", [tmp_path / "gone.png"]),
                         ("a cat", ["x.png"] * 17)]:
        with pytest.raises(ImageError):
            maker(post=post).make(prompt, refs)
    assert not post.calls


class Creatures(CreativeProcess):
    name = "creature"

    def make_options(self, rng, args):
        return [{"text": f"creature {rng.integers(100)}"} for _ in range(args.count)]

    def rating_guidelines(self):
        return ["Friendly."]

    def apply_selection(self, run, option, args):
        return {"text": option["text"]}


def creatures(tmp_path, *replies):
    post = FakePost(*(replies or [(200, GOOD[OpenAIImages])]))
    return Creatures(image_maker=OpenAIImages(post=post), picture_dir=tmp_path / "pictures"), post


def test_the_picture_step_is_off_without_an_image_maker(tmp_path):
    plain = Creatures()
    assert [s.name for s in plain.steps] == ["generate", "rate", "select"]
    assert "picture" not in plain(count=2)["next"] and "error" in plain(picture_ids=["o1"])
    with pytest.raises(ValueError, match="picture_dir"):
        Creatures(image_maker=OpenAIImages())
    assert [s.name for s in creatures(tmp_path)[0].steps] == ["generate", "picture", "rate", "select"]


def test_pictures_are_made_of_named_options_kept_and_seen_when_rating(tmp_path):
    c, post = creatures(tmp_path)
    run = c(count=3, seed=1)
    assert "picture_ids" in run["next"] and not post.calls
    out = c(picture_ids=["o2", "o2"])
    [pic] = out["pictures"]
    assert len(post.calls) == 1 and pic["option_id"] == "o2" and pic["prompt"] == run["options"][1]["text"]
    assert (pic["provider"], pic["model"]) == ("openai", "gpt-image-2.6-flare")
    assert open(pic["path"], "rb").read() == PNG
    assert c(picture_ids=["o2"])["pictures"] == [pic] and len(post.calls) == 1
    again = c(picture_ids=["o2"], again=True)["pictures"][0]
    assert again["path"] != pic["path"] and len(post.calls) == 2
    ranked = c(ratings=[{"option_id": "o2", "score": 5}])["ranked"]
    assert ranked[0]["picture"]["path"] == again["path"]
    assert c(option_id="o2")["selection"]["text"] == pic["prompt"]


def test_wrong_ids_and_too_many_pictures_cost_nothing(tmp_path):
    c, post = creatures(tmp_path)
    c(count=6)
    for ids in ([], ["o9"], ["o1", "o9"], ["o1", "o2", "o3", "o4", "o5"], "o1"):
        assert "error" in c(picture_ids=ids)
    assert not post.calls


def test_a_failure_keeps_the_pictures_already_paid_for(tmp_path):
    c, post = creatures(tmp_path, (200, GOOD[OpenAIImages]), (500, b"oops"), (200, GOOD[OpenAIImages]))
    c(count=3)
    error = c(picture_ids=["o1", "o2", "o3"])["error"]
    assert "no picture of o2" in error and "kept: o1" in error and len(post.calls) == 2
    assert len(c(picture_ids=["o1", "o2", "o3"])["pictures"]) == 3 and len(post.calls) == 4


def test_new_runs_do_not_overwrite_earlier_pictures(tmp_path):
    paths = set()
    for _ in range(2):  # a fresh in-memory store numbers its runs from 1 again
        c, _post = creatures(tmp_path)
        c(count=1)
        paths.add(c(picture_ids=["o1"])["pictures"][0]["path"])
    assert len(paths) == 2


@pytest.mark.live
@both
def test_live_picture(maker, tmp_path, monkeypatch):
    """Pays for one picture: needs the real key in the environment before the test starts."""
    monkeypatch.undo()
    import os
    if not os.environ.get(maker.key_variable):
        pytest.skip(f"no {maker.key_variable}")
    assert maker().make("A small red cube on a white background.").save(tmp_path, "cube").stat().st_size > 1000
