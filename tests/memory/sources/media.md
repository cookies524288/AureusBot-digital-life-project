# 即时图片与表情的上游对照基准

参考版本为 MaiBot 1.4.8（GPL-3.0）。该版本的来源快照没有可用的提交号，文末固定了源码、模板、测试和许可文本的逐文件摘要。具体引入的代码和目标位置见[第三方清单](../../../THIRD_PARTY.md)。[图片记忆](images.md)与[视觉请求](vision.md)分别覆盖持久化和模型输入阶段。

## 移植对照

上游入口相对 `src/`，测试入口相对 MaiBot 根目录。下列测试使用合成消息和模拟请求，运行时无需安装上游应用。

| 编号 | 上游入口 | Aureus 对应行为和核查方法 |
|---|---|---|
| P1 | `maisaka/builtin_tool/context.py` 的 `BuiltinToolRuntimeContext.load_emoji_attachment`、`load_context_emoji` 和 `maisaka/context/image_attachment.py` 的 `resolve_context_image` | `selected_sticker`、`_prepare_original`、`bind_image_position` 与 `media_marker` 保留所选表情和原始摘要，核对源位置和登记状态。发送回执不匹配时不写历史。 |
| P2 | `maisaka/visual/chat_history_refresher.py` 的 `_should_refresh_image_component`、`_should_refresh_emoji_component`、`_refresh_pending_visual_components`、`refresh_chat_history_visual_placeholders` 和 `maisaka/context/message_adapter.py` 的 `build_visible_text_from_sequence` | `MediaContext.resolve` 批量读取可用描述。`render_media` 保留组件次序和消息标识。测试检查多次渲染后每条说明仍只出现一次，原本折叠的转发仍保持折叠。 |
| P3 | `chat/image_system/image_manager.py` 与 `emoji_system/emoji_manager.py` 的 `_schedule_description_build`、`_finalize_description_build` | `ImageDescriptionWorker` 的 `_prepare`、`_execute`、`_permitted`、`_deliver` 合并相同任务，按订阅方分别核验授权。测试检查切换会话或取消任务后，迟到的旧结果是否被丢弃。 |
| P4 | `maisaka/reasoning_engine.py` 的 `_refresh_chat_history_visual_placeholders`、`_resolve_image_recognition_wait_seconds`，以及 `maisaka/visual/chat_history_refresher.py` 的 `has_pending_image_recognition`。`maisaka/builtin_tool/reply.py` 和 `chat/replyer/maisaka_generator_base.py` 决定刷新及模型能力。 | `MediaWaitBudget.wait`、`MediaAttempt.prepare` 与 `LLMOrgan._call` 按本次尝试核对图片和表情。规划与回复共用轮次预算，保留模型顺序，分别检查视觉和纯文本路径。 |
| P5 | `maisaka/memory/image_injector.py` 的 `ImageMemoryInjector.build_injection_message` | `CaptionMatch`、`InboxMedia.recall_earlier_images` 与 `with_hints` 区分完全相同和视觉相似，按来源去重。匹配阈值和可用范围由 Aureus 决定。 |
| P6 | `pytests/maisaka/test_emoji_attachment.py` 和 `pytests/maisaka/test_deferred_images.py` | 对照最终请求和实际编码次数，检查能否按索引选图、在引用错误时保留正文、压缩历史时使用描述，并只编码保留的图片。 |

## 核验入口

在仓库根目录运行以下命令，依次检查 QQ 发送和回执、聊天历史如何转换为文本、后台识图，以及模型适配层收到的消息结构。

```powershell
uv run --no-sync python -m pytest -q tests/channels/test_qq_sent_media.py tests/heartbeat/test_image_note_context.py tests/heartbeat/test_image_description_worker.py tests/organs/test_vision_messages.py
```

表情场景与情绪标签各自保留，普通图片沿用独立描述。GIF 取样、压缩、来源授权及缩略图缓存均由 Aureus 的媒体路径处理。

## 文件摘要

共 21 个文件。路径以 MaiBot 1.4.8 源码根目录为基准，SHA-256 按原始字节计算，含换行符。比对方法见[记忆基准](memory.md#核对方法)。

| 上游相对路径 | SHA-256 |
|---|---|
| `LICENSE` | `3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986` |
| `src/maisaka/builtin_tool/context.py` | `80645bc18f1581676073d60f57ef3dcc0b3422ec285ab6b6c6ca61878b5cd3ca` |
| `src/maisaka/context/image_attachment.py` | `0139d642032c7d135eee0c1dcb4d34d64ac258dc2df3d8ce7191278c719b27c9` |
| `src/maisaka/context/message_adapter.py` | `a1447833eff2b4dfbb332c1c80f3961f84669b1923339d67721be51fec5249e9` |
| `src/maisaka/visual/chat_history_refresher.py` | `f02394b15a86e4ac03b0d1c7b2fe6c55c608f3909ccee4da8ba200fa08c2be0c` |
| `src/maisaka/visual/mode_utils.py` | `2014969b8560cf21b0fb51279ca4963166fa5dfbaede0bd34d0dee4fe5649584` |
| `src/maisaka/visual/emoji_image_cache.py` | `06d5d108cab914a2d530006a8ed3cafbec2b94426d2154570a11890093637ec3` |
| `src/maisaka/context/messages.py` | `3c59413d1ab25fa96576c2a29aa69c2a0095dbb1e9a21a3a404f1977ba4deab1` |
| `src/maisaka/reasoning_engine.py` | `c2f52a77a7092d4589957059434f86d4d8676be968c152b38a759f35f5454a0b` |
| `src/maisaka/builtin_tool/reply.py` | `c08799877e95b47199651933d0c32e957fcb53e92024d0ee695e7289c7268f07` |
| `src/chat/replyer/maisaka_generator_base.py` | `3c4971e316d6ab0fbcd73db43a2a9751312e414a1400fabeef9d2a6c508aa7e5` |
| `src/config/official_configs.py` | `94723a8e91634edfea6e916344eb9be2dae0d4e62055d32268c4e4580e41201d` |
| `src/chat/image_system/image_manager.py` | `538cc515f3f3e62da778afb1bc215ec4a4fb9d685461333373bba3bc150706e5` |
| `src/emoji_system/emoji_manager.py` | `980f0bc09e216df1c69f4e8c065ee18dbf6df4ad6656a1be2884a873b7f0cf20` |
| `src/chat/message_receive/message.py` | `aaa52fdd1e49f8ce48c83e6cf92c26b1e0e412e020ae0b4d9f11fb72de10010e` |
| `src/maisaka/memory/image_injector.py` | `6304535e4daabd1f23c4e2b4ac54edb0d1144935b529b98805862e7dde78ddd0` |
| `prompts/zh-CN/main/media/image_description.prompt` | `8a09a77d94e19e49fd65db6ebea7ccb15717365749c919e6ccbcec22ff1916ba` |
| `prompts/zh-CN/main/media/emoji_content_analysis.prompt` | `4d0d91dc76d337aa59b7cb409a0b9cbbe531bb5ff94a6d02e63ac89c5e352630` |
| `prompts/zh-CN/main/media/emoji_grouped_tags.prompt` | `98f06394536ebe09cae6d9c71351da384d4b6ae92ebdb483d2219f3e9784f54f` |
| `pytests/maisaka/test_emoji_attachment.py` | `37ced0356441f712f57b7fef9921d59b408e9f30d48d9cfbd132b27e8bfd2138` |
| `pytests/maisaka/test_deferred_images.py` | `6a796bddbdbcc63f852db6e536490f448ab559d449abba59e45410322c149a2c` |
