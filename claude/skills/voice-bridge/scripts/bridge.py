#!/usr/bin/env python3
"""Claude Code side of the voice bridge (message format: ../INSTRUCTIONS.md).

Subcommands:
  new NAME --topic TEXT          create a session folder
  post SESSION FILE --kind K     publish FILE as the next code message
  watch SESSION                  block until a new voice message arrives, or until idle;
                                 on arrival, post an automatic status and print the message

SESSION is a folder name under the bridge root or a path to the folder.

The bridge root is $VOICE_BRIDGE_ROOT, defaulting to the voice-bridge folder in
the Google Drive for desktop sync folder, which the voice side reaches through
the Google Drive connector. Watcher state (read cursor, pidfile) and drafts
live outside it, under $VOICE_BRIDGE_STATE, so they never sync to Drive.
"""

import argparse
import datetime
import glob
import os
import re
import signal
import sys
import time
from pathlib import Path


def default_root() -> Path:
    drive = glob.glob(str(Path.home() / "Library/CloudStorage/GoogleDrive-*/My Drive/voice-bridge"))
    if len(drive) == 1:
        return Path(drive[0])
    if not drive:
        sys.exit(
            "no voice-bridge folder found under ~/Library/CloudStorage/GoogleDrive-*/My Drive/. "
            "Install Google Drive for desktop and create a private voice-bridge folder in My Drive, "
            "or set VOICE_BRIDGE_ROOT."
        )
    sys.exit("more than one Google Drive account has a voice-bridge folder; set VOICE_BRIDGE_ROOT to pick one:\n  " + "\n  ".join(drive))


ROOT = Path(os.environ["VOICE_BRIDGE_ROOT"]).expanduser() if "VOICE_BRIDGE_ROOT" in os.environ else default_root()
STATE = Path(os.environ.get("VOICE_BRIDGE_STATE", Path.home() / ".local/state/voice-bridge"))
MESSAGE_RE = re.compile(r"^(\d{4})-(voice|code)(\.detail)?\.md$")
VOICE_RE = re.compile(r"^(\d{4})-voice\.md$")
KINDS = ("question", "answer", "status", "end", "closed", "feedback", "retro")
# A voice message whose mtime is this recent may still be mid-write.
SETTLE_SECONDS = 1.0


def resolve(session: str) -> Path:
    path = Path(session).expanduser()
    if not path.is_dir():
        path = ROOT / session
    if not path.is_dir():
        sys.exit(f"no session folder: {session}")
    return path


def state_dir(folder: Path) -> Path:
    path = STATE / folder.name
    path.mkdir(parents=True, exist_ok=True)
    return path


def next_number(folder: Path) -> int:
    numbers = [int(m.group(1)) for p in folder.iterdir() if (m := MESSAGE_RE.match(p.name))]
    return max(numbers, default=0) + 1


def write_new(path: Path, text: str) -> bool:
    """Create path with text; False if it already exists. Never overwrites."""
    try:
        with path.open("x") as f:
            f.write(text)
    except FileExistsError:
        return False
    return True


def publish(folder: Path, body: str, kind: str, re_num: int | None) -> Path:
    header = ["---", "from: code", f"kind: {kind}"]
    if re_num is not None:
        header.append(f"re: {re_num:04d}")
    header += [f"at: {datetime.datetime.now().astimezone().isoformat(timespec='seconds')}", "---", ""]
    text = "\n".join(header) + body.rstrip() + "\n"
    while True:
        final = folder / f"{next_number(folder):04d}-code.md"
        if write_new(final, text):
            return final


def cmd_new(args: argparse.Namespace) -> int:
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", args.name):
        sys.exit("name must be lowercase words joined by hyphens, e.g. oauth-explainer")
    folder = ROOT / args.name
    if folder.exists():
        sys.exit(f"already exists: {folder}")
    (folder / "feedback").mkdir(parents=True)
    today = datetime.date.today().isoformat()
    (folder / "meta.md").write_text(f"topic: {args.topic}\ncreated: {today}\n")
    print(f"folder: {folder}")
    print(f"drafts: {state_dir(folder)}")
    return 0


def cmd_post(args: argparse.Namespace) -> int:
    folder = resolve(args.session)
    target = folder / "feedback" if args.feedback else folder
    target.mkdir(exist_ok=True)
    source = Path(args.file)
    final = publish(target, source.read_text(), args.kind, args.re)
    source.unlink()
    print(final)
    if args.detail:
        detail_source = Path(args.detail)
        detail = final.with_name(final.name.replace("-code.md", "-code.detail.md"))
        write_new(detail, detail_source.read_text())
        detail_source.unlink()
        print(detail)
    return 0


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def cmd_watch(args: argparse.Namespace) -> int:
    folder = resolve(args.session)
    state = state_dir(folder)
    pidfile = state / "watcher.pid"
    if pidfile.exists():
        try:
            other = int(pidfile.read_text().strip())
        except ValueError:
            other = 0
        if other and pid_alive(other):
            print(f"ALREADY_WATCHING pid={other}")
            return 0
    pidfile.write_text(str(os.getpid()))
    # SIGTERM (e.g. the harness stopping a background task) would otherwise
    # skip the finally block and leave a stale pidfile.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    cursor_file = state / "cursor"
    cursor = int(cursor_file.read_text().strip() or 0) if cursor_file.exists() else 0
    started = time.time()
    try:
        while True:
            now = time.time()
            voice = [(int(m.group(1)), p) for p in folder.iterdir() if (m := VOICE_RE.match(p.name))]
            ready = sorted((n, p) for n, p in voice if n > cursor and p.stat().st_mtime < now - SETTLE_SECONDS)
            if ready:
                cursor_file.write_text(str(ready[-1][0]))
                if args.ack and "\nkind: end\n" not in ready[-1][1].read_text():
                    publish(folder, "Got your message. Working on it now.", "status", ready[-1][0])
                for _, path in ready:
                    print(f"NEW {path}")
                    print(path.read_text().rstrip())
                    print()
                return 0
            last_voice = max((p.stat().st_mtime for _, p in voice), default=0.0)
            if now - max(started, last_voice) > args.idle:
                minutes = round(args.idle / 60)
                body = (
                    f"The Claude Code side stopped listening after {minutes} minutes with no new voice messages. "
                    "Messages written now will not be read until the user types something in the Claude Code session to wake it. "
                    "Tell the user that, then stop checking this folder."
                )
                print(f"CLOSED {publish(folder, body, 'closed', None)}")
                return 0
            time.sleep(args.poll)
    finally:
        if pidfile.exists() and pidfile.read_text().strip() == str(os.getpid()):
            pidfile.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(required=True)

    new = sub.add_parser("new", help="create a session folder")
    new.add_argument("name")
    new.add_argument("--topic", required=True)
    new.set_defaults(func=cmd_new)

    post = sub.add_parser("post", help="publish a file as the next code message")
    post.add_argument("session")
    post.add_argument("file", help="draft to publish; deleted after publishing")
    post.add_argument("--kind", required=True, choices=KINDS)
    post.add_argument("--re", type=int, help="number of the message this replies to")
    post.add_argument("--feedback", action="store_true", help="write into the session's feedback/ folder")
    post.add_argument("--detail", help="draft of an on-screen detail file published under the same number; deleted after")
    post.set_defaults(func=cmd_post)

    watch = sub.add_parser("watch", help="block until a new voice message, or until idle")
    watch.add_argument("session")
    watch.add_argument("--idle", type=float, default=3600, help="seconds without a voice message before closing")
    watch.add_argument("--poll", type=float, default=1.0)
    watch.add_argument("--no-ack", dest="ack", action="store_false", help="don't post an automatic status when a message arrives")
    watch.set_defaults(func=cmd_watch)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
