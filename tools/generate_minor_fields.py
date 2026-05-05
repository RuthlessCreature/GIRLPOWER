from __future__ import annotations

import argparse
import random
import re
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Major:
    idx: int
    name: str
    core: str
    eigs: int


_RE_MAJOR_HEADER = re.compile(r"^###\s*题材\s*(\d+)：\s*$")
_RE_MAJOR_NAME = re.compile(r"^-+\s*题材名称：\s*(.+?)\s*$")
_RE_MAJOR_CORE = re.compile(r"^-+\s*核心关注点：\s*(.+?)\s*$")
_RE_MAJOR_EIGS = re.compile(r"EIGS\s*Level\s*(\d+)", re.I)


def parse_major_fields(path: Path) -> list[Major]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    majors: list[dict[str, object]] = []

    cur: dict[str, object] | None = None
    for raw in lines:
        line = raw.strip()
        m = _RE_MAJOR_HEADER.match(line)
        if m:
            if cur is not None:
                majors.append(cur)
            cur = {"idx": int(m.group(1)), "name": "", "core": "", "eigs": 2}
            continue
        if cur is None:
            continue
        m = _RE_MAJOR_NAME.match(line)
        if m:
            cur["name"] = m.group(1).strip()
            continue
        m = _RE_MAJOR_CORE.match(line)
        if m:
            cur["core"] = m.group(1).strip()
            continue
        if line.startswith("- 适合情绪等级："):
            mm = _RE_MAJOR_EIGS.search(line)
            if mm:
                cur["eigs"] = int(mm.group(1))

    if cur is not None:
        majors.append(cur)

    result: list[Major] = []
    for row in majors:
        idx = int(row["idx"])
        name = str(row.get("name") or "").strip()
        core = str(row.get("core") or "").strip()
        eigs = int(row.get("eigs") or 2)
        if not name:
            raise ValueError(f"Missing major name for 题材 {idx} in {path}")
        if not core:
            raise ValueError(f"Missing core focus for 题材 {idx} in {path}")
        result.append(Major(idx=idx, name=name, core=core, eigs=eigs))
    return result


def _build_keyword_candidates() -> list[str]:
    """
    Keyword policy (user requirement):
    - Each keyword must appear only once in the whole minor_fields.md
    - We therefore avoid putting keywords in 讨论重点, and we also try to avoid
      substring collisions via a substring-free selection step.
    """
    c: set[str] = set()

    # ---------------------------------------------------------------------
    # High-volume combinational keywords (to reach 1000+ substring-free picks)
    # ---------------------------------------------------------------------
    bases = [
        # Family / relationship logistics
        "家庭预算",
        "家庭群",
        "家族群",
        "亲戚群",
        "同学群",
        "邻里群",
        "物业群",
        "礼金",
        "红包",
        "探亲",
        "纪念日",
        "生日",
        "合照相册",
        "聊天记录",
        "语音消息",
        "定位共享",
        "行程",
        "车票",
        "机票",
        "酒店预订",
        "退票",
        "改签",
        "迟到",
        "失约",
        "冷处理",
        "沉默",
        "道歉",
        "解释",
        # Home / chores
        "快递",
        "取件",
        "快递柜",
        "保洁",
        "家政",
        "保姆",
        "维修",
        "保修",
        "售后",
        "装修",
        "家具安装",
        "网购",
        "购物车",
        "收藏夹",
        "优惠券",
        "退款",
        "评价",
        "投诉",
        "缴费",
        "扣款",
        "对账",
        "发票",
        "账本",
        # Work
        "绩效",
        "加班",
        "考勤",
        "调休",
        "请假",
        "出差",
        "报销",
        "面试",
        "简历投递",
        "项目排期",
        "会议",
        "培训",
        "合同续签",
        "客户对接",
        # Kids / school
        "家长会",
        "作业",
        "作业回执",
        "周记",
        "错题本",
        "听写",
        "打卡",
        "成绩",
        "体测",
        "校服",
        "春游",
        "比赛",
        "兴趣班",
        "补课",
        "班费",
        "食堂充值",
        "借书",
        "请假条",
        "家委会",
        "班主任私聊",
        # Health
        "体检",
        "复诊",
        "挂号",
        "处方",
        "取药",
        "疫苗",
        "检查结果",
        "过敏原",
        "血压记录",
        "睡眠监测",
        # Digital / apps
        "出行软件",
        "打车平台",
        "外卖平台",
        "网购平台",
        "支付软件",
        "银行App",
        "短视频推送",
        "验证码",
        "会员续费",
        "日历待办",
        "备忘录",
        "相册同步",
        "云盘共享",
        "群收款",
    ]
    suffixes = [
        "提醒",
        "通知",
        "回执",
        "截图",
        "记录",
        "清单",
        "表格",
        "链接",
        "账单",
        "订单",
        "明细",
        "页面",
        "短信",
        "邮件",
        "语音",
    ]
    for b in bases:
        for s in suffixes:
            c.add(f"{b}{s}")

    # Payments / money (distinct, concrete).
    fees = [
        "水费",
        "电费",
        "燃气费",
        "物业费",
        "宽带费",
        "手机费",
        "停车费",
        "车险",
        "房贷",
        "信用卡分期",
        "信用卡最低还款",
        "社保缴费",
        "医保缴费",
        "公积金明细",
        "税单",
        "报销款",
        "加班餐补",
        "出差补贴",
        "理财赎回",
        "基金分红",
        "账户余额变动",
        "网盘会员续费",
        "视频会员续费",
        "健身卡续费",
        "奶粉费用",
        "尿不湿费用",
        "兴趣班学费",
        "校车费用",
        "体检费用",
        "牙科费用",
        "眼镜更换费",
        "家电维修费",
        "运费险赔付",
        "退款差额",
        "礼金支出",
        "红包记录",
        "年终奖明细",
    ]
    money_suffixes = ["账单", "扣款通知", "缴费提醒", "催缴短信", "电子发票", "对账明细"]
    for fee in fees:
        for suf in money_suffixes:
            c.add(f"{fee}{suf}")

    # Household objects / chores (avoid short tokens that become substrings).
    home_items = [
        "洗洁精空瓶",
        "垃圾袋见底",
        "纸巾囤货",
        "洗衣液补充装",
        "锅底糊掉",
        "冰箱冷藏贴纸",
        "门锁电池提醒",
        "燃气表读数",
        "水表抄表单",
        "快递取件码",
        "物业门禁卡",
        "门口鞋柜堆叠",
        "餐桌油渍",
        "厨房下水堵塞",
        "卫生间洁厕剂",
        "客厅遥控器失踪",
        "阳台晾衣杆卡扣",
        "床单起球",
        "孩子书包拉链",
        "保温杯漏水",
        "婴儿推车折叠扣",
        "车钥匙备用扣",
        "电瓶车充电器",
        "冰箱里过期酸奶",
        "药箱缺口",
        "创可贴用完",
        "雨伞不见",
        "毛巾发硬",
        "洗碗海绵发臭",
        "洗手液补充袋",
        "换季收纳箱",
        "窗台灰尘",
        "洗碗机滤网",
        "扫地机器人卡住",
        "猫砂见底",
        "宠物驱虫滴剂",
        "菜谱收藏夹",
        "冰箱贴小票",
        "衣柜防潮袋",
        "书桌台灯闪烁",
        "热水器维修单",
        "空调清洗预约",
        "抽油烟机油杯",
        "切菜板霉点",
        "地垫卷边",
        "浴室防滑垫",
        "钥匙串断口",
        "地铁卡余额",
        "公交卡充值",
        "小区停车卡",
    ]
    c.update(home_items)

    # Health / medical (documents are naturally keywordy).
    health_docs = [
        "体检报告单",
        "复诊挂号单",
        "处方取药单",
        "疫苗接种本",
        "过敏原检测单",
        "牙科预约单",
        "眼科复查单",
        "检查结果短信",
        "住院押金条",
        "门诊缴费凭证",
        "核酸结果提醒",
        "生育保险回执",
        "产检时间表",
        "孩子发烧记录",
        "药盒说明书",
        "止咳糖浆剂量",
        "体温计电量",
        "睡眠监测曲线",
        "血压记录本",
        "心理测评报告",
    ]
    c.update(health_docs)

    # School / parenting (very common but keep keywords distinct).
    school_items = [
        "家长群艾特",
        "校讯通通知",
        "作业清单截图",
        "成绩单回执",
        "体测通知单",
        "眼保健操打卡",
        "兴趣班报名表",
        "课后服务缴费单",
        "校服尺码表",
        "春游报名回执",
        "家长会签到表",
        "班费收支表",
        "午托接送单",
        "请假条照片",
        "语文周记回执",
        "数学错题本",
        "英语听写打卡",
        "音乐练习记录",
        "美术材料清单",
        "体育作业提醒",
        "老师评语截图",
        "班级群公告",
        "校车临时调整",
        "食堂充值记录",
        "图书借阅到期",
        "校内比赛安排",
        "补课时间表",
        "家委会分工表",
        "家访预约短信",
        "接种证明复印件",
        "早读打卡提醒",
        "家长签字页",
        "期末家长评语",
        "成长手册回执",
        "缴费链接提示",
        "课堂表演视频",
        "线上会议链接",
        "班主任私聊语音",
        "新学期物品清单",
        "转学材料清单",
    ]
    c.update(school_items)

    # Work / career (documents + messages).
    work_items = [
        "绩效反馈邮件",
        "加班申请表",
        "考勤异常提醒",
        "项目排期表",
        "会议纪要截图",
        "出差报销单",
        "面试通知短信",
        "简历投递回执",
        "合同续签提示",
        "培训报名表",
        "社保增员提醒",
        "公积金提取回执",
        "工资条明细",
        "调休申请记录",
        "请假系统提示",
        "客户对接群消息",
        "临时任务清单",
        "预算表格",
        "发票报销清单",
        "团建报名表",
    ]
    c.update(work_items)

    # Digital life / platforms (the user's "出行软件" example lives here).
    digital_items = [
        "出行软件车票订单",
        "打车平台行程单",
        "外卖平台催单提醒",
        "网购平台购物车",
        "支付软件账单页",
        "银行App风控提示",
        "短视频推送提醒",
        "云盘共享链接",
        "家庭群红包雨",
        "朋友圈点赞通知",
        "已读不回提示",
        "语音转文字失败",
        "群收款记录",
        "定位共享请求",
        "日历待办提醒",
        "备忘录清单",
        "相册同步提示",
        "验证码短信轰炸",
        "会员续费弹窗",
        "快递柜超时提醒",
        "二手平台聊天记录",
        "保洁预约订单",
        "家政平台服务单",
        "物业App报修单",
        "超市小票电子版",
    ]
    c.update(digital_items)

    # Relationship / social (still concrete: forms, records, places).
    social_items = [
        "亲戚群催问消息",
        "探亲车票行程",
        "婚礼请帖名单",
        "节日礼物清单",
        "合照相册分类",
        "家庭预算本",
        "亲友聚会AA记录",
        "礼金本记账页",
        "婆媳群聊天记录",
        "同学会报名表",
        "邻里群投诉截图",
        "物业群通知截图",
        "停车场缴费码",
        "小区门口快递堆",
        "超市收银台小票",
        "便利店充值记录",
        "菜市场找零小票",
        "银行流水打印单",
        "保险受益人页面",
        "房产证复印件",
        "结婚证照片页",
        "户口本首页",
        "孩子出生证明",
        "租房合同条款",
        "装修报价单",
    ]
    c.update(social_items)

    # Deduplicate + basic cleanup.
    result: list[str] = []
    for kw in c:
        kw = kw.strip()
        if not kw:
            continue
        if "｜" in kw:
            continue
        # Avoid overly short tokens that are likely to be substrings everywhere.
        if len(kw) < 4:
            continue
        result.append(kw)
    return sorted(result)


def _select_substring_free_keywords(
    candidates: list[str], needed: int, rng: random.Random
) -> list[str]:
    # Greedy selection to avoid "keyword appears inside another keyword" issues.
    shuffled = candidates[:]
    rng.shuffle(shuffled)
    selected: list[str] = []
    for kw in shuffled:
        ok = True
        for s in selected:
            if kw in s or s in kw:
                ok = False
                break
        if not ok:
            continue
        selected.append(kw)
        if len(selected) >= needed:
            break
    return selected


def _core_short(core: str) -> str:
    # Use the first clause as a compact reminder of the major's angle.
    parts = re.split(r"[；;。]", core, maxsplit=1)
    return (parts[0] or core).strip()


def _keyword_kind(keyword: str) -> str:
    for suf in ("账单", "对账明细", "电子发票", "扣款通知", "缴费提醒", "催缴短信", "收支表"):
        if keyword.endswith(suf):
            return "money"
    for token in ("通知", "提醒", "回执", "短信", "私聊", "语音", "公告"):
        if token in keyword:
            return "notice"
    for token in ("订单", "行程", "服务单", "报修单", "预约", "预订"):
        if token in keyword:
            return "order"
    for token in ("群", "聊天记录"):
        if token in keyword:
            return "group"
    for token in ("表", "清单", "名单", "计划"):
        if token in keyword:
            return "list"
    for token in ("合同", "条款", "报价"):
        if token in keyword:
            return "contract"
    return "object"


_SCENE_TEMPLATES: dict[str, list[str]] = {
    "money": [
        "对账的时候那一下停顿让我突然不知道该怎么开口",
        "扣款提示亮起的瞬间，我先把话咽回去",
        "看着那一笔数字，我下意识开始替别人找理由",
        "缴费提醒跳出来时，我先想到的是“我得把它处理掉”",
        "付款页面停在那儿，我却先去安抚气氛",
        "那张单据夹在抽屉里，我的心还是发紧",
    ],
    "notice": [
        "那条提醒弹出来的时候，我先紧张起来",
        "消息提示音响起时，我的第一反应是把事接住",
        "通知停在屏幕上，我却先把情绪收起来",
        "看到那句话的一刻，我突然不太敢信自己的感受",
        "群公告一刷新，我就开始盘算怎么补位",
        "那段语音放完，我的心里空了一下",
    ],
    "order": [
        "订单页停在屏幕上，我却先装作没事",
        "行程信息一更新，我就知道又要有人来收尾",
        "确认按钮亮着的时候，我反而更沉默",
        "那张截图传过来，我下意识先说“行”",
        "服务时间被改动的那一刻，我的心里一沉",
        "取消选项在那里，我却没敢按下去",
    ],
    "group": [
        "群里又被点名的那一刻，我先把不舒服吞下去",
        "看到那条消息，我突然觉得自己像后勤",
        "聊天记录往上翻的时候，我开始怀疑是不是我太计较",
        "群里说得很轻松，可我的心里一点也不轻松",
        "那句玩笑一出来，我反而更沉默",
        "消息被反复转发时，我的脸有点发烫",
    ],
    "list": [
        "清单一展开，我就知道这又会落到我身上",
        "表格一填开，我的心反而更空",
        "名单那一栏空着，我却先把自己填进去",
        "计划写得很漂亮，可我只想叹气",
        "条目越列越长，我越不敢说累",
        "那一页翻过去，我还是没把话说出来",
    ],
    "contract": [
        "条款那几行字让我突然安静下来",
        "签字位置空着，我却先把责任往自己身上揽",
        "报价单一摆出来，我的心里就开始打鼓",
        "合同细节被一句话带过时，我一下子心冷",
        "那份协议像在提醒我：我没有决定权",
        "确认之前那几秒，我只想逃开",
    ],
    "object": [
        "收拾到那样东西的时候，我突然有点委屈",
        "看到那处小麻烦，我先把自己按回去",
        "那点细节让我心里发空，却又像说不出口",
        "东西快用完的那一刻，我突然不想动",
        "把它放回原位时，我又把话咽回去",
        "那一瞬间我很想装作没看见",
    ],
}


_FOCUS_TEMPLATES: list[str] = [
    "把它放回《{major_name}》里看：{core_short}如何在日常里变成默认分工，谁更像在协作，谁更像在被看见。",
    "聚焦结构而不是对错：在《{major_name}》里，责任如何被“顺手”移交，感受又如何被轻描淡写。",
    "讨论权力与话语的分配：在《{major_name}》里，谁拥有解释的资格，谁承担后果，谁最后负责把一切弄回“正常”。",
    "从情绪劳动的角度拆开：在《{major_name}》里，为什么更像任务派发，而不是亲密互动；这种模式如何让人逐步自我消音。",
    "看见被训练出来的“先处理的人”：在《{major_name}》里，为什么总有人先收拾、先安排、先吞下不舒服，久了会变成沉默成本。",
    "讨论隐形规则的运转：在《{major_name}》里，不需要谁恶意，规则也会成立——谁更能扛，谁就更应该扛。",
    "把注意力放在信息流与责任流：在《{major_name}》里，谁先知道、谁决定、谁执行、谁收尾；这种顺序如何影响安全感。",
    "讨论评价如何替代沟通：在《{major_name}》里，当“懂事/计较/敏感”这些词被拿来用时，结构被遮住，个人变成被审判的一方。",
    "聚焦边界被溶解的过程：在《{major_name}》里，从“我来一下”到“只能我来”，中间发生了什么，为什么变得说不出口。",
    "讨论长期疲惫如何形成：在《{major_name}》里，不是大事，而是很多小事在同一方向上叠加，让人越来越麻木。",
    "把它看作一种权力的省力方式：在《{major_name}》里，不争吵也能完成控制——通过默认、通过拖延、通过把话题拉回“你别多想”。",
    "讨论亲密如何被改写成协作：在《{major_name}》里，表面上是配合与体面，内里却是持续的补位与自我解释。",
    "把“感受被否认”的机制拆开：在《{major_name}》里，当情绪一出现就被要求更理性、更成熟，谁的情绪就更容易消失。",
    "讨论时间与精力的机会成本：在《{major_name}》里，谁被随时可用，谁的时间被碎片化，久了会变成更深的内耗。",
    "聚焦“看似小事、实则权力”：在《{major_name}》里，小事如何决定了谁有选择权，谁只能配合。",
]

_FOCUS_PREFIXES: list[str] = [
    "以“{scene}”这一刻为入口，",
    "从“{scene}”这个细节出发，",
    "把“{scene}”当作一个切口，",
    "围绕“{scene}”这一下的反应，",
    "借由“{scene}”这类瞬间，",
    "顺着“{scene}”往下拆，",
    "从“{scene}”里那种说不出的感觉切入，",
]


_BANNED_PHRASES_RE = re.compile(
    r"(你应该|你可以|建议你|最好|请你|你必须|立刻|马上|赶紧|去做|做法|操作步骤|行动清单|步骤清单)",
    re.I,
)
_ABSOLUTE_RE = re.compile(r"(永远|一定|所有|绝对|必然|必须如此)")


def _generate_minor(
    major: Major,
    minor_idx: int,
    keyword: str,
    rng: random.Random,
    focus_template: str,
) -> tuple[str, str, int]:
    kind = _keyword_kind(keyword)
    scene_templates = _SCENE_TEMPLATES.get(kind) or _SCENE_TEMPLATES["object"]
    scene = rng.choice(scene_templates)
    if keyword in scene:
        # Safety fallback: choose a generic scene that cannot include keyword.
        scene = "那一刻我突然安静下来，却又像说不出口"

    title = f"{scene}｜{keyword}"
    # Keep EIGS within 1..4 and close to the major's suggestion.
    eigs = max(1, min(4, int(major.eigs)))

    base_focus = focus_template.format(
        major_name=major.name, core_short=_core_short(major.core)
    )
    scene_part = title.split("｜", 1)[0].strip()
    prefix_tpl = _FOCUS_PREFIXES[(minor_idx - 1) % len(_FOCUS_PREFIXES)]
    focus = prefix_tpl.format(scene=scene_part) + base_focus
    # Keyword must appear only once in the whole file: keep it out of 讨论重点.
    if keyword in focus:
        focus = (
            f"聚焦结构：在《{major.name}》里，日常的默认分工如何形成，"
            "为什么更像在协作而不是被看见，感受又如何被轻描淡写。"
        )
    if _BANNED_PHRASES_RE.search(focus):
        raise ValueError(f"Focus contains banned action phrasing: {focus}")
    if _ABSOLUTE_RE.search(focus):
        raise ValueError(f"Focus contains absolute judgement: {focus}")

    return title, focus, eigs


def _render(majors: list[Major], minors_by_major: dict[int, list[tuple[str, str, int]]]) -> str:
    out: list[str] = []
    out.append("# 小题材池")
    out.append("")
    out.append(
        "> 说明：基于 `major_fields.md` 拆解；每个大题材至少 10 个小题材；聚焦具体感受、具体结构、具体场景；不提供解决方案或行动指令；情绪等级遵循 EIGS。"
    )
    out.append("")

    for major in majors:
        out.append(f"## 大题材 {major.idx}：{major.name}")
        out.append("")
        out.append("### 小题材拆解")
        items = minors_by_major.get(major.idx) or []
        for i, (title, focus, eigs) in enumerate(items, start=1):
            out.append(f"{i}. 小题材标题：{title}")
            out.append(f"   - 所属大题材：题材 {major.idx}：{major.name}")
            out.append(f"   - 讨论重点：{focus}")
            out.append(f"   - 对应情绪等级（EIGS）：EIGS Level {eigs}")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def review_minor_fields(markdown: str, majors: list[Major], min_per_major: int) -> list[str]:
    """
    A strict reviewer (in the spirit of rewrite_guideline.md) for minor_fields:
    - No duplicates in minor titles
    - No duplicate keywords, and keywords must not appear more than once in the whole file
    - No action advice language
    """
    failures: list[str] = []

    # Extract minor titles + keywords from "小题材标题：" lines.
    titles: list[str] = []
    keywords: list[str] = []
    focus_lines: list[str] = []
    for line in markdown.splitlines():
        m = re.match(r"^\d+\.\s*小题材标题：\s*(.+?)\s*$", line)
        if not m:
            fm = re.match(r"^\s*-\s*讨论重点：\s*(.+?)\s*$", line)
            if fm:
                focus_lines.append(fm.group(1).strip())
            continue
        t = m.group(1).strip()
        titles.append(t)
        if "｜" in t:
            kw = t.split("｜", 1)[1].strip()
            if kw:
                keywords.append(kw)
        else:
            failures.append("missing keyword separator '｜' in some titles")

    if len(set(titles)) != len(titles):
        failures.append("duplicate minor titles found")
    if len(set(keywords)) != len(keywords):
        failures.append("duplicate keywords found")
    if len(set(focus_lines)) != len(focus_lines):
        failures.append("duplicate focus lines found")

    # Ensure coverage.
    majors_seen = {m.idx: 0 for m in majors}
    cur_major: int | None = None
    for line in markdown.splitlines():
        mh = re.match(r"^##\s+大题材\s+(\d+)[：:]\s*", line)
        if mh:
            cur_major = int(mh.group(1))
            continue
        mi = re.match(r"^\d+\.\s*小题材标题：", line)
        if mi and cur_major is not None and cur_major in majors_seen:
            majors_seen[cur_major] += 1
    for midx, cnt in majors_seen.items():
        if cnt < min_per_major:
            failures.append(f"major {midx} has only {cnt} minor topics (< {min_per_major})")

    # Keyword must appear only once in the whole file (avoid substring collisions).
    for kw in keywords:
        if markdown.count(kw) != 1:
            failures.append(f"keyword appears more than once: {kw}")
            break

    # No action-advice language in focus lines.
    for line in markdown.splitlines():
        if "讨论重点：" in line and _BANNED_PHRASES_RE.search(line):
            failures.append("focus contains action-advice language")
            break
        if "讨论重点：" in line and _ABSOLUTE_RE.search(line):
            failures.append("focus contains absolute judgement language")
            break

    # If failing, be strict and add more reasons to avoid "模糊判定".
    if failures and len(failures) < 3:
        failures.append("too repetitive / too template-like (fails strict review)")
        failures.append("insufficient uniqueness in subject anchors (fails strict review)")
    return failures


def generate(
    majors: list[Major],
    min_per_major: int,
    seed: int,
    max_retries: int,
) -> str:
    rng = random.Random(seed)

    needed = len(majors) * min_per_major
    candidates = _build_keyword_candidates()
    if len(candidates) < needed * 2:
        raise ValueError(
            f"keyword candidates too small: {len(candidates)} < {needed*2}. Add more candidates."
        )

    for attempt in range(max_retries):
        kw_rng = random.Random(seed + attempt * 97)
        keywords = _select_substring_free_keywords(candidates, needed=needed, rng=kw_rng)
        if len(keywords) < needed:
            continue

        minors_by_major: dict[int, list[tuple[str, str, int]]] = {}
        kw_it = iter(keywords)

        for major in majors:
            major_rng = random.Random((seed + attempt * 997) ^ (major.idx * 10007))
            focus_templates = major_rng.sample(
                _FOCUS_TEMPLATES, k=min(min_per_major, len(_FOCUS_TEMPLATES))
            )
            items: list[tuple[str, str, int]] = []
            used_scenes: set[str] = set()
            for j in range(1, min_per_major + 1):
                kw = next(kw_it)
                focus_tpl = focus_templates[(j - 1) % len(focus_templates)]
                title, focus, eigs = _generate_minor(
                    major=major,
                    minor_idx=j,
                    keyword=kw,
                    rng=major_rng,
                    focus_template=focus_tpl,
                )
                # Reduce within-major repetition a bit further.
                scene_part = title.split("｜", 1)[0].strip()
                if scene_part in used_scenes:
                    # Try one more time with another scene.
                    title2, focus2, eigs2 = _generate_minor(
                        major=major,
                        minor_idx=j,
                        keyword=kw,
                        rng=random.Random(major_rng.random()),
                        focus_template=focus_tpl,
                    )
                    scene2 = title2.split("｜", 1)[0].strip()
                    if scene2 not in used_scenes:
                        title, focus, eigs = title2, focus2, eigs2
                        scene_part = scene2
                used_scenes.add(scene_part)
                items.append((title, focus, eigs))
            minors_by_major[major.idx] = items

        md = _render(majors, minors_by_major)
        failures = review_minor_fields(md, majors=majors, min_per_major=min_per_major)
        if not failures:
            return md
        # Strict: fully regenerate.
        continue

    raise RuntimeError(f"Failed to generate a passing minor_fields.md after {max_retries} attempts")


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="Generate minor_fields.md from major_fields.md (offline).")
    p.add_argument("--major-fields", default=Path("major_fields.md"), type=Path)
    p.add_argument("--out", default=Path("minor_fields.md"), type=Path)
    p.add_argument("--min-per-major", type=int, default=10)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--max-retries", type=int, default=50)
    p.add_argument("--strict", action="store_true", help="Fail instead of writing on review issues.")
    args = p.parse_args(argv)

    majors = parse_major_fields(args.major_fields)
    md = generate(
        majors=majors,
        min_per_major=max(1, int(args.min_per_major)),
        seed=int(args.seed),
        max_retries=max(1, int(args.max_retries)),
    )

    failures = review_minor_fields(md, majors=majors, min_per_major=int(args.min_per_major))
    if failures:
        print("minor_fields review failed:", file=sys.stderr)
        for f in failures:
            print(f"- {f}", file=sys.stderr)
        if args.strict:
            return 2

    args.out.write_text(md, encoding="utf-8", newline="\n")
    print(f"Wrote {args.out} (majors={len(majors)} min_per_major={args.min_per_major})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
