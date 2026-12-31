# Workflows for Hermes

Hand a task to a small team of agents (build, test, review, fix) that run as real Hermes sessions in the
background, and get told in your chat when it is done or needs you.

- **A Workflows page in Hermes Desktop** to make and edit workflows and watch runs: each step's live session, its
  report and verdict, pause / resume / stop, retry a step with another model, change who does a step for the rest
  of a run.
- **Step instructions.** Each step has an optional box for extra directions (up to 4,000 characters). They go to
  whoever does that step with the task; the first step's also go to whoever makes the fixes.
- **Sessions start the runs.** Ask a chat to "use Build & Review for this", pick a workflow in the message box's
  Workflow menu (next to the model), or set a default for the profile. The agent hands the task over with the
  `workflow_start` tool and carries on with you.
- **The loop:** Implement → Run tests → Reviews (side by side). A failed test or a required review asking for
  changes sends the findings to the fixer; tests and reviews run again, up to the round limit; then the run stops
  and hands back to you ("Needs you").
- **Every step is a real Hermes session** in the same profile as your chat (so its persona, memory, skills, tools
  and model settings apply), created hidden so it never clutters the sidebar. Open any of them from the run page.
- **Each step can use a different model**: any model your profile has, "Claude Code" (through the `claude-code`
  skill), or the profile's default. Hermes' model lock (or, for custom providers, a check of which model answered)
  makes sure a step's result really came from the model you chose.
- **Optional local model server support**: steps on a local server that holds one model at a time are batched by
  model so it switches as rarely as possible.
- **Pictures & video workflows** (Create → Check files → Look and judge), using your own image/video skills.

## Requirements

- Hermes Agent **1.0.3 or newer** with Hermes Desktop.
- Windows is what it is tested on. Nothing in it is Windows-only, but macOS and Linux are untested so far.
- The Hermes **API server** turned on (the steps are sessions created through it; see step 2).
- For "Claude Code" steps: the `claude-code` skill and Claude Code CLI signed in.

## Install

1. Install and enable the plugin:

   ```
   hermes plugins install sneakyhipp0/hermes-workflows --enable
   ```

2. Turn on the API server for the profile (only on this computer: host 127.0.0.1). Pick any long random key:

   ```
   hermes config set API_SERVER_ENABLED true
   hermes config set API_SERVER_HOST 127.0.0.1
   hermes config set API_SERVER_KEY <a-long-random-string>
   ```

   (PowerShell makes a key with `[guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')`.) The port
   defaults to 8642; set `API_SERVER_PORT` to change it.

3. Give chats the workflow tools, and let run results reach Desktop chats:

   ```
   hermes tools enable workflows
   hermes config set plugins.entries.workflows.allow_gateway_injection true
   ```

4. Restart Hermes (`hermes gateway restart`, then reopen Desktop). **Workflows** appears in the sidebar.

**Other profiles.** Hermes loads plugins per profile. For each named profile that should use Workflows, repeat the
steps with `--profile`, e.g. `hermes --profile work plugins install sneakyhipp0/hermes-workflows --enable`, and give
that profile its own `API_SERVER_KEY` (Hermes refuses one profile's key for another profile). Chats that existed
before the install don't get the tools (Hermes fixes a session's tools when it starts): start a new chat.

## Built-in workflows

Every step of the built-in workflows uses the profile's default model, so they work on any setup. Open one on the
Workflows page and pick who does each step: for example a strong model to build, a cheap one to run tests, and a
different model (or Claude Code) to review.

| Workflow | Steps |
|---|---|
| **Build & Review** | Implement, run tests, one required review; up to 3 fix rounds |
| **Quick Fix** | Implement, run tests, one review; 1 fix round |
| **Build & Two Reviews** | Implement, run tests, a required review and an advice-only second opinion; 2 fix rounds |
| **Fast Build** | Implement the whole job, a script runs the tests (no AI), one review with a 20-minute limit; 1 fix round, then only the fix is checked again |

Make your own with **New workflow**. A pictures-and-video workflow can pause for your approval and then start a
follow-on workflow (for example: make keyframe options, you pick, then render).

## Settings

Change these on Desktop's **Plugins** page (Workflows → Settings) or with `hermes plugins config workflows`. All are
optional. A named profile's own value wins over the root profile's, except the `local_*` settings: they describe one
physical server, so they are read from the root profile only.

| Setting | What it does |
|---|---|
| `claude_code_host` | `provider/model` of the session that drives Claude Code CLI in "Claude Code" steps. It only launches Claude Code and relays its result, so a small or local model is enough. While another local model reviews beside it, that model drives it instead, so both reviews run at once. Empty: the profile's default. |
| `block_fallback` | On: steps on a custom provider or the profile default refuse to start when the profile has a fallback model configured. Off (default): they run, and a step that another model answered (in any turn) is refused afterwards. |
| `step_effort` | Model name → reasoning effort for steps on that model, e.g. `{"my-local-model": "medium"}`. |
| `local_providers` | Provider names served by a local model server that holds one model at a time. Their steps are batched by model. |
| `local_parallel` | Steps at once on the local server's loaded model (default 4). |
| `local_model_groups` | Model-name fragment → group, for models the server serves as one loaded model, e.g. `{"qwen": "qwen"}`. |
| `local_one_at_a_time` | Groups the server takes one request at a time. |
| `local_status_url` | Optional address that answers `{"mode": "<loaded group>", "switching": false}`, so Workflows starts steps for the model already loaded and shows switching problems. If the address ends in `/gate/status`, Workflows also posts `{"active": true, "label": "<run>"}` to `/gate/coding` beside it while a coding run works, so a server with a video queue can keep waiting videos behind coding. |
| `media_folder` | Where pictures/video runs keep their files (default `Videos/Hermes Workflows`). |
| `media_skills` | Image/video skill names pictures-and-video steps must use. Empty: whatever the profile has. |
| `media_rules` | Your own rules added to every pictures/video step, e.g. "Render on the studio PC only." |

## Kanban cards

Turn on **Workflows on Kanban cards** in the plugin's settings, then use **New Kanban card** on the Workflows page (or
create a card from anywhere with the assignee `workflow-<workflow id>`). The workflow takes the card when it is Ready
and adds a comment after each stage. A card that needs you waits in Review: comment "approve", "continue" or what to
change, then move it to Ready, and the same run carries on. One such card runs at a time, never two runs in one folder,
and `hermes pause` holds them. While one is Running it counts towards Kanban's own `max_in_progress`.

**Standby.** Standard Hermes has no `standby` column, and everything else works without it. On a Hermes that has one,
moving a card there pauses its workflow: the step at work finishes and
its result is kept, nothing new starts, and other cards may run. Move the card to Ready and the same run goes on from
there, with what you commented meanwhile. Moving a Running card to any other column still ends its run.

**Done when.** Give a coding card a list of checkable results, in the form or as lines under `DONE WHEN` in the card's
text. Every round the reviewers mark each one pass, fail or not checked, with proof, and the card shows the score. Only a
failed item, a broken limit or a real bug starts another fix round; smaller points are listed for you. An item that fails
twice comes back to you early. When no reviewer confirmed an item, the card waits for you instead of going to Done.

**Limits.** Each board can keep standing limits ("never touch the tablet") that every step of every workflow card there
is told to follow. Edit them in the New Kanban card form. They are instructions, not a lock.

**Prepare card.** Write a rough idea in the form and a model of your choice fills in the title, the task, the "Done when"
list and what this card must leave alone. It may read the project folder and is told to change nothing (an instruction,
not a lock). It also says when a decision is yours, or when the job looks too big for one card. Nothing starts until you
press Create card. While a run uses the local model server, choose a cloud model for the draft.
For pictures and video it adds visual detail to the idea (look, place, light, action, sound), puts what to look for at the
end of the task, and lists what it chose itself so you can change it.

Pictures/video workflows work on cards too. Each run has its own output folder; the files are attached to the card (and
sent to your alerts chat) and you always look before it is Done. A pictures card can run beside a coding card. A card that
renders video waits while coding work is going on; comment "now" to start it anyway. Once a video step
runs, coding steps that need another local model wait for it, and the video no longer waits for them. A workflow in two parts stays on one
card: comment "approve: <your picks>" to start the second part.

## How it works

- The plugin's dashboard backend runs a scheduler in Hermes (one runner at a time across Hermes' processes, chosen
  through a lease in its store). Runs live in `<Hermes home>/workflows/workflows-v2.sqlite`, shared by all profiles.
- Steps are created through the API server (`/p/<profile>/api/sessions`) and their turns streamed through
  `/chat`. A step may run for 3 hours; then it is stopped, restarted once in a fresh session that carries on from
  the files already written, and a second stop waits for you.
- Nothing in the plugin installs software, restarts Hermes or commits code on its own. Agents in the steps do what
  your task and their tools allow, in the workspace you give.
- It uses a few Hermes internals that have no public plugin API yet (which model answered a session, delivering a
  note into a local chat, the size limit for hook notes). Each is optional: if a future Hermes changes one, the
  affected feature waits or skips instead of breaking runs.

## Development

```
python -m pytest -q -p no:cacheprovider tests
```

The tests use a fake Hermes API; no models are called. `tests/legacy_setup.py` installs a richer setup (a local
model server with a model-switching gate, Codex and Claude Code steps, pictures and video) so the scheduler and
media paths stay covered.

## Updates

`hermes plugins update workflows` moves to the latest published version. To stay on a version you have checked,
install an exact commit instead: `hermes plugins install sneakyhipp0/hermes-workflows --ref <40-character commit sha>` (every
release is tagged; the tags page lists each one's commit).

## License

MIT. See [LICENSE](LICENSE).
