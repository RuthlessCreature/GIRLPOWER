from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests


@dataclass(frozen=True)
class Topic:
    major_idx: int
    major_name: str
    minor_idx: int
    minor_title: str
    focus: str
    eigs: int | None

    @property
    def topic_id(self) -> str:
        return f"{self.major_idx:03d}-{self.minor_idx:02d}"


_RE_MAJOR = re.compile(r"^##\s+大题材\s+(\d+)[：:]\s*(.+?)\s*$")
_RE_ITEM = re.compile(r"^(\d+)\.\s*小题材标题：\s*(.*)\s*$")
_RE_BELONG = re.compile(r"^\s*-\s*所属大题材：\s*(.*)\s*$")
_RE_FOCUS = re.compile(r"^\s*-\s*讨论重点：\s*(.*)\s*$")
_RE_EIGS = re.compile(r"^\s*-\s*对应情绪等级（EIGS）：\s*EIGS\s*Level\s*(\d+)\s*$", re.I)


def _append_continuation(existing: str, continuation: str) -> str:
    continuation = continuation.strip()
    if not continuation:
        return existing
    existing = existing.rstrip()
    if not existing:
        return continuation
    if (
        existing[-1].isascii()
        and existing[-1].isalnum()
        and continuation[0].isascii()
        and continuation[0].isalnum()
    ):
        return f"{existing} {continuation}"
    return f"{existing}{continuation}"


def parse_minor_fields(path: Path) -> list[Topic]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()

    major_idx: int | None = None
    major_name: str | None = None

    current_minor_idx: int | None = None
    current_minor_title: str | None = None
    current_focus: str | None = None
    current_eigs: int | None = None
    last_field: str | None = None  # minor_title | focus | belong_major (unused)

    topics: list[Topic] = []

    def finalize_current() -> None:
        nonlocal current_minor_idx, current_minor_title, current_focus, current_eigs, last_field
        if current_minor_idx is None:
            return
        if major_idx is None or major_name is None:
            raise ValueError(
                f"Found minor topic {current_minor_idx} before any major header in {path}"
            )
        minor_title = (current_minor_title or "").strip()
        focus = (current_focus or "").strip()

        def norm(s: str) -> str:
            return re.sub(r"\s+", " ", s).strip()

        topics.append(
            Topic(
                major_idx=major_idx,
                major_name=major_name,
                minor_idx=current_minor_idx,
                minor_title=norm(minor_title),
                focus=norm(focus),
                eigs=current_eigs,
            )
        )
        current_minor_idx = None
        current_minor_title = None
        current_focus = None
        current_eigs = None
        last_field = None

    for line in lines:
        m = _RE_MAJOR.match(line)
        if m:
            finalize_current()
            major_idx = int(m.group(1))
            major_name = m.group(2).strip()
            last_field = None
            continue

        m = _RE_ITEM.match(line)
        if m:
            finalize_current()
            current_minor_idx = int(m.group(1))
            current_minor_title = m.group(2).strip()
            current_focus = ""
            current_eigs = None
            last_field = "minor_title"
            continue

        if current_minor_idx is None:
            continue

        m = _RE_BELONG.match(line)
        if m:
            # Keep for continuity, but currently not required for prompt.
            last_field = "belong_major"
            continue

        m = _RE_FOCUS.match(line)
        if m:
            current_focus = m.group(1).strip()
            last_field = "focus"
            continue

        m = _RE_EIGS.match(line)
        if m:
            current_eigs = int(m.group(1))
            last_field = None
            continue

        if last_field == "minor_title" and current_minor_title is not None:
            current_minor_title = _append_continuation(current_minor_title, line)
        elif last_field == "focus" and current_focus is not None:
            current_focus = _append_continuation(current_focus, line)

    finalize_current()
    return topics


_FILENAME_FORBIDDEN = re.compile(r'[<>:"/\\\\|?*]')
_FILENAME_SPACES = re.compile(r"\s+")


def sanitize_filename_component(text: str, max_len: int = 80) -> str:
    cleaned = _FILENAME_FORBIDDEN.sub("＿", text)
    cleaned = cleaned.replace("\u0000", "")
    cleaned = _FILENAME_SPACES.sub(" ", cleaned).strip(" .\t\r\n")
    if not cleaned:
        cleaned = "untitled"
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .")
    return cleaned or "untitled"


def extract_markdown_title(markdown: str) -> str | None:
    for line in markdown.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip() or None
        return stripped
    return None


def approx_non_whitespace_chars(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


def lint_article_markdown(markdown: str, min_chars: int, max_chars: int) -> list[str]:
    issues: list[str] = []
    text = markdown.strip()
    if not text:
        return ["empty output"]

    char_count = approx_non_whitespace_chars(text)
    if char_count < min_chars:
        issues.append(f"too short: {char_count} < {min_chars} (non-whitespace chars)")
    if char_count > max_chars:
        issues.append(f"too long: {char_count} > {max_chars} (non-whitespace chars)")

    forbidden_phrases = [
        "你应该",
        "你可以",
        "建议你",
        "最好",
        "请你",
        "你需要",
        "你必须",
        "立刻",
        "马上",
        "赶紧",
        "一定要",
        "离婚",
        "分手",
        "报复",
        "对抗",
        "维权",
        "律师",
        "法律建议",
        "心理咨询",
        "心理治疗",
        "抑郁症",
        "药物",
        "所有男人",
        "男人都",
        "所有女人",
        "女人都",
        "永远",
        "绝对",
        "必然",
    ]
    hits = [p for p in forbidden_phrases if p in text]
    if hits:
        issues.append("contains risky phrases: " + ", ".join(hits[:12]) + ("..." if len(hits) > 12 else ""))
    return issues


def _topic_seed(topic: Topic) -> int:
    digest = hashlib.sha256(topic.topic_id.encode("utf-8")).hexdigest()
    return int(digest[:16], 16)


def _extract_scene(topic: Topic) -> str:
    focus = (topic.focus or "").strip()
    m = re.search(r"[「『](.+?)[」』]", focus)
    if m:
        return m.group(1).strip()
    return topic.minor_title.split("｜", 1)[0].strip()


def _extract_clue(topic: Topic) -> str | None:
    if "｜" not in topic.minor_title:
        return None
    clue = topic.minor_title.split("｜", 1)[1].strip()
    clue = re.sub(r"的?线索$", "", clue)
    clue = clue.replace("线索", "").strip()
    return clue or None


def _pick_emotion_word(scene: str) -> str:
    candidates = [
        "委屈",
        "失落",
        "麻木",
        "心冷",
        "紧张",
        "羞耻",
        "疲惫",
        "空",
        "迟钝",
        "烦",
    ]
    for w in candidates:
        if w in scene:
            return w
    return "难受"


def _focus_angle_paragraph(
    topic: Topic, scene: str, clue_hint: str, emotion: str, rng: random.Random
) -> str:
    """
    Weave the topic.focus into the body without pasting it verbatim. The goal is
    to keep each minor topic's "discussion focus" meaningfully different.
    """
    major_name = topic.major_name.strip()
    focus = (topic.focus or "").strip()
    # Prefer clue-driven angles (they map well to minor_fields.md).
    if "信息差" in clue_hint:
        templates = [
            f"我后来意识到，这里真正让我发空的不是那句/那一下，而是信息差：很多事我永远是最后一个知道的，知道的时候已经是“你去补位”的那一刻。它把亲密改写成协作流程，我像在接一个接一个的任务单，{emotion}也只能自己消化。",
            f"信息差听起来像知识问题，可在关系里它更像权力分配：谁掌握规则、谁决定节奏、谁只负责执行。就像「{scene}」之后，我才发现我又站在“该我来收尾”的位置上。大题材「{major_name}」里，这种默认其实很常见，只是太日常了。",
            f"我不太擅长把它说得很宏大，但我能感觉到信息差带来的那种不安全：我不知道发生了什么，却要对结果负责。于是我只能先道歉、先把气氛稳住，像这样才算“配合”。",
        ]
    elif "自责机制" in clue_hint:
        templates = [
            f"自责机制有时候不是一句指责，而是披着关心的语气：道理讲得很顺，语气也不凶，可它会把我往一个位置推——我先检讨、我先收回情绪、我先证明自己不麻烦。于是控制就完成了，甚至不需要对抗。",
            f"我也不是没听过“关心”，可有些关心里藏着规则：你要懂事、你要体谅、你别太敏感。听多了我就开始怀疑自己，明明我在{emotion}，却又像犯了错。大题材「{major_name}」里，这种把结构性失衡翻译成个体自责的方式，真的很省力。",
            f"我最讨厌的是那种感觉：我想讲感受，话题却被拽去讲道理。道理当然没错，可我的{emotion}又一次被当成需要修正的东西。于是我更沉默，也更会怪自己。",
        ]
    elif "道德化评价" in clue_hint:
        templates = [
            f"道德化评价是一种很快的判决：你懂不懂事、你能不能体谅、你怎么这么计较。它不解释规则从哪里来，只用评价把规则压下来。被评价的人通常是我，所以我连反驳都显得“不好看”。",
            f"我越来越明白，关系里最省事的控制不是吵架，是评价。评价一出来，规则就成立了：谁该忍、谁该让、谁该把家维持得体面。大题材「{major_name}」里，这种规则往往不是某个人发明的，更像是大家顺手继承的。",
            f"有时候我都分不清我是在跟谁争：跟对方、跟长辈、还是跟一种早就写好的剧本。可只要评价一落下，我就会下意识先收回声音，怕自己变成那个“不讲理的人”。",
        ]
    elif "羞耻感" in clue_hint:
        templates = [
            f"羞耻感会让我立刻忙起来：收拾桌面、擦掉痕迹、把一切弄得体面。可我越忙越清楚：这不是卫生问题，是分工与优先级的问题——谁负责“体面”，谁负责“脏活累活”，谁的情绪可以被看见。",
            f"我在「{scene}」里紧张的那一下，其实像一种提前的自罚：我怕被嫌弃、怕被评价、怕被说“不像个样子”。于是我先把自己放低。大题材「{major_name}」里，这种羞耻感常常是结构的副产品，不是我天生玻璃心。",
            f"我明明知道这点小乱不会毁掉什么，可我还是会觉得丢脸。因为在这个家里，“谁没做到”往往比“这件事该谁做”更容易被讨论。于是我就更想把桌面收干净，也更想把话收回去。",
        ]
    elif "安全感" in clue_hint:
        templates = [
            f"安全感掉下去的时候，我会把失衡翻译成自责：是不是我太敏感、是不是我想太多。这样做很傻，可它至少让我觉得事情还有个“原因”。但代价就是我更沉默，感受也更容易被轻描淡写。",
            f"我不确定别人是不是意识到，安全感这种东西一旦开始漏，很多话就会变得说不出口。你会先算后果：说了会不会吵、会不会被说矫情。大题材「{major_name}」里，这种不对等的代价，最后还是落在更愿意维持关系的人身上。",
            f"我也不是要一句甜话，我只是需要一个确认：我说的不是笑话。可当回应总是“你别多想”，我就会更不敢相信自己，{emotion}也像被按进更深的地方。",
        ]
    elif "定义权" in clue_hint:
        templates = [
            f"定义权很多时候就在语言里：谁把我的委屈叫“矫情”，谁把我的追问叫“计较”，谁把他的沉默叫“冷静”。一旦定义被占了，我再解释就像在辩护，越说越像错的人。",
            f"我后来发现，我争的不是某一件事，而是谁有权说“这算什么”。当对方一句话把它定成“小题大做”，我就很难再把自己的{emotion}摆出来。大题材「{major_name}」里，这种定义权的不平衡，会让人越来越像在自我审判。",
            f"我嘴上说算了，其实是在让出定义权：让出“我有资格难受”的资格。可我让出一次，就会更习惯让出下一次，直到我自己也开始怀疑：我是不是不该这么在意。",
        ]
    else:
        templates = [
            f"这件事如果硬要落到一个“讨论重点”，我想到的是：{focus}。我说得不一定准确，但我能感觉到，它不是一次情绪失控，而是一种长期的默认与补位。",
            f"我不想把它写成鸡汤或道理，只想顺着这个小场景把结构拆开：{focus}。它听起来很抽象，可落到我身上就是一次次咽回去的{emotion}。",
        ]
    return rng.choice(templates)


def _topic_seed_with_attempt(topic: Topic, attempt: int) -> int:
    digest = hashlib.sha256(f"{topic.topic_id}:{attempt}".encode("utf-8")).hexdigest()
    return int(digest[:16], 16)


def review_rewrite_guideline(markdown: str) -> list[str]:
    """
    Heuristic gate for rewrite_guideline.md. We don't output the review; we use it
    to decide whether to fully rewrite (regenerate) the article.
    """
    text = markdown.strip()
    failures: list[str] = []
    if text.count("我") < 18:
        failures.append("voice too neutral: not enough first-person ('我')")
    if not re.search(r"(我还在|我没走|我没有走|我还留在|我没离开|我没有离开|我还住在)", text):
        failures.append("missing 'still staying in the relationship' perspective")
    if not re.search(r"(我还没想清楚|我还没想明白|我也说不清|我也不知道|我不确定|说不清)", text):
        failures.append("missing 'not fully figured out' uncertainty")
    if not re.search(r"(明明|可是|但|却|一边|又|偏偏|嘴上|其实|还是)", text):
        failures.append("missing self-contradiction / inner conflict markers")
    if re.search(r"(总之|总结|归根结底|结论|最后想说|最后我想|愿你|祝你|希望你|会越来越好|走出来)", text):
        failures.append("contains wrap-up / uplift phrasing (too 'AI summary')")
    # Too-structured writing tends to read like an essay template.
    if re.search(r"^##\s+", markdown, flags=re.M):
        failures.append("contains section headings (too tidy)")
    if failures and len(failures) < 3:
        failures.append("too polished: lacks unresolved, messy human texture")
        failures.append("tone too stable: needs more 'stuck but still living' feeling")
    return failures


def generate_local_article(topic: Topic, eigs_level: int, min_chars: int, max_chars: int, attempt: int = 0) -> str:
    # More human / less essay-like, to satisfy rewrite_guideline.md.
    rng = random.Random(_topic_seed_with_attempt(topic, attempt))
    scene = _extract_scene(topic)
    clue = _extract_clue(topic)
    emotion = _pick_emotion_word(scene)
    major_name = topic.major_name.strip()

    clue_hint = clue or "某种默认规则"
    title_templates = [
        "{scene}之后，我又把话咽回去了",
        "我明明不想这样，可还是在{scene}里先把情绪收回去",
        "{scene}：我说不清为什么会这么{emotion}",
        "{scene}：又一次让我觉得自己多余",
    ]
    title = rng.choice(title_templates).format(scene=scene, emotion=emotion).replace("\n", " ").strip()

    # Core voice blocks: first-person, messy, self-contradicting, stuck-but-staying.
    openers = [
        f"我想从「{scene}」说起。事情很小，小到说出来都像我在找茬，可那一下{emotion}是很真的。",
        f"「{scene}」发生的时候，我甚至没反应过来自己在{emotion}。我先做的，是把气氛弄回“正常”。",
        f"有时候我会怀疑是不是我太爱想。比如「{scene}」，我明明没做错什么，却又下意识先道歉。",
    ]
    stuck_lines = [
        "我还在这段关系里。说出来有点丢脸，但我没走。",
        "我当然想过离开，可我现在还在这里。",
        "这段关系说不上好，也说不上立刻就散，我还留在这里，像没走干净的人。",
    ]
    uncertainty_lines = [
        "我也说不清我到底在等什么，可能只是怕麻烦，也可能是我还没想清楚。",
        "我没有把一切想明白，我只是越来越敏感，敏感到自己都烦。",
        "我不确定我是不是在夸大，可那种心里空一下的感觉很难装作没有。",
    ]
    contradiction_lines = [
        "明明我知道这不是我的错，可我还是会先把责任往自己身上揽。",
        "我嘴上说算了，心里却又过不去；我怕吵，但更怕一直这样。",
        "我一边告诉自己别计较，一边又忍不住把细节记得很清楚。",
    ]
    structural_lines = [
        f"后来我慢慢发现，刺痛不在「{scene}」本身，而在{clue_hint}这件事上：很多东西默认落到我这里，默认我会处理，默认我会消化。",
        f"在大题材「{major_name}」里，这种感觉很常见：付出像空气，谁也不说，可一旦你停一下，就显得你“不懂事”。",
        "最难的不是没有回应，而是回应总带着一种轻描淡写：像在提醒我，别把感受当回事。",
    ]
    focus_line = _focus_angle_paragraph(
        topic=topic, scene=scene, clue_hint=clue_hint, emotion=emotion, rng=rng
    )
    no_blame_lines = [
        "我不想把它写成对谁的控诉。我只是想把那种被忽略的过程讲清楚：它不是一次爆炸，而是一点点积灰。",
        "如果一定要说对象，我更愿意说是“规则”：谁被期待更能扛、谁更该忍、谁更该把家维持得体面。",
        "很多时候我甚至不知道该怪谁，因为它看起来太日常了，日常到像是我自己太矫情。",
    ]
    ending_lines = [
        f"写到这里我也没有答案。我只知道我在「{scene}」里那一下{emotion}，不是凭空来的。",
        "我不确定下一次我会不会还是先道歉。可能会。可我现在至少知道：我不是突然变坏了，是我太久没有被接住。",
        "我还没想清楚怎么跟它相处。我只是把这件事先放在心里，不再急着证明自己没事。",
    ]

    paragraphs: list[str] = []
    paragraphs.append(rng.choice(openers))
    paragraphs.append(rng.choice(contradiction_lines))
    paragraphs.append(rng.choice(stuck_lines))
    paragraphs.append(rng.choice(uncertainty_lines))
    paragraphs.append(rng.choice(structural_lines))
    paragraphs.append(focus_line)
    paragraphs.append(rng.choice(no_blame_lines))

    filler_pool = [
        "有时候我会回想自己是从什么时候开始变得这么小心翼翼的。不是因为我天生爱道歉，而是因为我很清楚：只要我把情绪放出来，下一秒就会被要求更懂事。",
        "我在很多细节里被训练成一个“先处理的人”。谁先发现问题，谁就把问题收走；谁先不舒服，谁就把不舒服吞回去。",
        "最刺人的地方是：当我把这些说出来，往往会被当成“你想太多”。可我不是想太多，我只是记得太多次：我怎么努力都换不来被认真对待。",
        "我知道这样写会显得我很失败。可我就是失败啊。我没有把生活过成很清爽的样子，我只是把一地碎屑扫进更小的角落里。",
        "我也会责怪自己：为什么不能更果断一点？可我又会想到现实：孩子、钱、老人、房子、工作空档。想到这些，我就更沉默。",
        f"当{clue_hint}一次次出现，我开始不再争论对错。我更在意的是：为什么总是我在补位？为什么我一开口就像在打扰？",
        "我不喜欢把关系说成战场，但我确实常常像在排兵布阵：该先说什么、该先让步到哪里、该先把火灭掉。",
        "有时我会羡慕那些说走就走的人。可我又很清楚，我不是不勇敢，我只是被很多东西拽住了。",
        f"我常常在「{scene}」之后才反应过来：我又把{emotion}藏起来了。像是只要我不提，就能当作它没发生。",
        f"我也会给自己找理由：也许对方只是累，也许这只是个误会。可我心里又知道，这不是第一次在{clue_hint}上卡住。",
        "我发现我越来越擅长把自己解释成“没关系”。嘴上没关系，身体却先紧起来，像在提前受罚。",
        "有时我会把不舒服压成一句玩笑，甚至还笑出来。可我笑完就更空，像是连自己的情绪也被我赶走了。",
        f"我不是没尝试开口，只是很多时候我一说，就会被带到“讲道理”。讲道理当然没错，可我的{emotion}又一次没地方放。",
        "我会在一些很琐碎的时刻突然崩一下：洗碗水太冷、衣服堆太高、消息提示音又响。明明都是小事，可它们像同一个方向的风。",
        "我也不是要谁认错，我只想要那一瞬间被看见。可我得到的通常是“别多想”，于是我又把自己收回去。",
        f"在大题材「{major_name}」的叙事里，很多期待是隐形的：你要理解、你要体谅、你要能扛。我也想扛，可我不是机器。",
        "我会在心里偷偷算账：这次我先让了，那下次呢？然后我又觉得自己这样算很丑，很计较。",
        f"我明明知道{clue_hint}不是我一个人的任务，可当它真的落下来的时候，我还是习惯性伸手去接。",
        "我有时候会突然害怕：如果我真的不再补位，会不会一切就散得很快。可我又更害怕：我一直补位，最后散得也一样快。",
        "我不想把自己写成受害者，可我也不想再把一切都写成“我太敏感”。我其实只是太久没被认真对待。",
        f"「{scene}」那一刻，我最难受的不是发生了什么，而是我已经预设了自己的位置：我该退一步，我该先安抚。",
        "我会在夜里回放白天的对话，回放到自己都烦。可我停不下来，因为我在找一个“我是不是错了”的证据。",
        "我也会突然对自己很陌生：明明我以前不是这样的人。可现在我好像只剩下“把事情弄过去”。",
        f"有时我会想，也许{emotion}并不是坏情绪，它只是提醒我：我还在这里活着，只是活得有点憋屈。",
    ]

    dyn_starts = [
        f"我不是没看见「{scene}」里的那个细节，只是我当时更怕把关系搞僵。",
        f"我也会在「{scene}」之后突然发愣：我到底在忍什么？可下一秒我又开始替别人找台阶。",
        f"我明明觉得{emotion}，却还是先把自己按回去，像按回一个不合时宜的声音。",
    ]
    dyn_mids = [
        f"这种{clue_hint}不是一次两次，是很多次叠起来的。",
        "它不靠吵架成立，它靠日常成立：靠默认、靠沉默、靠我一次次把话咽回去。",
        "它也不需要谁恶意，它只需要大家都顺着“谁更能扛”的方向走。",
    ]
    dyn_ends = [
        "我写到这里还是会犹豫：是不是我真的太计较。可我又知道，如果我连计较都不敢，那我就只剩下更深的麻木。",
        f"我也不知道要怎么解释这份{emotion}才不会显得我在无理取闹，所以我就更沉默。",
        "我有时候会在心里跟自己吵：你别这样了。可我又停不下来，因为我真的累。",
    ]

    def _dynamic_filler() -> str:
        return rng.choice(dyn_starts) + rng.choice(dyn_mids) + rng.choice(dyn_ends)

    soft_max = max_chars - 80 if max_chars > 160 else max_chars
    target = min(max(min_chars + 200, 1800), soft_max)
    used: set[int] = set()
    while True:
        current = approx_non_whitespace_chars("\n\n".join(paragraphs + [ending_lines[0]]))
        if current >= target:
            break
        if current >= max_chars:
            break
        next_para = ""
        if len(used) < len(filler_pool):
            i = rng.randrange(len(filler_pool))
            if i in used:
                continue
            used.add(i)
            next_para = filler_pool[i]
        else:
            next_para = _dynamic_filler()
        if current + approx_non_whitespace_chars(next_para) > max_chars:
            break
        paragraphs.append(next_para)

    paragraphs.append(rng.choice(ending_lines))
    body = "\n\n".join(paragraphs).strip()
    return f"# {title}\n\n{body}\n"


def build_messages(
    topic: Topic,
    account_name: str,
    audience: str,
    min_chars: int,
    max_chars: int,
    eigs_level: int,
    attempt: int = 0,
) -> list[dict[str, str]]:
    system = (
        "你是一个长期主义女性自媒体账号的写作 Agent。\n"
        f"账号名称：{account_name}\n"
        f"目标读者：{audience}\n\n"
        "写作人设与语气要求（必须满足）：\n"
        "- 像一个 35–45 岁的中国女性：长期关系失败、情绪长期被忽视，但仍然还留在这段关系里\n"
        "- 她并没有把一切想清楚：话里允许矛盾、摇摆、反复；不要写得很“答案感”\n"
        "- 文字要有人味：不整齐、不分小标题、不做总结升华，不提供出口\n\n"
        "总原则：女性主体立场清晰，但不煽动；批判结构与模式，而非攻击具体个体；"
        "情绪可以被表达，但必须被结构承载；语言有共鸣但保持克制。\n\n"
        "硬性禁止：\n"
        "- 不提供任何现实行动建议/步骤/清单/指令（包括但不限于“你应该/你可以/建议你/最好/请你/你必须/立刻/马上/赶紧”等）\n"
        "- 不煽动性别对立，不使用群体仇恨或标签化表达\n"
        "- 不做绝对化判断（避免“所有/永远/绝对/必然/一定”等定性）\n"
        "- 不涉及法律/医疗/心理治疗建议，不塑造作者为拯救者或唯一答案\n\n"
        f"输出：一篇可直接发布到公众号的中文文章，字数约 {min_chars}–{max_chars}（按非空白字符近似），"
        "仅输出正文，不添加任何系统说明或免责声明。第一行用 Markdown H1 作为标题（以“# ”开头）。正文不要使用任何二级及以上标题（不要出现“##”）。"
    )

    user = (
        "请围绕以下小题材写作：\n"
        f"- 大题材：大题材 {topic.major_idx}：{topic.major_name}\n"
        f"- 小题材：{topic.minor_title}\n"
        f"- 讨论重点：{topic.focus}\n"
        f"- 情绪等级：EIGS Level {eigs_level}（不要超过该等级）\n\n"       
        f"- 生成轮次：第 {attempt + 1} 次尝试（如果写得太像“文章模板/总结”，请完全换一种写法重写）\n\n"
        "写作要求：\n"
        "- 使用女性第一/第二人称视角\n"
        "- 重点放在“被忽视、被要求承担”的结构性机制\n"
        "- 不进行对具体人物的指责\n"
        "- 结尾以“理解与认知安放”为主，而非鼓动"
    )

    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


class OpenAIChatClient:
    def __init__(self, api_key: str, model: str, base_url: str, timeout_s: int) -> None:
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s

    def generate(
        self,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
    ) -> str:
        url = f"{self._base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {self._api_key}"}
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=self._timeout_s)
        resp.raise_for_status()
        data = resp.json()
        return (data["choices"][0]["message"]["content"] or "").strip()


def dry_run_article(topic: Topic, min_chars: int) -> str:
    title = topic.minor_title.split("｜", 1)[0].strip()
    body = (
        "（dry-run：未调用模型，仅用于验证流程与命名。）\n\n"
        f"这篇文章对应：大题材 {topic.major_idx}《{topic.major_name}》；小题材《{topic.minor_title}》。\n"
        f"讨论重点：{topic.focus}\n\n"
        "这里会写入完整正文。"
    )
    # pad to avoid lint complaining in dry-run
    if approx_non_whitespace_chars(body) < min_chars:
        body += "\n" + ("。" * (min_chars - approx_non_whitespace_chars(body)))
    return f"# {title}\n\n{body}\n"


def find_existing_output(out_dir: Path, topic: Topic) -> Path | None:      
    prefix = f"【大题材{topic.major_idx}_小题材{topic.minor_idx:02d}_"     
    matches = list(out_dir.glob(prefix + "*.md"))
    return matches[0] if matches else None


def load_generated_topic_ids(out_dir: Path) -> set[str]:
    """
    Best-effort: read manifest.jsonl first (fast + canonical), then fall back
    to parsing filenames to avoid accidental duplicates if manifest is missing.
    """
    ids: set[str] = set()
    manifest_path = out_dir / "manifest.jsonl"
    if manifest_path.exists():
        with manifest_path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                topic_id = row.get("topic_id")
                if topic_id:
                    ids.add(str(topic_id).strip())

    name_re = re.compile(r"^【大题材(\d+)_小题材(\d{2})_.*】\.md$")
    for p in out_dir.glob("【大题材*_小题材*_*.md"):
        m = name_re.match(p.name)
        if not m:
            continue
        try:
            major = int(m.group(1))
            minor = int(m.group(2))
        except Exception:
            continue
        ids.add(f"{major:03d}-{minor:02d}")
    return ids


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def write_progress_file(out_dir: Path, generated_count: int, last_row: dict[str, Any]) -> None:
    try:
        progress = {
            "generated_count": generated_count,
            "last_topic_id": last_row.get("topic_id"),
            "last_major_idx": last_row.get("major_idx"),
            "last_minor_idx": last_row.get("minor_idx"),
            "last_title": last_row.get("title"),
            "last_path": last_row.get("path"),
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        }
        content = json.dumps(progress, ensure_ascii=False, indent=2) + "\n"
        write_text(out_dir / "progress.json", content)
    except Exception:
        return


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Generate WeChat articles from minor_fields.md (one article per minor topic)."
    )
    parser.add_argument("--minor-fields", default="minor_fields.md", type=Path)
    parser.add_argument("--out-dir", default="articles", type=Path)
    parser.add_argument("--account-name", default="她不是问题")
    parser.add_argument("--audience", default="35–45 岁中国女性，长期关系中情绪被忽视")
    parser.add_argument("--model", default=os.getenv("OPENAI_MODEL", "deepseek-reasoner").strip())
    parser.add_argument("--base-url", default=os.getenv("OPENAI_BASE_URL", "https://api.deepseek.com/v1"))
    parser.add_argument("--api-key", default=os.getenv("OPENAI_API_KEY", "").strip())
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--max-tokens", type=int, default=2200)
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=12,
        help="Max full rewrites per topic until lint + rewrite_guideline pass.",
    )
    parser.add_argument("--min-chars", type=int, default=1500)
    parser.add_argument("--max-chars", type=int, default=3000)
    parser.add_argument("--cap-eigs", type=int, default=3)
    parser.add_argument("--sleep", type=float, default=0.0)
    parser.add_argument("--limit", type=int, default=0, help="Only generate first N topics (after filters).")
    parser.add_argument("--only-major", type=int, default=0, help="Only generate a specific major index.")
    parser.add_argument("--resume", action="store_true", help="Skip topics that already have output (default).")
    parser.add_argument("--no-resume", action="store_true", help="Do not skip existing outputs.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not call any network model; generate locally (offline).",
    )
    parser.add_argument(
        "--spread-majors",
        action="store_true",
        help="When used with --limit, try to spread picks across different majors first.",
    )
    parser.add_argument(
        "--from-progress",
        action="store_true",
        help="Start after last_topic_id recorded in out_dir/progress.json (useful for batch runs).",
    )
    parser.add_argument(
        "--start-after",
        default="",
        help="Start after a specific topic_id (e.g. 020-01). Overrides --from-progress when set.",
    )
    parser.add_argument("--strict", action="store_true", help="Fail on lint issues instead of warning.")
    args = parser.parse_args(argv)

    topics = parse_minor_fields(args.minor_fields)
    if args.only_major:
        topics = [t for t in topics if t.major_idx == args.only_major]

    start_after = (args.start_after or "").strip()
    if args.from_progress and not start_after:
        progress_path = args.out_dir / "progress.json"
        if progress_path.exists():
            try:
                progress = json.loads(progress_path.read_text(encoding="utf-8"))
                start_after = str(progress.get("last_topic_id") or "").strip()
            except Exception:
                start_after = ""
    if start_after:
        start_idx: int | None = None
        for i, t in enumerate(topics):
            if t.topic_id == start_after:
                start_idx = i
                break
        if start_idx is None:
            print(f"start-after topic_id not found: {start_after}", file=sys.stderr)
            return 2
        topics = topics[start_idx + 1 :]

    resume = args.resume or not args.no_resume
    # Filter already-generated topics before applying --limit/--spread-majors,
    # otherwise a spread run can accidentally pick only existing items and end
    # up generating nothing.
    if resume:
        existing_ids = load_generated_topic_ids(args.out_dir)
        if existing_ids:
            topics = [t for t in topics if t.topic_id not in existing_ids]

    if args.limit and args.limit > 0:
        if args.spread_majors and not args.only_major:
            picked: list[Topic] = []
            seen_major: set[int] = set()
            for t in topics:
                if t.major_idx in seen_major:
                    continue
                picked.append(t)
                seen_major.add(t.major_idx)
                if len(picked) >= args.limit:
                    break
            if len(picked) < args.limit:
                for t in topics:
                    if t in picked:
                        continue
                    picked.append(t)
                    if len(picked) >= args.limit:
                        break
            topics = picked
        else:
            topics = topics[: args.limit]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = args.out_dir / "manifest.jsonl"
    manifest_count = 0
    if manifest_path.exists():
        with manifest_path.open("r", encoding="utf-8", errors="replace") as f:
            for _ in f:
                manifest_count += 1

    client: OpenAIChatClient | None = None
    if not args.dry_run:
        if not args.api_key:
            print("Missing OPENAI_API_KEY (or --api-key).", file=sys.stderr)
            return 2
        if not args.model:
            print("Missing OPENAI_MODEL (or --model).", file=sys.stderr)
            return 2
        client = OpenAIChatClient(
            api_key=args.api_key, model=args.model, base_url=args.base_url, timeout_s=90
        )

    total = len(topics)
    generated = 0
    skipped = 0
    max_attempts = max(1, int(args.max_attempts))
    for idx, topic in enumerate(topics, start=1):
        if resume:
            existing = find_existing_output(args.out_dir, topic)
            if existing is not None:
                skipped += 1
                continue

        eigs_level = topic.eigs or 2
        if args.cap_eigs > 0:
            eigs_level = min(eigs_level, args.cap_eigs)

        article_md = ""
        last_lint: list[str] = []
        last_review: list[str] = []
        for attempt in range(max_attempts):
            if args.dry_run:
                article_md = generate_local_article(
                    topic=topic,
                    eigs_level=eigs_level,
                    min_chars=args.min_chars,
                    max_chars=args.max_chars,
                    attempt=attempt,
                )
            else:
                assert client is not None
                messages = build_messages(
                    topic=topic,
                    account_name=args.account_name,
                    audience=args.audience,
                    min_chars=args.min_chars,
                    max_chars=args.max_chars,
                    eigs_level=eigs_level,
                    attempt=attempt,
                )
                try:
                    article_md = client.generate(
                        messages=messages,
                        temperature=args.temperature,
                        max_tokens=args.max_tokens,
                    )
                except requests.HTTPError as e:
                    print(
                        f"[{idx}/{total}] {topic.topic_id} API error: {e}",
                        file=sys.stderr,
                    )
                    return 3

            last_lint = lint_article_markdown(
                article_md, min_chars=args.min_chars, max_chars=args.max_chars
            )
            last_review = review_rewrite_guideline(article_md)
            if not last_lint and not last_review:
                break
        else:
            msg = f"[{idx}/{total}] {topic.topic_id} failed after {max_attempts} attempts"
            if last_lint:
                msg += f"; lint={last_lint}"
            if last_review:
                msg += f"; rewrite_guideline={last_review}"
            print(msg, file=sys.stderr)
            return 4

        title = extract_markdown_title(article_md) or topic.minor_title    
        safe_title = sanitize_filename_component(title, max_len=80)        
        filename = f"【大题材{topic.major_idx}_小题材{topic.minor_idx:02d}_{safe_title}】.md"
        out_path = args.out_dir / filename
        write_text(out_path, article_md.strip() + "\n")

        manifest_row = {
            "topic_id": topic.topic_id,
            "major_idx": topic.major_idx,
            "major_name": topic.major_name,
            "minor_idx": topic.minor_idx,
            "minor_title": topic.minor_title,
            "eigs_source": topic.eigs,
            "eigs_used": eigs_level,
            "title": title,
            "path": str(out_path),
        }
        with manifest_path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(manifest_row, ensure_ascii=False) + "\n")
        manifest_count += 1
        write_progress_file(args.out_dir, manifest_count, manifest_row)

        generated += 1
        if args.sleep and args.sleep > 0:
            time.sleep(args.sleep)

    print(f"Done. total={total} generated={generated} skipped={skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
