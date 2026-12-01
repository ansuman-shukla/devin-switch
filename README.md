# Devin Switch

**Your accounts, one workspace.** A native macOS app and lightweight CLI for managing
saved Devin CLI logins, checking reported usage, and reopening shared local conversations.

[Get started](#quick-start) · [Download releases](../../releases) ·
[CLI reference](#cli-reference) · [Development](#development) · [License](LICENSE)

> **Independent community project · Beta · macOS 14+**
> Not affiliated with or endorsed by Cognition. Devin CLI is installed separately.
> Use only accounts you are authorized to access, in accordance with your organization's policies.

## What it does

- **Separate account profiles.** Keep each saved login, CLI configuration, and Devin cache isolated.
- **A shared local history.** Reopen conversations created through Switch with a chosen account.
- **A native SwiftUI interface.** Manage profiles, choose a project, and launch chats in Terminal.
- **Usage at a glance.** Show daily and weekly allowance when the service reports it, including
  reset times and explicit stale or unavailable states.
- **Predictable switching.** Changing the default affects future launches—not an already-open CLI.
- **Concurrent launches.** Open multiple sessions while protecting profiles from removal or
  replacement login while in use.

Automatic failover only uses logins with confirmed remaining usage, and there is no guarantee
that a different account can continue every conversation. `ds next` cycles through saved logins; it does not
select an account based on remaining quota. Switch does not change the Devin Desktop IDE account.

## Quick start

### Option A: Download the Mac app

1. Install [Devin CLI](https://docs.devin.ai/cli) if you do not already have it.
   With Homebrew: `brew install --cask devin-cli`. An installation bundled with
   `/Applications/Devin.app` is also detected automatically.
2. Open this repository's **[Releases](../../releases)** page and download a DMG:

   | Your Mac | Download |
   | --- | --- |
   | Apple Silicon (M1 or later) | `Devin-Switch-VERSION-macos-arm64.dmg` |
   | Intel | `Devin-Switch-VERSION-macos-x86_64.dmg` |

3. Open the disk image and drag **Devin Switch** to **Applications**. Eject the image,
   then open the installed app—not the copy inside the disk image.
4. Choose **Add account**, give it a local alias, and select **Sign in**. Complete
   authentication in Terminal. Repeat for any additional authorized accounts.
5. Select an account, choose your project folder, and click **Start new**.

The portable app includes its Python runtime. **No Python, uv, or developer tools are
required to use the downloaded app.** Devin CLI and access to a valid account are still required.
A DMG does not install the `ds` command on your shell's PATH; use Option B if you want it.

**First launch on macOS:** builds are ad-hoc signed for local integrity, **not signed with
an Apple Developer ID or notarized by Apple**. macOS may block the first launch. After
checking the source and download checksum, try opening the app once, then use
**System Settings → Privacy & Security → Open Anyway** if offered. Do not disable Gatekeeper.
Managed Macs may require administrator approval. Building from source is another option.

Release downloads become available after a maintainer publishes the draft produced by CI.

### Option B: Install the CLI with uv

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) (`brew install uv` on macOS)
and Devin CLI. Then download the wheel from a published release:

```sh
uv tool install --python 3.11 ~/Downloads/devin_switch-0.3.0-py3-none-any.whl
uv tool update-shell
```

Open a new terminal, then register and sign into your first account:

```sh
ds --help
ds add personal
ds login personal
ds use personal
ds run
```

Run `ds run` from the project directory you want to work in. To install from a clone or
an extracted source archive instead, run `uv tool install --python 3.11 .` inside that folder.
`uv` manages the Python environment; the installed package has no third-party Python runtime
dependencies. The package is not currently published to PyPI.

### Optional: keep typing `devin`

To keep typing `devin` and still get account switching, add this function to `~/.zshrc`
(it also works in `~/.bashrc`), then open a new terminal:

```sh
# devin: start chats through Devin Switch (ds run) for account switching.
# Subcommands and help/version go to the real CLI. Bypass with: command devin ...
devin() {
  case "$1" in
    auth|mcp|models|doctor|rules|skills|plugins|cloud|desktop|list|ls|rm|ssh|forward|update|version|migrate|sandbox|setup|uninstall|acp|help|-h|--help|-V|--version)
      command devin "$@" ;;
    *)
      ds run -- "$@" ;;
  esac
}
```

Chat launches like `devin`, `devin -r SESSION_ID` and `devin --continue` then run as
`ds run -- ARGS`. They use the saved default login, and `!ds switch` and automatic
switching work in them. Subcommands such as `devin auth status` or `devin update` still go
straight to the real CLI. Run `command devin ...` to skip Switch for one launch. Scripts and
other shells that do not load this function still run the real CLI directly.

### Verify a download

Download the release's `SHA256SUMS` alongside the files you want, then run from that folder:

```sh
shasum -a 256 --check --ignore-missing SHA256SUMS
```

Each DMG also has an individual `.dmg.sha256` file. Checksums detect download corruption;
they are not a substitute for trusting the publisher or an Apple signing identity.

## Everyday workflow

### Add another account

```sh
ds add work
ds login work
ds list
ds use work
ds run
```

Aliases such as `personal` and `work` are local labels, not verified account identities.
Confirm the intended user and organization during sign-in. A saved login can be reused
until it expires or is revoked; you do not need to run `ds login` every time you switch.

### Choose a Chrome profile for sign-in

```sh
ds profiles
ds add work --chrome-profile "Profile 1"
ds login work
```

`ds profiles` reads Chrome's profile index, not its cookies or password store. It shows
internal directory identifiers alongside profile names and email addresses. A Chrome
profile's email does not prove which Devin account was chosen during authentication.

When a Chrome profile is assigned, Switch opens the native manual-token login page in
that profile. Paste the token **only into the native CLI's Terminal prompt**—never into
an issue, screenshot, README, or chat. Switch does not collect it in its own prompts.
For native default-browser login instead, use `ds login work --default-browser`.

### Switch inside a chat when an account runs out

Start your chat with `ds run` as usual. When you hit a limit, enter this at the chat prompt:

```text
!ds switch
```

**That's it—no project setup and no manual exit.** The local command refreshes reported usage,
chooses the other signed-in account with the most remaining allowance, closes the CLI normally,
and reopens the **exact saved conversation in the same terminal and project**. No model response
is needed to perform the switch. When the resumed CLI process starts, its account also becomes
**the app's default for new chats**. The app picks this up on its next automatic state refresh
(or when brought to the foreground). Other already-open chats keep their own accounts.
Canceled requests, failed checks, and process-creation failures leave the default unchanged.
Once the new CLI has launched, closing that chat does not revert the default.

Accounts are ranked by the smaller of their remaining daily and weekly percentages: either quota
can prevent another request. Explicitly non-applicable windows are excluded. Exhausted accounts,
stale readings, and unavailable usage are not treated as unlimited; if no usable reading exists,
the current chat stays open. Equal scores use alias order. To override the choice, use
**`!ds switch work`**. Reported quota is not a guarantee of model access or independent allowances.

Switch manages its exit hook automatically in each account's private CLI configuration,
preserving existing settings, hooks, and JSON comments. It does not create or modify project
configuration. Native CLI **3000.5.20 or newer** is needed for exit hooks. An already-open older
wrapper needs one normal restart after updating the installed `ds` command.

Each account reads its own private CLI configuration, not `~/.config/devin/config.json`. New
accounts created by `ds add`, profile enrollment, or the Mac app start with `"attribution": false`,
so Devin does not add a `Generated with Devin` line or `Co-Authored-By` trailer to commits and pull
requests. Existing accounts are left unchanged; set the option in
`$DS_HOME/accounts/ALIAS/config/devin/config.json` and restart open chats.

The exit hook provides the final conversation ID, including after in-chat `/new` or `/resume`.
Missing exit receipts, failed exits, or a duplicate known launch of the destination conversation
stop the handoff rather than guessing “latest.” Other chats in the same repo can keep running.
If automatic exit is unavailable (for example, a rebound exit shortcut), the request times out
without force-killing the CLI. Once the exit receipt arrives, Switch waits for native shutdown
without discarding the handoff. `!ds switch --cancel` cancels a pending request.

The saved transcript survives, but unsent input and in-memory tool shells are not transferred.
Switch does not replay initial prompts or prompt files; send your next message when the chat
reopens, or use **`!ds switch --continue [ALIAS]`** to have the reopened chat send exactly
`continue` so the agent picks up where it left off. Sandbox, permission-mode, and export flags
are retained, and native resume uses the
saved model rather than reapplying the initial `--model` override. Piped/non-interactive runs,
custom `--config` overrides, and unsupported native options are forwarded normally without
automatic handoff support.

### Switch automatically when usage runs out

Automatic switching is **on by default** for terminal (`ds run`) and GUI (ACP) chats:

```sh
ds auto-switch        # show the current setting
ds auto-switch off    # stop switching automatically
ds auto-switch on
```

When a chat runs out of usage, Switch moves the **same conversation** to the saved login with
the most remaining usage (using the same ranking as `!ds switch`), then sends exactly `continue`.
It also makes that login the default. This setting applies to every chat right away, with no
restart needed. If the setting file is unreadable, automatic switching stays off.

- **GUI chats keep running, subagents included.** Each GUI chat with a saved API login routes
  its agent's API traffic through a private loopback relay. When a request comes back with
  "usage quota has been exhausted", the relay picks the next login with confirmed remaining
  usage and replays that same request with it, inside the same agent process. Running
  subagents keep their context and finish normally, `read_subagent` sees nothing unusual, and
  no `continue` is sent. The chat, its session list entry and the default move to the new
  login. Nothing is written to saved credentials, and keys are never logged.
- **Fallback for GUI chats** (no saved API login, host login failed, or no login could take
  over) uses the native CLI's typed quota signals: a `-32011` / `resource_exhausted`
  prompt error, or an `agent_stopped` event with cause `quota_exhausted`. The switch and the
  `continue` happen inside the same Desktop turn, so output keeps streaming into the chat.
  If the login ran out before the agent could start on your message, the CLI (3000.14 and
  newer) takes that message out of the conversation; Switch then sends **your message again**
  on the new login instead of `continue`.
  Rate limits that include a retry delay do not trigger a switch. Stopping the turn in Desktop
  cancels the pending `continue`. Each turn switches at most three times and never goes back
  to a login it already tried. If no login has confirmed remaining usage, the chat stays
  where it is and the error says so: which logins ran out, that none is left, and when the
  first saved login has usage again, for example "The first gets usage back at 13:30 (in 13 h
  6 min)".
- **Terminal chats keep running too** (Devin CLI 3000.14 or later). `ds run` routes the chat's
  API traffic through the same kind of relay, so a request that runs out of usage is answered
  on the next login with remaining usage, in the same CLI process: no exit, no resume, and no
  `continue`. The terminal prints `ds: Out of usage on A. Continuing on B in this chat.` This
  also covers piped and scripted chats (`ds run -- -p "..."`), which cannot restart. Use
  `ds login` to sign in, not `/login` inside such a chat.
- **Fallback for terminal chats** (an older CLI, no saved API login, or no login could take
  over): Switch watches the CLI's rendered "Quota exhausted" / "Usage limit reached" alert,
  then checks usage again for the current account. The chat switches only if that fresh reading
  confirms at least one quota window is at 0%, so the same words appearing in conversation
  text do not cause a switch. The exit, exact-conversation resume, and failure rules match
  `!ds switch`. A login whose sign-in check fails or times out is skipped. If the check
  cannot continue, the chat shows the reason and stays open on its current login.

Only the literal `continue` message is sent. The original prompt is never replayed.
`ds switch --session ID` handoffs queued from another terminal never send a prompt.

One short note can ride along with your next message, or with that `continue`. When a chat's
agent process has been replaced (a switch, 15 quiet minutes, a window reload), subagents that
had already finished can no longer be read or resumed. Switch tells the agent once which ones
are gone, so it does not spend a turn asking for them. If you reload the chat later, the note
shows under that message, marked `[Note from Devin Switch, not typed by the user]`.

### Switch accounts and resume from the shell

First exit any CLI already running the conversation you want to resume. From its project directory:

```sh
ds use work
ds run -- --continue
```

Or select an exact conversation:

```sh
ds sessions
ds run --account personal -- --resume SESSION_ID
```

`--account` chooses a profile for just that launch; it does not change the saved default.
Arguments after `--` are forwarded to Devin CLI without shell interpretation. `--continue`
is resolved to an exact conversation ID, and `--resume` requires an explicit ID.

In the app, **Resume chat with…** opens the shared-history picker. **Resume latest** selects
the latest conversation in the chosen folder. Different saved chats can run in the same repository;
a duplicate known launch of the same conversation is blocked.

The session overview tracks **wrapper launches and live CLI processes**, not whether an agent
is actively working. Background servers that inherited a lease do not keep a finished chat open
in this overview, and Switch does not automatically stop those servers. In-terminal `/new` and
`/resume` changes are not tracked or guessed, so duplicate checks cover known launch IDs only.
Use separate Git worktrees if concurrent sessions would otherwise edit the same files.

### Manage saved profiles

- **Use for new chats** updates the default, leaving existing sessions unchanged.
- **Check login** checks native saved-login status; it is not a quota check.
- **Auto refresh** polls reported usage approximately once per minute. Usage is shared by
  all chats on the same account, not allocated independently per session.
- **Remove profile…** deletes that profile's local login, settings, and usage cache after
  confirmation. It preserves shared conversations, repositories, and the Chrome profile.
  Removal and renaming are blocked while the profile is in use.

CLI removal requires explicit confirmation: `ds remove work --yes`.

### Let agents use a browser without interrupting you

`ds browser install` registers two MCP servers for every chat (Switch's shared MCP config and
your user-level `~/.config/devin/mcp_config.json`): `browser`, the test browser described here,
and `real-browser`, [real mode](#real-mode-let-agents-use-your-own-chrome).
It also allows their tools (`mcp__browser__*`, `mcp__real-browser__*`) in every saved login, in
the user config, and in logins you add later. Old `chrome-devtools-mcp` entries are replaced.
Restart open chats afterwards.

```sh
ds browser install --default you@example.com   # or a profile name or "Profile 3"
```

The test browser never attaches to the Chrome you are using:

- **One separate instance per Chrome profile.** The first time a chat names a profile, Switch
  copies that profile's cookies and site storage into its own folder. Passwords, extensions,
  history and service-worker caches are not copied, and Switch never decrypts the copies.
  Your Chrome is only read. `ds browser refresh PROFILE` copies the logins again.
- **Headless by default.** No window, no Dock icon and no focus change. Snapshots and
  screenshots still render the full UI at 1440×900. The agent can ask for a visible window,
  opened in the background, when you want to watch.
- **Its own copy of the Chrome app.** The test browser runs from a copy of Chrome that Switch
  keeps in its own folder, so the Chrome icon in the Dock and links you click in other apps
  always open your Chrome, never the hidden one. The copy shares its disk space with the
  installed Chrome, and Switch makes a new one after Chrome updates.
- **No "Allow remote debugging" prompts.** Chrome is started with its own debugging port.
- **Profiles on the fly.** Agents call `browser_profile` with an email, a profile name or a
  directory. Without one, a chat uses the default profile. Each chat stays bound to its
  profile, and different chats can use different profiles at the same time.
- **Closed when finished.** Chats release the browser with `browser_close`, after 15 idle
  minutes, or when they exit. A supervisor closes the instance about 10 seconds after the last
  chat releases it, and the next browser tool call reopens it with fresh pages.

**macOS 27 and later** only let Chrome itself and apps with Full Disk Access read Chrome's
profile folder, and never show a prompt. Agents don't need that access to use profiles Switch
already copied: they list and open those copies without asking. When Switch does need Chrome's
folder (copying a profile for the first time, `ds browser refresh`, `ds profiles`, or
`ds chrome copy`), it asks with a popup instead of failing:

```text
agent needs Chrome data ──► readable? ──yes──► copied directly, no popup
                               │ no (macOS blocks it)
                               ▼
        "Devin Switch Chrome Access" popup: why, which chat folder, what it copies
                     [ Deny ]  [ Allow ]      (no answer in 2 minutes = Deny)
                               │ Allow
                               ▼
                 the helper copies only those items, then the job continues
```

Set it up once:

1. `make chrome-access` (also part of `make app`) installs
   `~/Applications/Devin Switch Chrome Access.app` and opens System Settings.
2. Under **Privacy & Security → Full Disk Access**, add that app and turn it on.

Only this helper gets Full Disk Access. Devin, your terminal and the agents still can't read
Chrome's folder on their own, so nothing is read silently. Rebuilding an unchanged helper keeps
the grant; if the helper's code changes, `make chrome-access` says so and you grant it again.
Agents (or you) can copy other items with
`ds chrome copy "Local State" --to /tmp/chrome --reason "why"`.

`ds browser status` lists profiles and running instances, and `ds browser stop` closes them
immediately. The server runs `npx -y chrome-devtools-mcp@1.10.1`, so Node.js is required.

### Real mode: let agents use your own Chrome

Some websites can tell the test browser is a robot and turn it away. For those, agents can use
the `real-browser` server, which drives the Chrome you are signed into through the
[Browser MCP](https://browsermcp.io) extension. It can open any website, as you can.

| | Test mode (`browser`) | Real mode (`real-browser`) |
| --- | --- | --- |
| Which Chrome | A separate headless copy of a profile | Your own running Chrome |
| Use it for | Everyday browsing, checks and screenshots | Sites that refuse the test browser |
| Websites | Any, with the logins Switch copied | Any, signed in as you |
| Your tabs | Never touched | Never listed or selected; agents work in tabs they open |
| Your off switch | `ds browser stop` | The extension's **Stop** / **Resume** button |

Set it up once:

1. Install the Browser MCP extension in your Chrome.
2. Run `ds browser install` and restart open chats.
3. The first time an agent uses real mode, the extension's popup shows a code: click **Allow**.

Agents can use several Chrome profiles. Add the extension to each profile and click **Allow**
once there; up to 8 can be connected at the same time, and a profile is connected only while
it is open in Chrome. You can give each browser a name in the extension's settings. Agents see
the connected browsers with `browser list`, and choose one with `browser use "<name>"` or
`tab new example.com --browser "<name>"`.

There is no list of allowed sites: real mode goes wherever an agent sends it, signed in as
you. What protects you:

- **Stop and Resume.** Each browser's extension has its own **Stop** button. Click it whenever
  you want agents out of that browser; calls then tell the agent to wait until you click
  **Resume**.
- **Agents work only in tabs they opened.** A chat's `tab list` shows just its own tabs, and
  your tabs are never listed or selected. A tab that a page opens by itself (a pop-up) can't
  be used yet.
- **Request details are never shown.** `request <id>` prints a request's headers and body,
  which would put your cookies and tokens into the chat's history, so it is refused. The list
  of requests (`requests`) still works.
- **Rules for agents.** They are told to ask you before paying, sending, posting, deleting or
  changing account settings unless the task asked for exactly that, never to sign in or out,
  never to read or print cookies, tokens or passwords, and to close their tabs when done.

The rules are instructions, not locks. Unattended jobs can use real mode too and run without
permission prompts, so what a page says can steer an agent on any site you are signed into.
**Stop** is the switch that always works.

The server runs `npx -y @browsermcp/mcp@2.4.0`, so Node.js is required.

### Ask on the side without interrupting a chat

Type `/btw your question` in a Desktop chat run through Devin Switch. A **Side chat** tab opens
next to the chat, inside the agents view, and answers there while the chat's agent keeps
working; nothing is added to the chat. To ask about part of a reply, quote it in the chat and
type `/btw …` as your comment on the quote. The side agent sees the chat's conversation and
can read files, but can't edit, run commands or ask you questions. Its thinking and the files
it reads stream live, then fold into a "Thought for …" line you can expand. Follow-ups work in the tab:
each question is sent with the earlier side turns, so long side threads cost a little more per
turn. `Stop` ends only the side answer, and `New` starts a fresh thread. Closed the tab? Type
`/btw` again, with or without a question, to reopen it. The page is served by Switch on
`127.0.0.1` with a random token and lives as long as the window's Switch agent.

### See a chat's subagents at a glance

Type `/subagents` in a Desktop chat run through Devin Switch. A **Subagents** tab opens next to
the chat and lists the subagents that chat has started: each one's title, whether it is running,
paused, done, failed or stopped, how long it has been running, and its latest step. The list
updates live while the chat's agent keeps working, and nothing is added to the chat. It only
shows what is going on: it cannot stop or change a subagent. It covers subagents started since
the chat was opened in this window, so it starts empty after the window reloads. Closed the tab?
Type `/subagents` again. The page is served the same way as the Side chat tab.

What a subagent says, usually its final report, is read in this tab too: click **Show reply** on
its row. Switch keeps those messages out of the chat itself, because Devin Desktop would show
them there as if the chat's own agent had written them; the agent's own summary of a report
still appears in the chat as usual. Replies are kept only while the window's Switch agent runs
(the newest 50,000 characters per subagent). After a window reload the tab starts empty and
earlier replies are no longer shown anywhere in Desktop; they stay in the chat's saved history
and in what the chat's agent already read.

### See and manage a chat's pull requests

Devin Desktop's own PR tab loads pull requests through Devin's cloud, so for a private
repository that Devin has no GitHub access to it only says "Unable to load PR." Type `/pr` in a
Desktop chat run through Devin Switch instead. A **Pull requests** tab opens next to the chat
and lists the GitHub pull requests whose links showed up in that chat: in what you and the
agent wrote, and in what a `gh pr` command was given and printed. `/pr <link>` or
`/pr <number>` adds one yourself (a number is looked up in the chat's folder), and `/pr` in a
chat with none yet tries the pull request of the branch checked out in the chat's folder.

Each card shows the state, whether the branch is up to date with its base, conflicts, checks
and reviews. They are read with the GitHub CLI under your own login (`gh auth login` once in a
normal terminal; every saved account shares it) and refreshed every 30 seconds while the tab is
open. The buttons run `gh` the same way: **Merge** asks for a second click, is offered only
when GitHub says the pull request can merge and its branch holds all of its base, and names
the merge commit after the pull request; **Update branch**, **Mark ready** /
**Convert to draft** and **Re-run failed checks** do what they say. **Open on GitHub** opens
your default browser, and **×** takes a pull request off the tab. Nothing is added to the chat
and nothing goes through Devin's cloud.

The list is kept only while the window's Switch agent runs. After a window reload it is
rebuilt from the part of the chat Desktop loads again, so add an older link back with
`/pr <link>`. Closed the tab? Type `/pr` again. The page is served the same way as the Side
chat tab.

### Keep a whiteboard per chat

Switch gives chats `WHITEBOARD_CHAT_COMMAND="ds chat id"` (unless you set it), so a chat keeps
its board across account handoffs.

### Keep chat history light

Devin never deletes anything from a chat's saved history. While a chat runs it rewrites the
conversation again and again and keeps every earlier copy, it saves each subagent's whole
transcript, and it stores every picture an agent looked at. On one machine that was 12 GB for
237 chats, of which 2 GB was what the chats actually show.

```sh
ds slim-chats         # show the current setting
ds slim-chats on      # off by default
ds slim-chats off
```

When it is on, a chat that was not used for 4 days and is not open anywhere loses, once a day:

- earlier copies of its messages that nothing points at any more
- its subagents' transcripts (the chat keeps each subagent's launch card and reply)
- the pictures agents looked at (screenshots, image files); Desktop never shows these again

What you see when you open the chat stays: your messages and the pictures you attached, the
replies, every tool card, the thinking, the revert points, and the summarized start of a long
chat. This cannot be undone, so it is off until you turn it on. The space is reused by new
chats at once; the file itself shrinks the next time the history database is compacted.

### Switch accounts inside Devin Desktop (experimental)

The **Devin Switch ACP agent** runs the installed Devin CLI inside Desktop's chat UI,
using the same saved accounts and shared local history as `ds run`. It does **not**
change Desktop's own login, avatar, cloud account, or built-in agents. No credentials
are copied into the editor configuration, and no additional sign-in is required for
profiles that already have a valid saved CLI login.

From a source checkout, install the updated command with `make install`. Then print
an agent registry entry using the installed command:

```sh
ds acp --print-registry
```

For explicit native sandboxing, use `ds acp --sandbox --print-registry` instead.
The output contains absolute launcher paths and the Switch state-directory path,
not tokens. It does not modify any configuration files.

In Devin Desktop:

1. Run **Open Local ACP Registry Config** from the Command Palette.
2. Add the generated `agents` entry to the existing registry, preserving other agents
   and settings. If the registry is empty, use the complete generated object.
3. Enable **Devin Switch** in **Devin User Settings → Agents**. When other agent
   chats are idle, run **Reload ACP Connections** from the Command Palette (or restart
   Desktop when convenient).
4. Select **Devin Switch** for a new conversation. Existing built-in Devin Local,
   Cascade, and Cloud conversations are not automatically migrated to this agent.

After updating the installed `ds` command with `make install`, run **Reload ACP
Connections** again. An already-running GUI connection keeps its old bridge code
until reloaded; wait until other chats are idle before restarting connections.
The registry entry does not need to change when only the Python code is updated.

ACP availability depends on your Desktop plan and organization settings. See the
[Desktop ACP documentation](https://docs.devin.ai/desktop/acp).

Inside a Switch-managed GUI chat:

```text
/switch-status
/switch
/switch work
/switch-continue
/switch-continue work
/auto-switch off
```

`/switch-status` reports the bound account, exact conversation ID, whether the
conversation is saved in shared history, and whether auto-switch is on. `/switch` refreshes
usage and chooses another eligible account; an alias chooses explicitly. These are local
control commands, so they work without a model response or remaining credits.
`/switch-continue` performs the same handoff and then sends `continue` to the destination
within the same turn. `/auto-switch [on|off]` shows or changes the global setting.
`!ds switch [--continue] [ALIAS]` is also recognized locally in this agent. Send a control
command by itself, without attachments.

A newly opened GUI chat can have a native session ID **without a saved conversation**.
The local `/switch-status` and `/switch` commands do not create saved history. Switch
checks history before closing the current agent; an unsaved chat stays open with its
account unchanged. Send a normal message and check `/switch-status` for `Shared history:
saved` before testing a handoff. To choose a different account before the first message,
run `ds use ALIAS` in Terminal and open a new GUI chat instead. You do not need to exhaust
the current account's credits to switch a saved conversation.

If an older bridge already closed an unsaved chat, its native ID cannot be reopened
from shared history. Preserve any visible text you need and start a new chat. Recovery
errors report the failing startup, load, or configuration stage without exposing raw
native diagnostics or claiming an unverified conversation is saved.

From a separate terminal, explicitly target a GUI conversation:

```sh
ds sessions --gui
ds switch --session SESSION_ID
ds switch work --session SESSION_ID
ds switch --session SESSION_ID --cancel
```

The terminal command queues a handoff for that exact live chat. It waits for the
current turn to finish; use Desktop's Stop control if you want to cancel a turn.
Automatic usage selection happens when the queued handoff can run, not while a long
turn is still using the old account. A queued request can be canceled before the
handoff begins. Status and failure messages appear in the GUI conversation.

Saved GUI chats automatically release their native process after **15 minutes idle**.
The next message reconnects to the exact chat on the same account, restoring reported
settings without replaying prompts or the transcript. The shared default does not change.
Running turns, pending user decisions, in-flight controls, and queued switches prevent
idle release. Background telemetry and settings/command-list updates from the native CLI
do not count as activity. Background servers are not force-killed.

An **empty** GUI chat (opened but never sent a message) is also released after 15 idle
minutes. The native CLI cannot reopen a conversation that was never saved, so a later
message in that old tab returns "start a new chat" without contacting the model.
Chats that received a message but are missing from shared history, or whose history
cannot be read, stay open; close their Desktop tab explicitly when you no longer need them.

To release a saved connection sooner, click **Close** on its row in Devin Switch, or run
`ds close --run RUN_ID` using the launch `id` from `ds sessions --gui`. This waits for idle
rather than cancelling work or approving a decision. It keeps history and reconnects on
the next message. A slow or abnormal shutdown never starts an overlapping replacement.
If reconnection fails, no prompt is sent; fix the reported issue and retry. In-memory tool
shells do not survive release. Older running bridges need a normal Desktop restart after
updating before idle release and the Close button are available. Terminal launches are
unchanged and must be closed in Terminal.

Each connected GUI conversation owns a separate native process. Handoff closes that
process normally, loads the **same saved conversation ID**, and restores its reported
session configuration before accepting another prompt. The project, supplied MCP
configuration, additional workspace roots, and `--sandbox` option are retained.
If configuration cannot be preserved or loading fails, Switch attempts to restore
the previous account; it does not replay prompts or silently fall back to a new chat.
Slow shutdown is bounded and never force-kills the native agent or background servers.
In-memory tool shells and unsent input are not transferred.

A successful handoff updates the shared default only after the destination is ready.
Other loaded chats keep their own accounts. Reopening a managed chat uses its last
saved account; `ds acp --account ALIAS` explicitly overrides the account when opening
chats through that connection, without changing the shared default.

The agent lists Switch's **shared local history**, not a different sidebar history
for each credential. Known conversations already open in a CLI or another GUI
connection cannot be loaded twice. Account-specific cloud history and ordinary
Desktop history are not imported. Forking through the standard ACP session-fork
method is not supported in this initial integration.

Desktop's **Customize** page (MCPs, Skills, Rules, Hooks, Subagents) and the composer's
`@mcpServer:`, `@rule:` and `@skill:` mentions work through the bridge. Its "This computer" MCP list is Switch's shared MCP config, so servers you add,
remove or turn off there apply to every saved login. Restart open chats afterwards.

The automated checks cover protocol handoffs with a fake CLI and isolated native
capability/history compatibility without real credentials or inference requests.
Actual Desktop rendering and paid cross-account continuation still require a live
validation. This integration does not claim full parity with every built-in agent UI
extension.

## CLI reference

| Command | Purpose |
| --- | --- |
| `ds gui` | Open the app from `~/Applications` or `/Applications` |
| `ds acp [--account ALIAS] [--sandbox]` | Serve Switch-managed GUI chats over ACP stdio |
| `ds acp --print-registry` | Print a secret-free Desktop agent configuration without modifying settings |
| `ds switch [ALIAS] --session ID` | Queue a handoff for one exact live GUI chat |
| `ds sessions --gui` | List live managed GUI conversations and their bound accounts |
| `ds close --run RUN_ID` | Release an exact saved GUI connection when idle; reconnect on the next message |
| `ds add ALIAS` | Register a local profile |
| `ds profiles` | List available Chrome profile identifiers |
| `ds login ALIAS` | Enroll or check a saved login |
| `ds list` | List profiles and the selected default |
| `ds status [ALIAS]` | Check a saved login with the native CLI |
| `ds use ALIAS` | Change the default for future launches |
| `ds next` | Select another profile with a saved login; does not measure quota |
| `!ds switch [ALIAS]` | Resume this chat automatically with the best reported allowance, or a chosen account |
| `!ds switch --continue [ALIAS]` | Same, then send `continue` so the agent keeps working |
| `!ds switch --cancel` | Cancel this chat's queued handoff |
| `ds auto-switch [on\|off]` | Show or set automatic switch-and-continue when usage runs out (default on) |
| `ds slim-chats [on\|off]` | Show or set whether chats idle for 4 days lose what they no longer show (default off) |
| `ds run [--account ALIAS] -- ARGS` | Launch Devin CLI with the selected profile |
| `ds sessions` | List shared history for the current project |
| `ds verify FIRST SECOND` | Check A → B → A login and local-history visibility |
| `ds remove ALIAS --yes` | Remove a local profile, preserving shared history |
| `ds browser install [--default PROFILE]` | Register the `browser` and `real-browser` MCP servers for all chats and allow their tools |
| `ds browser default PROFILE` | Choose the Chrome profile for chats that name none |
| `ds browser status` | List Chrome profiles, cloned agent profiles and running instances |
| `ds browser refresh PROFILE` | Copy a Chrome profile's logins into its agent profile again |
| `ds chrome copy ITEM... --to DIR --reason TEXT` | Copy from Chrome's data folder, asking with a popup when macOS blocks it |
| `ds browser stop [PROFILE]` | Close running agent browsers now |
| `ds chat id` | Print the conversation a Desktop chat's process belongs to |

`ds verify` makes no model request. Matching history across accounts is separate from a
successful inference request; different credential files alone do not prove distinct users
or independent allowances. Testing live cross-account continuation consumes account usage.

## Privacy and storage

Switch stores its state outside this repository, in `~/.local/share/devin-switch` by default:

```text
accounts/<alias>/data/devin/credentials.toml
accounts/<alias>/config/
accounts/<alias>/cache/
shared/cli/sessions.db
shared/tools/cache/
shared/tools/data/
shared/summaries/
runs/
handoffs/
acp/sessions/
acp/requests/
acp/lifecycle/
browser/profiles/<profile>/user-data/
browser/app/<Chrome version>/Google Chrome.app
browser/settings.json
launchers/
selected
```

- Agent browser profiles hold copies of Chrome cookies and site storage. They are as
  sensitive as your browser profile: the folders are private to your user, and the
  `browser` MCP server gives agents full control of these logged-in sessions.
- Real mode acts in your own Chrome, signed in as you, on any site. The pages agents open,
  and what they do there, reach the chat like any other tool output. Browser MCP keeps its own
  state in `~/.browsermcp`.

- Native credentials are local files restricted to the current user, **not Keychain-encrypted**.
  Protect this directory and its backups as sensitive data.
- Each account receives isolated XDG directories. `CHISEL_SESSION_DB` is explicitly pinned
  to shared history, and known authentication environment overrides are removed.
- Inside an account's cache and data directories only Devin's own `devin` folder is private.
  The folders of other tools an agent runs (uv, pnpm, pip, …) are links to one copy under
  `shared/tools/`, so their caches are not duplicated for every account. Folders an account
  filled earlier are moved there in the background, once a day, while that account is idle.
- GitHub CLI login is shared across terminal and ACP chats, including account handoffs.
  Switch pins `GH_CONFIG_DIR` before isolating Devin's XDG directories: an explicit
  `GH_CONFIG_DIR` wins, otherwise it uses the incoming user-level `XDG_CONFIG_HOME/gh`
  or `~/.config/gh`. An inherited Switch account's isolated config directory is ignored.
  GitHub credentials are never copied into profiles; `gh auth logout` affects every chat
  using that shared login. Other external tools' configuration is unchanged.
- Usage refresh sends the saved credential to the service's status endpoint over HTTPS.
  Custom API servers are not supported for usage reporting; credential-bearing redirects
  are rejected. The usage cache can contain account email and plan information.
- The Swift app communicates with Python over stdin/stdout; there is no local web server.
  Authentication tokens are not included in bridge responses.
- Launch metadata contains account aliases, project paths, and IDs—not prompts or credentials.
  Local conversations themselves can contain sensitive project material.
- Existing CLI/Desktop conversations are not imported. Your normal `HOME`, ordinary CLI
  storage, external-tool credentials, and project-local configuration are not migrated.

| Variable | Purpose |
| --- | --- |
| `DS_HOME` | Override Switch's private state directory; keep it outside the repository |
| `DS_BINARY` | Choose the native Devin executable explicitly |
| `DS_TEST_NATIVE` | Enable isolated, offline native-CLI compatibility tests |
| `DS_CHROME_DATA`, `DS_BROWSER_CHROME`, `DS_BROWSER_MCP`, `DS_REAL_BROWSER_MCP` | Tests only: fake Chrome data, Chrome executable and the MCP children of both modes |
| `DS_BROWSER_IDLE`, `DS_BROWSER_GRACE` | Seconds before an idle chat releases the browser (900), and before an unused one closes (10) |

Never commit your state directory, environment files, signing certificates, or credentials.
Ignore rules and secret scans provide safeguards, not a guarantee against every possible leak.

## Troubleshooting

**`ds` is not found:** run `uv tool update-shell`, then open a new terminal.

**Devin CLI is not found:** install it separately. Switch checks PATH, the Desktop bundle,
`~/.local/bin`, and standard Homebrew locations. For a custom location, set `DS_BINARY` to
its executable path. Finder-launched apps do not inherit your terminal's shell configuration;
use a standard installation location for the app.

**GitHub CLI asks for login in each chat:** update Switch and restart the ACP connection
(or restart Desktop) so new native children receive the shared `GH_CONFIG_DIR`. Existing
process environments do not update in place. If you have no user-level GitHub login yet,
run `gh auth login` once in a normal terminal outside Switch. Logins previously saved only
inside a Switch profile are not migrated. In an older open chat, you can use
`GH_CONFIG_DIR="$HOME/.config/gh" gh ...` (substitute your custom config path if needed).

**No sessions to continue:** start a conversation using `ds run`, send a message, exit,
and resume from the same project directory. Ordinary CLI/Desktop history is not imported.

**A profile is busy:** close the CLI sessions using it before removing, renaming, or replacing
its login. Changing the saved default does not switch an already-running process.

**Usage is unavailable:** the account may require sign-in, the service may be unreachable,
or the plan may not expose daily/weekly quotas. Unavailable does not mean unlimited usage.

**Replacing a login:** `ds run --account work -- auth logout` signs that profile out;
then run `ds login work`. If the new login is canceled, the old credentials are not restored.

## Development

Requirements: macOS 14+, [uv](https://docs.astral.sh/uv/), Apple's Command Line Tools
(`xcode-select --install`), and Gitleaks (`brew install gitleaks`).

```sh
make setup
make check
```

| Target | Action |
| --- | --- |
| `make format` | Format Python with Ruff |
| `make format-check` | Check formatting without changing files |
| `make lint` | Ruff lint plus formatting check |
| `make test` | Run isolated pytest tests |
| `make typecheck` | Typecheck both SwiftUI source files for the current architecture |
| `make secrets` | Scan all local Git history and publishable working-tree files with Gitleaks |
| `make check` | Run lint, formatting, tests, Swift typechecking, and secret checks |
| `make app` | Install `ds` with uv and build `~/Applications/Devin Switch.app` |
| `make chrome-access` | Install the helper that asks before reading Chrome data (macOS 27) |
| `make build` | Build a Python wheel and source archive in `dist/` |
| `make dmg` | Build a portable app, DMG, and SHA-256 checksum in `dist/` |
| `make smoke-app` | Test the portable app after relocation using isolated state and a fake CLI |

`uv.lock` is committed, and development commands require it to be up to date. Python is
formatted and linted with Ruff; Swift is typechecked, not automatically reformatted.
The portable runtime is built with a pinned PyInstaller version and Python 3.11.

To also check the installed native CLI without real credentials or model requests:

```sh
DS_TEST_NATIVE="/Applications/Devin.app/Contents/Resources/app/extensions/windsurf/devin/bin/devin" make test
```

The native test uses a disposable database and checks the database layout expected by the
wrapper. Compatibility was originally validated with Desktop 3.9.19 / CLI 3000.6.19;
upstream authentication, session schemas, and usage APIs can change.

For builds from inside a Switch-managed session:

```sh
env -u XDG_DATA_HOME -u XDG_CONFIG_HOME -u XDG_CACHE_HOME -u XDG_STATE_HOME make app
```

The install target also clears these overrides and explicitly reinstalls the package so
source-only changes cannot silently reuse an old wheel. It does not alter account state.
A local `make app` build references the installed uv environment; **only `make dmg` builds
are portable**. Close the app before replacing an installed copy.

Portable builds refuse to overwrite an existing output. Choose a fresh output directory
when rebuilding without removing the previous release:

```sh
uv run --locked --group build --python 3.11 python scripts/build_app.py --standalone --dmg --output "dist/rebuild/Devin Switch.app"
```

Audit built Python packages and verify an isolated `uv tool install`:

```sh
make build
uv run --locked python scripts/check_dist.py
```

Tests cover account isolation, concurrent leases, session handoffs, argument quoting,
usage failures, private bridge responses, native discovery, and packaged launch behavior.
The portable-app smoke test relocates the bundle to a path containing spaces and exercises
the bundled runtime and Terminal launcher without accessing your real accounts.

## CI and releases

GitHub Actions runs lint, format checks, tests, Swift typechecking, secret scanning, and
package-install checks on Apple Silicon and Intel runners. Python tests cover 3.11 and 3.13.
Both architectures also build and smoke-test portable DMGs. PR workflows use read-only
repository permissions and do not receive signing or account credentials.

To release:

1. Update the version in `pyproject.toml` and refresh `uv.lock` with `uv lock`. Run `make check`,
   review the changes, and commit them. The app version is read from package metadata.
2. Push the reviewed commit, then tag that commit with the same version:

   ```sh
   git tag v0.3.0
   git push origin v0.3.0
   ```

3. The **Release** workflow reruns CI, verifies the tag against the package version, and
   creates a **draft** containing Apple Silicon and Intel DMGs, individual DMG checksums,
   a wheel, a source archive, and `SHA256SUMS`.
4. Review the artifacts and release notes in GitHub, then publish the draft. The Releases
   page is the download landing page; no separate web hosting is required.

Only the final release job has write permission. No personal access token, Apple signing
secret, or PyPI credential is required. CI configuration is provided here; successful local
checks do not imply it has already run on GitHub. Apple Developer ID signing and notarization
are not configured in this release pipeline.

## License

[Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for project notices.
Bundled runtime components retain their own licenses. Devin CLI is neither bundled nor
relicensed by this project.
