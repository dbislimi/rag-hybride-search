from collections import defaultdict
from dataclasses import dataclass, field

from pydantic import BaseModel, Field


@dataclass(frozen=True)
class EvalConfig:
    sample_size: int = 0
    seed: int = 42
    candidate_k: int = 50
    k: int = 10
    source_k: int = 5


@dataclass
class EvaluationPerMethod:
    ndcg_at_k: dict[str, list[float]] = field(
        default_factory=lambda: defaultdict(list)
    )
    all_found_at_k: dict[str, list[bool]] = field(
        default_factory=lambda: defaultdict(list)
    )
    recall_at_k: dict[str, list[float]] = field(
        default_factory=lambda: defaultdict(list)
    )


class Evaluation(BaseModel):
    date: str
    metrics: dict[str, float]


class MethodEvals(BaseModel):
    parameters: dict[str, object]
    evaluations: list[Evaluation] = Field(default_factory=list)


class ConfigEvals(BaseModel):
    config: dict[str, object]
    methods: dict[str, list[MethodEvals]] = Field(default_factory=dict)


EvalHistory = list[ConfigEvals]
