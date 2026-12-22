"""Deterministic reference-plan checks; never invokes a model or rewrites user text."""

from __future__ import annotations

import re

from productflow_backend.domain.errors import BusinessValidationError

UNAVAILABLE_IMAGE = re.compile(
    r"(?:按|照|参考|参照|如|复刻)\s*(?:第?\s*[2-9二三四五六七八九]\s*[张幅]?\s*图|图\s*[2-9二三四五六七八九]|目标图|效果图)"
    r"|(?:refer\s+to|as\s+in|follow|match)\s+(?:image\s*[2-9]|the\s+(?:target|reference)\s+image)"
    r"|data:image/|file://|https?://|[A-Za-z]:[\\/]",
    re.IGNORECASE,
)


def validate_reference_plan(copy: str, prompt: str, limit: int) -> None:
    if not prompt.strip():
        raise BusinessValidationError("画面提示词不能为空；草稿仍可保存")
    if max(len(copy), len(prompt)) > limit:
        raise BusinessValidationError(f"文案或画面提示词超过 {limit} 字符；请缩短后确认，原草稿已保留")
    if UNAVAILABLE_IMAGE.search(prompt):
        raise BusinessValidationError("请将图片指代、路径或链接改为独立画面描述；首图不会接收目标图")


def confirmation_warnings(copy: str, prompt: str) -> list[str]:
    warnings = []
    no_text = r"无(?:宣传)?文字|不(?:要|含|添加)文字|no\s+text|text[- ]free"
    if copy.strip() and re.search(no_text, prompt, re.IGNORECASE):
        warnings.append("文案有内容，但画面提示词要求无字；图片文字将以文案字段为准。")
    quoted = re.findall(r"(?:标题|文案|排印|文字|title|caption)\s*[:：为是]?\s*[“「\"]([^”」\"]+)[”」\"]", prompt, re.I)
    if any(text.strip() and text not in copy for text in quoted):
        warnings.append("画面提示词引用了文案字段中没有的文字；请核对，最终图片文字以文案字段为准。")
    return warnings
