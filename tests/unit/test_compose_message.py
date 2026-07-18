def _fake_bedrock_response(text: str) -> dict:
    return {"output": {"message": {"content": [{"text": text}]}}}


def test_returns_bedrock_composed_text_on_success(monkeypatch, load_lambda):
    module = load_lambda("compose_message")
    monkeypatch.setattr(
        module._bedrock_client,
        "converse",
        lambda **kwargs: _fake_bedrock_response("ISS pass at 21:14, look NW."),
    )

    result = module.handler({"sky": {}}, None)

    assert result == "ISS pass at 21:14, look NW."


def test_falls_back_to_template_on_bedrock_failure(monkeypatch, load_lambda):
    module = load_lambda("compose_message")

    def _raise(**kwargs):
        raise RuntimeError("throttled")

    monkeypatch.setattr(module._bedrock_client, "converse", _raise)

    result = module.handler({"sky": {}}, None)

    assert result == module.FALLBACK_MESSAGE


def test_falls_back_on_malformed_response(monkeypatch, load_lambda):
    module = load_lambda("compose_message")
    monkeypatch.setattr(module._bedrock_client, "converse", lambda **kwargs: {"unexpected": "shape"})

    result = module.handler({"sky": {}}, None)

    assert result == module.FALLBACK_MESSAGE
