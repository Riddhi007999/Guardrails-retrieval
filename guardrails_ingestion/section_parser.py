from __future__ import annotations

import re

from .models import SectionNode


_SECTION_RE = re.compile(r"^(Section|Rule)\s+(\d+[A-Za-z]?)\b(.*)$", re.IGNORECASE)
_NUMERIC_RE = re.compile(r"^(\d+(?:\.\d+){0,10})\b(.*)$")
_ALPHA_RE = re.compile(r"^\(([a-z])\)\s*(.*)$")
_ROMAN_RE = re.compile(r"^\(((?:i|ii|iii|iv|v|vi|vii|viii|ix|x))\)\s*(.*)$", re.IGNORECASE)
_UPPER_ALPHA_RE = re.compile(r"^\(([A-Z])\)\s*(.*)$")
_CHAPTER_RE = re.compile(r"^(CHAPTER|PART)\s+([A-Z0-9IVXLC]+)\b(.*)$", re.IGNORECASE)
_HEADING_RE = re.compile(r"^(Facts|Question|References|Discussion|Conclusion|Subject)\s*:\s*(.*)$", re.IGNORECASE)



class SectionParser:
    def parse(self, text: str) -> list[SectionNode]:
        nodes: list[SectionNode] = []
        stack: list[SectionNode] = []
        current: SectionNode | None = None
        counter = 0

        for raw_line in text.splitlines():
            line = " ".join(raw_line.split())
            if not line:
                continue

            marker = self._match_marker(line)
            if marker is None:
                if current is not None:
                    current.text_lines.append(line)
                continue

            counter += 1
            label, title, detected_level, confidence = marker
            while stack and stack[-1].normalized_hierarchy_level >= detected_level:
                stack.pop()

            parent = stack[-1] if stack else None
            section_path = list(parent.section_path) if parent else []
            section_path.append(label)
            node = SectionNode(
                section_id=f"section_{counter}",
                section_label=label,
                section_title=self._build_title(label, title),
                section_level=detected_level,
                normalized_hierarchy_level=detected_level,
                section_path=section_path,
                parent_section_id=parent.section_id if parent else None,
                parser_confidence=confidence,
            )
            if title:
                node.text_lines.append(title)
            if parent is not None:
                parent.child_ids.append(node.section_id)

            nodes.append(node)
            stack.append(node)
            current = node

        return nodes

    def _match_marker(self, line: str) -> tuple[str, str, int, float] | None:
        chapter_match = _CHAPTER_RE.match(line)
        if chapter_match:
            label = f"{chapter_match.group(1).title()} {chapter_match.group(2)}"
            return label, chapter_match.group(3).strip(), 1, 0.98

        section_match = _SECTION_RE.match(line)
        if section_match:
            label = f"{section_match.group(1).title()} {section_match.group(2)}"
            return label, section_match.group(3).strip(), 1, 0.97

        numeric_match = _NUMERIC_RE.match(line)
        if numeric_match:
            label = numeric_match.group(1)
            depth = len(label.split("."))
            return label, numeric_match.group(2).strip(), depth, 0.94

        roman_match = _ROMAN_RE.match(line)
        if roman_match:
            label = f"({roman_match.group(1).lower()})"
            return label, roman_match.group(2).strip(), 3, 0.92

        alpha_match = _ALPHA_RE.match(line)
        if alpha_match:
            label = f"({alpha_match.group(1)})"
            return label, alpha_match.group(2).strip(), 2, 0.93

        upper_alpha_match = _UPPER_ALPHA_RE.match(line)
        if upper_alpha_match:
            label = f"({upper_alpha_match.group(1)})"
            return label, upper_alpha_match.group(2).strip(), 4, 0.9

        heading_match = _HEADING_RE.match(line)
        if heading_match:
            label = heading_match.group(1).title()
            return label, heading_match.group(2).strip(), 1, 0.95

        return None

    def _build_title(self, label: str, body: str) -> str:
        body = body.strip()
        if not body:
            return label
        return f"{label} {body}".strip()
