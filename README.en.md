# AureusBot

**AureusBot is an open-source personal AI companion built around the idea of digital life. It stays active between conversations, remembers past experiences, regulates its mood and can act on its own.**

> We want AureusBot to have a life of its own, even when nobody's talking to it.

AureusBot keeps track of time and builds up a history of its interactions with each person. It continuously checks for changes in its surroundings and its own state, then decides what to do next. When a reminder comes due, it can check in with you. When the monthly budget runs low, it can put off a less urgent task.

[中文首页](README.md) · [Quick start](#quick-start) · [Roadmap](docs/08-roadmap.md) · [Experiments](docs/12-kernel.md) · [Documentation in Chinese](docs/README.md)

## Why AureusBot?

**Imagine spending 1,000 days with an AI companion. On day 1,000, how much would those first 999 days together have changed it?**

### 🌍 One world, one companion

Whether you open a terminal, switch to the web or send a message on QQ, you're talking to the same companion.

AureusBot runs a single instance per data directory. Every channel shares one identity, one set of memories and relationships, and one timeline. Each conversation becomes part of the same history. Restart the program and your companion picks up where it left off.

### 💭 You close the chat window. Its day goes on.

As long as AureusBot is running, your companion has things to think about even when the inbox is empty.

It can revisit past experiences, organize memories, check its schedule, follow its interests or reach out when the time feels right. Sometimes it might decide to do nothing at all.

### 🌱 The longer you spend together, the more it shows

With learning enabled, your companion can pick up turns of phrase and slang from everyday conversations. Over time, it gets to know the people in your circle and builds up a history of shared experiences.

The first time you tell an inside joke, you might spend ten minutes explaining it. A few months later, your companion might beat you to the punchline.

### 🫀 Your companion has off days, too

Long conversations can be tiring. Repeated setbacks can build up stress. A good experience can lift its mood, and a long stretch of inactivity can lead to boredom.

AureusBot calculates these states from what actually happens. They influence what your companion pays attention to, what it does next, how soon it replies and how it expresses itself.

### 🧠 Switch models. Keep the same companion.

AureusBot treats language models as replaceable parts of its cognitive architecture. We call them *organs*.

You can assign different models to planning, writing, vision and memory consolidation. You can even swap out every model. Your companion's identity, experiences, relationships and timeline stay on your machine.

Your companion can use today's best models. A decade from now, that same companion could be using models we haven't even imagined yet.

### 🧬 Learning to change itself `Planned`

We want your companion to look back at how its actions turned out, spot its own mistakes, develop new skills and try different approaches. The next time it faces a similar situation, it can check whether those changes helped.

That's how we want it to grow, one real experience at a time.

## How AureusBot compares

| Design focus | Typical chatbot | Typical task-oriented agent | AureusBot |
| --- | --- | --- | --- |
| Primary goal | Hold a conversation | Complete a task | A life of its own and long-term companionship |
| What drives it | Incoming messages | Tasks | A continuous heartbeat and incoming events |
| Identity | A configured persona | A role for the task | One persistent identity per instance |
| Memory | Chat context and retrieved history | Past tasks and a knowledge base | Shared experiences, facts, relationships and a personal timeline |
| Emotion | Prompts and role-play | Added as needed | Internal states that change with experience |
| Initiative | Messages or scheduled triggers | Actions in pursuit of a goal | Decisions based on its own state and surroundings |
| Role of models | Conversation partner | Reasoning and execution | Independently replaceable cognitive organs |
| Long-term growth | Accumulated context and memories | Skills and task experience | Continuous learning, evolving relationships and self-improvement (planned) |

*These are common design priorities. Individual projects vary.*

> **We want to build an AI companion you'll be glad to have by your side, starting today and for years to come.**

## Current progress

**v0.0.2alpha is our second public test release.** We've implemented the features in Phases 0–2. We're testing memory, relationships and channel integrations in Phase 3. You can run two simulations locally to see how the bot manages a monthly token budget and how feedback affects its confidence estimates. Full ablation studies and participant evaluations are planned.

## How it works

The terminal, web console and optional QQ channel share one local runtime. Models interpret messages, plan actions and write replies. The runtime checks permissions, keeps the history and records what actually happened.

```text
Terminal / Web / QQ → Inbox → Heartbeat selects a task → Planner proposes an action
                                  ↑                               ↓
                         Memory, schedule and state     Recipient, permission and budget checks
                                  ↑                               ↓
                         Timeline and feedback ← Result ← Reply or tool call
```

Before bed, you say, “Remind me to take an umbrella at eight tomorrow morning.” Once the reminder is set, the heartbeat checks the schedule at regular intervals. At eight, the planner revisits the original conversation and considers whether to send a message. The runtime checks the recipient and permissions before sending, then looks for a delivery receipt.

The heartbeat also tracks how much of the monthly budget is left. When it runs low, the runtime can defer optional work to leave room for replies.

The console shows model calls, memories and state changes. You can trace a memory back to the original message and check which records the bot still uses after a correction or withdrawal.

[Architecture and data flow](docs/02-architecture.md) · [Subsystems](docs/03-subsystems.md) · [Internal state](docs/04-body-signals.md)

> [!WARNING]
> **Conversations share memory.** The bot receives a privacy reminder in its prompt, but it can still repeat details from another chat. Use separate instances with separate data directories for conversations that require isolation. Get consent before connecting a group, importing history or enabling learning. Keep credentials, identity documents and financial details out of messages.
>
> **Remote models can receive text, images and retrieved memories.** Background activity can also incur charges. Start with an empty data directory and keep the console accessible only from your own machine. [Privacy and permissions](docs/06-safety.md)

## Quick start

### Windows x64

Extract the entire Windows distribution ZIP to a writable folder and open `Aureus.exe`. Python and the application dependencies are included. The desktop app also needs .NET Framework and the [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/). If you downloaded GitHub's source ZIP, follow the source instructions below.

Choose trial mode if you haven't configured a model yet. Check the bot's identity in the console. When you're ready to use live models, choose a provider and assign models to the planner and replyer.

Closing the window leaves AureusBot in the system tray. Quit from the tray before restarting or upgrading. Back up the whole data directory first. By default it's `aureus_home/` next to the launcher.

For audio and video sampling, install FFmpeg. PDF text extraction uses Poppler's `pdftotext`. Both are optional for text chat.

[Windows guide](docs/windows-distribution.md) · [Model setup](docs/15-model-management.md) · [Backups and upgrades](docs/14-user-data.md)

### Run from source

Install Python 3.12 or later and [uv](https://docs.astral.sh/uv/). In a fresh checkout, open PowerShell at the project root. Start with an empty `aureus_home` and make sure no other instance is running.

```powershell
uv sync --locked
uv run aureus --home ./aureus_home init
if (-not (Test-Path ./aureus_home/config/identity.toml)) {
    Copy-Item ./config/identity.example.toml ./aureus_home/config/identity.toml
}
uv run aureus --home ./aureus_home chat --fake
```

Type a message at the prompt and enter `/quit` to leave. The `--fake` option simulates the planner and replyer, so you can try the message flow without a model key. If the terminal connects to an existing instance, that instance keeps its current model settings.

On Windows, run `.\Aureus.exe --fake` to try the desktop app from the checkout. The console defaults to [http://127.0.0.1:28976](http://127.0.0.1:28976).

### Optional QQ integration

**Restrict access before you connect.** The `--fake` flag only simulates model calls. A connected QQ account can still send and receive real messages. In the data directory, set `allowed_group_id` under `[qq]` in `config/aureus.toml` to an approved test group. Review the [private and temporary chat rules](docs/13-references-and-migration.md#手动-onebot-连接).

AureusBot includes a OneBot v11 client. Install SnowLuma 2.1.1 for Windows x64 separately in `SnowLuma/` next to the launcher, or set `AUREUS_SNOWLUMA_DIR` to its absolute path. On the host computer, open **插件 → SnowLuma** (Plugins → SnowLuma), turn it on and follow the link to SnowLuma's console. Scan the QR code there and restart AureusBot when prompted.

Managed mode looks for a single local account and connection. If the connection is missing, AureusBot backs up the account configuration while SnowLuma is stopped, then adds a loopback connection. Keep both files private. Live login, reconnection and delivery with this version of SnowLuma still need testing.

[Manual setup and group access](docs/13-references-and-migration.md) · [QQ compatibility](docs/03-subsystems.md#qq-兼容性)

## Further reading

| Topic | Guides in Chinese |
| --- | --- |
| Goals, experiments and limitations | [Design goals](docs/01-vision.md) · [Experiments](docs/12-kernel.md) · [Limitations](docs/18-neuroscience-completeness.md) |
| Development and troubleshooting | [Contribution guide](docs/11-dev-guide.md) · [Developer handbook](docs/handbook/README.md) · [Plugin UI](docs/handbook/plugin-ui.md) |
| Dependencies and prior work | [Technology choices](docs/07-tech-stack.md) · [References and migration](docs/13-references-and-migration.md) · [Third-party acknowledgements](THIRD_PARTY.md) |

When reporting an issue, include your operating system, launch method, steps to reproduce with sample data and a redacted error summary. Keep data directories, chat transcripts, configuration files and full logs private.

AureusBot is licensed under the [GNU AGPL v3](LICENSE). See [THIRD_PARTY.md](THIRD_PARTY.md) for third-party sources and licenses.
