"""
voice.py
=========
음성 입출력 계층. "AI 두뇌(Claude)"와 분리되어 있다.

설계 원칙 (60~70대 사용자 + 해커톤 데모 안정성):
1. 고령자 친화: 크고 또렷한 안내, 천천히 말하는 TTS, 조작은 진행자(면담원)가 대신.
2. 무조건 돌아간다: 오디오 라이브러리/마이크가 없으면 자동으로 '텍스트 모드'로 폴백.
3. 유료 API 불필요: STT는 로컬 faster-whisper, TTS는 OS 내장(macOS `say`) 또는 pyttsx3.

turn 방식:
- 진행자가 Enter를 누르면 녹음 시작, 다시 Enter를 누르면 녹음 종료(사장님이 편하게 말하도록).
- VAD(침묵감지) 대신 Enter-toggle을 쓰는 이유: 고령자는 말 사이 공백이 길고,
  진행자가 옆에서 노트북을 조작하는 실제 면담 상황이 가장 흔하기 때문. 훨씬 안정적.
"""

from __future__ import annotations

import os
import sys
import shutil
import tempfile
import subprocess
from dataclasses import dataclass


# ----- 선택적 의존성 로딩 (없으면 우아하게 폴백) -----
def _try_import(name):
    try:
        return __import__(name)
    except Exception:
        return None


_sd = _try_import("sounddevice")
_np = _try_import("numpy")
_sf = _try_import("soundfile")
_pyttsx3 = _try_import("pyttsx3")


@dataclass
class VoiceConfig:
    force_text: bool = False        # True면 무조건 텍스트 모드
    slow_tts: bool = True           # 고령자용 느린 발화
    sample_rate: int = 16000
    whisper_model: str = "small"    # tiny/base/small/medium; 한국어는 small 이상 권장
    language: str = "ko"


class Speaker:
    """텍스트 -> 음성 (TTS)."""

    def __init__(self, cfg: VoiceConfig):
        self.cfg = cfg
        self._engine = None
        self._mode = self._pick_mode()
        if self._mode == "pyttsx3":
            self._engine = _pyttsx3.init()
            rate = self._engine.getProperty("rate")
            self._engine.setProperty("rate", int(rate * (0.82 if cfg.slow_tts else 1.0)))
            # 한국어 음성이 있으면 우선 선택
            for v in self._engine.getProperty("voices"):
                if "ko" in (getattr(v, "id", "") + getattr(v, "name", "")).lower():
                    self._engine.setProperty("voice", v.id)
                    break

    def _pick_mode(self) -> str:
        if self.cfg.force_text:
            return "text"
        if sys.platform == "darwin" and shutil.which("say"):
            return "say"           # macOS 내장, 품질 좋고 설치 불필요
        if _pyttsx3 is not None:
            return "pyttsx3"        # 크로스플랫폼
        return "text"

    @property
    def is_voice(self) -> bool:
        return self._mode != "text"

    def say(self, text: str) -> None:
        # 화면에는 항상 출력 (진행자/사장님이 눈으로도 확인)
        print(f"\n🧑‍💼 AI 면담원: {text}\n")
        if self._mode == "say":
            rate = "150" if self.cfg.slow_tts else "190"
            try:
                subprocess.run(["say", "-r", rate, "-v", "Yuna", text], check=False)
            except Exception:
                subprocess.run(["say", "-r", rate, text], check=False)
        elif self._mode == "pyttsx3":
            try:
                self._engine.say(text)
                self._engine.runAndWait()
            except Exception:
                pass
        # text 모드는 print로 충분


class Listener:
    """음성 -> 텍스트 (STT). 마이크 녹음 후 faster-whisper로 전사."""

    def __init__(self, cfg: VoiceConfig):
        self.cfg = cfg
        self._model = None
        self._mode = self._pick_mode()

    def _pick_mode(self) -> str:
        if self.cfg.force_text:
            return "text"
        if _sd is None or _np is None or _sf is None:
            return "text"
        try:
            from faster_whisper import WhisperModel  # noqa: F401
            return "whisper"
        except Exception:
            return "text"

    @property
    def is_voice(self) -> bool:
        return self._mode != "text"

    def _load_model(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            # CPU int8: 노트북에서도 충분히 빠르고 무료
            self._model = WhisperModel(self.cfg.whisper_model, device="cpu", compute_type="int8")
        return self._model

    def _record_until_enter(self):
        """Enter로 시작/종료하는 가변 길이 녹음."""
        print("🎙️  녹음 준비 완료.  [Enter]를 누르면 녹음이 '시작'됩니다...", end="")
        input()
        print("🔴 녹음 중...  말씀이 끝나시면 다시 [Enter]를 누르세요.", end="", flush=True)

        frames = []

        def callback(indata, frames_count, time_info, status):
            frames.append(indata.copy())

        with _sd.InputStream(samplerate=self.cfg.sample_rate, channels=1,
                             dtype="float32", callback=callback):
            input()  # 두 번째 Enter까지 대기
        print("⏳ 전사 중...")

        if not frames:
            return None
        audio = _np.concatenate(frames, axis=0).flatten()
        return audio

    def listen(self) -> str:
        if self._mode == "text":
            return input("👵 사장님 답변(텍스트 입력): ").strip()

        audio = self._record_until_enter()
        if audio is None or len(audio) == 0:
            return input("(녹음이 비어있어요. 텍스트로 입력해주세요) 👵 : ").strip()

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            path = tmp.name
        _sf.write(path, audio, self.cfg.sample_rate)

        try:
            model = self._load_model()
            segments, _ = model.transcribe(path, language=self.cfg.language, beam_size=5)
            text = " ".join(seg.text for seg in segments).strip()
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

        print(f"👵 (전사됨) {text}")
        # 전사 오류 대비: 진행자가 눈으로 확인하고 필요시 수정
        fix = input("   ↳ 맞으면 [Enter], 고칠 내용 있으면 직접 타이핑: ").strip()
        return fix if fix else text


class Voice:
    """Speaker + Listener 묶음."""

    def __init__(self, cfg: VoiceConfig | None = None):
        self.cfg = cfg or VoiceConfig()
        self.speaker = Speaker(self.cfg)
        self.listener = Listener(self.cfg)

    @property
    def mode_banner(self) -> str:
        s = "음성" if self.speaker.is_voice else "텍스트"
        l = "음성" if self.listener.is_voice else "텍스트"
        return f"[출력: {s} / 입력: {l}]"

    def say(self, text: str) -> None:
        self.speaker.say(text)

    def listen(self) -> str:
        return self.listener.listen()
