"""Request options shared by configured OpenAI-compatible callers."""


def completion_options(provider: str, model: str, *, temperature: float | None = None,
                       limit: int | None = None, completion_limit: bool = False) -> dict:
    options = {}
    luna = provider.lower() == "openai" and model == "gpt-5.6-luna"
    if luna:
        options["reasoning_effort"] = "none"
    elif temperature is not None:
        options["temperature"] = temperature
    if limit is not None:
        options["max_completion_tokens" if luna or completion_limit else "max_tokens"] = limit
    return options
