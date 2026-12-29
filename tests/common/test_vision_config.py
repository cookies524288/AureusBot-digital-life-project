"""视觉路线配置独立约束直连、历史窗口及后台说明。"""

import tomllib
from pathlib import Path

import pytest
from pydantic import ValidationError

from aureus.common import RuntimeConfig, VisionConfig


def test_vision_defaults_and_independent_controls() -> None:
    defaults = RuntimeConfig().vision
    assert defaults.model_dump() == {
        "enabled": True,
        "max_images_per_request": 6,
        "high_detail_images_per_request": 3,
        "history_scan_limit": 20,
        "image_compression_threshold_mb": 1.5,
        "image_max_side": 512,
        "background_descriptions": True,
        "background_description_limit": 8,
        "similar_caption_hints": True,
        "continue_recognition_on_switch": True,
        "text_image_wait_seconds": 2.0,
    }
    example = (Path(__file__).parents[2] / "config/aureus.example.toml").read_text("utf-8")
    section = example.split("[vision]\n", 1)[1].split("\n[", 1)[0]
    fields = VisionConfig.model_fields
    values = tomllib.loads(
        "\n".join(line[2:] for line in section.splitlines() if line[2:].split(" = ")[0] in fields)
    )
    assert values == defaults.model_dump()
    parsed = tomllib.loads(example.replace('# log_level = "INFO"', 'log_level = "DEBUG"'))
    assert RuntimeConfig.model_validate(parsed).log_level == "DEBUG"
    assert (
        RuntimeConfig.model_validate(
            {"vision": {"max_images_per_request": 3}}
        ).vision.max_images_per_request
        == 3
    )
    assert VisionConfig(enabled=False, max_images_per_request=0).background_descriptions
    switches = {"similar_caption_hints", "continue_recognition_on_switch"}
    legacy = defaults.model_dump(exclude=switches | {"text_image_wait_seconds"})
    assert VisionConfig.model_validate(legacy) == defaults
    disabled = VisionConfig(enabled=False, background_descriptions=False)
    for switch in switches:
        assert disabled.model_dump()[switch] is True
        other = VisionConfig.model_validate({switch: False})
        assert other.model_dump() == {**defaults.model_dump(), switch: False}
    for wait in (0, 0.25, 5):
        config = VisionConfig(enabled=False, text_image_wait_seconds=wait)
        assert config.text_image_wait_seconds == wait
        assert config.background_descriptions and config.continue_recognition_on_switch
    for threshold in (0, 0.25, 8):
        assert (
            VisionConfig(image_compression_threshold_mb=threshold).image_compression_threshold_mb
            == threshold
        )
    for total, detail in ((0, 0), (0, 3), (1, 3), (6, 0), (6, 3), (10, 10)):
        config = VisionConfig(max_images_per_request=total, high_detail_images_per_request=detail)
        assert (config.max_images_per_request, config.high_detail_images_per_request) == (
            total,
            detail,
        )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("max_images_per_request", -1),
        ("max_images_per_request", 11),
        ("high_detail_images_per_request", -1),
        ("high_detail_images_per_request", 11),
        ("history_scan_limit", 0),
        ("history_scan_limit", 51),
        ("image_compression_threshold_mb", -0.01),
        ("image_compression_threshold_mb", 8.001),
        ("image_compression_threshold_mb", "1.5"),
        ("max_images_per_request", True),
        ("high_detail_images_per_request", False),
        ("high_detail_images_per_request", 3.5),
        ("image_compression_threshold_mb", False),
        ("image_max_side", 255),
        ("image_max_side", 2049),
        ("background_description_limit", 0),
        ("background_description_limit", 21),
        ("enabled", 1),
        ("background_descriptions", "true"),
        ("similar_caption_hints", 0),
        ("similar_caption_hints", 1),
        ("similar_caption_hints", "true"),
        ("similar_caption_hints", "false"),
        ("similar_caption_hints", None),
        ("continue_recognition_on_switch", 0),
        ("continue_recognition_on_switch", 1),
        ("continue_recognition_on_switch", "true"),
        ("continue_recognition_on_switch", "false"),
        ("continue_recognition_on_switch", None),
        ("text_image_wait_seconds", True),
        ("text_image_wait_seconds", False),
        ("text_image_wait_seconds", "2"),
        ("text_image_wait_seconds", None),
        ("text_image_wait_seconds", -0.001),
        ("text_image_wait_seconds", 5.001),
        ("text_image_wait_seconds", float("nan")),
        ("text_image_wait_seconds", float("inf")),
        ("text_image_wait_seconds", float("-inf")),
    ],
)
def test_reject_invalid_vision_config(key: str, value: object) -> None:
    with pytest.raises(ValidationError):
        VisionConfig.model_validate({key: value})
