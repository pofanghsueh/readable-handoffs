# Readable handoffs

**Makes sure you can read what your Codex agents tell each other.** [中文](README.zh-TW.md)

When Codex starts subagents, it encrypts the messages between them. You see that agents talked, but not what they said ([openai/codex#28058](https://github.com/openai/codex/issues/28058)). If a subagent does the wrong thing, you cannot find out what it was told.

**First try [two lines in the settings of Codex](#first-try-this-setting).** They solved it in our tests and need no plugin. If they do not work for you, use this plugin.

The plugin does not let an encrypted message through. The agent has to write the message to a file first and may then send only the path:

```
main wants to start "north" with a long encrypted message   → not sent
main writes handoffs/1226-1632/main-to-north-1.md            → you can open it
main sends "Read handoffs/1226-1632/main-to-north-1.md"      → sent
```

You keep using Codex as it is: no patched version, no proxy, nothing is decrypted.

## First try this setting

Put this in `~/.codex/config.toml` and start Codex again:

```toml
[features.multi_agent_v2]
non_code_mode_only = false
```

Agents then send their messages from inside a script, and Codex does not encrypt them there. [One of Codex's own tests](https://github.com/openai/codex/blob/rust-v0.180.0/codex-rs/core/tests/suite/code_mode_agent_message_tests.rs) checks this. We learned about the setting from a comment in openai/codex#28058 that is no longer there. On 1 January 2027 we tried it with Codex 0.180.0-alpha.5.1 and `gpt-6-luna` on a small job with 2 subagents:

| | Readable messages and reports | Tokens | Time |
|---|---|---|---|
| Nothing changed, 2 runs | 5 of 18 | 231k and 207k | 25 and 24 s |
| With the setting, 3 runs | **23 of 23** | 228k, 237k and 160k | 30, 30 and 28 s |

- We found no documentation for it, so an update may change it. Look at the conversation now and then with [the script below](#see-the-conversation).
- If the file already has a line `multi_agent_v2 = ...` under `[features]`, remove that line. With both, Codex does not start.
- We did not test long jobs or the desktop app. Our runs got the setting on the command line; for the file we only checked that Codex accepts it.
- Messages that are already encrypted stay encrypted.

## Install the plugin

In a terminal:

```
codex plugin marketplace add pofanghsueh/readable-handoffs
codex plugin add readable-handoffs@readable-handoffs
```

If the terminal says `command not found: codex`, you use Codex inside the ChatGPT desktop app. On a Mac, use the copy in the app:

```
/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex plugin marketplace add pofanghsueh/readable-handoffs
/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex plugin add readable-handoffs@readable-handoffs
```

Then start Codex. It says "Hooks need review". Choose **Review hooks**, open "Checking that you can read this message", look at the command, and press `t` to trust it. It works at once. Without this step the plugin does nothing. If the question does not appear, type `/hooks`. In the desktop app, restart the app and look under Settings > Hooks (we did not test this part).

You need Python 3.9 or newer, on macOS or Linux.

When an agent first tries to send an encrypted message, Codex shows "Blocked by hook". That is the plugin at work. The agent then writes the file and goes on by itself.

## See the conversation

Ask Codex: "Show me what the agents told each other." You get a list like this one, and the whole conversation as a file:

```
Codex: 2 subagents, 7 messages and reports, 7 readable
  16:33:03  north_orders -> main: encrypted, text in handoffs/1226-1632/north_orders-to-main-1.md
  16:33:12  south_orders -> main: readable in the log
  ...
```

You can also do this without Codex. Copy this repository, go to your project folder, and run `python3 <copy>/skills/readable-handoffs/scripts/check_handoffs.py --save agent-conversation.md`. It also works with the setting above, without the plugin. It then lists the messages that arrived, so one that never reached its agent is missing. Use version 0.2.1 or newer: older ones left out most of these messages and still said that all were readable.

This works for Claude Code too. There the messages are already in the logs as plain text, so nothing has to be stopped.

## How it works

The text of a message is encrypted, but its length is not. A message passes only if it is exactly as long as `Read <path>` for a new file whose name says who sends it and who gets it. At that moment the plugin records the text of the file, so you can see what was sent even if the file changes later.

## What was tested

26 December 2026, Codex 0.173.0-alpha.4.1 with its default model, on macOS. The rules were written before each round.

| | Messages and reports | Readable |
|---|---|---|
| Without the plugin, long job (4 subagents), stopped early | 11 | 0 |
| With the plugin, 5 runs, then 4 more after a fix | 190 | **190** |

- In the last round we also compared the record with the logs: every sender, receiver and text was right, and no subagent opened a file meant for another one. An earlier round had found two reports recorded under each other's name; that is fixed and has its own test.
- Installing the plugin and trusting the hook were tested in an empty Codex folder with a made-up model server: before the trust step the hook did not run, and right after it an encrypted message was stopped. The nine runs above used the real model and a command-line option in place of the trust step.

On 27 December 2026 we repeated a small job with Codex 0.180.0-alpha.5.1. Codex still encrypts these messages, and the plugin still works: all 14 messages and reports of 2 runs were readable.

On 1 January 2027 we used the plugin and the setting together once. All 8 messages and reports were readable, and the plugin did not get in the way.

## Limits

- **It costs tokens and time.** On a very small job Codex used about 1.8 times as many tokens, most of them cached, and took about 1.8 times as long.
- **The length check is not proof.** Up to about 15 extra bytes in a message would not be noticed, and neither would a path of the same length to another file.
- If an agent cannot write files, for example in a read-only sandbox, it cannot send messages. It is told to do the work itself.
- If the setting above works for you, you do not need the plugin.
- If the format changes, the plugin lets messages through and warns you that you may not be able to read them.
- The files can contain private information. The plugin keeps `handoffs/` out of git. Look at a saved conversation before you share it.
- Agents' private reasoning is not covered.

## Other ways

**Use the older multi-agent version of Codex.** It does not encrypt these messages. Codex picks the version for each model from its list of models, and you can give it a changed list. This was described in [openai/codex#70943](https://github.com/openai/codex/issues/70943). In the terminal:

```
codex debug models --bundled | jq '(.models) |= map(.multi_agent_version = "v1")' > ~/.codex/models-v1.json
```

Then in `~/.codex/config.toml`, with your own model and the full path of the file:

```
model = "gpt-6-luna"
model_catalog_json = "/Users/you/.codex/models-v1.json"

[features]
multi_agent_v2 = false
```

We tried the same small job, with the settings given for one run only:

| | Readable | Tokens | Time |
|---|---|---|---|
| Nothing changed, 1 run | 2 of 7 | 180k | 28 s |
| Older version, 2 runs | **12 of 12** | **126k and 139k** | 22 and 32 s |
| This plugin, 2 runs | **14 of 14** | 310k and 296k | 41 and 44 s |

- It is not an official setting and may stop working with any update. Make the list again after each update, or you will miss new models.
- Set `model` yourself. Without it Codex chose a model that our account may not use, and stopped.
- You lose what is new in the newer version. We did not test the desktop app.

[CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) has an option that removes the encryption itself. That costs no extra tokens, but all your Codex traffic has to go through the proxy.

## Tests

`python3 -m unittest discover -s tests` uses made-up logs. No account is needed.

MIT license.
