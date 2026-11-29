# 3.138 器官候选合同

- 未挂载 `/organs`。使用模型页共享 `modelsOptions` 和 `queueModelsEdit`；每次更改有序链/参数都交一项编辑，不另建保存队列，不静默重试。内置但未配置的器官可从现有默认值建立，失效引用仍保留并标记。
- 从模型配置返回的兼容能力和协议过滤候选；思考等级取所有已启用绑定模型的交集，关闭仅在厂商地址和模型均符合已验证组合时可选。不支持的旧值不擅自改写。
- 逻辑连线仅来自服务端拓扑，不假造实时调用；拖动和键盘布局仅保存节点位置，不写模型配置。
- 器官卡复用 `PromptPreview`；配置已保存且没有失败的编辑时才能打开预览。仅实际规划器显示工具列表。
- 嵌入进度在进入编辑器或最近一次保存成功后读取；保存期间取消/隐藏旧统计，保存失败不显示旧计数。关闭编辑器取消未完成的读取。
- 进度指向精确字段 `language.recall_enabled` 与 `heartbeat.qq_emoji_visual_enabled`；由设置元数据选择分区并滚动聚焦，不按键名前缀猜测。
- 网页搜索设置入口进入「探索」的搜索服务字段；保留旧页的一轮来信处理说明。仅查看和定位，不调用搜索服务。
- 旧壳未改；与模型页共享队列、两页串行写入和最终路由切换必须经独立联合验收，不能用本候选代替。

候选复验：`npm ci --offline --no-audit --no-fund`、`npm test`、`npm run build`；在仓库根运行 `uv run pytest tests/web/test_console_organs_candidate.py tests/web/test_inbox_candidate_browser.py -k 'organs or runtime_config_search or qq_settings_from_platform' -q -s`。浏览器合同使用临时配置、真实回环 API 和独立候选入口，不挂生产路由；发布构建留给后续串行整合。
