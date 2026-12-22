---
name: tracer
description: Record a research question, plan, hypotheses, evidence and results as a replayable map. Use on explicit Tracer requests, when continuing an active trace or when given a Tracer delegation. Supports $tracer start, $tracer stop, $tracer show and $tracer review. Reviews assess only the recorded work.
license: MIT
---

# Tracer

Record the parts of an investigation that someone else can inspect. Include observed results, sources, limitations and concise reasons for decisions. Exclude private reasoning, hidden prompts, transcripts, credentials, personal information and tool-by-tool logs. Reports include earlier versions of corrected entries. Use English unless asked for another language.

Run the bundled `scripts/tracer` from the **research working directory** on macOS or Linux with Python 3.9+. Throughout these instructions `tracer` stands for that executable. If it is outside `PATH` or lacks execute permission, use `python3 "/absolute/path/to/this/skill/scripts/tracer"`. Keep the working directory unchanged. Use only the CLI to write events.

## Choose a command

If you received a Tracer delegation, go straight to [Delegated branches](#delegated-branches).

- **`$tracer start [topic]`** starts or resumes recording in this chat until an explicit stop. Follow [Start with the question](#start-with-the-question). If there is no task yet, run only `tracer start` and confirm readiness. Complete the opening when the user gives the task.
- **`$tracer stop`** closes the current trace and returns the local map. Follow [Close the trace](#close-the-trace). Repeating this command returns the same report.
- **`$tracer show [path]`** displays the map. Follow [Open the map](#open-the-map).
- **`$tracer review [path]`** assesses a closed trace. Follow the [review workflow](references/review.md). Start a fresh reviewer for each available role. Only the methodology reviewer sees the plan. Report research quality and efficiency, plan adherence and fulfillment of each step's purpose separately. Never look up or verify facts during review.

For a one-off research request with `$tracer` and no command, start recording and close the trace when done if you started it. Keep an existing explicit recording open. Neither viewing, reviewing nor finding a `.tracer` folder enables recording.

Each working directory has one current trace selected by `.tracer/current`. Use `tracer --trace "/path/to/run" COMMAND` to target a different run, including after changing directories. If given an `events.jsonl` path, use its parent. If the requested trace is missing, explain how to start one. Do not silently create a trace or switch to another one.

## Start with the question

Before investigating or delegating, write one short plan based on the user's instructions. Choose a method appropriate to the task where the user left it open. Tracer imposes no particular method, number of hypotheses or division of work. Keep the question and its purpose in `R1`. Put the method and the reason for choosing it in `R1.M1` only.

```sh
tracer start "Fewer orders" \
  --task "Why did orders fall in February?" \
  --purpose "Decide whether to roll back the new checkout." \
  --methodology "Compare visits and order rates by device, then hold the device mix constant." \
  --methodology-purpose "A change in visitor mix can lower the overall rate even when both device rates are stable."
```

Save the returned absolute path. An open trace resumes in place. After a closed trace, `start` creates a new run. On resumption, inspect `tracer show --json` and keep the original plan. Never backfill a missing plan after work has started, revise it or rate it while recording.

## Record meaningful steps

Capture checks, conflicting evidence, abandoned branches and results that affect the answer. Combine routine operations into evidence. Give each node a readable title and use `--short-title` for a two-to-four-word map label on long hypotheses.

1. Before work, run `add` with `--parent`, `--title`, `--task` (what to do) and `--purpose` (why it matters to this decision). Keep the original task and purpose intact.
2. After work, use `update ID --result "..."` for what actually happened. This completes the step. If blocked or abandoned, specify `--status blocked` or `--status abandoned` and explain what remains unresolved. Use `--outcome` to label a verdict.
3. A `finding` or `limitation` discovered during another step may include all three fields at creation. Link it to the work that revealed it. Avoid inventing steps or a timeline.
4. Add repeatable `--evidence SOURCE NOTE` pairs with a URL, file and line numbers, or reproducible measurement and the observation it supports. Keep `--detail` for supplementary notes. Never overwrite historical entries to fill gaps.

Always use the **full ID returned by the CLI**. The parent gives a branch, a dotted ID and an agent's scope. Capture dependencies separately with `--rel TYPE INPUT_ID`, repeated for each direct input. To add a link later, use `tracer link ID TYPE INPUT_ID`. References must already exist. Reverse links are automatic.

| Node | What to record and how to link it |
| --- | --- |
| `question` | The distinction the answer will resolve, then the answer or remaining uncertainty. |
| `hypothesis` | A testable claim, why it is plausible and the evidence for the verdict. |
| `verification` | The check, what doubt it resolves and the observed result. Use `tests` for the hypothesis. |
| `finding` | What follows from the check and why it matters. Use `derives_from` for the check. |
| `synthesis` | What becomes clear across branches, including conflicts. Use `synthesizes` for each input. |
| `review` | A challenge during the investigation. Use `reviews` for the claim and `derives_from` for any independent check. |
| `conclusion` | The recommendation and its conditions. Use `derives_from` for the findings or synthesis. |
| `limitation` | What the evidence cannot establish. Use `limits` for the affected claim. |

Use `supports`, `contradicts` and `limits` for effects on claims. Record the source of a finding separately. Use `supersedes` to replace a conclusion with a new one. Other branch relations are `decomposes` and `proposes`. A shared parent or nearby timestamp alone does not establish a dependency. A direct external source can stand on its own.

```sh
h=$(tracer add hypothesis --parent R1 --title "Fewer visitors" \
  --task "Test whether the store received fewer visits." \
  --purpose "Lower traffic could explain the drop without a checkout problem.")
v=$(tracer add verification --parent "$h" --title "Count visits" --rel tests "$h" \
  --task "Sum visits across devices for each month." \
  --purpose "Compare the size of the two audiences.")
# Only after checking the data
tracer update "$v" --result "Both months had 10,000 visits." \
  --evidence "traffic.csv, rows 2–5" "8,000 + 2,000 and 5,000 + 5,000." --rel contradicts "$h"
tracer update "$h" --result "The number of visits stayed constant." --outcome refuted
```

Statuses are `pending`, `active` (default), `completed`, `abandoned` and `blocked`. Outcomes are `confirmed`, `partially_confirmed`, `refuted` and `inconclusive`. Inspect a node and its incoming links with `tracer show ID` or replay its state after N events with `tracer show ID --at N`.

## Delegated branches

For a real handoff, first run `tracer delegate --scope BRANCH_ID`. Repeat `--context ID` for additional inputs. The CLI includes `R1.M1` if present. Pass the entire returned JSON, assignment and path to this skill to the subagent. The CLI allocates an ID. Launch the agent separately.

A delegated agent sets `TRACER_DIR`, `TRACER_ID` and `TRACER_AGENT` from `trace_dir`, `trace_id` and `agent_id` on every command. Read `tracer show R1.M1` if supplied and inspect the assigned branch. Work inside `scope`, reference other branches as needed and follow the same rules for further handoffs. Return findings and full node IDs. Distinguish reading another agent's results from independent verification. Leave opening, closing and post-run reviews to the lead agent.

## Close the trace

Wait for delegated writes to finish. Inspect `tracer show --json`, check branch states and run `tracer validate`. Finish with `tracer stop --result "Answer to the original question"`. If stopped early, leave unfinished steps open and summarize only supported findings. Return the answer and a link to the resulting `report.html`.

## Open the map

Run `tracer show` or `tracer --trace "/path/to/run" show` and return the exact URL as a clickable link. This starts or reuses a read-only preview server on the private network. Anyone with the URL and network access to the server can read the entire history and reviews. The link still works after closing the trace. The server stops after 24 hours of inactivity. Append `#agent=A3` for a requested agent.

For local output, or if the network preview is unavailable, use `tracer show --offline` and link the HTML. Explain any preview error. For an explicitly requested local live preview, use `tracer show --live`. Use `show --json` or `show ID` for inspection without a server.

To provide display labels for an archived run, `tracer render` can read an optional `short-titles.json` beside the log, such as `{"R1.H1":"Fewer visits"}`. A node's own short title takes precedence.
