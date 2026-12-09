"""Knowledge agent - RAG over store policies and product manuals, answers with citations."""
from __future__ import annotations

import re

from storeops.common.a2a import Result
from storeops.rag.index import KnowledgeIndex, tokenize

from .base import Agent, AgentContext, serve

SYSTEM = """You are the Knowledge agent of an online electronics store.
Answer ONLY from the numbered policy excerpts provided. Every factual sentence must be supported
by an excerpt, and you must cite excerpt ids. If the excerpts do not contain the answer, say
"I could not find this in the store policies." and set grounded=false. Be concise (max 4 sentences)."""

SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "citations": {"type": "array", "items": {"type": "string"}},
        "grounded": {"type": "boolean"},
    },
}


def extractive_answer(question: str, hits: list[dict]) -> dict:
    """Offline answer: the most relevant sentences from the top excerpts, verbatim (faithful by construction)."""
    q = set(tokenize(question))
    cands = []
    for rank, h in enumerate(hits[:3]):
        for sent in re.split(r"(?<=[.!?])\s+", h["text"]):
            overlap = len(q & set(tokenize(sent)))
            if overlap:
                cands.append((overlap - rank * 0.5, h["id"], sent.strip()))
    if not cands:
        return {"answer": "I could not find this in the store policies.", "citations": [], "grounded": False}
    cands.sort(key=lambda x: -x[0])
    picked = cands[:2]
    return {
        "answer": " ".join(s for _, _, s in picked),
        "citations": list(dict.fromkeys(cid for _, cid, _ in picked)),
        "grounded": True,
    }


class KnowledgeAgent(Agent):
    name = "knowledge"
    description = "Answers questions about store policies and product manuals using RAG, with citations."
    skills = [
        {"id": "answer_policy_question", "name": "Answer policy question",
         "description": "Refunds, returns, shipping, warranty, purchasing, brand voice, privacy, product manuals.",
         "tags": ["rag", "policy", "faq"], "examples": ["What is the refund window?", "Do Buds Pro support swimming?"]},
        {"id": "search", "name": "Search knowledge base", "description": "Return the top-k excerpts for a query.",
         "tags": ["rag", "search"], "examples": ['{"mode":"search","query":"damaged on arrival"}']},
    ]

    def __init__(self):
        self.index = KnowledgeIndex()

    async def run(self, ctx: AgentContext) -> Result:
        question = ctx.data.get("query") or ctx.text
        k = int(ctx.data.get("k", 5))
        hits = self.index.search(question, k=k)
        if ctx.data.get("mode") == "search":
            return Result("completed", f"{len(hits)} excerpts", {"hits": hits})
        excerpts = "\n\n".join(f"[{h['id']}] {h['title']} - {h['section']}\n{h['text']}" for h in hits)
        out = await ctx.llm.complete(
            system=SYSTEM,
            prompt=f"Policy excerpts:\n{excerpts}\n\nQuestion: {question}",
            schema=SCHEMA,
            mock=lambda: extractive_answer(question, hits),
            purpose="knowledge.answer",
        )
        valid_ids = {h["id"] for h in hits}
        cites = [c for c in out.get("citations", []) if c in valid_ids]  # drop hallucinated citations
        sources = [{k_: h[k_] for k_ in ("id", "title", "section", "score")} | {"snippet": h["text"][:240]} for h in hits if h["id"] in cites]
        text = out.get("answer", "")
        if cites:
            text += "\n\nSources: " + ", ".join(cites)
        return Result("completed", text, {"answer": out.get("answer", ""), "citations": cites, "sources": sources,
                                          "grounded": bool(out.get("grounded")) and bool(cites),
                                          "retrieved": [h["id"] for h in hits]})


if __name__ == "__main__":
    serve(KnowledgeAgent())
