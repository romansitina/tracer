# Tracer

> I built Tracer out of frustration with AI-generated research.
>
> ChatGPT would give me a detailed, convincing analysis, but I had no way of knowing how thoroughly it had explored the problem. Which hypotheses did it consider? Which did it dismiss too early? Where did it dig deep, and where did it barely scratch the surface?
>
> **Was I getting good research, or just a well-written answer?**
>
> I wanted to see how the research unfolded, understand where it fell short, and experiment with different methodologies to see whether they actually improved the outcome.

**Tracer makes AI research observable.**

You get an **interactive HTML report with problems highlighted directly on the research map.** Click any step to see what the agent investigated, why, and what it found.

Independent reviewers flag gaps, premature conclusions and unexplored alternatives. Click a highlighted problem to understand why it matters and what to investigate next.

> [!NOTE]
> Tracer doesn’t prescribe a research method. Simply asking the agent to spell out its plan and explain the purpose of each step may make the research more systematic.

## [Why did Andrej Babiš stay in politics?](https://romansitina.github.io/tracer/babis.html)

Five agents tested six explanations against the public record from 2011 to 2025. A devil’s advocate found a [2012 interview](https://www.euro.cz/clanky/andrej-babis-miliardy-na-politiku-rozhazovat-nebudu-777007/) that challenged the idea that Babiš’s motives had changed.

[![Research map showing six hypotheses, fifteen checks and a devil’s advocate challenging the initial explanation. Click to explore the evidence.](examples/babis-map.png)](https://romansitina.github.io/tracer/babis.html)

[Explore the map](https://romansitina.github.io/tracer/babis.html) · [See the challenge](https://romansitina.github.io/tracer/babis.html#R1.Q1.RV1) · [Read the conclusion](https://romansitina.github.io/tracer/babis.html#R1.C1) · [Open the review](https://romansitina.github.io/tracer/babis.html#review) · [Inspect the data](examples/)

<a name="example-research-questions"></a>

## Example research questions (and where agents can go wrong)

- **Buying a bike** — Which electric mountain bike under €4,000 offers the best value for steep, rocky trails?<br>
  *Shallow research* — The agent compares spec sheets without checking how the bikes perform on real trails.
- **Planning a holiday** — Where can a family of four spend a week by the sea in September for €2,000, including flights from Prague?<br>
  *Stopping too early* — The agent stops searching as soon as one destination fits the budget.
- **Housing** — How much of the rise in Prague rents can be traced to short-term rentals?<br>
  *Confusing cause and effect* — The agent assumes short-term rentals raise rents without asking how rising rents might change landlords’ choices.
- **Politics** — Was support for Brexit higher in areas with more factory closures, even after accounting for age, income and education?<br>
  *Too few hypotheses* — The agent tests only the explanation suggested by the question.

## Install

Paste this into Codex or Claude Code.

> Add `romansitina/tracer` from GitHub as a plugin marketplace and install the `tracer` plugin.

Alternatively, [download the skill ZIP](https://github.com/romansitina/tracer/raw/refs/heads/main/packages/tracer.zip) for manual installation or upload to [ChatGPT](https://help.openai.com/en/articles/20001066-skills-in-chatgpt) or [Claude](https://support.claude.com/en/articles/12512180-use-skills-in-claude) where supported.

Recording requires Python 3.9+ on macOS or Linux and a writable workspace. Reviews require fresh subagents with a shared filesystem.

<details>
<summary>Terminal installation</summary>

**Codex**

```sh
codex plugin marketplace add romansitina/tracer
codex plugin add tracer@tracer
```

**Claude Code**

```sh
claude plugin marketplace add romansitina/tracer
claude plugin install tracer@tracer
```

</details>

## Use it

Start a new chat. In Codex, use the commands below. In Claude Code, select Tracer from the slash command menu.

| Command | Action |
| --- | --- |
| `$tracer start` | Record the question and initial plan, then follow the work across turns. |
| `$tracer stop` | Close the run and save a standalone HTML map. |
| `$tracer show` | Get a read-only link to the map or ask for an offline HTML file. |
| `$tracer review` | Review a closed run and save a new version of the assessment. |

Three reviewers separately assess research quality and efficiency, adherence to the plan, and whether each step fulfilled its purpose. Only the second sees the plan. Reviewers assess the record without verifying external facts.

Runs stay in `.tracer/` in your working directory. Add it to `.gitignore`. Anyone with the preview link and network access to the server can read the entire trace and all saved reviews.

[Skill](skills/tracer/SKILL.md) · [Review criteria](skills/tracer/references/reviewer.md) · [Development](CONTRIBUTING.md) · [MIT license](LICENSE)
