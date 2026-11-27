"""Judges: the only place a model is allowed to speak, and it never writes a number that is stored."""

from agentlens.judges.base import Finding, Judge, JudgeError, ModelProvider, ProviderError
from agentlens.judges.fake import FakeJudge
from agentlens.judges.llm import LLMJudge
from agentlens.judges.panel import JUDGE_NAMES, build_panel

__all__ = [
    "JUDGE_NAMES",
    "FakeJudge",
    "Finding",
    "Judge",
    "JudgeError",
    "LLMJudge",
    "ModelProvider",
    "ProviderError",
    "build_panel",
]
