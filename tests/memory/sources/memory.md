# 长期记忆的上游对照基准

这组基准用于核对记忆写入、检索和证据归属。参考源码为 MaiBot 1.4.8（GPL-3.0）及其包含的 A_Memorix 2.0.0（AGPL-3.0）。参考快照没有可用的 Git 提交号，文件版本以文末清单为准。`LICENSE-MAIBOT-GPL.md` 中的额外授权指向 MaiBot，其他项目对 A_Memorix 的许可标注不随之改变。逐项来源、对应符号及修改说明见[第三方清单](../../../THIRD_PARTY.md)。

## 移植对照

| 核对内容 | 上游入口 | Aureus 的对照方式 |
|---|---|---|
| 写入触发与事实筛选 | `src/services/memory_flow_service.py` 中的 `_can_trigger` 与 `_parse_fact_items` | `v2_reference.py` 以固定时间、窗口和脚本化提取结果复现触发条件。对象数组去重并过滤过短的事实。 |
| 摘要与事实标识 | `src/A_memorix/core/utils/summary_importer.py` 中的 `_normalize_summary_facts` | 校验文本事实，拒绝重复的事实标识。新摘要还需关联已核实的原始消息。 |
| 稀疏检索 | `src/A_memorix/core/retrieval/sparse_bm25.py` 中的 `_tokenize`、`_match_tokens`、`_build_match_query` | 通过结巴分词和 SQLite FTS5 内存表检查查询构造、命中和删除。 |
| 会话窗口与候选范围 | `src/maisaka/memory/heuristic_injector.py` 中的 `build_injection_message`、`_search_related_memory` 和 `_is_hit_allowed` | 固定参与者、窗口、目标和原文。分别比较预置内容与从合成消息提取的内容，保留来源和时间约束。 |
| 画像、事件与生命周期 | `src/A_memorix/core/utils/` 下的 `episode_*`、`person_profile_service.py`、`profile_*` 和 `memory_lifecycle_policy.py` | 清单包含实现与测试参考。实际纳入的部分及其归属以第三方清单为准。 |

## 测试范围

在仓库根目录运行 `uv run --no-sync python -m pytest -q tests/memory/test_v2_reference.py`。测试使用 `tests/memory/v2_cases.py` 的合成材料，无需安装 MaiBot 或调用外部模型。

测试分别按上游默认设置、显式开启和扩大候选数三种配置运行。每组配置使用相同的 52 个查询。

- 短期信息、说话者、主题、事实变化和事件各 8 个。评分同时检查来源、主体、时间和排名。
- 错误归属、缺失、过期和排除各 3 个。这些查询作为对照，检查系统是否错误地召回了本应排除的内容。

这组基准测量组件在固定输入下的表现。真实对话质量评估和系统消融实验仍待完成。

相关清单包括[即时媒体](media.md)、[图片记忆](images.md)和[视觉请求](vision.md)。

## 核对方法

离线测试校验公开清单的顺序、数量和摘要。要核对上游原件，先准备适用版本的源码副本。将 PowerShell 变量 `$ReferenceRoot` 设为该副本的根目录，在 Aureus 仓库根目录运行以下命令。脚本按字节检查四份清单，不执行上游代码。

```powershell
foreach ($file in 'memory', 'media', 'images', 'vision') {
    $rows = Get-Content -LiteralPath "tests/memory/sources/$file.md" -Encoding UTF8
    foreach ($row in $rows) {
        if ($row -match '^\| `([^`]+)` \| `([a-f0-9]{64})` \|$') {
            $path = Join-Path $ReferenceRoot $Matches[1]
            $expected = $Matches[2]
            if ((Get-FileHash -LiteralPath $path -Algorithm SHA256 -ErrorAction Stop).Hash -ne $expected) {
                throw "文件摘要不匹配 $($Matches[1])"
            }
        }
    }
}
```

## 文件摘要

共 43 个文件。路径以 MaiBot 1.4.8 源码根目录为基准，SHA-256 按原始字节计算，含换行符。

| 上游相对路径 | SHA-256 |
|---|---|
| `pyproject.toml` | `f28dbaaaca1730c4f92e878fb1d69d971713c9cae424dbeb235d28f227b84306` |
| `LICENSE` | `3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986` |
| `src/A_memorix/__init__.py` | `bd48cbb647fc38a0e383f967ee22c5cdeee6096c3ae41665e247be49a28f2fe0` |
| `src/A_memorix/LICENSE` | `7f8f48e4266aa8fd3033dfaa4bb7f6e83a60c6e099f82d4959b81de90e67cd8f` |
| `src/A_memorix/LICENSE-MAIBOT-GPL.md` | `c28218567027b036e04e3c4066f87dd2dd5d605d3876911f7d6d695ababa8885` |
| `src/config/official_configs.py` | `94723a8e91634edfea6e916344eb9be2dae0d4e62055d32268c4e4580e41201d` |
| `src/services/memory_flow_service.py` | `3985fb3497888c6ce399cd1a1d0386fd6e8ac400425d203f1372b582c800a760` |
| `src/A_memorix/core/utils/summary_importer.py` | `b1759050c8b4ea0841bb48fc67ee404e2260333d2a8d30469059bd8fbc0fe6e5` |
| `src/A_memorix/core/utils/summary_identity.py` | `aa417f2c6fbe6b94ae4e9e2ceda12a86f0e47d8188b6aab00072011d5d56803e` |
| `src/A_memorix/core/utils/fact_deduplication.py` | `f4872c6e95092ed8f01dd36e10c521cc5faa7c4ee3ced0faf3633e4b6391cc4f` |
| `prompts/zh-CN/main/memory/a_memorix_chat_summary.prompt` | `09fcdcea7733a53fb0d6987ae70b4dd6246dc42c2173a2659d851e8e52814429` |
| `prompts/zh-CN/main/memory/a_memorix_fact_deduplication.prompt` | `74dfe7f69db60b6b214f83b020e5be49a9da206387527ca7dbf913e0a2d57f3a` |
| `src/maisaka/memory/heuristic_injector.py` | `f53d92f63338441f1fdd7aeb029a636e852a698f081d4bb61d84d26224c49339` |
| `prompts/zh-CN/instructions/memory/heuristic_memory_impression.prompt` | `8ac8e0f6e47ef1f55a685f5b57193112f152ab02334bacf7f9156d22152092f2` |
| `src/A_memorix/core/retrieval/sparse_bm25.py` | `f30e69ecdbc0f284466072428e167a4ff4bdfd3a4abf52c116a25091678c0631` |
| `src/A_memorix/core/retrieval/dual_path.py` | `69e69d1a581dcca2b682bb8efafdc86ac0287ad3ccbaf51828361393969b1701` |
| `src/A_memorix/core/retrieval/graph_relation_recall.py` | `f17f726136f1281b1356537c4f24c50c5c28e23f0af53f972f58b288b193fbc4` |
| `src/A_memorix/core/retrieval/score_calibration.py` | `311cc1a7db3f81911ddbc755fef3cc4c3b7ff9e86e13ef181f3ffeb7b2de8424` |
| `src/A_memorix/core/utils/search_postprocess.py` | `777b94c33ad94a77015724aec65407aee7134ccdae2ff18d0919007816ffc90c` |
| `src/A_memorix/core/utils/episode_service.py` | `3a40973547a7a7c37e702e1e2fdd1f307ae2eca5adca51f75466955e712684ca` |
| `src/A_memorix/core/utils/episode_segmentation_service.py` | `58a1305425415411ff8c23964f8fc580e5c0984732c17737523318b63dba5a20` |
| `src/A_memorix/core/utils/episode_retrieval_service.py` | `ae2478b6758474be6d030c7f698af9cd858ea3a759bf38dc0410667e64921633` |
| `src/A_memorix/core/utils/person_profile_service.py` | `79b71d846214ca9776cb8e2b4c07e1c2f7975c7f63ff07412368a700e9f99364` |
| `src/A_memorix/core/utils/profile_policy.py` | `37e1544365ef04fc5410c60132e8eb94ead56f4abc46f8fc058d061da527d7dd` |
| `src/A_memorix/core/utils/profile_evidence.py` | `09b45924ac12497868eedc49523495aa3464d6fd198f87597bb68567c3c8ea1c` |
| `src/A_memorix/core/utils/memory_lifecycle_policy.py` | `817da99c7f2d73921bc2699eef951dd1674c3bfbc5c7ead5c3c6b25280f6862f` |
| `pytests/A_memorix_test/test_memory_flow_service.py` | `2378103b362ba719daedf827791a0a70cefbe0a1f00babde32e97d9513e28ab1` |
| `pytests/A_memorix_test/test_memory_automation_identity_failures.py` | `1d2f7ae2fc8e564d2899f4c5e28c3a27e312768bda197ac56081a0ec081caebf` |
| `pytests/A_memorix_test/test_person_fact_verification.py` | `8c14871c92f6bd9668168078e226765c92b13c1e45332460c4e9a78d71b64d41` |
| `pytests/A_memorix_test/test_person_fact_cost_controls.py` | `ac0ccf271d0fa1adad3ca20539bbc8e731adc480efa657bdcf67b090bf10e838` |
| `pytests/A_memorix_test/test_summary_identity.py` | `e8fd067495f1a6dcd49ac7e838faef3293a710a1ce8c42f37a4c39f2ad274df3` |
| `pytests/A_memorix_test/test_summary_deduplication.py` | `5231d7f374039975b73c9f9fbca0200abd5b650a9fb5c893f7b00a7fa826b296` |
| `pytests/A_memorix_test/test_chat_summary_writeback_integration.py` | `eea07da6053948b8e4d0bb186f9bf93b93c7681421205211bdd725c9572b0632` |
| `pytests/A_memorix_test/test_fact_deduplication.py` | `53429164ce4a652f851de4263de7947639e8aad0f988c73523f168a14814099a` |
| `pytests/A_memorix_test/test_selected_memory_correction.py` | `7aa316c69f1cdf804a50fbf8f32a7674c5cd78b2f330ff88486492d3d0a407dd` |
| `pytests/A_memorix_test/test_sparse_warmup_backend.py` | `000018c95cb832c7b103efb8cce356bb1a0326686a4bc627e67787462a77330d` |
| `pytests/A_memorix_test/test_score_calibration.py` | `0205e8a3c83e08e20af3e96e626c90a848c8a103155e13308915c54e92f90ff6` |
| `pytests/A_memorix_test/test_dual_path_local_ppr.py` | `7257314acf994286033ea9ff6c834bcc7d646a0352adc1ce9ff68e5517fe6d4f` |
| `pytests/A_memorix_test/test_chat_summary_episode_incremental.py` | `6b1691871bde5eae5247e59df02f9f8c7aa58be13efd5487ad4e676cf583f159` |
| `pytests/A_memorix_test/test_episode_retrieval_service_strategy.py` | `40d241116f30fa5fcd0bd45f4041197204d82d39e92674b7570972e72721ec60` |
| `pytests/A_memorix_test/test_person_profile_service.py` | `e886b2364afb97228ed08214d369f9d85cead804fcca3518c73530bf418a7ad1` |
| `pytests/A_memorix_test/test_person_profile_evidence_version.py` | `5c0915ef02df9aeecea0c77d82144dcb26cac306f15c2e91339ae1df7058a613` |
| `pytests/A_memorix_test/test_memory_lifecycle_policy.py` | `ba51ff9449e58dc86c4fcb072299f5e2acb751292728e133862ea3d6d14c03f8` |
