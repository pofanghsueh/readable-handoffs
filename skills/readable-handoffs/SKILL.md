---
name: readable-handoffs
description: Shows, saves or checks what AI agents told each other in Codex or Claude Code. Use it when the user wants to see, read, save or check the messages between agents or subagents, or asks why some of them cannot be read. Also for 子代理, 多代理, agent 對話, 交接.
license: MIT
compatibility: Needs Python 3.9 or newer. Tested with Codex and Claude Code on macOS.
---

# Readable handoffs

Run this in the project folder. `<skill>` is the folder of this file.

```bash
python3 <skill>/scripts/check_handoffs.py --save agent-conversation.md
```

It reads the local logs of Codex and Claude Code, finds the newest job in this folder that used subagents, and lists every message and report as readable or not. `--save` writes the whole conversation to a new file. Leave it out if the user only wants the check. Use `--session ID` for an older job.

Give the user the counts, anything that is not readable, and the path of the saved file. Do not copy the conversation into your answer unless they ask.

If messages in Codex are not readable, tell the user about the two ways to change that, and let them choose. Do not change their settings yourself unless they ask.

1. Two lines in `~/.codex/config.toml`, then start Codex again. A line `multi_agent_v2 = ...` under `[features]` has to go first.

   ```toml
   [features.multi_agent_v2]
   non_code_mode_only = false
   ```

2. The hook of this plugin, which did not run: open `/hooks` in Codex, review the hook named "Checking that you can read this message", and trust it.

Messages that were already sent stay unreadable: they are encrypted, and this tool does not decrypt anything.
