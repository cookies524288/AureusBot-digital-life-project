"""Web 与 QQ 通道及平台功能配置。"""

from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aureus.common.config_meta import FILE_ONLY_FIELD, meta_field
from aureus.common.config_types import (
    DEFAULT_QQ_INBOUND_EVENT_BACKPRESSURE_TIMEOUT_SECONDS,
    DEFAULT_QQ_INBOUND_EVENT_QUEUE_LIMIT,
    DEFAULT_WEB_INBOUND_QUEUE_LIMIT,
    DEFAULT_WEB_PORT,
)


class WebConfig(BaseModel):
    """网页通道的配置（aureus.toml 的 [web]，设计见 docs/10-decisions.md 的 D63、D53 第 5 条）。"""

    # 严格类型，理由同 SafetyConfig：端口写成字符串要报错，不悄悄转换。
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # 网页通道的总开关（D5）；关掉后 aureus chat 不启动网页服务。
    enabled: Annotated[
        bool,
        meta_field(
            "网页服务",
            "是否启动网页管理界面。",
            "web",
            order=252,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = True
    # 默认只监听本机 127.0.0.1；打开后监听局域网，手机才能用。
    # 局域网里是不加密的 HTTP，同一 Wi-Fi 下有人抓包能看到内容（D53 第 5 条）。
    allow_remote: Annotated[
        bool,
        meta_field(
            "局域网访问",
            "是否允许同一局域网内的其他设备访问网页。",
            "web",
            order=253,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = False
    # 监听端口。默认值是随手挑的、不常被占用的端口，占用了可以改；
    # 不许小于 1024：那一段在不少系统上需要管理员权限。
    port: Annotated[
        int,
        meta_field(
            "网页端口",
            "浏览器使用哪个端口连接网页服务。",
            "web",
            order=254,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = Field(default=DEFAULT_WEB_PORT, ge=1024, le=65535)
    # 登录状态的有效天数，从最后一次活动算起，每次请求续期（D63 第 7 条）。
    session_days: Annotated[
        int,
        meta_field(
            "登录有效期（天）", "从上次活动起，多少天没有访问网页就需要重新登录。", "web", order=255
        ),
    ] = Field(default=7, ge=1)
    # 登录失败限流（按 IP）：窗口内失败这么多次，就在锁定期内拒绝这个 IP 的登录（D63 第 7 条）。
    login_max_failures: Annotated[
        int,
        meta_field(
            "登录失败上限", "按来源 IP 分别统计，成功登录会清空该来源的失败记录。", "web", order=256
        ),
    ] = Field(default=7, ge=1)
    login_window_seconds: Annotated[
        int,
        meta_field("失败统计时段（秒）", "统计登录失败次数时回看最近多少秒。", "web", order=257),
    ] = Field(default=300, ge=1)
    login_lockout_seconds: Annotated[
        int,
        meta_field("登录锁定时长（秒）", "触发锁定后等待多少秒才能重新登录。", "web", order=258),
    ] = Field(default=30, ge=1)
    qq_avatars_enabled: Annotated[
        bool,
        meta_field(
            "平台会话 QQ 头像",
            "只通过服务端读取获准会话的 QQ 头像；关闭后显示像素头像。",
            "qq",
            group="scope",
            order=268,
        ),
    ] = True
    incremental_updates_enabled: Annotated[
        bool,
        meta_field(
            "网页增量更新",
            "通过事件与增量读取更新聊天和时间线，避免反复重新加载完整列表。",
            "web",
            order=70,
        ),
    ] = True
    # D310：所有设备共享同一激活材质包，网页可即时切换。
    theme_pack: Annotated[str, FILE_ONLY_FIELD] = Field(
        default="builtin-warm-paper", pattern=r"^[a-z0-9][a-z0-9-]{0,63}$"
    )
    # 跨请求总览运行快照；默认关闭，维护员验收后显式启用（D261）。
    overview_snapshot_cache_enabled: Annotated[bool, FILE_ONLY_FIELD] = False
    inbound_queue_limit: Annotated[
        int,
        meta_field(
            "网页私聊等候上限",
            "所有网页共享，满载时拒收新消息。10–5000 条，0 表示不限制队列长度。QQ 和终端不受影响。",
            "web",
            order=259,
        ),
    ] = Field(default=DEFAULT_WEB_INBOUND_QUEUE_LIMIT, ge=0, le=5000)
    # 事件循环超过这么多秒没有响应时记录调用栈；0 关闭看门狗（D203 第 6 条）。
    # 两个循环共用这个值：网页线程和心跳所在的循环。
    loop_stall_log_seconds: Annotated[
        float,
        meta_field(
            "事件循环卡顿日志",
            "网页或心跳事件循环超过该秒数没有响应时，记录卡顿时长和调用栈。"
            "0 关闭日志，范围 0.1–10 秒。"
            "重启后生效。",
            "web",
            order=260,
        ),
    ] = Field(default=0.5, ge=0, le=10)

    @field_validator("loop_stall_log_seconds")
    @classmethod
    def check_loop_stall_log_seconds(cls, seconds: float) -> float:
        """只允许关闭或设置至少 0.1 秒；太小的值会把正常调度也记成卡顿。"""
        if 0 < seconds < 0.1:
            raise ValueError("loop_stall_log_seconds 须为 0 或 0.1 到 10")
        return seconds

    @field_validator("inbound_queue_limit")
    @classmethod
    def check_inbound_queue_limit(cls, limit: int) -> int:
        """只允许关闭或设置至少十条待处理消息。"""
        if 0 < limit < 10:
            raise ValueError("网页入站上限须为 0 或 10 到 5000")
        return limit


class QzoneConfig(BaseModel):
    """独立的 QQ 空间开关与行动配额。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    enabled: Annotated[
        bool,
        meta_field(
            "启用 QQ 空间",
            "开启后按下方权限和预算处理 QQ 空间动态。",
            "qq",
            group="qzone",
            effect="live",
            order=1,
        ),
    ] = True
    browse_enabled: Annotated[
        bool,
        meta_field("允许浏览", "允许查看空间动态。", "qq", group="qzone", effect="live", order=2),
    ] = True
    like_enabled: Annotated[
        bool,
        meta_field(
            "允许动态点赞",
            "允许给空间动态点赞，受每日额度限制。",
            "qq",
            group="qzone",
            effect="live",
            order=3,
        ),
    ] = True
    comment_enabled: Annotated[
        bool,
        meta_field(
            "允许自主评论和回复",
            "有话想说时可直接评论或回复，两者共用评论额度和冷却时间。",
            "qq",
            group="qzone",
            effect="live",
            order=4,
        ),
    ] = True
    post_enabled: Annotated[
        bool,
        meta_field(
            "允许自主发说说和删帖",
            "会公开发布说说，好友筛选不能限制读者。只能删除平台已确认由自己发布的说说，"
            "删帖尝试间隔 60 秒，不占用或返还发帖额度。关闭后也不能删帖。",
            "qq",
            group="qzone",
            effect="live",
            order=5,
        ),
    ] = True
    bot_work_directory: Annotated[
        str,
        meta_field(
            "AI伙伴个人工作目录",
            "填写运行 Aureus 的本机绝对目录。保存并重启后，在 Gallery "
            "子目录手动放入可公开发布的图片。留空关闭图库。",
            "qq",
            group="qzone",
            order=6,
        ),
    ] = ""
    browse_cooldown_seconds: Annotated[
        int,
        meta_field(
            "浏览冷却（秒）",
            "两次访问的最短间隔。0 表示无需等待，翻页不受影响。",
            "qq",
            group="qzone",
            effect="live",
            order=7,
        ),
    ] = Field(default=0, ge=0, le=86400)
    post_cooldown_seconds: Annotated[
        int,
        meta_field(
            "发帖冷却（秒）",
            "两次发帖之间至少要等待多少秒。",
            "qq",
            group="qzone",
            effect="live",
            order=8,
        ),
    ] = Field(default=21600, ge=600, le=604800)
    comment_cooldown_seconds: Annotated[
        int,
        meta_field(
            "评论冷却（秒）",
            "两次评论之间至少要等待多少秒。",
            "qq",
            group="qzone",
            effect="live",
            order=9,
        ),
    ] = Field(default=1800, ge=60, le=86400)
    max_browses_per_day: Annotated[
        int,
        meta_field(
            "每日浏览上限",
            "按访问次数计算，翻页不另计。-1 表示不限，0 表示禁止浏览。",
            "qq",
            group="qzone",
            effect="live",
            order=10,
        ),
    ] = Field(default=-1, ge=-1, le=48)
    max_posts_per_day: Annotated[
        int,
        meta_field(
            "每日发帖上限",
            "只统计平台确认的发帖，0 禁止发帖，仍可删除自己的说说。",
            "qq",
            group="qzone",
            effect="live",
            order=11,
        ),
    ] = Field(default=1, ge=0, le=10)
    max_comments_per_day: Annotated[
        int,
        meta_field(
            "每日评论上限",
            "评论和回复共用，0 表示禁止。",
            "qq",
            group="qzone",
            effect="live",
            order=12,
        ),
    ] = Field(default=5, ge=0, le=50)
    max_likes_per_day: Annotated[
        int,
        meta_field(
            "每日动态点赞上限",
            "点赞和取消点赞合计次数，0 表示禁止。",
            "qq",
            group="qzone",
            effect="live",
            order=13,
        ),
    ] = Field(default=15, ge=0, le=100)
    allowed_friend_account_ids: Annotated[
        tuple[Annotated[str, Field(pattern=r"^[1-9][0-9]{0,19}$")], ...],
        meta_field(
            "浏览和互动的好友范围",
            "空名单允许所有符合条件的好友。只影响浏览、点赞、评论和回复，不限制发帖读者。",
            "qq",
            group="qzone",
            effect="live",
            order=14,
        ),
    ] = ()

    @field_validator("bot_work_directory")
    @classmethod
    def check_bot_work_directory(cls, value: str) -> str:
        """空值停用图库，填写时只接受运行主机上的本地绝对路径。"""
        directory = value.strip()
        path = Path(directory)
        if directory and (
            "\0" in directory or not path.is_absolute() or path.drive.startswith("\\\\")
        ):
            raise ValueError("AI伙伴个人工作目录须填写本机绝对路径，或留空关闭公开图库")
        return directory


class QQConfig(BaseModel):
    """QQ 正向 WebSocket 的部署参数（路线图 3.6）"""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)

    enabled: Annotated[
        bool,
        meta_field(
            "启用 QQ 通道",
            "决定启动时是否连接 QQ 网关收发消息。",
            "qq",
            group="connection",
            order=262,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = False
    inbox_media_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    inbox_media_max_bytes: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=8 * 1024 * 1024, ge=1, le=8 * 1024 * 1024
    )
    inbox_media_total_megabytes: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=1024, ge=1, le=1024 * 1024
    )
    media_retention_days: Annotated[int, FILE_ONLY_FIELD] = Field(default=30, ge=0, le=3650)
    avatar_cache_hours: Annotated[int, FILE_ONLY_FIELD] = Field(default=24, ge=1, le=8760)
    avatar_negative_seconds: Annotated[int, FILE_ONLY_FIELD] = Field(default=300, ge=1, le=86400)
    endpoint: Annotated[
        str,
        meta_field(
            "QQ 网关地址",
            "程序主动连接的 QQ 网关 WebSocket 服务地址。",
            "qq",
            group="connection",
            order=263,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = ""
    account_id: Annotated[
        str,
        meta_field(
            "QQ 机器人账号",
            "用于确认网关登录账号与当前配置一致的 QQ 号。",
            "qq",
            group="connection",
            order=264,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = Field(default="", pattern=r"^(?:[1-9][0-9]{0,19})?$")
    # 不写 = 所有群和私聊；填写后只允许该群和本人普通私聊（D136）。
    allowed_group_id: Annotated[
        str | None,
        meta_field(
            "允许的 QQ 群（可选）",
            "不填时这项不限制群聊和私聊。填写后仅允许指定群、来自该群的临时会话"
            "和本人普通私聊。账号和测试群等限制仍生效。",
            "qq",
            group="scope",
            order=265,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = Field(default=None, pattern=r"^[1-9][0-9]{0,19}$")
    token_key: Annotated[str, FILE_ONLY_FIELD] = Field(
        default="", pattern=r"^(?:AUREUS_KEY_[A-Z0-9_]+)?$"
    )
    profile_like_enabled: Annotated[bool, FILE_ONLY_FIELD] = True
    profile_like_max_per_target_per_day: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=10, ge=1, le=20
    )
    profile_like_max_total_per_day: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=50, ge=1, le=500
    )
    action_timeout_seconds: Annotated[
        float,
        meta_field(
            "QQ 操作超时（秒）",
            "向 QQ 网关发起一次操作后，最多等待多少秒取得响应。",
            "qq",
            group="connection",
            order=266,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = Field(default=10.0, gt=0, le=120)
    reconnect_seconds: Annotated[
        float,
        meta_field(
            "QQ 重连等待（秒）",
            "与 QQ 网关断开或连接失败后，等待多久再连接。",
            "qq",
            group="connection",
            order=267,
            readonly_reason="此项只能在本机配置文件修改。",
        ),
    ] = Field(default=5.0, gt=0, le=120)
    inbound_event_queue_limit: Annotated[int, FILE_ONLY_FIELD] = Field(
        default=DEFAULT_QQ_INBOUND_EVENT_QUEUE_LIMIT, ge=1
    )
    inbound_event_backpressure_timeout_seconds: Annotated[float, FILE_ONLY_FIELD] = Field(
        default=DEFAULT_QQ_INBOUND_EVENT_BACKPRESSURE_TIMEOUT_SECONDS, gt=0
    )
    chat_actions_enabled: Annotated[
        bool,
        meta_field(
            "QQ 原生聊天动作",
            "允许在获准会话发原生表情、贴表情、戳一戳、撤回自己的消息、发素材、重发原图、复读、"
            "名片点赞和打开私聊。禁言、解除禁言、踢人及拒绝再入群默认关闭，需在群会话设置单独授权。"
            "关闭此项会停用全部原生动作，但保留群授权。",
            "qq",
            group="actions",
            order=269,
        ),
    ] = True
    poke_response_enabled: Annotated[
        bool,
        meta_field(
            "回应戳一戳",
            "收到平台通知有人戳了自己时，允许判断是否回应。",
            "qq",
            group="actions",
            effect="live",
            order=270,
        ),
    ] = True
    poke_cooldown_seconds: Annotated[
        float,
        meta_field(
            "戳一戳冷却（秒）",
            "同一会话面对同一个人时，限制发戳与回应被戳的频率，避免反复打扰。",
            "qq",
            group="actions",
            effect="live",
            order=271,
        ),
    ] = Field(default=60.0, gt=0, le=3600)
    follow_recall_enabled: Annotated[
        bool,
        meta_field(
            "原消息撤回时跟撤",
            "默认关闭。只有平台通知原消息已撤回，才尝试撤掉自己直接关联且已送达的回复。",
            "qq",
            group="actions",
            effect="live",
            order=272,
        ),
    ] = False
    friend_request_mode: Annotated[
        Literal["off", "manual", "auto", "accept_all"],
        meta_field(
            "好友申请",
            "手动模式只记录申请，请到 QQ 处理。自主判断会调用模型，"
            "全部通过会直接添加符合条件的好友。",
            "qq",
            group="requests",
            choice_labels={
                "off": "关闭",
                "manual": "手动处理",
                "auto": "自主判断",
                "accept_all": "全部通过",
            },
            effect="live",
            order=321,
        ),
    ] = "off"
    group_invitation_mode: Annotated[
        Literal["off", "manual", "auto"],
        meta_field(
            "入群邀请",
            "只处理邀请本账号加入群聊的请求。手动模式只记录邀请，请到 QQ 处理。"
            "自主判断会调用模型。",
            "qq",
            group="requests",
            choice_labels={"off": "关闭", "manual": "手动处理", "auto": "自主判断"},
            effect="live",
            order=322,
        ),
    ] = "off"

    @model_validator(mode="after")
    def check_endpoint(self) -> "QQConfig":
        """启用时要求明确的账号与端点。凭据只由密钥接口读取"""
        if not self.enabled:
            return self
        try:
            url = urlsplit(self.endpoint)
            port = url.port
        except ValueError:
            raise ValueError("QQ 通道的 WebSocket 端点无效") from None
        if (
            not self.account_id
            or not url.hostname
            or url.scheme not in ("ws", "wss")
            or url.username is not None
            or port == 0
            or "?" in self.endpoint
            or "#" in self.endpoint
            or any(character.isspace() for character in self.endpoint)
        ):
            raise ValueError("QQ 通道需要账号和不含凭据、查询参数或片段的 WebSocket 端点")
        if url.scheme == "ws" and url.hostname not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("QQ 的 ws 端点仅限回环地址，远程端点使用 wss")
        return self
