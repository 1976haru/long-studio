"""Launch the production server with a test-only subtitle template directory."""

import sys
from pathlib import Path

from studio.subtitles import ass
from studio.mcp_server import main

style_dir = Path(sys.argv[1])
ass.style_dir = lambda: style_dir
raise SystemExit(main())
