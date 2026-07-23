# CLAUDE.md — 매도자 인계 지식 인터뷰 AI

Claude Code가 이 프로젝트를 이어서 개발할 때 참고하는 컨텍스트 파일.

## 무엇을 하는 프로젝트인가

소상공인 M&A(가게 양수도) 현장에서, 가게를 넘기는 **60~70대 사장님**과
30분간 **음성 인터뷰**를 진행해 재무제표엔 없는 **암묵지**(단골·거래처·상권·
계절성·실패담 등)를 뽑아내고, 인수자용 **구조화 인계 문서(Markdown)** 를 자동 생성한다.

해커톤 M&A 프로젝트용 프로토타입.

핵심 설계 원칙: **"AI 두뇌 = Claude API" 와 "음성 입출력 = 로컬 무료 STT/TTS" 를 분리**한다.
Anthropic API 키 하나로 두뇌가 돌고, 음성은 로컬 컴포넌트(faster-whisper / macOS `say` / pyttsx3)로 붙인다.

## 파이프라인

```
사장님 음성 → STT(voice.Listener) → interviewer.InterviewEngine (Claude가 다음 질문 판단)
   → TTS(voice.Speaker)로 질문 → … 반복 … → extractor (Claude가 전사를 구조화) → handover_*.md
```

## 파일 구조와 책임

| 파일 | 책임 | 수정 시 주의 |
|---|---|---|
| `rubric.py` | 인터뷰 '지식 지도'. 11개 `Domain`(key/title/why/seed/probes/must_have) | 도메인 추가/변경 시 `extractor.DOMAIN_TITLE`와 렌더링 순서에 자동 반영됨. key는 고유해야 함 |
| `voice.py` | STT/TTS 계층. `Voice`=`Speaker`+`Listener` | 오디오 라이브러리 없으면 **텍스트 폴백**이 기본 동작. 이 폴백을 절대 깨지 말 것 |
| `interviewer.py` | `InterviewEngine`(대화 상태·종료조건), `ClaudeClient`(실제 API), `MockClient`(키 없이 데모) | Claude는 **JSON만** 반환하도록 프롬프트됨. 스키마 바꾸면 `_parse`와 `main` 루프도 함께 수정 |
| `extractor.py` | 전사 → 구조화 JSON → 인계 Markdown 렌더링 | "전사에 없는 내용 지어내지 말 것" 지시가 프롬프트에 있음. 유지할 것 |
| `main.py` | CLI 오케스트레이터. 인자 파싱→인터뷰 루프→문서 생성 | 산출물은 `./output/`에 저장 |

## 실행법

```bash
# 키 없이 전체 흐름 데모 (API 비용 0) — 개발 중 이걸로 테스트 권장
python main.py --mock --text

# 실제 Claude, 텍스트 입력
export ANTHROPIC_API_KEY=sk-ant-...
python main.py --text --store "행복분식" --seller "김순자"

# 음성까지 (마이크 필요)
pip install -r requirements.txt
python main.py --store "행복분식" --seller "김순자"
```

플래그: `--mock`(모의), `--text`(음성끄기), `--minutes N`, `--store`, `--seller`

## 개발 시 규칙

- **테스트는 `--mock --text`로.** 실제 API를 매번 때리지 말 것. `MockClient`는 인터뷰
  진행 응답과 인계 문서 추출 응답을 **둘 다** 흉내 낸다(system 프롬프트 문자열로 분기).
- 코드 수정 후 최소 검증:
  ```bash
  python -m py_compile *.py
  printf '답변1\n답변2\n답변3\n' | python main.py --mock --text --store T --seller S
  ```
- `MockClient`는 `_idx`로 도메인을 순서대로 진행한다. `DOMAINS` 개수/순서를 바꾸면
  mock 흐름도 그에 맞춰 자동 동작하지만, `_mock_extract`의 매핑도 함께 확인할 것.
- 주석·사용자 대면 문자열은 **한국어**로 유지(대상 사용자가 한국 소상공인).
- 고령자 친화 원칙 훼손 금지: 한 번에 한 질문, 공감 먼저·질문 나중, Enter 토글 녹음.

## 알려진 TODO / 확장 포인트

- [ ] `main.py`의 기본 모델 문자열(`DEFAULT_MODEL`)이 예시값 → **현재 유효한 Anthropic 모델명으로 교체 필요**
- [ ] 인계 문서 **PDF 내보내기** (인수자 전달용)
- [ ] 인터뷰 답변을 **실사(due diligence) 체크리스트와 자동 대조** → 빠진 확인사항 추출
- [ ] 인수자용 **"첫 30일 액션플랜"** 자동 생성
- [ ] 웹 UI(큰 버튼) 래핑, 세션 저장/재개

## 데이터 민감성

인터뷰에는 개인 이름·거래처·연락처 등 민감정보가 포함될 수 있다.
`output/` 산출물은 커밋하지 말 것(`.gitignore` 권장). 외부 전송 시 동의·비식별화 고려.
