"""
extractor.py
=============
인터뷰 전사(transcript) -> 인수자용 '구조화 인계 문서(Markdown)' 변환.

두 단계:
1) Claude에게 전체 대화를 주고 도메인별로 핵심을 요약/구조화시킨다.
   (실제 대화에서 언급되지 않은 내용은 지어내지 말고 '언급 없음'으로 두도록 지시)
2) 그 결과 JSON을 보기 좋은 Markdown 인계 문서로 렌더링한다.

MockClient 도 지원 → 키 없이도 문서 골격이 생성된다.
"""

from __future__ import annotations

import os
import json
from datetime import datetime
from typing import List, Dict

from rubric import DOMAINS
from interviewer import Turn


EXTRACT_SYSTEM = """당신은 소상공인 M&A 인수인계 문서를 작성하는 전문 애널리스트입니다.
아래는 가게를 넘기는 사장님과의 실제 인터뷰 전사입니다.
이를 인수자(새 주인)가 바로 쓸 수 있는 '인계 지식 문서'로 구조화하세요.

[엄수]
- 전사에 실제로 나온 내용만 사용한다. 추측하거나 지어내지 않는다.
- 언급이 없는 항목은 값을 "(인터뷰에서 언급되지 않음)" 으로 둔다.
- 사장님의 표현·뉘앙스를 살리되, 인수자가 실행 가능한 문장으로 정리한다.
- 특히 '주의사항/실패담', '거래처 조건', '단골 관리'는 최대한 구체적으로.

[출력 형식] 아래 JSON '하나'만 출력한다.
{
  "summary": "인수자가 가장 먼저 알아야 할 3~5줄 핵심 요약",
  "top_tips": ["인수자를 위한 가장 값진 조언 5개 내외"],
  "domains": {
     "<domain key>": {
        "highlights": ["핵심 포인트들(문장)"],
        "action_items": ["인수자가 취해야 할 구체적 행동"],
        "watch_outs": ["주의/리스크 (없으면 빈 배열)"]
     }
  },
  "seller_message": "사장님이 새 주인에게 남기는 당부의 말 (전사 기반)"
}
"""

DOMAIN_TITLE = {d.key: d.title for d in DOMAINS}


def transcript_to_text(transcript: List[Turn]) -> str:
    lines = []
    for t in transcript:
        who = "면담원" if t.speaker == "ai" else "사장님"
        lines.append(f"{who}: {t.text}")
    return "\n".join(lines)


def extract_structured(client, model: str, transcript: List[Turn]) -> Dict:
    convo = transcript_to_text(transcript)
    user = f"[인터뷰 전사]\n{convo}\n\n위 전사를 지정된 JSON 형식으로 구조화하세요."
    raw = client.complete(
        system=EXTRACT_SYSTEM,
        messages=[{"role": "user", "content": user}],
        model=model,
    )
    return _parse(raw, transcript)


def _parse(raw: str, transcript: List[Turn]) -> Dict:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        raw = raw[raw.find("{"):]
    try:
        s, e = raw.find("{"), raw.rfind("}")
        return json.loads(raw[s:e + 1])
    except Exception:
        # 폴백: 도메인별로 전사를 대충 묶어 최소 문서라도 만든다
        by_domain: Dict[str, List[str]] = {}
        for t in transcript:
            if t.speaker == "seller":
                by_domain.setdefault("_misc", []).append(t.text)
        return {
            "summary": "(자동 구조화에 실패하여 원문 위주로 정리되었습니다.)",
            "top_tips": [],
            "domains": {
                "_misc": {"highlights": by_domain.get("_misc", []),
                          "action_items": [], "watch_outs": []}
            },
            "seller_message": "",
        }


def render_markdown(data: Dict, meta: Dict) -> str:
    md: List[str] = []
    md.append(f"# 🏪 가게 인수인계 지식 문서")
    md.append("")
    md.append(f"> 매도자 인터뷰 기반 · 자동 생성 · {datetime.now():%Y-%m-%d %H:%M}")
    md.append("")
    md.append("| 항목 | 내용 |")
    md.append("|---|---|")
    md.append(f"| 가게명 | {meta.get('store_name', '(미입력)')} |")
    md.append(f"| 매도자(사장님) | {meta.get('seller_name', '(미입력)')} |")
    md.append(f"| 면담 일시 | {meta.get('date', '')} |")
    md.append(f"| 면담 소요 | 약 {meta.get('minutes', '?')}분 |")
    md.append("")

    md.append("## ⭐ 한눈에 보는 요약")
    md.append("")
    md.append(data.get("summary", "").strip() or "_(요약 없음)_")
    md.append("")

    tips = data.get("top_tips", [])
    if tips:
        md.append("## 💡 인수자를 위한 핵심 조언 Top")
        md.append("")
        for i, tip in enumerate(tips, 1):
            md.append(f"{i}. {tip}")
        md.append("")

    md.append("## 📋 분야별 인계 노트")
    md.append("")
    domains = data.get("domains", {})
    # 루브릭 순서대로 출력
    ordered_keys = [d.key for d in DOMAINS] + [k for k in domains if k not in DOMAIN_TITLE]
    for key in ordered_keys:
        if key not in domains:
            continue
        block = domains[key]
        title = DOMAIN_TITLE.get(key, "기타")
        md.append(f"### {title}")
        md.append("")
        hl = block.get("highlights", [])
        if hl:
            md.append("**핵심 내용**")
            md.append("")
            for h in hl:
                md.append(f"- {h}")
            md.append("")
        ai = block.get("action_items", [])
        if ai:
            md.append("**✅ 인수 후 할 일**")
            md.append("")
            for a in ai:
                md.append(f"- [ ] {a}")
            md.append("")
        wo = block.get("watch_outs", [])
        if wo:
            md.append("**⚠️ 주의사항**")
            md.append("")
            for w in wo:
                md.append(f"- {w}")
            md.append("")

    msg = data.get("seller_message", "").strip()
    if msg:
        md.append("## 🙏 사장님이 새 주인에게 남기는 말")
        md.append("")
        md.append(f"> {msg}")
        md.append("")

    md.append("---")
    md.append("_이 문서는 매도자 인터뷰를 AI가 구조화한 것으로, 사실관계는 인수 실사(due diligence)로 별도 검증이 필요합니다._")
    return "\n".join(md)


def save_transcript_md(transcript: List[Turn], path: str) -> None:
    lines = ["# 인터뷰 전문(Transcript)", ""]
    for t in transcript:
        who = "**면담원**" if t.speaker == "ai" else "**사장님**"
        tag = f" _({DOMAIN_TITLE.get(t.domain, '')})_" if t.domain else ""
        lines.append(f"{who}{tag}: {t.text}")
        lines.append("")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
