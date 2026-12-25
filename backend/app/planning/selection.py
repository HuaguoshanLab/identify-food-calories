"""Validation policy for AI-generated plans."""

import re
import unicodedata
from decimal import Decimal
from pydantic import BaseModel, Field


class MealSelectionPolicy(BaseModel):
    max_target_deviation: Decimal = Field(default=Decimal("0.10"), ge=0, le=Decimal("0.25"))


def normalized_label(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def matches_exclusion(exclusions: tuple[str, ...], labels: tuple[str, ...]) -> bool:
    """Use controlled aliases as well as display labels; never infer missing ingredients."""

    normalized_labels = tuple(normalized_label(label) for label in labels)
    for exclusion in exclusions:
        # Preserve clause boundaries before removing whitespace: “不吃辣 饮食清淡”
        # contains an exclusion and a preference, not the food name “辣饮食清淡”.
        clauses = re.split(r"[，。；,;\n]+|(?<=[\u3400-\u9fff])\s+|\s+(?=[\u3400-\u9fff])", exclusion)
        for clause in clauses:
            term = normalized_label(clause)
            for prefix in ("不要吃", "不能吃", "不吃", "不要", "避免"):
                if term.startswith(prefix):
                    term = term[len(prefix) :]
                    break
            if term and any(term in label for label in normalized_labels):
                return True
    return False
