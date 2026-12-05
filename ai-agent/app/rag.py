from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from app.models import RagSnippet


def _tokenize(text: str) -> list[str]:
    """混合分词：提取英文/编号 token（如 eq-001）以及中文单字与二元词组。"""
    lowered = text.lower()
    tokens: list[str] = []
    # 英文单词与设备/物料编号（如 eq-001, mat-light-01）
    tokens.extend(re.findall(r"[a-z0-9]+(?:[-_][a-z0-9]+)*", lowered))
    # 中文字符序列拆分为单字 + bigram
    for seq in re.findall(r"[\u4e00-\u9fff]+", lowered):
        chars = list(seq)
        tokens.extend(chars)
        for i in range(len(chars) - 1):
            tokens.append(chars[i] + chars[i + 1])
    return tokens


@dataclass
class _KBChunk:
    doc_id: str
    title: str
    category: str
    aliases: list[str]
    content: str
    self_check_steps: list[str]
    tokens: list[str]
    tf: Counter[str]


class KnowledgeBase:
    """园区设备故障排查知识库 RAG 检索引擎（BM25 + 设备别名精确加权）。"""

    def __init__(self, knowledge_path: Path) -> None:
        self.knowledge_path = knowledge_path
        self.chunks: list[_KBChunk] = []
        self.idf: dict[str, float] = {}
        self.avg_len: float = 1.0
        self.reload()

    def reload(self) -> None:
        raw = self.knowledge_path.read_text(encoding="utf-8")
        sections = re.split(r"(?m)^##\s+", raw)
        parsed: list[_KBChunk] = []
        for sec in sections:
            sec = sec.strip()
            if not sec.startswith("["):
                continue
            lines = sec.splitlines()
            header = lines[0].strip()
            match = re.match(r"^\[([^\]]+)\]\s*(.+)$", header)
            if not match:
                continue
            doc_id, title = match.group(1).strip(), match.group(2).strip()
            body = "\n".join(lines[1:]).strip()

            category = "通用"
            aliases: list[str] = []
            steps: list[str] = []
            in_steps = False
            for line in lines[1:]:
                stripped = line.strip()
                if stripped.startswith("- 设备类别:"):
                    category = stripped.split(":", 1)[1].strip()
                    in_steps = False
                elif stripped.startswith("- 适用设备:"):
                    aliases = [a.strip().lower() for a in stripped.split(":", 1)[1].split(",") if a.strip()]
                    in_steps = False
                elif stripped.startswith("- 优先自助排查步骤:"):
                    in_steps = True
                elif stripped.startswith("- ") and not re.match(r"^\d+\.", stripped):
                    in_steps = False
                elif in_steps and re.match(r"^\d+\.\s+", stripped):
                    steps.append(re.sub(r"^\d+\.\s+", "", stripped))

            full_text = f"{title}\n{body}"
            tokens = _tokenize(full_text)
            parsed.append(
                _KBChunk(
                    doc_id=doc_id,
                    title=title,
                    category=category,
                    aliases=aliases,
                    content=body,
                    self_check_steps=steps,
                    tokens=tokens,
                    tf=Counter(tokens),
                )
            )

        self.chunks = parsed
        total_docs = len(parsed) or 1
        df: Counter[str] = Counter()
        for chunk in parsed:
            df.update(chunk.tf.keys())
        self.idf = {
            tok: math.log(1.0 + (total_docs - freq + 0.5) / (freq + 0.5))
            for tok, freq in df.items()
        }
        self.avg_len = (sum(len(c.tokens) for c in parsed) / total_docs) or 1.0

    def search(self, query: str, top_k: int = 2) -> list[RagSnippet]:
        """检索最相关的知识库片段，支持关键词语义匹配与设备编号精确加权。"""
        q_clean = query.strip()
        if not q_clean or not self.chunks:
            return []
        q_lower = q_clean.lower()
        q_tokens = _tokenize(q_clean)
        if not q_tokens:
            return []

        k1 = 1.5
        b = 0.75
        scored: list[tuple[float, _KBChunk]] = []
        for chunk in self.chunks:
            score = 0.0
            dl = len(chunk.tokens) or 1
            for tok in set(q_tokens):
                freq = chunk.tf.get(tok, 0)
                if freq <= 0:
                    continue
                idf = self.idf.get(tok, 0.0)
                denom = freq + k1 * (1.0 - b + b * dl / self.avg_len)
                score += idf * (freq * (k1 + 1.0)) / denom

            # 设备编号 / 设备别名精确命中加权
            for alias in chunk.aliases:
                if alias and alias in q_lower:
                    score += 6.0
            if chunk.category.lower() in q_lower:
                score += 2.5
            if score > 0:
                scored.append((score, chunk))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            RagSnippet(
                doc_id=chunk.doc_id,
                title=chunk.title,
                category=chunk.category,
                score=round(score, 3),
                content=chunk.content,
                self_check_steps=chunk.self_check_steps,
            )
            for score, chunk in scored[:top_k]
        ]
