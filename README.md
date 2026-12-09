# Long Studio

Codex 또는 Claude Code에서 Windows PC의 영상 작업을 지시하는 로컬 stdio MCP 서버입니다. FFmpeg와 Pillow로 자막·컷 편집·썸네일을 처리하고, 오래 걸리는 작업은 별도 워커가 순서대로 실행합니다.

- 한국어 음성인식에서 교정·번역·로마자·미리보기까지 이어서 MP4와 SRT를 만들 수 있습니다.
- 무음 컷과 로고·BGM을 적용하고, 영상 프레임으로 썸네일 시안을 만들 수 있습니다.
- 플레이리스트·음악 숏츠 엔진을 연결하거나 CapCut용 SRT와 에셋 안내를 내보낼 수 있습니다.

**Windows 시작** · `INSTALL.bat` → `fonts\`에 폰트 추가 → `MCP_CONFIG.bat`으로 연결 → `inbox\`에 영상 준비.

[한국어 사용 설명서](docs/USAGE_KO.md) · [에이전트 운영 지침](docs/AGENT_PLAYBOOK.md) · [진행과 검증](docs/PROGRESS.md) · [변경 기록](CHANGELOG.md)
