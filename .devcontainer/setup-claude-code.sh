#!/usr/bin/env bash
set -euo pipefail

WORKSPACE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "--- Claude Code, OpenAI Codex & Git-Hooks einrichten ---"

# 1a. Claude Code CLI (@anthropic-ai/claude-code) bei Bedarf global per npm installieren (nicht-fatal bei Offline-Betrieb)
if ! command -v claude >/dev/null 2>&1; then
  if command -v npm >/dev/null 2>&1; then
    echo "Installiere @anthropic-ai/claude-code global über npm ..."
    if ! npm install -g @anthropic-ai/claude-code --no-audit --no-fund >/dev/null 2>&1; then
      echo "Warnung: @anthropic-ai/claude-code konnte nicht per npm installiert werden (z. B. offline). Du kannst es später mit 'npm install -g @anthropic-ai/claude-code' nachholen."
    fi
  else
    echo "Warnung: npm wurde nicht auf dem PATH gefunden – überspringe @anthropic-ai/claude-code CLI-Installation."
  fi
fi

# 1b. OpenAI Codex CLI (@openai/codex) bei Bedarf global per npm installieren (nicht-fatal bei Offline-Betrieb)
if ! command -v codex >/dev/null 2>&1; then
  if command -v npm >/dev/null 2>&1; then
    echo "Installiere @openai/codex global über npm ..."
    if ! npm install -g @openai/codex --no-audit --no-fund >/dev/null 2>&1; then
      echo "Warnung: @openai/codex konnte nicht per npm installiert werden (z. B. offline). Du kannst es später mit 'npm install -g @openai/codex' nachholen."
    fi
  else
    echo "Warnung: npm wurde nicht auf dem PATH gefunden – überspringe @openai/codex CLI-Installation."
  fi
fi

# 2. Lokalen Pre-Commit-Schutz (.githooks) aktivieren, falls ein Git-Repository vorliegt
if [ -f "${WORKSPACE_DIR}/.githooks/pre-commit" ]; then
  chmod +x "${WORKSPACE_DIR}/.githooks/pre-commit" 2>/dev/null || true
fi
if [ -e "${WORKSPACE_DIR}/.git" ] && command -v git >/dev/null 2>&1; then
  git -C "${WORKSPACE_DIR}" config core.hooksPath .githooks || true
fi

# 3. Freundlicher 3-Zeilen-Start-Hinweis für Claude-Abo, ChatGPT/Codex-Abo & Laufzeit-KI
echo "Hinweis (Claude-Abo): Melde dich einmalig in der VS-Code-Seitenleiste 'Claude Code' oder im Terminal per 'claude' an."
if [ -f "${HOME}/.codex/auth.json" ]; then
  echo "Hinweis (ChatGPT/Codex-Abo): Codex-Login (~/.codex/auth.json) ist bereits startklar."
else
  echo "Hinweis (ChatGPT/Codex-Abo): Im GitHub Codespace klappt der Login in 15 Sek. per 'codex login --device-auth' (ohne 127.0.0.1-Browserfehler)."
fi
echo "Hinweis (Laufzeit-KI): Für die FlowDesk-App & n8n läuft lokal das 0-€-Mock-LLM; EU Azure OpenAI bleibt per 'make ki-live' / 'make ki-mock' jederzeit startklar."
