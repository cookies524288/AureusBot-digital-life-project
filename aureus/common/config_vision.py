"""普通会话图片的视觉输入和后台描述设置。"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from aureus.common.config_meta import meta_field


class VisionConfig(BaseModel):
    """普通会话图片的直连预算与后台描述开关（D185）。"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    enabled: Annotated[
        bool,
        meta_field(
            "视觉模型直接看图",
            "只给支持看图的规划或回复模型附图，不影响后台生成说明。",
            "vision",
            effect="live",
            order=50,
        ),
    ] = True
    max_images_per_request: Annotated[
        int,
        meta_field(
            "单次附图上限",
            "每次规划或回复请求中普通图片和缺少画面说明的表情包共用上限。默认 6，填 0 不附图。",
            "vision",
            effect="live",
            order=51,
        ),
    ] = Field(default=6, ge=0, le=10)
    high_detail_images_per_request: Annotated[
        int,
        meta_field(
            "其中高画质张数",
            "每次请求最多有多少张图片使用高画质，默认 3，包含在单次附图上限内。"
            "填 0 时全部使用 128 像素缩略图。",
            "vision",
            effect="live",
            order=52,
        ),
    ] = Field(default=3, ge=0, le=10)
    history_scan_limit: Annotated[
        int,
        meta_field(
            "选图回看条数",
            "规划和回复选图时回看的历史记录条数，包含缺少画面说明的表情包，不改变文字上下文。",
            "vision",
            order=53,
        ),
    ] = Field(default=20, ge=1, le=50)
    image_compression_threshold_mb: Annotated[
        float,
        meta_field(
            "普通图片压缩阈值（MB）",
            "直传、后台说明和图片索引仅在普通静图超过此大小时尝试压缩。"
            "1 MB 为 1024 × 1024 字节。填零时每张普通静图都尝试压缩。",
            "vision",
            order=54,
        ),
    ] = Field(default=1.5, ge=0, le=8)
    image_max_side: Annotated[
        int,
        meta_field(
            "压缩后最长边（像素）",
            "压缩普通静图时按此上限等比缩小，不放大小图。文件未变小时沿用原图。"
            "表情包附图最长边不超过 256 像素。原件不变。",
            "vision",
            order=55,
        ),
    ] = Field(default=512, ge=256, le=2048)
    background_descriptions: Annotated[
        bool,
        meta_field(
            "后台图片说明",
            "在后台生成缺少的普通图片说明，独立于模型直接看图。",
            "vision",
            effect="live",
            order=56,
        ),
    ] = True
    background_description_limit: Annotated[
        int,
        meta_field(
            "每轮后台描述上限", "每轮最多处理多少张缺少说明的普通图片。", "vision", order=57
        ),
    ] = Field(default=8, ge=1, le=20)
    similar_caption_hints: Annotated[
        StrictBool,
        meta_field(
            "参考相似图片说明",
            "相似图片的细节可能不同，说明只作未确认的提示。关闭后仍可识别原图、"
            "复用相同图片的说明和匹配表情包。",
            "vision",
            effect="live",
            order=58,
        ),
    ] = True
    continue_recognition_on_switch: Annotated[
        StrictBool,
        meta_field(
            "切换会话后继续识图",
            "切换会话后，允许已接收的识图任务继续完成。关闭后会取消原会话的任务。"
            "仍需通过权限检查，串行调用时优先处理前台请求。",
            "vision",
            effect="live",
            order=59,
        ),
    ] = True
    text_image_wait_seconds: Annotated[
        float,
        meta_field(
            "纯文本识图等待上限（秒）",
            "纯文本规划和回复每轮共用一次等待，只等已在识别的本轮图片。"
            "填零或串行调用时不等待，发送前仍会读取已有说明。",
            "vision",
            effect="live",
            order=60,
        ),
    ] = Field(default=2.0, ge=0, le=5, allow_inf_nan=False)
