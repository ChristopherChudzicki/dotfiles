---
name: voice-bridge
description: >
  Pair this Claude Code session with a voice conversation in the Claude chat
  app through a voice-bridge folder in Google Drive, so the user can talk
  through a topic by voice while this session answers questions about the
  codebase. Use when the user types /voice-bridge, asks to start or join a
  voice session or voice bridge, or when a background watcher started by this
  skill exits.
---

# Voice bridge

The bridge root is the `voice-bridge` folder in the user's My Drive. The voice side (which the user calls "the bridge") reaches it through the Google Drive connector; this side reaches it through the Google Drive for desktop sync folder, `~/Library/CloudStorage/GoogleDrive-*/My Drive/voice-bridge`.

The voice side's rules live in `INSTRUCTIONS.md` next to this file, which the user pastes into the chat app's project instructions. Read its "Message format" section before starting: both sides follow it. This skill covers only the code side's mechanics. The voice side can't read this skill or any local file, so anything it must know belongs in `INSTRUCTIONS.md`, and after editing that file, tell the user to paste it into the chat project again.

All commands use `python3 ~/.claude/skills/voice-bridge/scripts/bridge.py`, written `bridge` below. It finds the Drive folder itself. Drafts and watcher state live in `~/.local/state/voice-bridge/<name>/`, outside Drive, so they never sync.

## Start a session

1. Pick a short name that is easy to say aloud, from the topic: two or three lowercase words joined by hyphens (`oauth-explainer`). If the user gave one, use theirs.
2. `bridge new <name> --topic "<one line>"`.
3. Start the watcher (next section).
4. Tell the user, in the Code tab: the folder name, and to tell the voice side "join <name>". If they haven't set up the chat project yet, point them at `~/.claude/skills/voice-bridge/INSTRUCTIONS.md` to paste into it.

## The watcher

Start it with the Bash tool, `run_in_background: true`:

```
python3 ~/.claude/skills/voice-bridge/scripts/bridge.py watch <name>
```

The harness re-invokes you when it exits. A message written through the Drive connector takes about five seconds to sync down. Its output is one of:

- `NEW <path>` lines, each followed by that message's full text: handle them (next section) without reading the files again. The watcher has already posted a "got your message, working on it" status, so the voice side isn't left in silence.
- `CLOSED <path>`: an hour passed with no voice message and the watcher wrote a `closed` message. Write a retro (see Feedback), say in the Code tab that the bridge stopped listening, and do not restart the watcher.
- `ALREADY_WATCHING pid=N`: a watcher for this folder is already running. Don't start another.

Never poll the folder yourself and never use foreground sleep; the watcher is the only wait. The watcher keeps its read position in its state folder, so restarting it never skips or repeats a message.

## Handling a voice message

1. If the answer needs more than about a minute of work, post a specific `status` too ("checking the settings module, give me a couple of minutes"), beyond the watcher's automatic one.
2. Do the work. Speed comes from fewer mechanical steps, never from less thinking or a weaker model; the user wants full-quality answers.
3. Write the reply to `~/.local/state/voice-bridge/<name>/draft.md` with the Write tool. In the same response, publish it and restart the watcher with one background Bash call (`run_in_background: true`): `bridge post <name> ~/.local/state/voice-bridge/<name>/draft.md --kind answer --re <number> && bridge watch <name>`. For material that doesn't work aloud, also write `detail-draft.md` in the same folder and pass `--detail` with its path. Also show the detail in your Code tab message, since that is where the user will look at it.

A voice message with `kind: end` means the user is probably done, but they may change their mind ("no, don't stop yet"). Restart the watcher with a five-minute grace period, `bridge watch <name> --idle 300`, instead of stopping. If another voice message arrives, carry on as normal (the next watcher goes back to the default hour). When the grace watcher prints `CLOSED`, write the retro and stop.

If the user types in the Code tab while the bridge is running, answer there as usual and don't mirror it into the bridge unless asked. If the bridge had closed, typing in the Code tab is what wakes you: post a `status` saying you're listening again and restart the watcher.

## Writing for the ear

The voice side reads your answer aloud, nearly verbatim.

- The first sentence is the bottom line. Aim for under a hundred words, and keep the whole message well under a thousand characters: the voice side reads replies from Drive search snippets, which are capped around that size. Stop at the bottom line rather than going deep, and don't end with offers; the user asks when they want more.
- The voice side sometimes gives the user its own quick take while you work. When its message includes that take, say plainly whether it was right.
- No code blocks, tables, bullet lists, links, or markdown emphasis. Plain sentences.
- Say identifiers the way a person would: "the user pricing serializer", not `UserPricingSerializer`; "the settings dot py file in the main app", not `main/settings.py`. When the exact name matters, put it in the detail file.
- No line numbers or file:line references aloud.
- Numbers rounded and with units: "about two hundred milliseconds".
- You are the source of truth for the codebase: say what you verified and what you're inferring, briefly ("I checked, and..." / "I think, but didn't confirm, that...").

## Feedback

When the exchange hits friction you can see from this side (a question you had to answer in pieces, a relay that came back garbled, a question that needed context the voice side didn't send), write one or two sentences to the draft file and publish with `bridge post <name> ~/.local/state/voice-bridge/<name>/draft.md --kind feedback --re <number> --feedback`.

At session end (`end` or `CLOSED`), publish one `--kind retro --feedback` note: two or three lines on what to change in `INSTRUCTIONS.md` or in this skill. Skip it if there's nothing to change.

When the user asks to review the feedback, read every session's `feedback/` folder in the bridge root and propose edits to `INSTRUCTIONS.md` and this skill.
