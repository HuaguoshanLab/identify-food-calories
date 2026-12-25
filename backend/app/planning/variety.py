"""Bounded meal history and conservative checks for same-day menu changes."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from app.planning.selection import normalized_label


@dataclass(frozen=True)
class MealHint:
    slot: str
    name: str
    method: str

    def prompt_data(self) -> dict[str, str]:
        data = {"slot": self.slot, "name": self.name, "method": self.method}
        if staple := _staple(self.name):
            data["staple"] = staple
        if self.slot != "breakfast" and (main := _base(self.name, _PROTEINS)):
            data["protein"] = main
        return data


@dataclass(frozen=True)
class MenuHistory:
    previous: tuple[MealHint, ...] = ()
    recent: tuple[MealHint, ...] = ()
    earlier_today: tuple[MealHint, ...] = ()

    def constraints(self) -> dict[str, object]:
        # Keep dates, archive IDs, personal details and nutrition out of the extra prompt.
        return {
            key: [m.prompt_data() for m in meals]
            for key, meals in (
                ("previous", self.previous),
                ("earlier_today", self.earlier_today),
                ("recent", self.recent),
            )
            if meals
        }


# Older snapshots have display names but no ingredient list. Only use distinctive
# ingredients in those names, so shared seasonings or vegetables never veto a meal.
_PROTEINS = (
    (
        "鸡肉",
        "鸡胸",
        "鸡丝",
        "鸡腿",
        "鸡丁",
        "鸡块",
        "鸡排",
        "鸡柳",
        "滑鸡",
        "蒸鸡",
        "炖鸡",
        "烧鸡",
    ),
    ("牛肉", "牛排", "牛腩", "牛柳", "牛腱", "肥牛", "牛里脊"),
    ("猪肉", "猪里脊", "排骨", "瘦肉", "肉片", "肉丝", "里脊肉"),
    ("鸭肉", "鸭胸", "鸭腿"),
    ("羊肉", "羊排"),
    ("虾",),
    ("豆腐", "豆干", "豆皮"),
    (
        "鱼肉",
        "蒸鱼",
        "鲈鱼",
        "鳕鱼",
        "鱼片",
        "鱼排",
        "三文鱼",
        "龙利鱼",
        "巴沙鱼",
        "鲫鱼",
        "海鱼",
        "鲳鱼",
        "鲷鱼",
    ),
)
_BREAKFAST_BASES = (
    ("小米粥", "小米南瓜粥", "南瓜小米粥"),
    ("燕麦", "麦片"),
    ("全麦面包", "全麦吐司", "吐司"),
    ("包子",),
    ("馒头",),
    ("鸡蛋饼", "蛋饼"),
    ("杂粮粥", "八宝粥"),
    ("玉米",),
    ("红薯", "紫薯", "地瓜"),
)


def _staple(name: str) -> str | None:
    # Only classify recognisable staples. A bare 面 may also mean bread or flour.
    if any(
        term in name
        for term in (
            "米饭",
            "杂粮饭",
            "糙米",
            "焖饭",
            "盖饭",
            "炒饭",
            "蒸饭",
            "藜麦饭",
            "白饭",
        )
    ):
        return "rice"
    if re.search(
        r"面条|荞麦面|意面|汤面|拌面|炒面|拉面|乌冬|面(?:$|配|搭配|与|和|、)", name
    ):
        return "noodles"
    if "粥" in name:
        return "porridge"
    if "饺" in name:
        return "dumplings"
    if "馒头" in name:
        return "steamed bun"
    return None


def _key(name: str) -> str:
    return re.sub(r"[\W_]+|搭配|配|以及|和", "", normalized_label(name))


def _base(name: str, groups: tuple[tuple[str, ...], ...]) -> str | None:
    return next(
        (group[0] for group in groups if any(term in name for term in group)), None
    )


def repeated_slots(
    proposed: tuple[MealHint, ...],
    history: MenuHistory,
    *,
    specific_request: bool = False,
    rotate_staples: bool = True,
) -> list[str]:
    """Reject copied meals, including shuffled slots, and cosmetic same-slot changes."""
    repeated = []
    for meal in proposed:
        name = _key(meal.name)
        for old in (*history.previous, *history.earlier_today):
            prior = _key(old.name)
            if not name or not prior:
                continue
            if name == prior:
                repeated.append(meal.slot)
                break
            if specific_request or old.slot != meal.slot:
                continue
            latest = old in history.previous
            if (
                latest
                and rotate_staples
                and (base := _staple(old.name))
                and base == _staple(meal.name)
            ):
                repeated.append(meal.slot)
                break
            groups = _BREAKFAST_BASES if meal.slot == "breakfast" else _PROTEINS
            main = _base(prior, groups)
            if (
                main and (latest or rotate_staples) and main == _base(name, groups)
            ) or SequenceMatcher(None, name, prior).ratio() >= 0.8:
                repeated.append(meal.slot)
                break
    return repeated
