"""
main.py
========
매도자 인터뷰 -> 인계 문서 전체 파이프라인 오케스트레이터 (CLI).

실행:
    python main.py                 # 실제 Claude + (가능하면)음성
    python main.py --mock          # API 키 없이 데모 (텍스트/모의응답)
    python main.py --text          # 음성 끄고 텍스트로만
    python main.py --minutes 30    # 인터뷰 시간 상한
    python main.py --store "OO분식" --seller "김OO"

산출물(./output/):
    handover_<가게>_<날짜>.md   # 구조화 인계 문서
    transcript_<가게>_<날짜>.md # 인터뷰 전문
"""

from __future__ import annotations

import os
import sys
import argparse
from datetime import datetime

from voice import Voice, VoiceConfig
from interviewer import InterviewEngine, ClaudeClient, MockClient
from extractor import extract_structured, render_markdown, save_transcript_md


DEFAULT_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-20250514")


def build_client(use_mock: bool):
    if use_mock:
        print("⚙️  Mock 모드: 실제 API 없이 데모용 응답을 사용합니다.")
        return MockClient(), "mock-model"
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("⚠️  ANTHROPIC_API_KEY 가 없어 Mock 모드로 전환합니다. "
              "(.env 참고: export ANTHROPIC_API_KEY=sk-...)")
        return MockClient(), "mock-model"
    try:
        return ClaudeClient(), DEFAULT_MODEL
    except Exception as e:
        print(f"⚠️  Anthropic 초기화 실패({e}). Mock 모드로 전환합니다.")
        return MockClient(), "mock-model"


def main():
    ap = argparse.ArgumentParser(description="매도자 인계 지식 인터뷰 AI")
    ap.add_argument("--mock", action="store_true", help="API 없이 데모 실행")
    ap.add_argument("--text", action="store_true", help="음성 끄고 텍스트로만 진행")
    ap.add_argument("--minutes", type=int, default=30, help="인터뷰 시간 상한(분)")
    ap.add_argument("--store", default="", help="가게명")
    ap.add_argument("--seller", default="", help="사장님 성함")
    args = ap.parse_args()

    # --- 초기화 ---
    voice = Voice(VoiceConfig(force_text=args.text))
    client, model = build_client(args.mock)
    engine = InterviewEngine(client, model, max_minutes=args.minutes)

    store = args.store or input("가게명을 입력하세요: ").strip() or "이름없는 가게"
    seller = args.seller or input("사장님 성함을 입력하세요: ").strip() or "사장님"

    print("\n" + "=" * 60)
    print(f"  🏪 매도자 인계 인터뷰  {voice.mode_banner}")
    print(f"  가게: {store} · 사장님: {seller} · 최대 {args.minutes}분")
    print("  (진행자: 사장님이 편히 말씀하시도록 도와주세요. 종료는 Ctrl+C)")
    print("=" * 60)

    # --- 인터뷰 루프 ---
    step = engine.opening_question()
    voice.say(step["acknowledgement"] + " " + step["next_question"])

    try:
        while step.get("should_continue", True):
            answer = voice.listen()
            if answer.lower() in {"그만", "종료", "끝", "quit", "exit"}:
                print("사장님 요청으로 인터뷰를 마칩니다.")
                break
            if not answer:
                voice.say("괜찮습니다. 편하실 때 말씀해 주세요.")
                continue
            step = engine.next_step(answer)
            voice.say(step["acknowledgement"] + " " + step["next_question"])
    except KeyboardInterrupt:
        print("\n(진행자 종료) 인터뷰를 마무리합니다.")

    # --- 인계 문서 생성 ---
    print("\n📝 인터뷰 내용을 인계 문서로 정리하는 중입니다...")
    elapsed_min = round((engine.transcript[-1].ts - engine.transcript[0].ts) / 60, 1) \
        if len(engine.transcript) >= 2 else 0
    structured = extract_structured(client, model, engine.transcript)
    meta = {
        "store_name": store,
        "seller_name": seller,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "minutes": elapsed_min,
    }
    md = render_markdown(structured, meta)

    os.makedirs("output", exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    safe_store = "".join(c for c in store if c.isalnum() or c in "._-") or "store"
    handover_path = os.path.join("output", f"handover_{safe_store}_{stamp}.md")
    transcript_path = os.path.join("output", f"transcript_{safe_store}_{stamp}.md")

    with open(handover_path, "w", encoding="utf-8") as f:
        f.write(md)
    save_transcript_md(engine.transcript, transcript_path)

    print("\n✅ 완료!")
    print(f"   • 인계 문서 : {handover_path}")
    print(f"   • 인터뷰 전문: {transcript_path}")
    print("\n----- 인계 문서 미리보기 -----\n")
    print(md[:1200] + ("\n..." if len(md) > 1200 else ""))


if __name__ == "__main__":
    main()
