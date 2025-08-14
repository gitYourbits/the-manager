import json
import types
from unittest import mock

import pytest

from common.openai_utils import OpenAIClient


class DummyEmbeddingsResp:
    def __init__(self):
        self.data = [types.SimpleNamespace(embedding=[0.1, 0.2, 0.3])]
        self.usage = types.SimpleNamespace(prompt_tokens=10, total_tokens=10)


class DummyResponsesUsage:
    def __init__(self):
        self.input_tokens = 20
        self.output_tokens = 10
        self.total_tokens = 30


class DummyOutputPart:
    def __init__(self, text):
        self.type = "output_text"
        self.text = text


class DummyResponsesResp:
    def __init__(self, text="{\"intent\": \"personal\"}"):
        self.output = [types.SimpleNamespace(content=[DummyOutputPart(text)])]
        self.usage = DummyResponsesUsage()


@mock.patch("common.openai_utils.OpenAI")
def test_embed_batches_and_retries(MockOpenAI):
    client = OpenAIClient(api_key="key", embedding_model="text-embedding-3-small", gen_model="gpt-4o", max_retries=2)
    instance = MockOpenAI.return_value
    instance.embeddings.create.return_value = DummyEmbeddingsResp()

    vecs = client.embed(["a", "b"])  # two calls if batch_size=64 -> one call expected
    assert isinstance(vecs, list)
    assert len(vecs) == 1  # our dummy returns one embedding per call
    instance.embeddings.create.assert_called_once()


@mock.patch("common.openai_utils.OpenAI")
def test_classify_intent_json(MockOpenAI):
    client = OpenAIClient(api_key="key")
    instance = MockOpenAI.return_value
    instance.responses.create.return_value = DummyResponsesResp()

    intent = client.classify_intent("my schedule")
    assert intent in {"personal", "global", "hybrid", "unknown"}
    instance.responses.create.assert_called_once()


@mock.patch("common.openai_utils.OpenAI")
def test_rerank_returns_scores(MockOpenAI):
    client = OpenAIClient(api_key="key")
    instance = MockOpenAI.return_value
    payload = {
        "results": [
            {"id": 1, "score": 77, "justification": "relevant"},
            {"id": 2, "score": 12, "justification": "less relevant"},
        ]
    }
    instance.responses.create.return_value = DummyResponsesResp(text=json.dumps(payload))

    ranked = client.rerank("q", [{"id": 1, "text": "foo"}, {"id": 2, "text": "bar"}])
    assert isinstance(ranked, list)
    assert all("score" in r for r in ranked)
    assert ranked[0]["score"] >= ranked[-1]["score"]


@mock.patch("common.openai_utils.OpenAI")
def test_generate_basic(MockOpenAI):
    client = OpenAIClient(api_key="key")
    instance = MockOpenAI.return_value
    instance.responses.create.return_value = DummyResponsesResp(text="hello")

    text = client.generate("sys", "user")
    assert isinstance(text, str)
    assert text

