from uuid import uuid4

from src.core.memory.models import MemoryRecord


class MemoryExtractor:
    """
    Rule-based candidate extractor for reviewed dialogue.
    In later phases this will be replaced by an LLM-based extractor.
    """

    FACT_HINTS = ("我是", "我在", "我叫", "我住在", "搬到", "正在做", "my name", "i am", "i work")
    PREFERENCE_HINTS = (
        "喜欢",
        "不喜欢",
        "偏好",
        "希望",
        "能吃",
        "不能吃",
        "不太能吃",
        "吃不了",
        "不吃",
        "忌口",
        "prefer",
        "like",
        "dislike",
    )
    EMOTION_HINTS = ("难过", "开心", "焦虑", "生气", "低落", "压力", "sad", "happy", "anxious", "angry")

    def extract(self, user_id: str, message: str, session_id: str | None = None) -> MemoryRecord | None:
        text = message.strip()
        lower = text.lower()
        if self._looks_like_question(text) or self._looks_like_relationship_probe(text) or self._looks_like_chat_repair(text):
            return None

        if self._contains(lower, self.EMOTION_HINTS):
            kind = "emotion"
        elif self._contains(lower, self.PREFERENCE_HINTS):
            kind = "preference"
        elif self._contains(lower, self.FACT_HINTS):
            kind = "fact"
        else:
            return None

        return MemoryRecord(
            memory_id=str(uuid4()),
            user_id=user_id,
            kind=kind,
            content=text,
            score=0.5,
            session_id=session_id,
            evidence=text,
        )

    @staticmethod
    def _contains(text: str, hints: tuple[str, ...]) -> bool:
        return any(h in text for h in hints)

    @staticmethod
    def _looks_like_question(text: str) -> bool:
        question_hints = ("？", "?", "什么", "哪里", "为什么", "怎么", "是否", "吗")
        return any(hint in text for hint in question_hints)

    @staticmethod
    def _looks_like_relationship_probe(text: str) -> bool:
        probes = (
            "你是不是喜欢我",
            "你喜不喜欢我",
            "你喜欢我吗",
            "你都没说喜欢我",
            "我喜不喜欢",
        )
        return any(probe in text for probe in probes)

    @staticmethod
    def _looks_like_chat_repair(text: str) -> bool:
        repair_hints = (
            "不是你问",
            "不是我说",
            "我说的是",
            "你刚刚问",
            "你刚才问",
            "只是确认一下",
            "对的",
            "嗯嗯是的",
        )
        return any(hint in text for hint in repair_hints)
