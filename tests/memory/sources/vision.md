# 视觉请求的上游对照基准

参考版本为 MaiBot 1.4.8（GPL-3.0）。快照没有可用的提交号，文末固定上游源文件的版本。引入符号和本地修改见[第三方清单](../../../THIRD_PARTY.md)。这组基准检查从选择图片到组装请求的过程，[即时媒体基准](media.md)单独检查发送和历史呈现。

## 移植对照

上游入口相对 `src/`，测试入口相对 MaiBot 根目录。Aureus 先按图片预算选图，再编码，并按原消息顺序组装请求。

| 编号 | 上游入口 | Aureus 对应实现与验证 |
|---|---|---|
| P1 | `maisaka/visual/message_limiter.py` 的 `limit_latest_images_in_messages`（19–69 行） | `rank_vision_slots` 与 `prepare_vision_selection` 先确定目标、引用及位置的优先级，再对同级候选保留较新的唯一原图。核对上限为零时不读取图片，混合内容仍保留绝对位置。 |
| P2 | `chat/replyer/reply_prompt.py` 的 `_prepare_reply_visual_history`（212–287 行） | `render_dialogue_media` 与 `bind_vision` 将选中的图片绑定到独立请求副本。只移除实际提交位置的重复说明，预览与正文不重复发送，留在文本中的表情场景和标签保持独立。 |
| P3 | 同文件的 `_build_request_messages`（175–209 行）和 `maisaka/context/messages.py` 的 `_append_image_component`、`_append_emoji_component` | `render_prompt_runs` 在模板展开后保留组件边界。`llm_organ.py` 按原位置交错输出文本与图片，并保留末尾指令、工具历史和缓存边界。 |
| P4 | `reply_prompt.py` 的 `_resize_reply_image`（61–86 行）、`maisaka/visual/emoji_image_cache.py` 与 `maisaka/context/messages.py` | `prepare_vision_variant` 和 `prepare_vision_thumbnail` 处理方向、宽高比、透明通道和单像素下限。缩略图长边不超过 128 像素，高清表情上限 256 像素，GIF 按播放进度取样。 |
| P5 | `maisaka/visual/deferred_images.py` 的 `append_context_image`、`transform_context_image` 和 `defer_context_image_encoding`，以及 `maisaka/chat_loop_service.py` | `VisionInventory` 与 `_prepare_slot` 推迟转换，按轮次、原始字节与清晰度复用。测试核对异常清理、请求重算和未采用图片不编码。 |
| P6 | `pytests/maisaka/test_deferred_images.py` 的 `test_planner_uses_limit_before_encoding`、`test_emoji_resize_is_skipped_when_discarded`、`test_reply_replyer_resizes_only_retained_images`、`test_deferred_image_variants_keep_source_and_skip_discarded_work` | 在 `test_inline_vision.py`、`test_vision_selection.py` 和 `test_vision_image.py` 中用 RGB 与 RGBA 合成图分别核对重复图片、不同图片、变体隔离、尺寸及原件不变。 |

## 核验入口

在仓库根目录运行以下命令，核对所选图片、请求内容和图文排列的次序。测试使用模拟请求，模型的图像理解能力需要另行评估。

```powershell
uv run --no-sync python -m pytest -q tests/heartbeat/test_inline_vision.py tests/heartbeat/test_vision_selection.py tests/heartbeat/test_vision_image.py tests/organs/test_vision_messages.py
```

## 文件摘要

共 9 个文件。路径以 MaiBot 1.4.8 源码根目录为基准，SHA-256 按原始字节计算，含换行符。比对方法见[记忆基准](memory.md#核对方法)。

| 上游相对路径 | SHA-256 |
|---|---|
| `LICENSE` | `3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986` |
| `src/chat/replyer/reply_prompt.py` | `abd038d41ba69d7f42fdc83771ccdcbb7ba0e2138c4e0417649983c9bd206027` |
| `src/maisaka/visual/message_limiter.py` | `d7fcc7e27a6957d736b3d8c61ee90127b713cc0975c54d8da8ae3f068bede08b` |
| `src/maisaka/visual/deferred_images.py` | `329f9b5bdc26e5e0dcff55f3a723f5b68726c1147e5c2a886d518b555992f964` |
| `src/maisaka/visual/emoji_image_cache.py` | `06d5d108cab914a2d530006a8ed3cafbec2b94426d2154570a11890093637ec3` |
| `src/maisaka/context/messages.py` | `3c59413d1ab25fa96576c2a29aa69c2a0095dbb1e9a21a3a404f1977ba4deab1` |
| `src/maisaka/chat_loop_service.py` | `4b81bec6b3accb4cad77b791cf52a42486624416db4b88b191e3ada7b66e4264` |
| `src/config/official_configs.py` | `94723a8e91634edfea6e916344eb9be2dae0d4e62055d32268c4e4580e41201d` |
| `pytests/maisaka/test_deferred_images.py` | `6a796bddbdbcc63f852db6e536490f448ab559d449abba59e45410322c149a2c` |
