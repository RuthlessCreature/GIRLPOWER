from __future__ import annotations

import argparse
import base64
import html
import json
import os
import re
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

try:
    import requests
except Exception:  # pragma: no cover - only needed for API publishing
    requests = None  # type: ignore[assignment]


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TOPICS = ROOT / "content_factory" / "topics_seed.jsonl"
DEFAULT_OUT_DIR = ROOT / "content_factory" / "packages"
DEFAULT_LLM_MODEL = (os.getenv("DEEPSEEK_MODEL") or os.getenv("OPENAI_MODEL") or "deepseek-chat").strip()
DEFAULT_LLM_BASE_URL = (
    os.getenv("DEEPSEEK_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "https://api.deepseek.com/v1"
).strip()
DEFAULT_LLM_API_KEY = (os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip()
DEFAULT_MINIMAX_BASE_URL = os.getenv("MINIMAX_BASE_URL", "https://api.minimax.io").strip()
DEFAULT_MINIMAX_IMAGE_MODEL = os.getenv("MINIMAX_IMAGE_MODEL", "image-01").strip()
DEFAULT_MINIMAX_TTS_MODEL = os.getenv("MINIMAX_TTS_MODEL", "speech-2.8-turbo").strip()
DEFAULT_MINIMAX_VOICE_ID = os.getenv("MINIMAX_VOICE_ID", "Chinese (Mandarin)_Warm_Bestie").strip()

PLATFORM_MODES = {
    "wechat": "official_draft_api_available",
    "douyin": "official_video_api_available_after_scope_approval",
    "xiaohongshu": "manual_publish_package_only",
    "zhihu": "manual_publish_package_only",
}

HARD_BAN = [
    "所有男人",
    "男人都",
    "所有女人",
    "女人都",
    "报复",
    "维权",
    "律师",
    "法律建议",
    "心理咨询",
    "心理治疗",
    "抑郁症",
    "药物",
    "自杀",
    "伤害自己",
    "伤害他人",
    "弄死",
]

ACTION_BAN = [
    "你应该",
    "你可以",
    "建议你",
    "请你",
    "你需要",
    "你必须",
    "立刻",
    "马上",
    "赶紧",
    "一定要",
    "操作步骤",
    "行动清单",
]

ABSOLUTE_BAN = [
    "永远",
    "绝对",
    "必然",
]

AI_TASTE_BAN = [
    "很多女性",
    "女性主体",
    "认知归位",
    "结构拆解",
    "长期模式",
    "默认规则",
    "识别信号",
    "被看见",
    "这不是单纯",
    "真正需要",
    "它背后",
    "我终于懂了问题不在我",
    "后来我慢慢想明白",
    "小事重复多了",
]

RANT_SLANG = [
    "NPD",
    "npd",
    "甩锅",
    "甩大锅",
    "背锅",
    "怨妇圣体",
    "真服了",
    "合着",
]

PUBLICATION_FORBIDDEN = {
    "xiaohongshu": [
        "未确认公开通用笔记发布 API；默认只生成待发布包，避免用非官方自动化触发风控。"
    ],
    "zhihu": [
        "知乎协议限制未经许可的自动化工具；默认只生成待发布包，避免自动登录或模拟发布。"
    ],
}


@dataclass(frozen=True)
class Topic:
    id: str
    pillar: str
    scene: str
    trigger: str
    structure: str
    reader_shift: str
    emotion: str
    eigs: int
    module: str
    boundary: str


@dataclass(frozen=True)
class SourceMaterial:
    id: str
    source: str
    text: str
    tags: list[str]


def _compact(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _plain(markdown: str) -> str:
    text = re.sub(r"`([^`]+)`", r"\1", markdown)
    text = re.sub(r"^#+\s*", "", text, flags=re.M)
    text = re.sub(r"[*_>#-]", "", text)
    return _compact(text)


def _safe_filename(text: str) -> str:
    text = re.sub(r'[<>:"/\\|?*]', "_", text)
    text = re.sub(r"\s+", "_", text).strip("._")
    return text or "untitled"


def _extract_json_object(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise
        value = json.loads(text[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("LLM response JSON must be an object")
    return value


def redact_material(text: str) -> str:
    text = re.sub(r"1[3-9]\d{9}", "[手机号]", text)
    text = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[邮箱]", text)
    text = re.sub(r"(微信|vx|VX|wechat|WeChat)[:：]?\s*[A-Za-z][A-Za-z0-9_-]{5,}", r"\1:[账号已隐去]", text)
    text = re.sub(r"(身份证|证件号)[:：]?\s*[0-9Xx*]{8,}", r"\1:[证件号已隐去]", text)
    text = re.sub(r"(住在|地址|小区)[:：]?\s*[^，。；\n]{4,32}", r"\1[地址已隐去]", text)
    return _compact(text)


def load_materials(path: Path) -> list[SourceMaterial]:
    materials: list[SourceMaterial] = []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for lineno, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno}: invalid JSON: {exc}") from exc
            text = str(row.get("text") or "").strip()
            if not text:
                raise ValueError(f"{path}:{lineno}: material text is empty")
            tags_raw = row.get("tags") or []
            tags = [str(x).strip() for x in tags_raw if str(x).strip()] if isinstance(tags_raw, list) else []
            materials.append(
                SourceMaterial(
                    id=str(row.get("id") or f"M{lineno:03d}"),
                    source=str(row.get("source") or "manual"),
                    text=redact_material(text),
                    tags=tags,
                )
            )
    if not materials:
        raise ValueError(f"no materials loaded from {path}")
    return materials


def _material_score(material: SourceMaterial, topic: Topic) -> int:
    text = material.text + " " + " ".join(material.tags)
    score = 0
    keyword_map = {
        "钱": ["钱", "收入", "工资", "消费", "买", "报销", "账单", "转账", "花销", "存款"],
        "孩子": ["孩子", "作业", "老师", "学校", "生病", "发烧", "成绩", "家长"],
        "婆": ["婆婆", "公婆", "婆家", "长辈", "老人", "孝顺", "聚会"],
        "冷": ["冷战", "冷处理", "不说话", "沉默", "刷手机", "吵完"],
        "家务": ["家务", "做饭", "洗碗", "垃圾", "冰箱", "洗洁精", "收拾"],
        "工作": ["工作", "上班", "面试", "简历", "职业", "复出", "收入"],
        "身体": ["身体", "胖", "产后", "月经", "围绝经", "照镜子", "外貌"],
        "饭局": ["饭局", "聚餐", "应酬", "亲戚", "节日", "过年"],
        "空间": ["房间", "角落", "书桌", "衣柜", "家里", "空间"],
        "朋友": ["朋友", "社交", "闺蜜", "约", "聊天"],
        "评论": ["评论", "私信", "匿名", "删掉", "故事"],
    }
    haystack = f"{topic.pillar} {topic.scene} {topic.trigger} {topic.structure}"
    for label, words in keyword_map.items():
        if any(w in text for w in words) and any(w in haystack for w in words + [label]):
            score += 3
    for tag in material.tags:
        if tag and tag in haystack:
            score += 4
    for token in re.findall(r"[\u4e00-\u9fff]{2,}", material.text):
        if len(token) >= 2 and token in haystack:
            score += 1
    return score


def topics_from_materials(materials: list[SourceMaterial], seed_topics: list[Topic]) -> list[Topic]:
    topics: list[Topic] = []
    for idx, material in enumerate(materials, start=1):
        ranked = sorted(seed_topics, key=lambda topic: _material_score(material, topic), reverse=True)
        base = ranked[0] if ranked else seed_topics[0]
        first_sentence = re.split(r"[。！？!?；;\n]", material.text, maxsplit=1)[0].strip()
        if len(first_sentence) > 52:
            first_sentence = first_sentence[:52].rstrip()
        scene = first_sentence or base.scene
        topics.append(
            Topic(
                id=f"INBOX_{material.id}",
                pillar=base.pillar,
                scene=scene,
                trigger=base.trigger,
                structure=base.structure,
                reader_shift=base.reader_shift,
                emotion=base.emotion,
                eigs=min(base.eigs, 3),
                module=base.module,
                boundary=f"{base.boundary}；素材来源：{material.source}；已做基础脱敏。",
            )
        )
    return topics


def _topic_title(topic: Topic) -> str:
    return _rant_title(topic)


def _first_person_scene(scene: str) -> str:
    scene = scene.strip()
    scene = scene.replace("她", "我")
    scene = scene.replace("妈妈", "我这个当妈的")
    scene = scene.replace("母亲", "我这个当妈的")
    return scene


def _first_person_text(text: str) -> str:
    text = text.strip()
    text = text.replace("她", "我")
    text = text.replace("妈妈", "我这个当妈的")
    text = text.replace("母亲", "我这个当妈的")
    text = text.replace("女性", "我这样的普通女人")
    return text


def _street_detail(topic: Topic) -> str:
    haystack = f"{topic.pillar} {topic.scene} {topic.trigger} {topic.structure}"
    if any(word in haystack for word in ["钱", "收入", "消费", "经济", "工资"]):
        return "我买东西会先看价格，再看余额，最后还要想这钱花出去会不会被问。"
    if any(word in haystack for word in ["孩子", "教育", "学校", "妈妈"]):
        return "老师消息弹出来的时候，我手里可能还拿着锅铲，孩子的药也没来得及收。"
    if any(word in haystack for word in ["婆", "老人", "孝", "节假日", "人情", "饭局", "礼"]):
        return "礼盒、水果、车费、红包，哪一样都不贵，可凑在一起就是我半个月的喘气钱。"
    if any(word in haystack for word in ["家务", "洗碗", "垃圾", "冰箱", "做饭"]):
        return "垃圾袋剩最后一个，洗洁精挤不出来，冰箱里只剩半颗菜，这些事没人提醒也会落到我眼前。"
    if any(word in haystack for word in ["冷", "情绪", "打断", "解释", "信任"]):
        return "我话还没说完，屋里就安静了，只剩手机屏幕的光和我自己咽下去的那口气。"
    if any(word in haystack for word in ["工作", "职业", "简历", "复出"]):
        return "简历空下来的那几年，不是空白，是接送、做饭、发烧、家长群和一堆没人记账的日子。"
    if any(word in haystack for word in ["身体", "胖", "羞耻", "外貌"]):
        return "我站在镜子前拉衣角，心里先算的不是好不好看，是这件衣服能不能遮住我不想被人说的地方。"
    return "这件事说出来很小，小到我都怕别人笑我矫情，可它就是压在心口好几天。"


def _plain_judgment(topic: Topic) -> str:
    haystack = f"{topic.pillar} {topic.scene} {topic.trigger} {topic.structure}"
    if any(word in haystack for word in ["钱", "收入", "消费", "经济", "工资"]):
        return "家里的钱说是一起过日子的钱，可到了我身上，连一点小钱都要先交代清楚。"
    if any(word in haystack for word in ["孩子", "教育", "学校", "妈妈"]):
        return "孩子明明不是我一个人的，可学校、亲戚、家里人第一个找的总是我。"
    if any(word in haystack for word in ["婆", "老人", "孝", "节假日", "人情", "饭局", "礼"]):
        return "体面说是全家的，最后跑腿、记事、赔笑、收拾烂摊子的常常是我。"
    if any(word in haystack for word in ["家务", "洗碗", "垃圾", "冰箱", "做饭"]):
        return "家务不是只有动手那一下，麻烦的是我总要先发现、先记得、先补上。"
    if any(word in haystack for word in ["冷", "情绪", "打断", "解释", "信任"]):
        return "我不是不会说话，是我太清楚说完以后，还要花力气证明自己不是在找事。"
    if any(word in haystack for word in ["工作", "职业", "简历", "复出"]):
        return "别人看见的是我几年没上班，没人把这些年家里那些活算成一份正经消耗。"
    if any(word in haystack for word in ["身体", "胖", "羞耻", "外貌"]):
        return "我的身体明明跟着日子吃了很多苦，可别人一句话就能把它说成我的不体面。"
    return "这不是谁单独坏，也不是我突然事多，是日子里太多小事都顺手压到我身上。"


def _human_shift(topic: Topic) -> str:
    haystack = f"{topic.pillar} {topic.scene} {topic.trigger} {topic.reader_shift}"
    if any(word in haystack for word in ["钱", "收入", "消费", "经济", "工资"]):
        return "我花自己的钱，不该先像犯错一样交代。"
    if any(word in haystack for word in ["孩子", "教育", "学校", "妈妈"]):
        return "我累，不是我不够能干，是大家太顺手把孩子的事都推给我。"
    if any(word in haystack for word in ["婆", "老人", "孝", "节假日", "人情", "饭局", "礼"]):
        return "我不周到的帽子，不该每次都扣到我头上。"
    if any(word in haystack for word in ["家务", "洗碗", "垃圾", "冰箱", "做饭"]):
        return "我不是爱管事，是这些事没人管的时候，最后乱的是我的日子。"
    if any(word in haystack for word in ["工作", "职业", "简历", "复出"]):
        return "我不是空了几年，我只是把那些年都填进了家里。"
    if any(word in haystack for word in ["身体", "胖", "羞耻", "外貌"]):
        return "我不用把别人的眼光，都当成自己的错。"
    return "我不必先骂自己矫情，这口气有来处。"


def _rant_title(topic: Topic) -> str:
    haystack = f"{topic.pillar} {topic.scene} {topic.trigger} {topic.structure}"
    if any(word in haystack for word in ["钱", "收入", "消费", "经济", "工资"]):
        return "我买件衣服，还得像报销一样解释"
    if any(word in haystack for word in ["孩子", "教育", "学校", "妈妈"]):
        return "孩子一有事第一个找我，我真服了"
    if any(word in haystack for word in ["婆", "老人", "孝", "节假日", "人情", "饭局", "礼"]):
        return "过个节，我像全家免费的项目经理"
    if any(word in haystack for word in ["家务", "洗碗", "垃圾", "冰箱", "做饭"]):
        return "垃圾袋没了也能算到我头上"
    if any(word in haystack for word in ["冷", "情绪", "打断", "解释", "信任"]):
        return "我一开口就成怨妇圣体，真会甩锅"
    if any(word in haystack for word in ["工作", "职业", "简历", "复出"]):
        return "我这几年没上班，不是去享福了"
    if any(word in haystack for word in ["身体", "胖", "羞耻", "外貌"]):
        return "我照个镜子都像在挨审"
    scene = re.split(r"[，。；]", _first_person_scene(topic.scene), maxsplit=1)[0].strip()
    if len(scene) > 18:
        scene = scene[:18].rstrip()
    return f"{scene}，我真有点绷不住"


def _rant_slang(topic: Topic) -> str:
    haystack = f"{topic.pillar} {topic.scene} {topic.trigger} {topic.structure}"
    if any(word in haystack for word in ["钱", "收入", "消费", "经济", "工资"]):
        return "这不就是甩大锅吗。钱不够是我不会过日子，钱花一点是我败家，我解释两句又成怨妇圣体。"
    if any(word in haystack for word in ["孩子", "教育", "学校", "妈妈"]):
        return "孩子出点事，锅先飞我脸上。管得多说我焦虑，管得少说我不上心，合着我就是背锅专用号。"
    if any(word in haystack for word in ["婆", "老人", "孝", "节假日", "人情", "饭局", "礼"]):
        return "人情做不好是我不懂事，钱花多了是我不会算，最后还要我笑。甩大锅都甩出花了。"
    if any(word in haystack for word in ["家务", "洗碗", "垃圾", "冰箱", "做饭"]):
        return "最搞笑的是，东西没了像我失职，补上了又像空气。家里这口锅，反正最后会滚到我脚边，背锅倒是从来没漏过我。"
    if any(word in haystack for word in ["冷", "情绪", "打断", "解释", "信任"]):
        return "我知道 NPD 不能乱扣帽子，咱也不是医生。但那种“我没问题，都是你太敏感”的味儿，我真的一听就头皮发紧。"
    if any(word in haystack for word in ["工作", "职业", "简历", "复出"]):
        return "别人一句你这几年没上班，说得好像我天天躺着享福。真会甩锅，家里那些破事难道自己长腿跑完的？"
    if any(word in haystack for word in ["身体", "胖", "羞耻", "外貌"]):
        return "一边要我扛日子，一边又嫌我不像以前好看。好嘛，我直接怨妇圣体附身，反正怎么都是我不对。"
    return "我知道 NPD 不能乱扣，但那种把错全推给我、还嫌我情绪多的味儿，真的很熟。"


def _messy_afterthought(topic: Topic) -> str:
    haystack = f"{topic.pillar} {topic.scene} {topic.trigger} {topic.structure}"
    if any(word in haystack for word in ["钱", "收入", "消费", "经济", "工资"]):
        return "我不是不知道家里要省钱。我比谁都知道。菜市场差两块钱我都能绕一圈，可我就想买个自己的东西，怎么也像犯错。"
    if any(word in haystack for word in ["孩子", "教育", "学校", "妈妈"]):
        return "我也疼孩子，这不用谁提醒。可我烦的是，孩子像我一个人生的，出了事也像我一个人没管好。"
    if any(word in haystack for word in ["婆", "老人", "孝", "节假日", "人情", "饭局", "礼"]):
        return "我不是不懂人情。我就是觉得，人情两个字一落地，怎么买东西、订车票、赔笑脸、收拾东西，全变成我的活。"
    if any(word in haystack for word in ["家务", "洗碗", "垃圾", "冰箱", "做饭"]):
        return "我不是爱干净爱操心，我也想坐着刷会手机。可没人动的时候，那堆东西就在那里臭着、空着、乱着。"
    if any(word in haystack for word in ["冷", "情绪", "打断", "解释", "信任"]):
        return "最累的是，我连生气都生得不硬气。刚冒点火，自己先想是不是语气不好，是不是又要被说作。"
    if any(word in haystack for word in ["工作", "职业", "简历", "复出"]):
        return "我也想挣钱，谁不想手里有钱。可孩子、饭、老人、家里那些电话，一个个都把我往回拽。"
    if any(word in haystack for word in ["身体", "胖", "羞耻", "外貌"]):
        return "我也想漂漂亮亮，可日子不是只要涂个口红就行。睡不够、吃剩饭、抱孩子、赶路，哪一样不落在身上。"
    return "我也不是非要争个输赢，我就是觉得自己这口气憋太久了，再不说出来人都要馊了。"


def load_topics(path: Path) -> list[Topic]:
    topics: list[Topic] = []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for lineno, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno}: invalid JSON: {exc}") from exc
            try:
                topic = Topic(
                    id=str(row["id"]),
                    pillar=str(row["pillar"]),
                    scene=str(row["scene"]),
                    trigger=str(row["trigger"]),
                    structure=str(row["structure"]),
                    reader_shift=str(row["reader_shift"]),
                    emotion=str(row["emotion"]),
                    eigs=int(row["eigs"]),
                    module=str(row["module"]),
                    boundary=str(row["boundary"]),
                )
            except KeyError as exc:
                raise ValueError(f"{path}:{lineno}: missing field {exc}") from exc
            if topic.eigs < 1 or topic.eigs > 5:
                raise ValueError(f"{path}:{lineno}: eigs must be 1..5")
            topics.append(topic)
    if not topics:
        raise ValueError(f"no topics loaded from {path}")
    return topics


def scan_risk(text: str, eigs: int, platform: str) -> dict[str, Any]:
    hits: dict[str, list[str]] = {
        "hard_ban": [word for word in HARD_BAN if word in text],
        "action_ban": [word for word in ACTION_BAN if word in text],
        "absolute_ban": [word for word in ABSOLUTE_BAN if word in text],
    }
    notes = list(PUBLICATION_FORBIDDEN.get(platform, []))

    status = "ready"
    if eigs >= 5 or hits["hard_ban"]:
        status = "blocked"
    elif eigs >= 4 or hits["action_ban"] or hits["absolute_ban"] or notes:
        status = "needs_review"

    return {
        "platform": platform,
        "status": status,
        "eigs": eigs,
        "hits": hits,
        "notes": notes,
        "publish_mode": PLATFORM_MODES.get(platform, "manual"),
    }


def scan_voice_quality(text: str) -> dict[str, Any]:
    first_person_count = len(re.findall(r"我|咱", text))
    third_person_hits = [word for word in ["她", "很多女性", "读者"] if word in text]
    ai_taste_hits = [word for word in AI_TASTE_BAN if word in text]
    rant_slang_hits = [word for word in RANT_SLANG if word in text]
    status = "ready"
    notes: list[str] = []
    if first_person_count < 4:
        status = "needs_rewrite"
        notes.append("第一人称密度不够，读起来不像投稿。")
    if third_person_hits:
        status = "needs_rewrite"
        notes.append("出现第三视角或编辑视角。")
    if len(ai_taste_hits) > 1:
        status = "needs_rewrite"
        notes.append("AI 腔抽象词过多。")
    if not rant_slang_hits:
        status = "needs_rewrite"
        notes.append("缺少真实吐槽口语，读起来仍然太规整。")
    return {
        "status": status,
        "first_person_count": first_person_count,
        "third_person_hits": third_person_hits,
        "ai_taste_hits": ai_taste_hits,
        "rant_slang_hits": rant_slang_hits,
        "notes": notes,
    }


def risk_has_content_hits(risk_report: dict[str, Any]) -> bool:
    for row in risk_report.get("platforms", {}).values():
        hits = row.get("hits") or {}
        if hits.get("hard_ban") or hits.get("action_ban") or hits.get("absolute_ban"):
            return True
    for row in risk_report.get("voice", {}).values():
        if row.get("status") == "needs_rewrite":
            return True
    return False


class OpenAICompatibleChatClient:
    def __init__(self, api_key: str, base_url: str, model: str, timeout_s: int = 90) -> None:
        if requests is None:
            raise RuntimeError("requests is required for LLM calls")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s

    def generate_json(self, messages: list[dict[str, str]], temperature: float, max_tokens: int) -> dict[str, Any]:
        assert requests is not None
        resp = requests.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
            },
            timeout=self.timeout_s,
        )
        if resp.status_code >= 400 and resp.status_code in {400, 404, 422}:
            # Some OpenAI-compatible providers do not support response_format.
            resp = requests.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
                timeout=self.timeout_s,
            )
        resp.raise_for_status()
        data = resp.json()
        content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError(f"empty LLM response: {data}")
        return _extract_json_object(content)


class MiniMaxClient:
    def __init__(self, api_key: str, base_url: str, timeout_s: int = 120) -> None:
        if requests is None:
            raise RuntimeError("requests is required for MiniMax API calls")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    def _post(self, path: str, payload: dict[str, Any], *, timeout_s: int | None = None) -> dict[str, Any]:
        assert requests is not None
        resp = requests.post(
            f"{self.base_url}{path}",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=timeout_s or self.timeout_s,
        )
        resp.raise_for_status()
        data = resp.json()
        base_resp = data.get("base_resp")
        if isinstance(base_resp, dict) and base_resp.get("status_code") not in (None, 0):
            raise RuntimeError(f"MiniMax API failed: {data}")
        return data

    def generate_image(
        self,
        *,
        prompt: str,
        model: str,
        aspect_ratio: str,
        n: int,
        prompt_optimizer: bool,
    ) -> dict[str, Any]:
        return self._post(
            "/v1/image_generation",
            {
                "model": model,
                "prompt": prompt[:1500],
                "aspect_ratio": aspect_ratio,
                "response_format": "base64",
                "n": n,
                "prompt_optimizer": prompt_optimizer,
            },
            timeout_s=180,
        )

    def synthesize_speech(
        self,
        *,
        text: str,
        model: str,
        voice_id: str,
        speed: float,
        language_boost: str,
    ) -> dict[str, Any]:
        return self._post(
            "/v1/t2a_v2",
            {
                "model": model,
                "text": text[:9990],
                "stream": False,
                "language_boost": language_boost,
                "output_format": "hex",
                "voice_setting": {
                    "voice_id": voice_id,
                    "speed": speed,
                    "vol": 1,
                    "pitch": 0,
                },
                "audio_setting": {
                    "sample_rate": 32000,
                    "bitrate": 128000,
                    "format": "mp3",
                    "channel": 1,
                },
            },
            timeout_s=180,
        )


def _first_string(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        for item in value:
            found = _first_string(item)
            if found:
                return found
    if isinstance(value, dict):
        for key in ("base64", "image_base64", "audio"):
            found = _first_string(value.get(key))
            if found:
                return found
    return ""


def _extract_image_base64(result: dict[str, Any]) -> str:
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    for key in ("image_base64", "image_base64s", "images", "image"):
        value = _first_string(data.get(key))
        if value:
            return value
    return ""


def _image_extension(image_bytes: bytes) -> str:
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if image_bytes.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if image_bytes.startswith(b"RIFF") and image_bytes[8:12] == b"WEBP":
        return ".webp"
    return ".png"


def _decode_base64_payload(payload: str) -> bytes:
    if "," in payload and payload.strip().lower().startswith("data:"):
        payload = payload.split(",", 1)[1]
    return base64.b64decode(payload)


def _strip_large_api_payloads(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if key in {"audio", "base64", "image_base64", "image_base64s"}:
                cleaned[key] = "[omitted: saved to file]"
            else:
                cleaned[key] = _strip_large_api_payloads(item)
        return cleaned
    if isinstance(value, list):
        return [_strip_large_api_payloads(item) for item in value]
    return value


def build_llm_messages(topic: Topic, attempt: int, previous_feedback: str = "") -> list[dict[str, str]]:
    system = (
        "你是女性自媒体内容工厂的主笔与风控编辑。"
        "任务是把一个选题种子写成像真实投稿一样的第一人称内容包。"
        "所有对外发布稿必须用“我”写，像一个底层女性把日子讲出来，不要第三人称旁白。"
        "先写账单、孩子、厨房、公交、工资、婆家、人情、夜里睡不着这些具体生活，再轻轻带出判断。"
        "整体要像碎碎念投稿，不要段落一二三讲逻辑；可以翻旧账，可以跑题，可以有怨气。"
        "可以使用网络口语：NPD、甩大锅、背锅、怨妇圣体、真服了、合着、笑死，但 NPD 只能当网络比喻，不能当医学诊断。"
        "不要写成心理咨询、社会学论文、公众号鸡汤或 AI 总结。"
        "禁止使用：很多女性、女性主体、认知归位、结构拆解、长期模式、默认规则、识别信号、被看见、真正需要、它背后。"
        "立场清晰站在当事人一侧，但只能批判分工、习惯和处境，不攻击群体或具体个人。"
        "禁止提供现实行动指令，禁止法律/医疗/心理治疗建议，禁止煽动冲突，禁止绝对化判断。"
        "文字要短句、土一点、真一点，有犹豫、有舍不得、有怕被笑话的自我压抑。"
        "不要口号化，不要自怜循环，不要出现后台词。"
        "只输出 JSON 对象，不要 Markdown 代码围栏。"
    )
    user = {
        "topic": asdict(topic),
        "required_keys": [
            "mother_md",
            "wechat_md",
            "douyin_md",
            "xiaohongshu_md",
            "zhihu_md",
            "cover_prompt",
        ],
        "platform_rules": {
            "mother_md": "内部母稿包可以列场景、触发、生活细节、核心句、边界。",
            "wechat_md": "公众号长文，900-1500 字，第一人称投稿体，Markdown H1 标题，可用二级标题。",
            "douyin_md": "45-75 秒第一人称中文口播，像当事人自己讲，含前三秒钩子、字幕、标题备选。",
            "xiaohongshu_md": "6-8 页第一人称图文卡片文案，加正文和标签，适合手动发布。",
            "zhihu_md": "第一人称回答一个具体问题，克制但有人味，不做人生建议。",
            "cover_prompt": "封面图提示词，极简抽象，无人物、无文字、无冲突。",
        },
        "voice_rules": {
            "must": [
                "对外稿使用第一人称“我”。",
                "像读者投稿，不像编辑解释。",
                "优先出现低收入/普通家庭的具体细节：买菜、药费、房租、工资、公交、孩子、家务、人情。",
                "句子短一点，口语一点，允许不完美。",
                "允许碎碎念、怨气、翻旧账，避免太完整的逻辑链。",
                "出现甩锅/甩大锅/背锅/怨妇圣体/NPD 这类真实网络口语，但不要做医学诊断。",
            ],
            "avoid": AI_TASTE_BAN + ["她", "很多女人", "很多人", "你应该", "你需要"],
        },
        "banned_phrases": HARD_BAN + ACTION_BAN + ABSOLUTE_BAN,
        "attempt": attempt + 1,
        "previous_feedback": previous_feedback,
    }
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
    ]


def normalize_llm_outputs(data: dict[str, Any], fallback_topic: Topic) -> dict[str, str]:
    mapping = {
        "mother.md": "mother_md",
        "wechat.md": "wechat_md",
        "douyin.md": "douyin_md",
        "xiaohongshu.md": "xiaohongshu_md",
        "zhihu.md": "zhihu_md",
        "cover_prompt.txt": "cover_prompt",
    }
    fallback = build_outputs(fallback_topic)
    outputs: dict[str, str] = {}
    for filename, key in mapping.items():
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            outputs[filename] = fallback[filename]
            continue
        outputs[filename] = value.strip()
    if not outputs["cover_prompt.txt"].startswith("极简"):
        outputs["cover_prompt.txt"] = outputs["cover_prompt.txt"].strip()
    return outputs


def generate_llm_outputs(
    topic: Topic,
    client: OpenAICompatibleChatClient,
    *,
    temperature: float,
    max_tokens: int,
    max_attempts: int,
) -> tuple[dict[str, str], dict[str, Any]]:
    feedback = ""
    attempts: list[dict[str, Any]] = []
    for attempt in range(max(1, max_attempts)):
        data = client.generate_json(
            build_llm_messages(topic, attempt=attempt, previous_feedback=feedback),
            temperature=temperature,
            max_tokens=max_tokens,
        )
        outputs = normalize_llm_outputs(data, fallback_topic=topic)
        risk_report = build_risk_report(topic, outputs)
        attempts.append(
            {
                "attempt": attempt + 1,
                "overall_status": risk_report["overall_status"],
                "content_hits": risk_has_content_hits(risk_report),
            }
        )
        if not risk_has_content_hits(risk_report):
            risk_report["llm_attempts"] = attempts
            return outputs, risk_report
        feedback = (
            "上一版命中了风险词或指令词，请完全重写，避免："
            + json.dumps(risk_report["platforms"], ensure_ascii=False)
        )
    risk_report["llm_attempts"] = attempts
    return outputs, risk_report


def render_mother(topic: Topic) -> str:
    title = _topic_title(topic)
    scene = _first_person_scene(topic.scene)
    detail = _street_detail(topic)
    trigger = _first_person_text(topic.trigger)
    structure = _first_person_text(topic.structure)
    reader_shift = _first_person_text(topic.reader_shift)
    return f"""# {title}

## 母题

- 选题 ID：{topic.id}
- 栏目：{topic.pillar}
- 模块：{topic.module}
- 情绪：{topic.emotion}
- EIGS：Level {topic.eigs}

## 场景

{scene}

## 情绪触发

{trigger}

## 生活细节

{detail}

## 后台判断

{structure}

## 读者转变

{reader_shift}

## 表达边界

{topic.boundary}

## 核心句

我不是突然变得计较，我只是这回真的累到不想再替所有人圆过去了。
"""


def render_wechat(topic: Topic) -> str:
    title = _topic_title(topic)
    scene = _first_person_scene(topic.scene)
    detail = _street_detail(topic)
    trigger = _first_person_text(topic.trigger)
    structure = _plain_judgment(topic)
    reader_shift = _human_shift(topic)
    slang = _rant_slang(topic)
    afterthought = _messy_afterthought(topic)
    return f"""# {title}

我先说，这事真不大。大到哪去呢，就是{scene}。你要是站旁边听，可能还会觉得我这个人怎么这么碎，一点小事也要拿出来讲。

但我就是难受。

而且是那种说不清楚的难受。不是哭天抢地，也不是要跟谁拼命，就是心口堵着，手上还在干活，脑子里已经开始翻旧账了。

{detail}

我当时最烦的就是这个：{trigger}。

你看，我又开始解释了。每次都是这样，我话还没说完，自己先替别人找理由。算了，他也累。算了，家里钱紧。算了，老人那边也要面子。算了，孩子还小。算到最后，我自己那点委屈就不算了。

有时候我都烦我自己，真的。明明心里一肚子火，嘴上还要装得像个人。还不能太冷脸，冷脸就是我甩脸子。还不能多说，多说就是我又开始怨妇圣体。好嘛，我都快被练成怨妇圣体本体了。

{slang}

我不是没想过把话讲明白。可是底层过日子的人，哪有那么多体面话可以慢慢讲。早上赶时间，中午看消息，晚上回家一地事。锅里还热着，孩子还喊着，手机还响着，账单还在那里。你刚想说两句，旁边一句“又来了”，人一下就泄气了。

然后我就开始怀疑自己。是不是我真的小心眼？是不是我太敏感？是不是我闲的？可是我闲吗，我闲个屁。

{afterthought}

说白了，{structure}

这话听起来像讲道理，但我不是从道理里想明白的。我是从一次次憋回去里想明白的。你憋一次没事，憋十次也能忍，憋多了人就变味了。以前我还怕别人说我像怨妇，现在我觉得，怨就怨吧，谁天天被塞锅不怨啊。

网上老说 NPD，我也知道这词不能乱扣，咱又不是医生。可有一种味儿我太熟了：反正我不舒服，就是我想多；我说累，就是我矫情；我一开口，锅就顺着地板滚到我脚边。你说这不是病名也行，反正它挺会折磨人。

我现在也没多清醒，更没什么大女主发疯文学。明天该干活还是干活，该看孩子还是看孩子，该算钱还是算钱。我只是突然不想再把自己骂成事多。

{reader_shift}

我就这么点出息。不是要赢谁，也不是要把谁按地上审判。我就是想承认一句：那天我难受，不是无缘无故。

我这口气咽了太久，今天先吐出来一点。
"""


def render_douyin(topic: Topic) -> str:
    title = _topic_title(topic)
    scene = _first_person_scene(topic.scene)
    detail = _street_detail(topic)
    trigger = _first_person_text(topic.trigger)
    slang = _rant_slang(topic)
    return f"""# {title}

## 口播脚本

开头 0-3 秒：
我以前一直以为，是我太计较了。

场景 3-15 秒：
那天就是很小一件事：{scene}
小到我说出来都怕别人笑。

推进 15-38 秒：
{detail}
我当时最堵的不是事情多，是{trigger}

转折 38-58 秒：
{slang}
我不是没脾气，我是太怕最后又变成我不懂事、我事多、我破坏气氛。

收口 58-70 秒：
我没想赢谁。
我就是不想再把自己那点{topic.emotion}，也一起收拾干净了。

## 屏幕字幕

我不是突然计较
我只是累太久了
锅甩过来太多次
心里那口气就咽不下去了

## 标题备选

- {title}
- 我不是突然事多
- 别再把锅甩我脚边了
- 怨妇圣体也不是天生的
"""


def render_xiaohongshu(topic: Topic) -> str:
    title = _topic_title(topic)
    scene = _first_person_scene(topic.scene)
    detail = _street_detail(topic)
    trigger = _first_person_text(topic.trigger)
    reader_shift = _human_shift(topic)
    slang = _rant_slang(topic)
    return f"""# {title}

## 图文页

1. 我以前真以为，是我太计较。
2. 那天只是：{scene}
3. {detail}
4. 我最堵的是：{trigger}
5. 我没吵，也没闹，只是突然很想哭。
6. {slang}
7. {reader_shift}
8. 不是我天生怨，是锅接多了。

## 正文

投稿的时候我删了好几次。

因为这事看起来太小了。

可我就是在那一刻，突然觉得特别{topic.emotion}。

我不是想把谁说成坏人。

我只是发现，日子里有些活、有些话、有些人情，最后都会慢慢落到我身上。

落久了，我就以为这本来就是我的命。后来想想，真服了，我又不是背锅专用号。

现在我不想这么骗自己了。

## 标签

#女性投稿 #普通女人的日子 #婚姻里的小事 #家务和钱 #妈妈也会累 #我不是太敏感
"""


def render_zhihu(topic: Topic) -> str:
    scene = _first_person_scene(topic.scene)
    detail = _street_detail(topic)
    trigger = _first_person_text(topic.trigger)
    structure = _plain_judgment(topic)
    reader_shift = _human_shift(topic)
    slang = _rant_slang(topic)
    title = f"为什么{scene}会让我这么难受？"
    return f"""# {title}

我以前也会先骂自己。

就这么点事，怎么又难受了。

可那次是：{scene}

{detail}

我心里最难受的地方，是{trigger}

这不是第一次。

第一次的时候我会解释，第二次的时候我会忍，次数多了我就开始怀疑自己是不是太敏感。

说得难听点，就是有些锅太顺手了。{slang}

这里面有一部分原因是：{structure}

我不想把复杂的日子简单说成谁好谁坏。

但我也不想再把所有不舒服都吞回去，然后再装成没事。

{reader_shift}

对我来说，这个答案不是让我去做什么决定。

只是让我知道，我当时那点难受不是凭空来的。
"""


def render_cover_prompt(topic: Topic) -> str:
    palette = {
        "委屈": "雾粉、暖灰、米白",
        "疲惫": "暖灰、浅砂色、雾白",
        "心冷": "蓝灰、冷白、浅紫",
        "憋屈": "灰绿、米白、低饱和棕",
        "羞耻": "雾玫瑰、浅灰、米白",
        "紧张": "浅青灰、雾蓝、象牙白",
        "失落": "雾蓝、浅灰紫、米白",
    }.get(topic.emotion, "雾蓝灰、米白、浅灰")
    return (
        f"极简抽象公众号封面，主题情绪：{topic.emotion}；"
        f"生活物件与室内空间隐喻，表现“{topic.trigger}”；"
        f"低饱和、低对比、安静、女性视角、留白充足；"
        f"色调：{palette}；油画质感、轻微颗粒、柔软边缘；"
        "no text, no letters, no watermark, no people, no men, no conflict, no violence."
    )


def build_outputs(topic: Topic) -> dict[str, str]:
    return {
        "mother.md": render_mother(topic),
        "wechat.md": render_wechat(topic),
        "douyin.md": render_douyin(topic),
        "xiaohongshu.md": render_xiaohongshu(topic),
        "zhihu.md": render_zhihu(topic),
        "cover_prompt.txt": render_cover_prompt(topic),
    }


def build_risk_report(topic: Topic, outputs: dict[str, str]) -> dict[str, Any]:
    platform_file = {
        "wechat": "wechat.md",
        "douyin": "douyin.md",
        "xiaohongshu": "xiaohongshu.md",
        "zhihu": "zhihu.md",
    }
    platform_reports = {
        platform: scan_risk(outputs[file_name], eigs=topic.eigs, platform=platform)
        for platform, file_name in platform_file.items()
    }
    voice_reports = {file_name: scan_voice_quality(outputs[file_name]) for file_name in platform_file.values()}
    statuses = [row["status"] for row in platform_reports.values()]
    voice_statuses = [row["status"] for row in voice_reports.values()]
    if "blocked" in statuses:
        overall = "blocked"
    elif "needs_review" in statuses or "needs_rewrite" in voice_statuses:
        overall = "needs_review"
    else:
        overall = "ready"
    return {
        "topic": asdict(topic),
        "overall_status": overall,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        "platforms": platform_reports,
        "voice": voice_reports,
    }


def write_package(
    topic: Topic,
    out_dir: Path,
    force: bool,
    *,
    outputs: dict[str, str] | None = None,
    risk_report: dict[str, Any] | None = None,
    generator: str = "template",
) -> dict[str, Any]:
    title = _topic_title(topic)
    package_dir = out_dir / f"{topic.id}_{_safe_filename(topic.pillar)}"
    if package_dir.exists() and not force:
        return {
            "topic_id": topic.id,
            "title": title,
            "package_dir": str(package_dir),
            "status": "skipped_existing",
        }

    package_dir.mkdir(parents=True, exist_ok=True)
    outputs = outputs or build_outputs(topic)
    risk_report = risk_report or build_risk_report(topic, outputs)
    risk_report["generator"] = generator

    for filename, content in outputs.items():
        (package_dir / filename).write_text(content.strip() + "\n", encoding="utf-8", newline="\n")

    (package_dir / "risk_report.json").write_text(
        json.dumps(risk_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    package_meta = {
        "topic_id": topic.id,
        "title": title,
        "pillar": topic.pillar,
        "module": topic.module,
        "eigs": topic.eigs,
        "overall_status": risk_report["overall_status"],
        "generator": generator,
        "platform_modes": PLATFORM_MODES,
        "files": sorted(outputs.keys()) + ["risk_report.json", "package.json"],
    }
    (package_dir / "package.json").write_text(
        json.dumps(package_meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    return {
        "topic_id": topic.id,
        "title": title,
        "package_dir": str(package_dir),
        "status": risk_report["overall_status"],
    }


def markdown_to_wechat_html(markdown: str) -> str:
    html_lines: list[str] = []
    para: list[str] = []
    in_ul = False

    def flush_para() -> None:
        nonlocal para
        if para:
            html_lines.append("<p>" + html.escape(" ".join(para)) + "</p>")
            para = []

    def close_ul() -> None:
        nonlocal in_ul
        if in_ul:
            html_lines.append("</ul>")
            in_ul = False

    for raw in markdown.splitlines():
        line = raw.strip()
        if not line:
            flush_para()
            close_ul()
            continue
        if line.startswith("# "):
            flush_para()
            close_ul()
            html_lines.append(f"<h1>{html.escape(line[2:].strip())}</h1>")
        elif line.startswith("## "):
            flush_para()
            close_ul()
            html_lines.append(f"<h2>{html.escape(line[3:].strip())}</h2>")
        elif line.startswith("- "):
            flush_para()
            if not in_ul:
                html_lines.append("<ul>")
                in_ul = True
            html_lines.append(f"<li>{html.escape(line[2:].strip())}</li>")
        else:
            para.append(line)
    flush_para()
    close_ul()
    return "\n".join(html_lines)


class WechatDraftClient:
    def __init__(self, appid: str, secret: str, timeout_s: int = 30) -> None:
        if requests is None:
            raise RuntimeError("requests is required for WeChat API calls")
        self.appid = appid
        self.secret = secret
        self.timeout_s = timeout_s

    def access_token(self) -> str:
        assert requests is not None
        resp = requests.get(
            "https://api.weixin.qq.com/cgi-bin/token",
            params={
                "grant_type": "client_credential",
                "appid": self.appid,
                "secret": self.secret,
            },
            timeout=self.timeout_s,
        )
        resp.raise_for_status()
        data = resp.json()
        token = data.get("access_token")
        if not token:
            raise RuntimeError(f"WeChat access_token failed: {data}")
        return str(token)

    def add_draft(
        self,
        *,
        title: str,
        content_markdown: str,
        thumb_media_id: str,
        author: str,
        digest: str,
    ) -> dict[str, Any]:
        assert requests is not None
        token = self.access_token()
        content_html = markdown_to_wechat_html(content_markdown)
        payload = {
            "articles": [
                {
                    "title": title,
                    "author": author,
                    "digest": digest[:120],
                    "content": content_html,
                    "thumb_media_id": thumb_media_id,
                    "need_open_comment": 1,
                    "only_fans_can_comment": 0,
                }
            ]
        }
        resp = requests.post(
            "https://api.weixin.qq.com/cgi-bin/draft/add",
            params={"access_token": token},
            json=payload,
            timeout=self.timeout_s,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("errcode") not in (None, 0):
            raise RuntimeError(f"WeChat add draft failed: {data}")
        return data


def push_wechat_draft(package_dir: Path, appid: str, secret: str, thumb_media_id: str, author: str) -> dict[str, Any]:
    package_json = json.loads((package_dir / "package.json").read_text(encoding="utf-8"))
    markdown = (package_dir / "wechat.md").read_text(encoding="utf-8")
    title = str(package_json["title"])
    digest = _plain(markdown)[:110]
    client = WechatDraftClient(appid=appid, secret=secret)
    result = client.add_draft(
        title=title,
        content_markdown=markdown,
        thumb_media_id=thumb_media_id,
        author=author,
        digest=digest,
    )
    record = {
        "topic_id": package_json["topic_id"],
        "package_dir": str(package_dir),
        "provider": "wechat",
        "action": "draft_add",
        "result": result,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
    }
    (package_dir / "wechat_draft_result.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return record


def update_package_file_list(package_dir: Path, file_names: list[str]) -> None:
    package_path = package_dir / "package.json"
    package_json = json.loads(package_path.read_text(encoding="utf-8"))
    files = set(str(x) for x in package_json.get("files", []))
    files.update(file_names)
    package_json["files"] = sorted(files)
    package_path.write_text(
        json.dumps(package_json, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def generate_minimax_cover(
    package_dir: Path,
    client: MiniMaxClient,
    *,
    model: str,
    aspect_ratio: str,
    n: int,
    prompt_optimizer: bool,
) -> dict[str, Any]:
    package_json = json.loads((package_dir / "package.json").read_text(encoding="utf-8"))
    prompt = (package_dir / "cover_prompt.txt").read_text(encoding="utf-8").strip()
    result = client.generate_image(
        prompt=prompt,
        model=model,
        aspect_ratio=aspect_ratio,
        n=n,
        prompt_optimizer=prompt_optimizer,
    )
    written_files = ["minimax_cover_result.json"]
    image_base64 = _extract_image_base64(result)
    if image_base64:
        image_bytes = _decode_base64_payload(image_base64)
        ext = _image_extension(image_bytes)
        image_name = f"cover_minimax{ext}"
        (package_dir / image_name).write_bytes(image_bytes)
        written_files.append(image_name)
    record = {
        "topic_id": package_json["topic_id"],
        "package_dir": str(package_dir),
        "provider": "minimax",
        "action": "image_generation",
        "model": model,
        "aspect_ratio": aspect_ratio,
        "written_files": written_files,
        "result": _strip_large_api_payloads(result),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
    }
    (package_dir / "minimax_cover_result.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    update_package_file_list(package_dir, written_files)
    return record


def extract_tts_text_from_douyin(markdown: str) -> str:
    match = re.search(r"##\s*口播脚本\s*(.*?)(?:\n##\s|\Z)", markdown, flags=re.S)
    block = match.group(1) if match else markdown
    block = re.sub(r"^\s*[^：:\n]{0,24}秒[：:]\s*", "", block, flags=re.M)
    block = re.sub(r"^\s*(开头|场景|推进|转折|收口)\s*\d*[-–]?\d*\s*秒?[：:]\s*", "", block, flags=re.M)
    return _plain(block)


def generate_minimax_tts(
    package_dir: Path,
    client: MiniMaxClient,
    *,
    model: str,
    voice_id: str,
    speed: float,
    language_boost: str,
) -> dict[str, Any]:
    package_json = json.loads((package_dir / "package.json").read_text(encoding="utf-8"))
    markdown = (package_dir / "douyin.md").read_text(encoding="utf-8")
    text = extract_tts_text_from_douyin(markdown)
    result = client.synthesize_speech(
        text=text,
        model=model,
        voice_id=voice_id,
        speed=speed,
        language_boost=language_boost,
    )
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    audio_hex = str(data.get("audio") or "")
    written_files = ["minimax_tts_result.json"]
    if audio_hex:
        (package_dir / "douyin_voice.mp3").write_bytes(bytes.fromhex(audio_hex))
        written_files.append("douyin_voice.mp3")
    record = {
        "topic_id": package_json["topic_id"],
        "package_dir": str(package_dir),
        "provider": "minimax",
        "action": "t2a_v2",
        "model": model,
        "voice_id": voice_id,
        "text_chars": len(text),
        "written_files": written_files,
        "result": _strip_large_api_payloads(result),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
    }
    (package_dir / "minimax_tts_result.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    update_package_file_list(package_dir, written_files)
    return record


def select_topics(topics: list[Topic], only_id: str, limit: int) -> list[Topic]:
    if only_id:
        wanted = {x.strip() for x in only_id.split(",") if x.strip()}
        topics = [topic for topic in topics if topic.id in wanted]
    if limit > 0:
        topics = topics[:limit]
    return topics


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Generate multi-platform content packages.")
    parser.add_argument("--topics", type=Path, default=DEFAULT_TOPICS)
    parser.add_argument("--materials", type=Path, default=None, help="Optional JSONL inbox; each row needs text, optional id/source/tags.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--only-id", default="", help="Comma-separated topic ids, e.g. T001,T002.")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--force", action="store_true", help="Overwrite existing packages.")
    parser.add_argument("--llm", action="store_true", help="Use an OpenAI-compatible chat model to write the content package.")
    parser.add_argument("--llm-model", default=DEFAULT_LLM_MODEL)
    parser.add_argument("--llm-base-url", default=DEFAULT_LLM_BASE_URL)
    parser.add_argument("--llm-api-key", default=DEFAULT_LLM_API_KEY)
    parser.add_argument("--llm-temperature", type=float, default=0.75)
    parser.add_argument("--llm-max-tokens", type=int, default=5000)
    parser.add_argument("--llm-max-attempts", type=int, default=3)
    parser.add_argument("--minimax-cover", action="store_true", help="Generate a cover image from cover_prompt.txt using MiniMax.")
    parser.add_argument("--minimax-tts", action="store_true", help="Generate a Douyin voiceover MP3 using MiniMax T2A.")
    parser.add_argument("--minimax-api-key", default=os.getenv("MINIMAX_API_KEY", "").strip())
    parser.add_argument("--minimax-base-url", default=DEFAULT_MINIMAX_BASE_URL)
    parser.add_argument("--minimax-image-model", default=DEFAULT_MINIMAX_IMAGE_MODEL)
    parser.add_argument("--minimax-image-aspect-ratio", default=os.getenv("MINIMAX_IMAGE_ASPECT_RATIO", "16:9").strip())
    parser.add_argument("--minimax-image-n", type=int, default=int(os.getenv("MINIMAX_IMAGE_N", "1")))
    parser.add_argument("--minimax-no-prompt-optimizer", action="store_true")
    parser.add_argument("--minimax-tts-model", default=DEFAULT_MINIMAX_TTS_MODEL)
    parser.add_argument("--minimax-voice-id", default=DEFAULT_MINIMAX_VOICE_ID)
    parser.add_argument("--minimax-tts-speed", type=float, default=float(os.getenv("MINIMAX_TTS_SPEED", "0.96")))
    parser.add_argument("--minimax-language-boost", default=os.getenv("MINIMAX_LANGUAGE_BOOST", "Chinese").strip())
    parser.add_argument("--push-wechat-draft", action="store_true", help="Create WeChat drafts for generated/selected packages.")
    parser.add_argument("--wechat-appid", default=os.getenv("WECHAT_APPID", "").strip())
    parser.add_argument("--wechat-secret", default=os.getenv("WECHAT_SECRET", "").strip())
    parser.add_argument("--wechat-thumb-media-id", default=os.getenv("WECHAT_THUMB_MEDIA_ID", "").strip())
    parser.add_argument("--wechat-author", default=os.getenv("WECHAT_AUTHOR", "她不是问题").strip())
    args = parser.parse_args(argv)

    seed_topics = load_topics(args.topics)
    if args.materials is not None:
        topics = topics_from_materials(load_materials(args.materials), seed_topics=seed_topics)
        derived_path = args.out_dir / "topics_from_materials.jsonl"
        args.out_dir.mkdir(parents=True, exist_ok=True)
        with derived_path.open("w", encoding="utf-8", newline="\n") as f:
            for topic in topics:
                f.write(json.dumps(asdict(topic), ensure_ascii=False) + "\n")
    else:
        topics = seed_topics

    topics = select_topics(topics, only_id=args.only_id, limit=args.limit)
    if not topics:
        print("No topics selected.", file=sys.stderr)
        return 2

    args.out_dir.mkdir(parents=True, exist_ok=True)
    llm_client: OpenAICompatibleChatClient | None = None
    minimax_client: MiniMaxClient | None = None
    generator = "template"
    if args.llm:
        if not args.llm_api_key:
            print("Missing DEEPSEEK_API_KEY or OPENAI_API_KEY (or --llm-api-key) for --llm.", file=sys.stderr)
            return 4
        if not args.llm_model:
            print("Missing --llm-model.", file=sys.stderr)
            return 4
        llm_client = OpenAICompatibleChatClient(
            api_key=args.llm_api_key,
            base_url=args.llm_base_url,
            model=args.llm_model,
        )
        generator = f"llm:{args.llm_model}"
    if args.minimax_cover or args.minimax_tts:
        if not args.minimax_api_key:
            print("Missing MINIMAX_API_KEY (or --minimax-api-key) for MiniMax generation.", file=sys.stderr)
            return 4
        if args.minimax_tts and not args.minimax_voice_id:
            print("Missing MINIMAX_VOICE_ID (or --minimax-voice-id) for --minimax-tts.", file=sys.stderr)
            return 4
        minimax_client = MiniMaxClient(api_key=args.minimax_api_key, base_url=args.minimax_base_url)

    manifest_path = args.out_dir / "manifest.jsonl"
    rows: list[dict[str, Any]] = []
    for topic in topics:
        outputs: dict[str, str] | None = None
        risk_report: dict[str, Any] | None = None
        if llm_client is not None:
            outputs, risk_report = generate_llm_outputs(
                topic,
                llm_client,
                temperature=args.llm_temperature,
                max_tokens=args.llm_max_tokens,
                max_attempts=args.llm_max_attempts,
            )
        row = write_package(
            topic,
            out_dir=args.out_dir,
            force=args.force,
            outputs=outputs,
            risk_report=risk_report,
            generator=generator,
        )
        rows.append(row)
    with manifest_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    if args.push_wechat_draft:
        missing = [
            name
            for name, value in {
                "WECHAT_APPID": args.wechat_appid,
                "WECHAT_SECRET": args.wechat_secret,
                "WECHAT_THUMB_MEDIA_ID": args.wechat_thumb_media_id,
            }.items()
            if not value
        ]
        if missing:
            print(f"Missing WeChat config: {', '.join(missing)}", file=sys.stderr)
            return 3
        for row in rows:
            package_dir = Path(str(row["package_dir"]))
            if not package_dir.exists():
                continue
            result = push_wechat_draft(
                package_dir=package_dir,
                appid=args.wechat_appid,
                secret=args.wechat_secret,
                thumb_media_id=args.wechat_thumb_media_id,
                author=args.wechat_author,
            )
            print(json.dumps(result, ensure_ascii=False))

    if minimax_client is not None:
        for row in rows:
            package_dir = Path(str(row["package_dir"]))
            if not package_dir.exists():
                continue
            if args.minimax_cover:
                result = generate_minimax_cover(
                    package_dir=package_dir,
                    client=minimax_client,
                    model=args.minimax_image_model,
                    aspect_ratio=args.minimax_image_aspect_ratio,
                    n=max(1, min(args.minimax_image_n, 9)),
                    prompt_optimizer=not args.minimax_no_prompt_optimizer,
                )
                print(json.dumps(result, ensure_ascii=False))
            if args.minimax_tts:
                result = generate_minimax_tts(
                    package_dir=package_dir,
                    client=minimax_client,
                    model=args.minimax_tts_model,
                    voice_id=args.minimax_voice_id,
                    speed=args.minimax_tts_speed,
                    language_boost=args.minimax_language_boost,
                )
                print(json.dumps(result, ensure_ascii=False))

    print(f"Done. selected={len(topics)} out_dir={args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
