# 🏪 매도자 인계 지식 인터뷰 AI

가게를 넘기는 **60~70대 사장님**과 30분간 대화하며, 재무제표엔 없는
**암묵지(단골·거래처·상권·계절성·실패담 등)** 를 음성으로 인터뷰하고,
인수자용 **구조화 인계 문서(Markdown)** 를 자동 생성합니다.

> 해커톤 M&A 프로젝트용 프로토타입. "AI 두뇌 = Claude", "음성 = 로컬 무료 STT/TTS"로 분리 설계.

## 구조

```
seller_interview/
├── rubric.py        # 인터뷰 '지식 지도' — 11개 도메인 + 질문/체크리스트
├── voice.py         # 음성 입출력 (STT: faster-whisper / TTS: say·pyttsx3), 없으면 텍스트 폴백
├── interviewer.py   # Claude 인터뷰 엔진 (동적 후속질문) + MockClient
├── extractor.py     # 전사 → 구조화 인계 문서(Markdown) 변환
├── main.py          # 전체 파이프라인 CLI
├── requirements.txt
└── .env.example
```

파이프라인: `사장님 음성` → `STT` → `Claude(다음 질문 판단)` → `TTS 질문` → … → `Claude(구조화)` → `인계 문서.md`

## 빠른 시작

```bash
# 1) (권장) 가상환경
python -m venv .venv && source .venv/bin/activate

# 2) 최소 설치 — AI만. 음성 없이 텍스트로 먼저 돌려보기
pip install anthropic
export ANTHROPIC_API_KEY=sk-ant-...
python main.py --text --store "행복분식" --seller "김순자"

# 3) 음성까지 (마이크 필요)
pip install -r requirements.txt
python main.py --store "행복분식" --seller "김순자"

# 4) API 키 없이 데모만 보기 (모의 응답)
python main.py --mock --text
```

## 옵션

| 플래그 | 설명 |
|---|---|
| `--mock` | API 키 없이 데모용 응답으로 전체 흐름 시연 |
| `--text` | 음성 끄고 텍스트 입력으로 진행 (조용한 환경/디버깅) |
| `--minutes 30` | 인터뷰 시간 상한 |
| `--store`, `--seller` | 가게명·사장님 성함 |

## 산출물 (`./output/`)

- `handover_*.md` — 요약 · 핵심 조언 Top · 분야별 인계 노트(할 일 체크박스 포함) · 사장님 당부
- `transcript_*.md` — 인터뷰 전문(도메인 태그 포함)

## 고령자 친화 설계 포인트

- 한 번에 **한 질문만**, 쉬운 말, 공감 먼저 → 질문 나중.
- 녹음은 **Enter로 시작/종료** (침묵감지 대신) — 말 사이 공백이 길어도 안전, 진행자가 옆에서 조작하는 실제 면담 상황에 맞춤.
- 전사 결과를 화면에 띄우고 진행자가 **즉석 교정** 가능.
- 음성 라이브러리·마이크가 없어도 **자동 텍스트 폴백** → 데모가 끊기지 않음.

## 다음 확장 아이디어

- 웹 UI(큰 버튼) 래핑, PDF 내보내기(`pdf` 스킬 연동)
- 실사(due diligence) 체크리스트와 자동 대조
- 인수자용 "첫 30일 액션플랜" 자동 생성
