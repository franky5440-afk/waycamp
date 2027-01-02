# Waycamp

[繁體中文](README.md)

Waycamp puts your Claude Code usage on your desktop: a travelers' camp on macOS, a Cinnamon desklet on Linux.

A Cinnamon desklet that keeps your [Claude Code](https://claude.com/claude-code) usage on your Linux desktop: quota bars, cost estimates, a per-project token breakdown, how much context each live conversation is using, and a clickable weekly history report. No browser tab, no CLI command — it's just there.

![license](https://img.shields.io/badge/license-Apache%202.0-blue)

## Features

- **Quota usage**: 5-hour session limit, weekly limit, and per-model weekly limits, each with a progress bar and a "resets in X hours" countdown
- **Cost estimate**: today's and this week's spend in USD, broken down by model (estimate only — actual billing follows your Claude subscription plan, not this number)
- **Project ranking**: today's top 5 projects by token usage
- **Session context**: how much context each in-progress conversation is currently holding, and what share of the context window that is (e.g. `13.5% of 1M`). Shows conversations active in the last 5 minutes, up to 3 of them
- **Weekly history report**: click the desklet to open a locally generated HTML report, tokens and cost rolled up by week

## Requirements

- Linux desktop with **Cinnamon 6.6+**
- **Python 3.9+** (tested on 3.12; runtime uses only the standard library, no third-party packages)
- A logged-in [Claude Code CLI](https://claude.com/claude-code) (reads the OAuth token from `~/.claude/.credentials.json` to check your quota)

## Installation

⚠️ The desklet hardcodes the collector's path as `~/Claude/claude_usage_widget`, so this repo **must be cloned to exactly that path** to work.

```bash
mkdir -p ~/Claude
git clone https://github.com/franky5440-afk/waycamp.git ~/Claude/claude_usage_widget
cd ~/Claude/claude_usage_widget

# Create the venv (no packages needed at runtime — this just matches the
# path the desklet expects)
python3 -m venv .venv

# Only needed if you want to run the test suite
.venv/bin/pip install pytest

# Copy the desklet files into Cinnamon's desklets directory
./install.sh
```

After installing:

1. Open Cinnamon Settings → Desklets
2. Find "Waycamp（Claude 用量監控）" ("Waycamp (Claude Usage Monitor)") under available desklets and add it to your desktop
3. Give the collector something to show — run it once by hand, or schedule it with cron:

   ```bash
   cd ~/Claude/claude_usage_widget && .venv/bin/python -m collector.main
   ```

   Example crontab entry (runs every minute):

   ```
   * * * * * cd ~/Claude/claude_usage_widget && .venv/bin/python -m collector.main
   ```

4. Right-click the desklet on your desktop → Configure, to adjust the update interval, toggle the cost/project/session sections, or change the width

## Architecture

Two layers connected by a single JSON file:

- **collector** (Python): periodically calls the Usage API for quota percentages, incrementally scans `~/.claude/projects/**/*.jsonl` transcripts to compute token counts and cost, and writes `~/.cache/claude-usage-widget/state.json`
- **desklet** (GJS / Cinnamon): reads `state.json` and renders the UI — it never touches credentials or transcripts directly

Full spec in [SPEC.md](SPEC.md).

## macOS (Übersicht)

Requirements: macOS, [Übersicht](https://tracesof.net/uebersicht/) installed, and Python 3. From the repository root, run:

```bash
./install-mac.sh
```

![macOS version: Waycamp (sample data)](docs/mac-widget.webp)

The script creates a symlink to this repository in Übersicht's widgets directory and registers a launchd job. The collector runs in the background every 30 seconds and continues updating while the screen is off; the widget only reads `state.json` (plus Herdr's live status if you have it, see below). Reload Übersicht; clicking the widget opens the local report page. On the first update, macOS may show an “Allow access to Keychain” prompt; choose “Always Allow”.

launchd explicitly uses `/usr/bin/python3` for the collector because other Python installations on macOS may lack the CA certificates required by the API.

- **Repository location**: launchd runs the collector from this repository as you every 30 seconds. Keep the repository inside your home directory, not in locations other users can write to such as `/tmp` or `/Users/Shared`.
- **Uninstall**: run `launchctl bootout gui/$(id -u)/com.github.franky5440-afk.claude-usage-widget`, then delete `~/Library/LaunchAgents/com.github.franky5440-afk.claude-usage-widget.plist` and the `~/Library/Application Support/Übersicht/widgets/claude-usage.widget` symlink.

- **Reading the scene**: the campfire size is what is left of the current session limit, and the moon (the sun by day) shows how much of that window has passed. Each traveler is a conversation; HP is the context left before auto-compaction. An orange note appears when a limit would run out before it resets at the current pace. The camera zooms out as more conversations join; the widget keeps its size. The sky follows your clock: day, dusk, night, and midnight, when the town turns its lights off.
- **What the travelers do**: they swing their weapon or do their trade while working, raise a hand when a conversation is waiting for you (the party list shows 「需要你」, "needs you"), and barely move when idle.
- **With Herdr (optional)**: if you use the [Herdr traveler cards](https://github.com/franky5440-afk/herdr-traveler), the same conversation has the same job and the same kind of action in both places, updated about every 2 seconds. Without Herdr everything still works: the actions come from Claude Code's own status, updated about every 30 seconds.
- **Report page**: one window is a day, one building is a week, and brighter means more usage. Click a window for that day's estimated cost by model.

  ![Report page: town at night (sample data)](docs/mac-report.webp)
- **Effects switch**: click 「特效：全開／全關」 (effects: on/off) at the bottom left of the card. When on, the campfire burns and the travelers move. When off, the picture is completely still and only the data updates. Nothing moves if the system's Reduce Motion setting is on.

  We measured the cost of the effects on a Mac mini (Apple M6, 12 cores, 16 GB), macOS 27.4, Übersicht 1.6, a 3360×1890 display (2x Retina) at 60 Hz, with 5 travelers on screen. Each figure is the average of three 8-second samples, as a percentage of one core:

  | | Widget itself | System drawing (WindowServer, includes other windows) |
  |---|---|---|
  | On | 8.2% | 22.2% |
  | Off | 1.2% | 16.1% |

  So the effects add roughly 13% of one core (about 1.1% of the whole machine). The numbers vary with whatever else is on screen and may be higher on older Macs, which we have not tested. If it is too heavy for yours, switch the effects off and [open an issue](https://github.com/franky5440-afk/waycamp/issues) with your Mac model, macOS version, and approximate CPU usage so we can fix it.
- **Size**: Drag the striped handle in the bottom-right corner to scale the whole card (60%–200%, never larger than the screen). The size is remembered.
- **Position**: The card cannot be moved with the mouse. Change `POSITION` at the top of `widget/claude-usage.widget/index.jsx` (default top-left `{ top: 20, left: 20 }`; bottom-right would be `{ bottom: 20, right: 20 }`). Saving the file applies it.
- **Start at login**: Übersicht does not start at login by default. Add it under System Settings → General → Login Items.
- **Credentials**: on macOS the collector reads Claude Code's login from the Keychain first and falls back to `~/.claude/.credentials.json`. It never writes either.
- **Dispatch usage**: if you use Dispatch in the Claude desktop app, its tokens are included in the cost estimate and project ranking (shown as `Dispatch`), and active conversations appear under Session Context. This reads the desktop app's local internal logs, whose format is undocumented and may stop working after an app update.

### Quota percentage vs. session context percentage

These two numbers look alike but mean **entirely different things**:

| | Quota usage | Session context |
|---|---|---|
| What it measures | How much of your allowance the billing window has consumed | How much of the context window this conversation currently holds |
| When it drops | Automatically, when the window resets | After the conversation is compacted |
| Where it comes from | Usage API | The `usage` field of the last assistant message in the transcript |

Context usage is `input_tokens + cache_read_input_tokens + cache_creation_input_tokens`
from that last message. The denominator comes from the model id recorded in the transcript
(`[1m]` means 1,000,000, otherwise 200,000). **When it can't be determined, only the token
count is shown and the percentage is left blank** — no guessed denominator.

## Security

- **Read-only credentials**: only reads the `accessToken` from `~/.claude/.credentials.json`, never attempts to refresh or overwrite it
- **The token never leaves memory**: it's never written to logs, `state.json`, error messages, or any file
- **Talks to exactly one host**: `api.anthropic.com` — no telemetry, no other outbound connections
- `state.json` is written with `0600` permissions

## Disclaimer

The cost figures shown are **estimates only**, not an official bill. Actual billing follows your Claude account's subscription plan.

## License

Code is [Apache License 2.0](LICENSE). **The character art is not**: all rights reserved. Use it with Waycamp, but don't reuse it elsewhere, share it on its own or sell it. See [ART-NOTICE.md](ART-NOTICE.md).
