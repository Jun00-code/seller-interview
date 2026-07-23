"""
interviewer.py
===============
Claude를 '따뜻한 면담원'으로 구동하는 인터뷰 엔진.

핵심 아이디어:
- 정해진 질문지를 기계적으로 읽지 않는다.
- 매 턴마다 Claude에게 (지금까지 대화 + 루브릭 체크리스트)를 주고,
  "다음에 무엇을 물어야 가장 값진 암묵지를 뽑아낼지"를 판단시킨다.
- Claude는 매 응답을 아래 JSON으로 반환한다:
    {
      "acknowledgement": "<사장님 답변에 대한 짧고 따뜻한 반응>",
      "next_question": "<다음 질문 (한 번에 하나만)>",
      "current_domain": "<루브릭 domain key>",
      "covered": ["<이번 답변으로 충분히 채워진 domain key들>"],
      "should_continue": true/false,
      "note": "<진행자용 내부 메모 (선택)>"
    }
- should_continue=false 이면(모든 핵심 도메인 커버 or 시간 종료) 인터뷰를 마무리한다.

Anthropic 미설치/키 없음 상황을 위한 MockClient 포함 → 데모가 안 끊긴다.
"""

from __future__ import annotations

import os
import json
import time
from dataclasses import dataclass, field
from typing import List, Dict, Optional

from rubric import DOMAINS, domains_as_prompt_block


SYSTEM_PROMPT = f"""당신은 소상공인 M&A(가게 양수도) 현장의 '인수인계 면담원'입니다.
지금 60~70대 사장님이 오래 운영하던 가게를 새 주인에게 넘기기 직전이며,
당신은 30분간 사장님과 대화하며 '재무제표에는 없는 값진 지식(암묵지)'을 기록합니다.

[말투와 태도]
- 사장님을 깍듯이 존중하고, 손주뻘 후배가 어른께 배우듯 따뜻하고 편안하게.
- 한 번에 딱 한 가지만 여쭙는다. 어려운 용어·외래어 금지, 짧고 쉬운 문장.
- 답변에 먼저 진심으로 공감/반응한 뒤 다음 질문으로 자연스럽게 넘어간다.
- 사장님이 자랑스러워하실 만한 노하우는 알아봐 드리고, 실패담엔 위로를 담는다.
- 절대 심문하듯 몰아붙이지 않는다. 사장님의 이야기가 곁길로 새도 값진 정보면 따라간다.

[면담 목표 — 아래 도메인을 골고루 채운다]
{domains_as_prompt_block()}

[진행 원칙]
- 이미 충분히 다룬 도메인은 반복하지 않는다.
- 아직 비어있고 인수자에게 가장 값진 도메인을 우선한다.
- 사장님 답이 짧거나 겉돌면, 구체적 사례("기억나는 손님/사건")를 청한다.
- 모든 핵심 도메인이 어느 정도 채워졌거나 마무리 신호가 오면 should_continue=false.

[반드시 지킬 출력 형식]
당신의 모든 응답은 아래 JSON '하나'만 출력한다. 다른 설명·마크다운 금지.
{{
  "acknowledgement": "사장님 답변에 대한 짧고 따뜻한 반응 (1~2문장)",
  "next_question": "다음에 여쭐 질문 하나 (마무리면 감사 인사)",
  "current_domain": "위 도메인 key 중 하나",
  "covered": ["이번 답변으로 충분히 채워진 domain key 목록"],
  "should_continue": true,
  "note": "진행자용 내부 메모 (선택, 없으면 빈 문자열)"
}}
"""


@dataclass
class Turn:
    speaker: str   # "ai" or "seller"
    text: str
    domain: str = ""
    ts: float = field(default_factory=time.time)


class InterviewEngine:
    def __init__(self, client, model: str, max_minutes: int = 30,
                 max_questions: int = 40):
        self.client = client
        self.model = model
        self.max_seconds = max_minutes * 60
        self.max_questions = max_questions
        self.transcript: List[Turn] = []
        self.covered: set[str] = set()
        self.start_ts: Optional[float] = None
        self._messages: List[Dict] = []   # Claude 대화 히스토리

    # ---------- 대화 흐름 ----------
    def opening_question(self) -> Dict:
        """첫 질문. 사장님이 편하게 말문을 열도록 첫 도메인의 seed로 시작."""
        self.start_ts = time.time()
        first = DOMAINS[0]
        payload = {
            "acknowledgement": "사장님, 오늘 귀한 시간 내주셔서 정말 감사합니다. "
                               "그동안 이 가게를 지켜오신 이야기를 편하게 들려주시면 됩니다.",
            "next_question": first.seed,
            "current_domain": first.key,
            "covered": [],
            "should_continue": True,
            "note": "opening",
        }
        self.transcript.append(Turn("ai", payload["acknowledgement"] + " " + payload["next_question"],
                                    first.key))
        # Claude 히스토리에도 첫 질문을 assistant 발화로 심어둔다.
        self._messages.append({"role": "assistant", "content": json.dumps(payload, ensure_ascii=False)})
        return payload

    def _remaining_domains(self) -> List[str]:
        return [d.key for d in DOMAINS if d.key not in self.covered]

    def _time_up(self) -> bool:
        if self.start_ts is None:
            return False
        return (time.time() - self.start_ts) >= self.max_seconds

    def next_step(self, seller_answer: str) -> Dict:
        """사장님 답변을 받아 다음 AI 응답(JSON dict)을 만든다."""
        self.transcript.append(Turn("seller", seller_answer))

        # Claude에게 현재 진행 상황을 함께 전달
        status = {
            "elapsed_min": round((time.time() - self.start_ts) / 60, 1) if self.start_ts else 0,
            "max_min": self.max_seconds // 60,
            "covered_domains": sorted(self.covered),
            "remaining_domains": self._remaining_domains(),
        }
        user_content = (
            f"[사장님 답변]\n{seller_answer}\n\n"
            f"[진행상황]\n{json.dumps(status, ensure_ascii=False)}\n\n"
            "위 답변에 반응하고, 아직 비어있는 도메인 중 가장 값진 것을 이어서 여쭤보세요. "
            "지정된 JSON 형식으로만 답하세요."
        )
        self._messages.append({"role": "user", "content": user_content})

        raw = self.client.complete(
            system=SYSTEM_PROMPT, messages=self._messages, model=self.model
        )
        data = self._parse(raw)

        # 히스토리/상태 갱신
        self._messages.append({"role": "assistant", "content": json.dumps(data, ensure_ascii=False)})
        for k in data.get("covered", []):
            if any(d.key == k for d in DOMAINS):
                self.covered.add(k)
        ai_line = (data.get("acknowledgement", "") + " " + data.get("next_question", "")).strip()
        self.transcript.append(Turn("ai", ai_line, data.get("current_domain", "")))

        # 종료 조건: 모델이 끝내자거나 / 시간 초과 / 질문 상한 / 전 도메인 커버
        n_q = sum(1 for t in self.transcript if t.speaker == "ai")
        if (not data.get("should_continue", True) or self._time_up()
                or n_q >= self.max_questions or not self._remaining_domains()):
            data["should_continue"] = False
        return data

    # ---------- 파싱 ----------
    @staticmethod
    def _parse(raw: str) -> Dict:
        raw = raw.strip()
        # 혹시 코드펜스가 붙어오면 제거
        if raw.startswith("```"):
            raw = raw.strip("`")
            raw = raw[raw.find("{"):]
        try:
            start, end = raw.find("{"), raw.rfind("}")
            return json.loads(raw[start:end + 1])
        except Exception:
            # 파싱 실패 시 안전한 기본 응답
            return {
                "acknowledgement": "말씀 감사합니다.",
                "next_question": "조금 더 자세히 말씀해 주실 수 있을까요?",
                "current_domain": "",
                "covered": [],
                "should_continue": True,
                "note": "parse_fallback",
            }


# ===================== Anthropic 클라이언트 =====================
class ClaudeClient:
    """Anthropic Messages API 래퍼."""

    def __init__(self, api_key: Optional[str] = None):
        from anthropic import Anthropic
        self._client = Anthropic(api_key=api_key or os.environ.get("ANTHROPIC_API_KEY"))

    def complete(self, system: str, messages: List[Dict], model: str) -> str:
        resp = self._client.messages.create(
            model=model,
            max_tokens=1024,
            system=system,
            messages=messages,
        )
        return "".join(block.text for block in resp.content if block.type == "text")


class MockClient:
    """API 키 없이 데모/테스트할 때 쓰는 가짜 클라이언트.
    루브릭을 순서대로 훑으며 그럴듯한 질문을 돌려준다."""

    def __init__(self):
        self._idx = 0

    def complete(self, system: str, messages: List[Dict], model: str) -> str:
        # 추출(인계 문서 생성) 요청이면 구조화 JSON을 돌려준다
        if "인계 문서" in system or "애널리스트" in system:
            return self._mock_extract(messages)

        # 인터뷰 진행: 방금 받은 답변은 '직전 도메인'을 채운 것으로 보고,
        # 다음 도메인으로 순서대로 넘어간다. (opening이 DOMAINS[0]을 이미 물었으므로
        # 첫 답변 처리 시 _idx=0 → 직전 도메인 daily_ops 커버, 다음은 DOMAINS[1])
        just_covered = DOMAINS[self._idx].key
        self._idx += 1

        if self._idx >= len(DOMAINS):
            return json.dumps({
                "acknowledgement": "사장님, 오늘 정말 값진 이야기 많이 들려주셨습니다.",
                "next_question": "귀한 시간 내주셔서 진심으로 감사합니다. 늘 건강하세요.",
                "current_domain": "handover",
                "covered": [just_covered],
                "should_continue": False, "note": "mock_end",
            }, ensure_ascii=False)

        d = DOMAINS[self._idx]
        return json.dumps({
            "acknowledgement": "아, 그러셨군요. 오래 하셨으니 다 몸으로 아시는 거네요.",
            "next_question": d.seed,
            "current_domain": d.key,
            "covered": [just_covered],
            "should_continue": True,
            "note": "mock",
        }, ensure_ascii=False)

    @staticmethod
    def _mock_extract(messages: List[Dict]) -> str:
        """전사에서 사장님 발화를 도메인별로 대충 묶어 구조화 JSON 생성(데모용)."""
        convo = messages[-1]["content"] if messages else ""
        # 사장님 발화만 추려 highlights 재료로 사용
        seller_lines = [ln.split("사장님:", 1)[1].strip()
                        for ln in convo.splitlines() if "사장님:" in ln]
        domains_out = {}
        for i, d in enumerate(DOMAINS):
            chunk = seller_lines[i:i + 1]
            domains_out[d.key] = {
                "highlights": chunk or ["(인터뷰에서 언급되지 않음)"],
                "action_items": [f"{d.title} 관련 세부사항 인수 첫 주에 재확인"],
                "watch_outs": [],
            }
        return json.dumps({
            "summary": "(데모/Mock 모드) 실제 Claude 연결 시 도메인별 요약이 자동 채워집니다.",
            "top_tips": ["단골 명단과 취향을 인계받을 것",
                         "핵심 거래처의 결제·납품 조건을 문서로 받을 것",
                         "성수기/비수기 현금흐름을 미리 파악할 것"],
            "domains": domains_out,
            "seller_message": "새 주인장, 손님들 얼굴 기억해주고 인사만 잘해도 반은 갑니다.",
        }, ensure_ascii=False)
