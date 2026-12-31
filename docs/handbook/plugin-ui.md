# 插件界面开发指南

[开发手册](README.md) · [控制台扩展](frontend.md#插件与宿主) · [后端权限](backend.md#插件运行与授权)

插件用 JSON 声明页面、面板、命令和所需数据。宿主校验描述文件，绘制控件，处理键盘焦点、主题和动效。创建静态页只需两个文件，无需构建前端或启动插件后端。声明式界面无权管理外部进程、扫码登录或发起任意 HTTP 请求。

## 创建阅读清单

在[数据目录](../14-user-data.md)的 `plugins/` 下新建空目录 `reading-list/`。先确认这个 ID 没有被其他插件占用，包括内置插件。把下面两个文件以 UTF-8 保存到新目录，JSON 中不要写注释。仓库的[完整示例](../../frontend/aureus-console/examples/reading-list/entry.json)还演示了怎样从插件面板跳转到清单。

`manifest.json`

```json
{
  "id": "reading-list",
  "name": "阅读清单",
  "version": "1.0.0",
  "apiVersion": "1",
  "compatibility": { "aureus": ">=0.0.1 <0.1.0" },
  "ui": {
    "host": "declarative",
    "entry": "entry.json",
    "permissions": []
  }
}
```

`entry.json`

```json
{
  "schemaVersion": 1,
  "routes": [{
    "id": "notes",
    "path": "/extensions/reading-list/notes",
    "template": "resource",
    "title": "阅读清单",
    "sections": [{
      "type": "facts",
      "title": "本周阅读",
      "items": [
        { "label": "已读", "value": "3 篇" },
        { "label": "待阅读", "value": "5 篇" }
      ]
    }]
  }],
  "navigation": [
    { "id": "notes", "label": "阅读清单", "route": "notes" }
  ]
}
```

打开「插件 → 已安装」，核对来源、版本、摘要和权限。确认软件包可信后启用它，点击插件进入设置。「阅读清单」应显示已读 3 篇、待阅读 5 篇。离开设置时卸载该插件的界面。

在窄窗口和深浅主题下，用键盘检查阅读顺序。也可以在设置中的[组件预览](frontend.md#组件预览)里切换三种插件模板和读取结果。预览使用本地示例，不会安装插件或授予权限。

- `id` 与目录名一致，首字符为小写英文字母或数字，后续允许小写英文字母、数字和连字符，全长最多 64 个字符。`compatibility.aureus` 填经过验证的 SemVer 版本范围。
- 路由作为设置页内的区块显示，不注册独立网址。为兼容已有软件包，声明路径必须位于 `/extensions/<插件 ID>` 或其子路径，各段遵守同样的 ID 规则。禁止查询参数、片段和末尾斜杠。
- `ui.entry` 是包内的相对路径，以 `.json` 结尾。文件和目录名可包含 ASCII 字母、数字、下划线、连字符和点，禁止以点结尾。不得使用链接、绝对路径或 `..` 越出包目录。

## 插件说明

在 `manifest.json` 顶层按需填写以下字段。旧包可以继续省略这些字段。有值时请填写非空文本。

| 字段 | 用途 | 限制 |
|---|---|---|
| `category` | 列表分类和筛选项，例如「阅读工具」 | 40 个字符 |
| `summary` | 在列表中简述插件的用途 | 500 个字符 |
| `author`、`license` | 作者和许可证 | 各 120 个字符 |
| `repository` | 详情中的 GitHub 仓库入口 | 仅接受 `https://github.com/所有者/仓库名`，不带查询参数或片段 |

在插件根目录放置 UTF-8 的 `README.md`，最多 64 KiB。详情页按 Markdown 排版，支持标题、强调、列表、引用、行内代码、代码块和表格。原始 HTML 按文字显示。文件缺失时仍可查看插件信息。文件过大、编码有误、内容嵌套过深或表格与段落过多时，详情会提示原因。清单和说明文件都参与整包摘要计算，改动后用户需要重新核对授权。

- **包内图片**使用 Markdown 图片语法，路径示例为 `./images/settings.png`。图片路径相对插件根目录，使用正斜杠，不能包含 `..`。登录后，控制台通过 `GET /api/plugins/{plugin_id}/readme-image` 读取图片，参数为来源 `source`、包摘要 `package_sha256` 和相对路径 `path`。支持 PNG、JPEG、GIF、WebP，单图最大 8 MiB、1600 万像素。
- **网络图片**可以使用完整的 HTTP 或 HTTPS 地址。滚动到图片附近时，浏览器会自动向图片站点发出请求，站点可以看到访问者的 IP 地址。图片请求不附带来源页地址。控制台会过滤指向自身、回环地址和常见内网地址的图片网址。过滤只检查网址中的主机名或 IP 地址，不能判断域名解析或重定向后的实际去向。点击图片可放大，按 Esc 关闭预览。
- **目录锚点**可以写成 `#快速开始`、`README.md#快速开始` 或 `./README.md#快速开始`。点击后在当前说明中定位标题，无需填写仓库。标题中的英文转为小写，空格换成短横线。例如 `Quick Start` 对应 `#quick-start`，第二个同名标题对应 `#quick-start-1`。找不到标题时保留目录文字。
- **网页链接**可写成 `[使用指南](https://example.org/guide)`。点击后桌面版会调用系统默认浏览器，网页版会另开标签页。填写 `repository` 后，点击 `docs/guide.md` 这样的相对链接可打开 GitHub 仓库默认分支中的文件。未提供仓库时保留链接文字。不要在链接里放入登录凭据。

## 描述文件契约

清单中的 `apiVersion` 是字符串 `"1"`，入口中的 `schemaVersion` 是整数 `1`。插件后端另有 API 版本和权限表。

宿主将省略的数组视为空数组。每个界面至少要有一个页面、面板、设置区或命令。同一数组内的 ID 和同一插件内的路由路径必须唯一。宿主按已校验的软件包确定插件归属，只解析包内引用。路由可以先引用再声明。

| 数组 | 每项必填字段 | 用途和约束 |
|---|---|---|
| `routes` | `id`、`path`、`template`、`title`、`sections` | 模板 `resource` 展示资料，`settings` 展示设置说明，`status` 展示状态。 |
| `navigation` | `id`、`label`、`route` | 当前插件设置页内的导航。`route` 指向本包路由 ID，每个目的地只出现一次。 |
| `panels` | `id`、`slot`、`title`、`sections` | 本插件设置页内的面板，仅支持 `slot: "plugins"`。 |
| `settings` | `id`、`label`、`sections` | 设置区中的只读内容。 |
| `commands` | `id`、`label`、`action` | 用户主动触发的命令。 |

`sections` 至少包含一个区块，不允许嵌套。每个区块的 `type` 决定其余字段。

| 类型 | 内容 |
|---|---|
| `facts` | 标题 `title` 和条目 `items`。每项包含 `label`，并从静态字符串 `value` 与只读绑定 `binding` 中二选一。 |
| `text` | 字符串 `text`。宿主按纯文本显示，标记不会解释成 HTML。 |
| `actions` | 数组 `items`，每项包含 `label` 和 `action`。 |

动作只能由用户触发。页面自带返回插件页的入口。宿主支持以下三种动作。

| 动作 | 结果 |
|---|---|
| `{"kind":"open_route","route":"notes"}` | 在当前插件设置页中定位到 ID 为 `notes` 的区块。 |
| `{"kind":"open_plugins"}` | 打开插件管理页。 |
| `{"kind":"refresh_status"}` | 刷新已获准读取的状态。 |

## 添加只读状态

将清单中的 `ui.permissions` 改为 `["console.read"]`，把以下数组中的两个对象追加到原路由的 `sections` 中。路由、路径和导航保持不变。

```json
[
  {
    "type": "facts",
    "title": "连接状态",
    "items": [
      { "label": "增量更新", "binding": "incremental_updates" }
    ]
  },
  {
    "type": "actions",
    "items": [
      { "label": "刷新状态", "action": { "kind": "refresh_status" } }
    ]
  }
]
```

`incremental_updates` 读取控制台状态中的布尔值。缺少这个字段时显示「不可用」，只有返回 `false` 时才显示「已关闭」。`refresh_status` 要求插件同时声明绑定和读取权限。当前不支持其他字段、查询、地址、自定义轮询和写操作。

更新版本，核对新摘要和权限后再确认。读取状态需要有效的登录会话，且插件界面已获授权并处于打开状态。读取被拒绝时，宿主关闭依赖该状态的插件界面，其他纯静态插件仍可用。关闭界面会注销相关内容并取消未完成的读取。要停止后端，还需停用软件包。

## 兼容性与故障排查

入口文件最大 128 KiB。每个顶层数组最多 32 项，每项最多 32 个区块，每个区块最多 64 个条目。标题和标签最长 80 个 Unicode 码点，正文和静态值最长 2,000 个。文本至少要有一个非空白字符。重复键、多余字段、无效引用、错误路径或不支持的版本会使整个界面注册失败。

| 现象 | 处理方法 |
|---|---|
| 此插件界面需要适配 | 旧 `react`、`iframe` 入口仅保留可识别的元数据。备份源码后在副本上迁移，保留用户文件与授权记录。宿主单独检查后端是否可以运行。 |
| 缺失字段或不支持的字段 | 按提示检查数组、下标和属性。删除 `style`、`className`、`html`、`component`、`url` 等额外键。 |
| 状态不可用 | 检查当前会话、权限和绑定名，通过宿主重试。 |
| 包已变更或发生冲突 | 刷新列表，重新检查来源、版本、摘要和权限。即使 ID 相同，也要重新核对授权。 |
| 插件界面未加载 | 确认插件已启用，进入该插件的设置页。会话过期时先重新登录。 |

宿主对内置、本地、导入和市场包使用相同的描述校验和渲染规则，各来源有独立的信任与启用条件。

迁移时，把组件改写成区块，把回调改成命名动作，把旧 `overview.cards` 改成 `plugins` 面板。从新版包移除可执行前端入口、样式、HTML、远程资源和浏览器运行依赖。主题包单独安装。重新加载控制台后，测试关闭、重开、停用以及读取期间撤销权限的情况。

## 扩展契约时的检查点

1. 在[清单解析](../../aureus/common/plugin_manifest.py)和[描述模型](../../aureus/common/plugin_description.py)核对服务端限制，在[激活接口](../../aureus/web/plugin_ui.py)核对包摘要和授权。
2. 对照前端 [parseDescription](../../frontend/aureus-console/src/plugins/description.ts)、[PluginManager](../../frontend/aureus-console/src/plugins/PluginManager.ts) 与 [PluginSections](../../frontend/aureus-console/src/plugins/PluginSections.tsx)，确认每个动作最少需要哪些数据、何时失效，以及无数据或请求出错时显示什么。
3. 补齐[共享用例](../../frontend/aureus-console/tests/plugin-descriptions.json)、[前端校验测试](../../frontend/aureus-console/src/plugins/description.test.ts)和[预览](../../frontend/aureus-console/src/plugins/gallery/PluginExamples.tsx)。宿主应先实现并审查新增能力。禁止让浏览器通过宿主任意读取包文件。界面权限只约束渲染和交互，本机运行的后端程序需要单独审查。
