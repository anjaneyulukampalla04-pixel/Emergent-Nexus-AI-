"""
Knowledge Graph Builder — Capability #1 (Research & Knowledge Intelligence).

Extracts entities, concepts, and semantic relationships from research text
or Knowledge Hub documents to produce a structured graph `{ nodes, edges }`
for UI visualization and related-concept discovery.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Dict, List, Tuple


_RELATION_VERBS = [
    ("uses", re.compile(r"\b([A-Z][A-Za-z0-9_+-]{2,})\s+(?:uses|utilizes|leverages)\s+([A-Z][A-Za-z0-9_+-]{2,})")),
    ("depends_on", re.compile(r"\b([A-Z][A-Za-z0-9_+-]{2,})\s+(?:depends on|requires|builds on)\s+([A-Z][A-Za-z0-9_+-]{2,})")),
    ("produces", re.compile(r"\b([A-Z][A-Za-z0-9_+-]{2,})\s+(?:produces|generates|outputs|delivers)\s+([A-Z][A-Za-z0-9_+-]{2,})")),
    ("integrates", re.compile(r"\b([A-Z][A-Za-z0-9_+-]{2,})\s+(?:integrates|connects)\s+(?:with\s+)?([A-Z][A-Za-z0-9_+-]{2,})")),
]

_STOP_ENTITIES = {
    "The", "This", "That", "These", "Those", "There", "Here", "When", "Where",
    "What", "Which", "While", "With", "From", "Into", "About", "After", "Before",
    "However", "Therefore", "Summary", "Conclusion", "Introduction", "Overview",
}


def build_knowledge_graph(
    documents: List[Tuple[str, str]],
    max_nodes: int = 18,
) -> Dict[str, List[dict]]:
    """
    Build a knowledge graph from a list of `(source_label, text)` tuples.

    Returns:
        {
          "nodes": [{ "id": str, "label": str, "kind": "source"|"concept", "weight": int }],
          "edges": [{ "source": str, "target": str, "relation": str }]
        }
    """
    nodes_map: Dict[str, dict] = {}
    edges_set: set[tuple[str, str, str]] = set()
    concept_counts: Counter[str] = Counter()
    source_concepts: Dict[str, Counter[str]] = {}

    for src_label, text in documents:
        if not text:
            continue
        src_id = f"src:{src_label}"
        nodes_map[src_id] = {
            "id": src_id,
            "label": src_label,
            "kind": "source",
            "weight": 3,
        }
        source_concepts.setdefault(src_id, Counter())

        # Extract capitalized multi-word or technical terms
        candidates = re.findall(r"\b[A-Z][A-Za-z0-9_+-]{2,}(?:\s+[A-Z][A-Za-z0-9_+-]{2,})?\b", text)
        for cand in candidates:
            term = cand.strip()
            if term in _STOP_ENTITIES or len(term) > 36:
                continue
            concept_counts[term] += 1
            source_concepts[src_id][term] += 1

        # Extract explicit verb-based relations
        for rel_name, pat in _RELATION_VERBS:
            for m in pat.finditer(text):
                a, b = m.group(1).strip(), m.group(2).strip()
                if a not in _STOP_ENTITIES and b not in _STOP_ENTITIES and a != b:
                    edges_set.add((f"concept:{a}", f"concept:{b}", rel_name))
                    concept_counts[a] += 2
                    concept_counts[b] += 2

    top_concepts = [c for c, _ in concept_counts.most_common(max_nodes)]
    top_set = set(top_concepts)

    for concept in top_concepts:
        cid = f"concept:{concept}"
        nodes_map[cid] = {
            "id": cid,
            "label": concept,
            "kind": "concept",
            "weight": min(5, 1 + concept_counts[concept]),
        }

    # Connect sources to their top concepts
    for src_id, counts in source_concepts.items():
        for concept, _ in counts.most_common(6):
            if concept in top_set:
                edges_set.add((src_id, f"concept:{concept}", "mentions"))

    # Connect co-occurring concepts within the same source
    for src_id, counts in source_concepts.items():
        local = [c for c, _ in counts.most_common(4) if c in top_set]
        for i in range(len(local)):
            for j in range(i + 1, len(local)):
                edges_set.add((f"concept:{local[i]}", f"concept:{local[j]}", "related_to"))

    # Keep only edges whose endpoints exist in nodes_map
    edges = [
        {"source": s, "target": t, "relation": r}
        for (s, t, r) in sorted(edges_set)
        if s in nodes_map and t in nodes_map
    ]

    return {
        "nodes": list(nodes_map.values()),
        "edges": edges,
    }
