"""Default creative context for independent image sets, not live marketplace research."""

from productflow_backend.domain.image_sets import ImageSetDraft


def creative_context(draft: ImageSetDraft) -> dict:
    markets = {"ID": "印度尼西亚", "MY": "马来西亚", "PH": "菲律宾"}
    platforms = {
        "TikTok Shop": "生活感与自然动作，近中景清晰展示上身效果，短标题突出一个购买理由。",
        "Shopee": "清晰直接的商品展示、易扫读的利益点与局部说明，突出穿着与结构。",
        "Lazada": "简洁精致的商品摄影、清楚的信息层级，兼顾上身效果与品质细节。",
    }
    return {
        "category": "内衣 / 哺乳文胸；根据商品图片与用户信息细化款式，若素材为其他品类则按实际商品策划",
        "market": draft.market,
        "market_name": markets[draft.market],
        "reference_source": "内置创意默认值，未采集平台热销数据",
        "model_direction": (
            f"面向{markets[draft.market]}消费者的自然日常电商摄影；使用虚构成年模特，"
            "年龄气质与受众相符，姿态舒展，重点展示合体程度和商品穿着轮廓。"
            "不得依据地区固定人物种族、肤色或宗教服饰，不复制素材人物的面孔；"
            "统一模特风格即可，无需全套同一张脸。"
        ),
        "platform_direction": platforms[draft.platform],
    }
