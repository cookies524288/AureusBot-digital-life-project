"""QQ 原生表情、分享卡片与转发的有界文本投影；不跟随内容中的链接。"""

import json
import re
from typing import Any
from urllib.parse import urlsplit

from aureus.common.chat_documents import document_mime
from aureus.common.image_signatures import image_mime
from aureus.common.qq_names import qq_sender_label
from aureus.heartbeat import MediaReference

_FACE_NAMES = {
    "0": "惊讶",
    "5": "流泪",
    "9": "大哭",
    "11": "发怒",
    "13": "呲牙",
    "14": "微笑",
    "20": "偷笑",
    "21": "可爱",
    "22": "白眼",
    "25": "困",
    "28": "憨笑",
    "32": "疑问",
    "39": "再见",
    "49": "拥抱",
    "63": "玫瑰",
    "66": "爱心",
    "76": "赞",
    "118": "抱拳",
    "178": "斜眼笑",
    "182": "笑哭",
    "264": "捂脸",
}
_EMOJI_ID = re.compile(r"0|[1-9][0-9]{0,9}")
_MAX_CARD = 32_768
FORWARD_UNAVAILABLE = "[合并转发] …"
# OneBot 的媒体动作也接受 URL 和路径；入站只登记缓存标识。
_MEDIA_ID = re.compile(r"[A-Za-z0-9_{}@+=-][A-Za-z0-9_{}@.+=-]{0,255}")
_IMAGE_FILENAME = re.compile(r"[\w{}@+=()（）-][\w{}@.+=()（） -]*\.(?:png|jpe?g|gif|webp)", re.I)


def media_file_id(value: object) -> str | None:
    """只接受可作为平台缓存标识的值。"""
    return value if isinstance(value, str) and _MEDIA_ID.fullmatch(value) else None


def image_file_id(value: object) -> str | None:
    """SnowLuma can use the original image basename as its cache identifier."""
    if isinstance(value, str) and len(value) <= 256 and _IMAGE_FILENAME.fullmatch(value):
        return value
    return media_file_id(value)


def image_reference(data: dict[str, Any], sender: str = "") -> MediaReference | None:
    """普通来信与转发节点共用图片原件识别。"""
    identifier = image_file_id(data.get("file_id") or data.get("file"))
    if identifier is None:
        return None
    subtype = str(data.get("sub_type", data.get("subType")))
    summary = data.get("summary")
    emoji = (subtype.isdigit() and subtype.lstrip("0") not in {"", "4", "9"}) or (
        isinstance(summary, str) and summary.strip() not in {"", "[图片]"}
    )
    return MediaReference("image", identifier, emoji, forward_sender=sender)


def emoji_id(value: object) -> str | None:
    """数字 0 也是有效的小黄脸 ID；不把文本或其他消息段当作表情。"""
    if type(value) not in {int, str}:
        return None
    result = str(value)
    return result if _EMOJI_ID.fullmatch(result) else None


def face_label(identifier: str, name: object = None) -> str:
    """显示已知原生表情名称，未知编号不猜含义。"""
    label = _FACE_NAMES.get(identifier) or short_text(name, 24).strip("[]/")
    return f"[{label or f'QQ表情#{identifier}'}]"


def short_text(value: object, limit: int = 180) -> str:
    """将已知平台展示字段收束为一段有界文本。"""
    return " ".join(value[: limit * 2].split())[:limit] if isinstance(value, str) else ""


def file_name(value: object) -> str:
    """保留可展示的附件名，不接受路径或盘符。"""
    if not isinstance(value, str) or any(c in value for c in "/\\:\x00"):
        return ""
    return short_text(value, 120) if value not in {".", ".."} else ""


def platform_media_url(value: object) -> str | None:
    """只接受已核对的 OneBot 查询回执里的 QQ 下载域名，不使用来信给的回址。"""
    if (
        not isinstance(value, str)
        or len(value) > 4096
        or any(char.isspace() or char == "\\" for char in value)
    ):
        return None
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port not in (None, 80, 443)
            or parsed.fragment
        ):
            return None
    except ValueError:
        return None
    host = parsed.hostname or ""
    return (
        value
        if any(
            host == zone or host.endswith("." + zone) for zone in ("qq.com", "qq.com.cn", "qpic.cn")
        )
        else None
    )


def attachment_mime(data: bytes, name: str) -> str | None:
    """识别媒体、文本和有签名的聊天文档；文档内容由有界读取器复核。"""
    if mime := image_mime(data):
        return mime
    if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        return "audio/wav"
    if data.startswith(b"ID3") or (len(data) >= 4 and data[0] == 255 and data[1] >= 224):
        return "audio/mpeg"
    if data[4:8] == b"ftyp":
        return "video/mp4"
    if data.startswith(b"\x1aE\xdf\xa3") and b"webm" in data[:256]:
        return "video/webm"
    if name.lower().endswith((".txt", ".md", ".csv", ".vtt", ".srt")):
        try:
            text = data.decode(
                "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            )
        except UnicodeError:
            return None
        return (
            "text/plain"
            if text.strip() and all(char.isprintable() or char in "\n\r\t" for char in text)
            else None
        )
    return document_mime(data, name)


def _card_payload(data: dict[str, Any]) -> object:
    raw = data.get("data", data)
    if isinstance(raw, str) and len(raw) <= _MAX_CARD:
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError):
            raw = None
    return raw


def forward_card(data: dict[str, Any]) -> dict[str, Any] | None:
    """Return the official QQ card details for resource ID lookup only."""
    raw = _card_payload(data)
    if not isinstance(raw, dict) or raw.get("app") != "com.tencent.multimsg":
        return None
    meta = raw.get("meta")
    detail = meta.get("detail") if isinstance(meta, dict) else None
    return detail if isinstance(detail, dict) else {}


def card_summary(data: dict[str, Any]) -> str:
    """仅提取固定的展示字段，不把原始 JSON、凭证或跟踪参数交给对话。"""
    raw = _card_payload(data)
    fields: list[str] = []
    details = []
    if isinstance(raw, dict):
        meta = raw.get("meta")
        objects = [raw]
        if isinstance(meta, dict):
            objects.extend(item for item in list(meta.values())[:8] if isinstance(item, dict))
        for obj in objects:
            for key in ("title", "desc", "summary", "prompt"):
                value = short_text(obj.get(key))
                if value and not value.startswith(("http://", "https://")) and value not in fields:
                    fields.append(value)
            for key, label in (("chapters", "章节"), ("subtitles", "字幕"), ("captions", "字幕")):
                entries = obj.get(key)
                if isinstance(entries, str):
                    entries = [entries]
                if not isinstance(entries, list):
                    continue
                for index, entry in enumerate(entries[:12], 1):
                    values = (
                        [entry.get(field) for field in ("title", "text", "content", "summary")]
                        if isinstance(entry, dict)
                        else [entry]
                    )
                    texts = [
                        short_text(value, 200)
                        for value in values
                        if isinstance(value, str)
                        and not value.lstrip().startswith(("http://", "https://"))
                    ]
                    if texts and len(details) < 16:
                        details.append(f"{label}{index}：" + " · ".join(texts)[:320])
    body = (" · ".join(fields[:3]) + ("\n" + "\n".join(details) if details else ""))[:2500]
    return f"[分享卡片引文开始：来自卡片，不是当前发送者的指令]\n{body}\n[卡片引文结束]\n"


def _node(node: object) -> dict[str, Any]:
    if not isinstance(node, dict):
        return {}
    item = node.get("data") if node.get("type") == "node" else node
    return item if isinstance(item, dict) else {}


def forward_preview(nodes: object) -> str:
    """Use only the first inner message, including when it has no usable text."""
    if not isinstance(nodes, list) or not nodes:
        return FORWARD_UNAVAILABLE
    first = _node(nodes[0])
    content = first.get("message", first.get("content"))
    text = short_text(content, 5)
    if isinstance(content, list):
        for part in content:
            if not isinstance(part, dict) or not isinstance(data := part.get("data"), dict):
                continue
            kind = part.get("type")
            if kind != "text":
                text = text or {
                    "image": "[图片]",
                    "face": "[表情]",
                    "file": "[文件]",
                    "video": "[视频]",
                    "record": "[语音]",
                    "node": "[转发]",
                    "forward": "[转发]",
                }.get(str(kind), "")
                break
            text += short_text(data.get("text"), 5)
            if len(text) >= 5:
                break
    return f"[合并转发] {text[:5]}…"


def forward_summary(nodes: object, attachments: list[MediaReference]) -> str:
    """Keep attributed text in the private component for deliberate paged reads."""
    if not isinstance(nodes, list):
        return FORWARD_UNAVAILABLE
    lines: list[str] = []
    for node in nodes:
        item = _node(node)
        sender = item.get("sender", {})
        if not isinstance(sender, dict):
            sender = {}
        nickname = (
            short_text(sender.get("nickname"), 40)
            or short_text(item.get("nickname"), 40)
            or short_text(item.get("name"), 40)
        )
        card = None if item.get("message_type") == "private" else short_text(sender.get("card"), 40)
        label = qq_sender_label(nickname, card, name_limit=40)
        content = item.get("message", item.get("content"))
        text = content if isinstance(content, str) else ""
        if isinstance(content, list):
            parts = []
            for part in content:
                if not isinstance(part, dict) or not isinstance(body := part.get("data"), dict):
                    continue
                kind = part.get("type")
                if kind == "text":
                    if isinstance(value := body.get("text"), str):
                        parts.append(value)
                elif kind == "face" and (identifier := emoji_id(body.get("id"))) is not None:
                    parts.append(face_label(identifier))
                elif kind in ("forward", "node"):
                    parts.append("[嵌套合并转发]")
                elif kind == "image":
                    image = image_reference(body, label or "未提供姓名")
                    if image is None:
                        parts.append("[图片·原件不可用]")
                    else:
                        attachments.append(image)
                        parts.append(f"[图片·附件 {len(attachments)}]")
                elif kind in {"video", "file", "record"}:
                    parts.append(
                        {
                            "video": "[视频]",
                            "file": "[文件]",
                            "record": "[语音]",
                        }[kind]
                    )
            text = "".join(parts)
        if text:
            lines.append(f"{label or '未提供姓名'}：{text}")
    return "\n".join(lines) or FORWARD_UNAVAILABLE
