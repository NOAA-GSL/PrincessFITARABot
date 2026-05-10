"""Adapter contract tests for Bedrock model families.

Adapters are pure data transforms with no I/O. Each one exposes:
    build_request(prompt: str, max_tokens: int) -> dict
    parse_response(body: dict) -> str

Tests pin the per-family JSON shapes so that an SDK upgrade or model-side
schema change breaks loudly here, before reaching a manual quote upload.
"""
from app.llm.bedrock_adapters import resolve_adapter
from app.llm.bedrock_adapters import claude, nova, llama


# ----- Claude (anthropic.* on Bedrock) -----

def test_claude_build_request_uses_messages_api():
    body = claude.build_request("hello", 1500)
    assert body["anthropic_version"] == "bedrock-2023-05-31"
    assert body["max_tokens"] == 1500
    assert body["messages"] == [
        {"role": "user", "content": [{"type": "text", "text": "hello"}]}
    ]


def test_claude_parse_response_extracts_first_content_text():
    body = {"content": [{"type": "text", "text": "the reply"}], "stop_reason": "end_turn"}
    assert claude.parse_response(body) == "the reply"


# ----- Nova (amazon.nova-*) -----

def test_nova_build_request_uses_inference_config():
    body = nova.build_request("hello", 1500)
    assert body["messages"] == [{"role": "user", "content": [{"text": "hello"}]}]
    assert body["inferenceConfig"] == {"maxTokens": 1500}


def test_nova_parse_response_walks_output_message_content():
    body = {"output": {"message": {"content": [{"text": "the reply"}]}}}
    assert nova.parse_response(body) == "the reply"


# ----- Llama (meta.llama*) -----

def test_llama_build_request_wraps_prompt_in_chat_template():
    body = llama.build_request("hello", 1500)
    assert "<|begin_of_text|>" in body["prompt"]
    assert "<|start_header_id|>user<|end_header_id|>" in body["prompt"]
    assert "hello" in body["prompt"]
    assert "<|start_header_id|>assistant<|end_header_id|>" in body["prompt"]
    assert body["max_gen_len"] == 1500
    assert body["temperature"] == 0.2


def test_llama_parse_response_returns_generation_field():
    body = {"generation": "the reply", "prompt_token_count": 5}
    assert llama.parse_response(body) == "the reply"


# ----- Registry resolution -----

def test_resolve_adapter_picks_claude_for_anthropic_prefix():
    assert resolve_adapter("anthropic.claude-sonnet-4-20250514-v1:0") is claude


def test_resolve_adapter_picks_nova_for_amazon_nova_prefix():
    assert resolve_adapter("amazon.nova-pro-v1:0") is nova


def test_resolve_adapter_picks_llama_for_meta_llama_prefix():
    assert resolve_adapter("meta.llama3-1-70b-instruct-v1:0") is llama


def test_resolve_adapter_returns_none_for_unknown_prefix():
    assert resolve_adapter("amazon.titan-text-express-v1") is None


# ----- Cross-region inference-profile resolution -----

def test_resolve_adapter_handles_us_anthropic_inference_profile():
    # Required for Sonnet 4+ on-demand throughput on AWS Bedrock.
    assert resolve_adapter("us.anthropic.claude-sonnet-4-20250514-v1:0") is claude


def test_resolve_adapter_handles_eu_anthropic_inference_profile():
    assert resolve_adapter("eu.anthropic.claude-3-5-sonnet-20240620-v1:0") is claude


def test_resolve_adapter_handles_apac_anthropic_inference_profile():
    assert resolve_adapter("apac.anthropic.claude-3-5-sonnet-20240620-v1:0") is claude


def test_resolve_adapter_handles_us_nova_inference_profile():
    assert resolve_adapter("us.amazon.nova-pro-v1:0") is nova


def test_resolve_adapter_handles_us_llama_inference_profile():
    assert resolve_adapter("us.meta.llama3-2-90b-instruct-v1:0") is llama


def test_resolve_adapter_returns_none_for_regional_prefix_with_unknown_family():
    # us. prefix is recognized as regional, but "titan-text" still isn't a registered family.
    assert resolve_adapter("us.amazon.titan-text-express-v1") is None
