"""External HTTP/REST API Inputs consumed by Symon as an upstream client."""

from engine.api.inputs.registry import (
    AnthropicApiInput,
    ApiInputRegistry,
    HuggingFaceApiInput,
    KalshiApiInput,
    OpenAiApiInput,
    WeatherApiInput,
)

__all__ = [
    "AnthropicApiInput",
    "ApiInputRegistry",
    "HuggingFaceApiInput",
    "KalshiApiInput",
    "OpenAiApiInput",
    "WeatherApiInput",
]
