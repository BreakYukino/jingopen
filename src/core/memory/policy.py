from src.core.memory.models import Decision, MemoryRecord


class MemoryPolicyEngine:
    """
    Add/update/delete/none helper for reviewed memory candidates.
    """

    def decide(self, candidate: MemoryRecord | None, existing: list[MemoryRecord]) -> Decision:
        if candidate is None:
            return Decision(action="none", reason="No memory-worthy signal detected.", memory=None)

        if not candidate.content.strip():
            return Decision(action="none", reason="Empty content.", memory=None)

        normalized = self._normalize(candidate.content)
        for mem in existing:
            if self._normalize(mem.content) == normalized:
                return Decision(action="none", reason="Duplicate memory.", memory=None)

        # A newer preference can explicitly replace an older opposite preference.
        # If user says "不喜欢X" and an existing memory includes "喜欢X", mark old one as delete.
        if "不喜欢" in candidate.content:
            for mem in existing:
                if mem.kind == "preference" and "喜欢" in mem.content and self._has_shared_chinese_keyword(
                    candidate.content, mem.content
                ):
                    return Decision(action="delete", reason="Preference conflict detected.", memory=mem)

        if candidate.kind == "fact" and self._looks_like_fact_revision(candidate.content, existing):
            for mem in existing:
                if mem.kind == "fact":
                    candidate.memory_id = mem.memory_id
                    candidate.score = min(1.0, mem.score + 0.1)
                    candidate.supersedes = mem.memory_id
                    return Decision(action="update", reason="Fact revision detected.", memory=candidate)

        # If same type exists and has overlapping tokens, update the closest one.
        for mem in existing:
            if mem.kind == candidate.kind and self._overlap(mem.content, candidate.content):
                candidate.memory_id = mem.memory_id
                candidate.score = min(1.0, mem.score + 0.1)
                candidate.supersedes = mem.memory_id
                return Decision(action="update", reason="Similar memory found, merge by update.", memory=candidate)

        return Decision(action="add", reason="New memory added.", memory=candidate)

    @staticmethod
    def _normalize(text: str) -> str:
        return " ".join(text.lower().split())

    @staticmethod
    def _overlap(a: str, b: str) -> bool:
        tokens_a = set(a.lower().split())
        tokens_b = set(b.lower().split())
        if not tokens_a or not tokens_b:
            return False
        return len(tokens_a.intersection(tokens_b)) >= 2

    @staticmethod
    def _looks_like_fact_revision(candidate: str, existing: list[MemoryRecord]) -> bool:
        if not any(mem.kind == "fact" for mem in existing):
            return False
        revision_hints = ("搬到", "现在", "之后", "改为", "换到")
        return any(hint in candidate for hint in revision_hints)

    @staticmethod
    def _has_shared_chinese_keyword(a: str, b: str) -> bool:
        keywords = ("咖啡", "拿铁", "长篇大论", "徒步", "技术决策")
        return any(keyword in a and keyword in b for keyword in keywords)
