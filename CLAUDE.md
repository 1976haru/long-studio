# CLAUDE.md — Claude Code 작업 규칙

@AGENTS.md

## Claude Code 추가 사항
- 위 AGENTS.md가 규칙 원본이다. 여기에는 Claude Code에만 해당하는 내용만 둔다.
- 지시문을 받으면 먼저 "선행 조건 확인 → 기존 테스트 실행 → 계획 요약(5줄 이내)"을 출력하고 바로 구현한다.
  사용자 승인을 기다리지 않는다. 단, 지시문과 실제 코드가 충돌하면 멈추고 보고한다.
- FFmpeg 동작(로그 형식, 필터 옵션)은 추측하지 말고 실제로 짧은 명령을 실행해 확인한 뒤
  그 출력을 테스트 fixture로 저장해 사용한다.
- 단계가 끝나면 AGENTS.md "인수인계"를 수행하고, 마지막에 사용자가 직접 확인할 항목
  (예: "CapCut에서 이 초안을 열어 보세요")을 3줄 이내로 출력한다.
- 이 저장소를 MCP 서버로 직접 써 볼 수 있다:
  `claude mcp add long-studio --scope user -- "<저장소>\.venv\Scripts\python.exe" -m studio.mcp_server`
