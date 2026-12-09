# Long Studio 시작 안내 (사용자용)

ChatGPT(Codex 모드)나 Claude Code에서 말로 지시하면, 내 PC에서 썸네일·자막·폰트·컷 편집·렌더를
처리하는 프로그램을 **8단계 지시문**으로 만드는 키트입니다. 각 단계는 Claude Code나 Codex 중
아무 쪽으로 실행해도 되게 썼고, 권장 담당만 표시해 두었습니다.

## 1. 저장소 준비 (1회, 10분)
1. GitHub에서 새 저장소 **`long-studio`** 를 만든다 (README·.gitignore 없이 빈 저장소).
2. 내 PC에 클론한다. 위치는 자유이고 아래는 예시:
   ```
   git clone https://github.com/1976haru/long-studio d:\long-studio
   ```
3. 이 키트 압축을 풀어 **안의 파일 전부**를 `C:\long-studio`에 복사한다.
   (`AGENTS.md`, `CLAUDE.md`, `docs\` 가 저장소 맨 위에 오도록)
4. 올린다:
   ```
   cd d:\long-studio
   git add -A
   git commit -m "[S00] instruction kit"
   git push -u origin main
   ```
5. 확인: `py -3.12 --version` (없으면 Python 3.12 64-bit 설치),
   FFmpeg는 `long`에서 쓰던 것을 그대로 써도 된다(S01이 자동으로 찾음).

## 2. 단계 실행 방법
각 단계마다 해당 에이전트에 **아래 한 줄만** 붙여넣는다 (N은 단계 번호, 파일명은 표 참고).

```
docs/instructions/S0N_xxx.md 를 읽고 지시대로 끝까지 수행해. 끝나면 docs/PROGRESS.md 갱신하고 push까지 해.
```

| 순서 | 파일 | 권장 담당 | 걸리는 정도 |
|---|---|---|---|
| 1 | `S01_foundation.md` | Claude Code | 큼 |
| 2 | `S02_thumbnail.md` | Codex | 중간 |
| 3 | `S03_subtitles_render.md` | Claude Code | 큼 |
| 4 | `S04_transcribe.md` | Codex | 중간 |
| 5 | `S05_edit.md` | Claude Code | 큼 |
| 6 | `S06_engines.md` | Codex | 작음 |
| 7 | `S07_capcut.md` | Claude Code | 중간 |
| 8 | `S08_integration.md` | Claude Code | 중간 |

- **Codex는 로컬 모드(내 PC의 `C:\long-studio` 폴더)로 실행**하는 걸 권장한다.
  클라우드 작업으로 돌리면 FFmpeg·폰트·GPU 테스트가 건너뛰어져서 실측 증거가 안 남는다.
- Codex는 `AGENTS.md`를, Claude Code는 `CLAUDE.md`(→ `AGENTS.md`)를 자동으로 읽는다. 규칙은 하나다.
- 에이전트를 바꿔도 `docs/PROGRESS.md`가 인수인계 장부 역할을 하니 이어서 진행된다.

### "한 번에" 돌리고 싶을 때 (Claude Code)
Claude Code 담당 단계를 묶어서 맡길 수 있다. 단, 각 단계 통과 기준을 만족해야 다음으로 넘어간다:
```
docs/instructions/ 의 S01, S03 을 순서대로 수행해. 각 단계의 통과 기준을 모두 만족하고 push한 뒤에만 다음 단계로 넘어가. 하나라도 막히면 거기서 멈추고 PROGRESS.md에 막힌 이유를 적고 보고해.
```
그 사이 Codex에 S02·S06을 맡기면 병렬로 진행된다(서로 다른 파일만 건드리게 설계됨).
병렬일 때는 각자 브랜치에서 작업하라고 덧붙인다: `작업은 s02-thumbnail 브랜치에서 하고, 끝나면 main에 합쳐.`

## 3. 단계가 끝날 때마다
1. 에이전트가 마지막에 출력한 **"사용자가 직접 확인할 것"** 을 해 본다 (보통 1~3개).
2. Claude 채팅에 `S0N 끝났어, 검증해줘` 라고 보내면, 저장소를 받아 독립적으로 실측 검증한다.
3. 문제가 있으면 보완 지시문(S0N-fix)을 받아 같은 방식으로 실행한다.

## 4. S01이 끝나면 ChatGPT(Codex)에 연결
`C:\long-studio\MCP_CONFIG.bat` 실행 → 화면에 나온 블록을 `%USERPROFILE%\.codex\config.toml`에 붙여넣고
Codex를 다시 시작한다. Claude Code용 명령도 같이 나온다. 연결 확인:
```
long_studio 도구로 studio_status 보여줘
```

## 5. 코드 없이 미리 해 두면 좋은 것
- **CapCut 공식 ChatGPT 플러그인**: ChatGPT 데스크톱 앱에서 설치를 시도해 본다. 한국 계정으로 설치·로그인이 되면
  3분 이내 영상은 그 플러그인으로 처리하는 게 가장 빠르다(이 프로그램과 함께 써도 충돌 없음).
- **CapCut 버전 확인**: CapCut PC → 설정에서 버전 확인. 아무 프로젝트 폴더의 `draft_content.json`을 메모장으로 열어
  `{`로 시작하는지 본다. S07에서 이걸 자동으로 점검하지만, 미리 알면 S07 계획이 정확해진다.
- **폰트**: `C:\long-studio\fonts\`에 TTF/OTF를 넣는다. 기본 템플릿은 **Pretendard**(한국어),
  **Noto Sans JP**(일본어), **Noto Serif KR**(감성 썸네일)을 쓴다. 모두 상업적 사용 가능한 OFL 라이선스.
