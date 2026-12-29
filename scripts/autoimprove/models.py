# [SECTOR: autoimprove/models] 채점 결과·턴 기록 자료구조.
from __future__ import annotations

from dataclasses import dataclass, field


class CandidateError(RuntimeError):
    """작성 AI 응답을 후보로 해석하지 못했을 때."""


class ScoreParseError(RuntimeError):
    """비평 AI 응답에서 점수를 해석하지 못했을 때."""


class TransientError(RuntimeError):
    """LLM 호출 실패 등 이번 틱을 소비하지 않고 넘길 오류."""


@dataclass
class Critique:
    scores: dict = field(default_factory=dict)     # axis -> 0..20
    total: float = 0.0
    strengths: list = field(default_factory=list)
    improvements: list = field(default_factory=list)
    fact_issues: list = field(default_factory=list)
    raw: str = ""

    def to_dict(self) -> dict:
        return {
            "scores": dict(self.scores),
            "total": self.total,
            "strengths": list(self.strengths),
            "improvements": list(self.improvements),
            "fact_issues": list(self.fact_issues),
        }

    @classmethod
    def from_dict(cls, d: dict) -> Critique:
        d = d or {}
        return cls(
            scores={k: float(v) for k, v in (d.get("scores") or {}).items()},
            total=float(d.get("total") or 0.0),
            strengths=list(d.get("strengths") or []),
            improvements=list(d.get("improvements") or []),
            fact_issues=list(d.get("fact_issues") or []),
        )
