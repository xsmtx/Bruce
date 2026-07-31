# Headless/chat-only container image: chat + memory/RAG + skills + the
# OS-independent plugins (datetime, system_info, file_ops, repo, search,
# mcp, web, news). Desktop control, screen/vision, voice, and terminal
# stay Windows-host-only -- see docs/ARCHITECTURE.md's "Docker container
# (Phase 8 slice 2)" section for why.
FROM python:3.11-slim

# git: read-only operations in repo_plugin.py.
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src/ ./src/
COPY config/ ./config/

# Windows-only deps (pywin32, pycaw, screen-brightness-control, winotify)
# carry `sys_platform == 'win32'` markers in pyproject.toml, so pip skips
# them here automatically.
#
# Editable install, not a real wheel install: core/config.py's PROJECT_ROOT
# is computed as `Path(__file__).resolve().parents[3]`, which assumes
# main.py lives at <root>/src/bruce/main.py (true for an editable install,
# since the package stays at the copied source tree) -- a real `pip install
# .` instead puts main.py under site-packages/bruce/, breaking that math
# (and with it config/default.yaml and web/static resolution) with no
# volume or source layout change able to fix it from outside.
RUN pip install --no-cache-dir -e .

EXPOSE 8420

CMD ["bruce-serve"]
