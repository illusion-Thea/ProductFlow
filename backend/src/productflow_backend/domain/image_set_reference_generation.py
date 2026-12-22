"""Versioned compiler for a confirmed standalone reference plan."""

from __future__ import annotations

import json

from productflow_backend.domain.image_set_reference import validate_reference_plan

REFERENCE_COMPILER = "reference_rebuild_v1"
LANGUAGES = {"zh": "中文", "ms": "马来语", "id": "印度尼西亚语", "fil": "菲律宾语"}


def reference_edit_prompt(*, copy: str, prompt: str, language: str) -> str:
    if not prompt.strip():
        from productflow_backend.domain.errors import BusinessValidationError

        raise BusinessValidationError("请填写本次修改提示词")
    return "\n\n".join([
        "第一张输入是用户明确选中的完整成图，是本次修改基准；第二张是必须保留的主商品原图，"
        "其余输入仅为同一商品的补充依据。只修改下述要求涉及的内容，未要求改变的构图、光线、背景和细节应保留。"
        "商品事实只来自第二张及之后的商品原图，不从生成图推断未展示结构、性能或认证。"
        "保持商品形态、比例、材质外观、颜色与关键结构。人物须为虚构成年人，不复制真人身份。",
        f"本次准确修改提示词：\n{prompt}",
        f"最终文案语言：{LANGUAGES[language]}。准确呈现下列文案，保留原文和换行，不翻译、扩写或替换。"
        "文案字段是唯一最终文字来源；为空则去除宣传文字。它优先于修改提示词中的其他文字示例。"
        f"\n最终文案（JSON 字符串）：{json.dumps(copy, ensure_ascii=False)}",
    ])


def reference_prompt(*, copy: str, prompt: str, language: str) -> str:
    validate_reference_plan(copy, prompt, 100000)
    text_rule = (
        "准确呈现下列最终文案，保留原文和换行，不翻译、扩写或替换文字。"
        if copy.strip() else "本图不添加宣传文字、标题、标语、水印或虚构品牌文字。"
    )
    return "\n\n".join([
        "生成一张完整商品图片。第一张输入是必须保留的商品原图，其余输入（如有）仅是同一商品的补充依据。"
        "保持商品形态、比例、材质外观、颜色和关键结构；未知背面、内部或性能不可凭空当成事实。"
        "画面人物如需出现须为虚构成年人，不复制参考资料中的真人身份。",
        f"已确认的独立画面方案：\n{prompt}",
        f"图片文案语言：{LANGUAGES[language]}。{text_rule}"
        "文案字段是唯一最终图片文字来源，优先于画面方案中其他文字示例或无字指令。"
        f"\n最终文案（JSON 字符串）：{json.dumps(copy, ensure_ascii=False)}",
    ])
