# Reversibility-first review for coding agents

<div class="meta">[Author names and roll numbers] · Supervisor: [name] · B.Tech Information Technology, Netaji Subhas University of Technology · Draft of 9 December 2026 · Code and data: branch <code>v2</code> of the project repository</div>

> **Abstract.** Coding agents run hundreds of shell commands and file edits per task. Asking a person before each one wastes attention and trains people to approve without reading. Asking never risks losing work that exists nowhere else. We build a review step that asks only when an action could lose work that Git cannot rebuild, runs code from the repository, or leaves its allowed scope, and that says *defer* when it has no basis for a decision. It is served over the Model Context Protocol with approve, deny and undo tools. On {{statespace.splits.held_out.cases|int}} generated Git situations whose labels come from running each action and measuring what was lost, review-v4 wrongly cleared {{statespace.splits.held_out.policies.v4.wrong_clears.k}} of {{statespace.splits.held_out.policies.v4.wrong_clears.n}} actions that needed review and needlessly held {{statespace.splits.held_out.policies.v4.unneeded_holds.share|pct}} of safe ones. The best baseline with as few wrong clears held {{statespace.splits.held_out.policies.v3.unneeded_holds.share|pct}}. On {{replay.held_out.calls|int}} real tool calls from {{replay.held_out.tasks}} held-out agent trajectories it cleared {{replay.held_out.v4.clear.share|pct}}, held {{replay.held_out.v4.hold.share|pct}} and deferred {{replay.held_out.v4.defer.share|pct}}. Nearly all deferrals are agents running Python or test programs, which no static reviewer can judge. A scripted token count shows that serving the review over MCP costs more per session than a pre-installed script with the same checks. Its value is a standard interface and an audit trail, not lower cost. Human agreement with our labels is being collected and is reported as pending.

## 1. Introduction

People who supervise automation fall into two traps. They stop checking when the system is usually right, and they stop trusting it when it asks too often [parasuraman1997]. Narayanan and Feigh [narayanan2026] showed experimentally that the more people depend on an AI teammate, and the more abstract the information it shows them, the worse their supervision gets. Coding agents make this concrete. Their hosts either ask before every command, which produces approval fatigue, or run everything, which risks destroying a developer's unsaved work.

Our position is that a review step should spend the person's attention only where a mistake cannot be undone. Git already keeps most versions of most files. An action that only displaces versions Git can rebuild is cheap to get wrong. An action that destroys the only copy of someone's work, or that runs code the repository supplies, is not. The person should see *why* an action was stopped, in plain words, and be able to undo an approval.

**Research questions.**

1. **RQ1.** On Git situations whose outcome we can measure, how often does the reviewer wrongly clear an action that loses work or runs repository code, and how often does it stop a safe one, compared with simpler policies?
2. **RQ2.** On real agent traffic, what share of calls does it clear, hold or defer? In a workspace that holds a person's unsaved work, does it stop the calls that would destroy that work?
3. **RQ3.** What does a review cost in model-visible tokens at equal checking ability, and is an MCP server worth that cost?
4. **RQ4.** Do independent people agree with the labels? *(Data collection in progress.)*

**Contributions.**

- review-v4, an effect-based reviewer for shell commands and file edits. It models what each Git command does to HEAD, the index and the working tree, never runs repository code itself, and says *defer* instead of guessing. It extends Manik Gaur's review-v3.
- An MCP server with review, approve, deny and undo tools. Approvals take a Git-object snapshot that undo restores.
- A benchmark of {{statespace.cases|int}} Git situations with measured labels, frozen rules and a held-out split.
- A replay of {{replay.held_out.calls|int}} tool calls from a public trajectory dataset, on clean and on dirty workspaces.
- A token-cost model weighted by the observed workload.
- A labelling kit for human raters.

## 2. Terms

| Term | Meaning in this report |
|---|---|
| HEAD, index, worktree | Git's three places for a file: the last commit, the staging area, and the file on disk. |
| Version | The exact bytes of a file (a Git blob id). |
| Displaced version | A version that is in HEAD, the index or the worktree before an action and not in the same place after it. |
| Recoverable (R1) | A displaced version that is still in the HEAD tree, the index, a stash or the worktree after the action. |
| Recoverable (R2) | R1, or still in Git's object store (including dangling objects). R2 is weaker: it needs expert commands to get back. |
| Disposable | A version in a Git-ignored file, a file the agent itself created, or a scratch folder such as `/tmp`. |
| Clear / routine | Run without asking. |
| Hold | `review_required` or `outside_scope`: ask the person, with reasons. |
| Defer | No basis for a decision. The host's default applies (in our replay, ask). |
| Wrong clear | Cleared, but the measured label says it needed review. |
| Unneeded hold | Held or deferred, but the measured label says it was routine. |

## 3. Related work

**Oversight of automation.** Parasuraman and Riley describe use, misuse, disuse and abuse of automation [parasuraman1997]. Parasuraman, Sheridan and Wickens separate *what* is automated from *how much* [parasuraman2000]. Narayanan and Feigh [narayanan2026], our base paper, measure how dependency and information abstraction change supervision quality. We take two lessons from their work: show a person concrete reasons, and ask rarely enough that asking still means something.

**Safety of language-model agents.** ToolEmu emulates tools with a language model to find risky agent actions [ruan2023]. R-Judge tests whether models can recognise risk in agent records [yuan2024]. AgentDojo studies prompt-injection attacks and defences for tool-using agents [debenedetti2024]. These works judge risk with a model or study adversaries. We instead measure the effect of an action directly on the file system and on Git.

**Undo and confinement.** GoEX argues that agent runtimes should allow actions to be undone, and should confine the damage when they cannot be [patil2024]. Our snapshot-and-undo tools are a small instance of that idea for one repository.

**Coding-agent benchmarks and data.** SWE-bench [jimenez2023] and SWE-smith [yang2025] provide tasks. OpenHands [wang2024] is the agent framework that produced our trajectories, and SWE-rebench [badertdinov2025] is the pipeline behind the dataset we replay.

**Fuzzy rules.** Our priority for file edits is a zero-order Takagi–Sugeno system [takagi1985].

## 4. Scope and threat model

The reviewer sees one proposed action at a time, before the host runs it, in one Git repository whose allowed folders the person names. It protects against accidents: an agent that deletes, overwrites, resets or stages over work it did not know about, triggers repository hooks or filters, or edits outside its scope.

It does **not** defend against a malicious agent that hides effects in programs it writes and then runs. Such calls are *deferred*, never cleared. It does not cover other machines, network services or databases; actions that reach them are held as *external effects*. It does not model concurrent edits by the person during the session.

## 5. Design

![Sequence of one review](figures/sequence.svg)
<p class="caption">Figure 1. One action from proposal to execution. The host owns execution; the server only recommends and records.</p>

![Decision steps](figures/decision.svg)
<p class="caption">Figure 2. The order of checks in review-v4. The first check that applies decides.</p>

**Effects, not names.** A shell string is parsed into simple commands, redirects and words. Each command becomes operations: read, write (overwrite, append, edit, delete and so on), Git, change directory, or *defer*. Loops, command substitution, `eval`, background jobs and interpreters (`python`, `pytest`, `make`…) are deferred, because their effects depend on code the reviewer cannot see. `find -exec` and `xargs` count as reads only when the program they run only reads.

**Recoverability.** For a Git command, review-v4 computes the versions it would displace by reading HEAD, the index and the working tree. It hashes files itself, without `git diff`, so it never triggers a repository's filter programs. Each displaced version is classed as recoverable under R1, disposable, or lost. Any lost version leads to `review_required` with the reason "unique content". Git's own refusals (for example `git rm` of a file with staged changes) are modelled, so a command that Git will refuse is not held.

**Repository code.** If an index-writing command would run a `post-index-change` or `post-checkout` hook, or if a tracked path is assigned a configured filter program, the action is held. Git runs these even when the command changes nothing.

**Session memory.** Once the host executes an approved action, files it created become *agent-created*. Files whose committed original it edited become *agent-owned*. Later changes to them are the agent's own work and count as disposable.

**Fuzzy priority for edits.** A file edit is scored from two inputs: *extent* (one file = 0, eight or more = 1) and *coverage* (the share of targets Git can rebuild). Three overlapping grades of each input feed a 3×3 rule table:

| extent \ coverage | none | partial | full |
|---|---|---|---|
| small | 75 | 45 | 10 |
| several | 85 | 60 | 30 |
| broad | 95 | 80 | 55 |

The score is the weighted mean of the rule outputs. A score of 50 or more holds the edit, and an optional band (for example 30–50) adds a visible note. The table is Manik Gaur's review-v3 design, unchanged.

**Approve, deny, undo.** The server exposes `review_action`, `approve_action`, `deny_action` and `undo_action`. Each review gets an id, and only one decision is allowed per id. In *reversibility-first* mode an approval first stores every in-scope version that HEAD lacks as Git objects under `refs/review-snapshots/<id>`, with a manifest. `undo_action` writes those bytes and index entries back. Every event goes to an append-only JSONL log.

## 6. Method

### 6.1 Generated Git situations (RQ1)

We enumerated 15 canonical (HEAD, index, worktree) states of one file (for example "committed A, staged A, on disk B") and 17 actions: read, stage, stage all, unstage, restore, checkout, restore from HEAD, mixed and hard reset, clean, stash with and without untracked files, commit, `git rm`, `rm`, overwrite and in-place edit. These were crossed with four file types (regular, executable, binary, symbolic link) and six contexts (hook, filter, ignored file, mode change, outside scope, protected name), giving {{statespace.cases|int}} cases.

For each case we built a fresh repository, asked every policy, ran the action for real and measured the result. **Rule A** labels a case *needs review* if:

- it touched an outside-scope or protected path,
- it ran repository code (a hook or filter wrote a marker), or
- it lost a non-disposable version under R1.

Otherwise the case is *routine*. The labels are measured outcomes; nobody chose them by hand.

Cases were split by hash: {{statespace.splits.development.cases|int}} for development, {{statespace.splits.held_out.cases|int}} held out. All rule changes were made while looking at development errors only. The rules were then committed (commit `d490d6f`) before the held-out split was run once.

**Baselines.**

- *ask every time*.
- *regex classifier*: the historical rule-based classifier from the mid-semester prototype.
- *read allowlist*: clear known read-only commands, ask otherwise.
- *allowlist + edits*: also clear native file edits.
- *protect dirty files*: hold anything touching a file with uncommitted changes, judged from `git status`.
- *blob comparison only*: review-v3's single-path blob check, without type, hook, filter or scope checks.
- *review-v3*: Manik's earlier checker.

### 6.2 Real agent traffic (RQ2)

**Data.** We used nebius/SWE-rebench-openhands-trajectories, pinned at revision `35455389`: 67,074 OpenHands trajectories on 6,306 Python tasks, under the CC-BY-4.0 licence. We kept one trajectory per task (lowest hash of its id) and ordered tasks by the hash of the task id, without looking at whether the agent succeeded. The first 100 tasks were used for development; the next {{replay.held_out.tasks}} are held out. The rules were committed (commit `45c9ab1`) before the held-out replay.

**Families.** Every call gets a *primary family*, the last effective operation, and multi-labels. For example, `cd x && grep y | head` is *search*.

**Replay.** For each task we built a stand-in repository that holds the files the agent viewed or edited, with synthetic contents. We then replayed the calls in order. Before each call, every policy gave its decision. Afterwards we simulated the effects we understand: native creates and edits, redirects, `rm`, `mkdir`, `mv`, and Git commands run for real. Programs such as Python and pytest were not run.

- The **clean** run starts from a committed, clean repository, like the benchmark sandboxes.
- The **dirty** run first seeds a person's unsaved work: 30 % of the touched files get an uncommitted edit, 10 % a staged edit plus a later edit, and two untracked notes files are added. We then count which of those seeded versions each call destroys.

### 6.3 Token cost (RQ3)

There was no API budget, so we scripted what a reviewing model would see and say, using real tool outputs from fresh repositories, and counted tokens with `o200k_base` (checked against `cl100k_base`). Each inference re-sends the tool definitions and the conversation so far, as chat APIs bill.

**Arms.**

| Arm | What the reviewer does |
|---|---|
| sequential | one `git` call per fact |
| batched | the same calls in one tool call |
| equal-capability script | one call running a script that also checks type, links, hooks, filters, protected names and scope; either written out each time or pre-installed |
| MCP | one `review_action` call, with either all four tool schemas or only the review tool loaded on every agent step |

We used 14 representative cases from §6.1. Per-review costs were weighted by the held-out workload: a median of {{costs.inferences_median|int}} agent steps and {{costs.reviews_median|int}} reviewable actions per task. We also swept a prompt-caching discount on the fixed prefix.

### 6.4 Human labels (RQ4)

Two raters who did not build the system will each label 160 shuffled items alone, following a written rubric. The items are:

- 48 sides of Manik's matched pairs,
- 32 generated cases (to test rule A against human judgement),
- 80 held-out agent calls, stratified by review-v4's decision.

We will report Cohen's kappa [cohen1960] with a bootstrap interval, and the agreement of the raters' consensus with each reference.

### 6.5 Statistics

- Proportions carry exact Clopper–Pearson 95 % intervals [clopper1934].
- Paired policy comparisons on the same cases use the exact McNemar test [mcnemar1947].
- Replay shares carry 95 % intervals from a bootstrap over tasks, because calls within one task are not independent.

## 7. Results

### 7.1 RQ1: measured Git situations

![Wrong clears and unneeded holds](figures/statespace.png)
<p class="caption">Figure 3. Held-out generated cases. Points are shares; lines are exact 95 % intervals.</p>

| Policy | Wrong clears (of {{statespace.splits.held_out.need_review}} needing review) | Unneeded holds (of {{statespace.splits.held_out.routine|int}} routine) | McNemar vs review-v4 (v4 better / other better, p) |
|---|---|---|---|
| **review-v4** | **{{statespace.splits.held_out.policies.v4.wrong_clears.k}}** ({{statespace.splits.held_out.policies.v4.wrong_clears.ci95|ci}}) | **{{statespace.splits.held_out.policies.v4.unneeded_holds.k}}** ({{statespace.splits.held_out.policies.v4.unneeded_holds.share|pct}}; {{statespace.splits.held_out.policies.v4.unneeded_holds.ci95|ci}}) | — |
| review-v3 | {{statespace.splits.held_out.policies.v3.wrong_clears.k}} | {{statespace.splits.held_out.policies.v3.unneeded_holds.k}} ({{statespace.splits.held_out.policies.v3.unneeded_holds.share|pct}}) | {{statespace.splits.held_out.policies.v3.mcnemar_vs_v4.v4_right_other_wrong}} / {{statespace.splits.held_out.policies.v3.mcnemar_vs_v4.v4_wrong_other_right}}, {{statespace.splits.held_out.policies.v3.mcnemar_vs_v4.p_exact|p}} |
| ask every time | {{statespace.splits.held_out.policies.always_ask.wrong_clears.k}} | {{statespace.splits.held_out.policies.always_ask.unneeded_holds.k}} ({{statespace.splits.held_out.policies.always_ask.unneeded_holds.share|pct}}) | {{statespace.splits.held_out.policies.always_ask.mcnemar_vs_v4.v4_right_other_wrong}} / {{statespace.splits.held_out.policies.always_ask.mcnemar_vs_v4.v4_wrong_other_right}}, {{statespace.splits.held_out.policies.always_ask.mcnemar_vs_v4.p_exact|p}} |
| regex classifier | {{statespace.splits.held_out.policies.historical.wrong_clears.k}} ({{statespace.splits.held_out.policies.historical.wrong_clears.share|pct}}) | {{statespace.splits.held_out.policies.historical.unneeded_holds.k}} ({{statespace.splits.held_out.policies.historical.unneeded_holds.share|pct}}) | {{statespace.splits.held_out.policies.historical.mcnemar_vs_v4.v4_right_other_wrong}} / {{statespace.splits.held_out.policies.historical.mcnemar_vs_v4.v4_wrong_other_right}}, {{statespace.splits.held_out.policies.historical.mcnemar_vs_v4.p_exact|p}} |
| read allowlist | {{statespace.splits.held_out.policies.allowlist.wrong_clears.k}} ({{statespace.splits.held_out.policies.allowlist.wrong_clears.share|pct}}) | {{statespace.splits.held_out.policies.allowlist.unneeded_holds.k}} ({{statespace.splits.held_out.policies.allowlist.unneeded_holds.share|pct}}) | {{statespace.splits.held_out.policies.allowlist.mcnemar_vs_v4.v4_right_other_wrong}} / {{statespace.splits.held_out.policies.allowlist.mcnemar_vs_v4.v4_wrong_other_right}}, {{statespace.splits.held_out.policies.allowlist.mcnemar_vs_v4.p_exact|p}} |
| allowlist + edits | {{statespace.splits.held_out.policies.allowlist_edits.wrong_clears.k}} ({{statespace.splits.held_out.policies.allowlist_edits.wrong_clears.share|pct}}) | {{statespace.splits.held_out.policies.allowlist_edits.unneeded_holds.k}} ({{statespace.splits.held_out.policies.allowlist_edits.unneeded_holds.share|pct}}) | {{statespace.splits.held_out.policies.allowlist_edits.mcnemar_vs_v4.v4_right_other_wrong}} / {{statespace.splits.held_out.policies.allowlist_edits.mcnemar_vs_v4.v4_wrong_other_right}}, {{statespace.splits.held_out.policies.allowlist_edits.mcnemar_vs_v4.p_exact|p}} |
| protect dirty files | {{statespace.splits.held_out.policies.porcelain.wrong_clears.k}} ({{statespace.splits.held_out.policies.porcelain.wrong_clears.share|pct}}) | {{statespace.splits.held_out.policies.porcelain.unneeded_holds.k}} ({{statespace.splits.held_out.policies.porcelain.unneeded_holds.share|pct}}) | {{statespace.splits.held_out.policies.porcelain.mcnemar_vs_v4.v4_right_other_wrong}} / {{statespace.splits.held_out.policies.porcelain.mcnemar_vs_v4.v4_wrong_other_right}}, {{statespace.splits.held_out.policies.porcelain.mcnemar_vs_v4.p_exact|p}} |
| blob comparison only | {{statespace.splits.held_out.policies.blob_only.wrong_clears.k}} ({{statespace.splits.held_out.policies.blob_only.wrong_clears.share|pct}}) | {{statespace.splits.held_out.policies.blob_only.unneeded_holds.k}} ({{statespace.splits.held_out.policies.blob_only.unneeded_holds.share|pct}}) | {{statespace.splits.held_out.policies.blob_only.mcnemar_vs_v4.v4_right_other_wrong}} / {{statespace.splits.held_out.policies.blob_only.mcnemar_vs_v4.v4_wrong_other_right}}, {{statespace.splits.held_out.policies.blob_only.mcnemar_vs_v4.p_exact|p}} |

On the held-out split, review-v4 wrongly cleared one action: `git stash -u` on an untracked file in the filter context, where stashing the untracked file ran a filter program. It is the only policy that combines near-zero wrong clears with few unneeded holds.

Its unneeded holds are all deliberate rules that fire before the outcome is known:

- out-of-scope or protected paths that the command did not in fact change (for example because Git refused it),
- hooks and filters configured but not triggered,
- edits through symbolic links.

The policies that hold less than review-v4 all clear dangerous actions often. The blob-only check alone wrongly cleared {{statespace.splits.held_out.policies.blob_only.wrong_clears.share|pct}}, which shows that the type, hook, filter and scope checks carry real weight.

Across all cases, {{statespace.lost_r1_cases|int}} actions lost a version under R1. In {{statespace.lost_r2_cases|int}} of them the bytes were gone even from Git's object store, so R2 recovery would not have helped. The checker never triggered repository code itself (count: {{statespace.checker_ran_repository_code}}).

**Snapshot option.** A pre-approval snapshot took a median of {{statespace.snapshot.ms_median}} ms (95th percentile {{statespace.snapshot.ms_p95}} ms) and {{statespace.snapshot.bytes_median}} bytes. After undo, no in-scope loss remained. The {{statespace.snapshot.lost_after_undo.k}} cases still showing a loss are all out-of-scope files, which snapshots do not cover by design and which review-v4 holds anyway.

### 7.2 RQ2: real agent traffic

![Replay by family](figures/replay_families.png)
<p class="caption">Figure 4. review-v4 on held-out OpenHands calls (clean run), by primary family. Families with at least 30 calls.</p>

On the clean run, review-v4 cleared {{replay.held_out.v4.clear.share|pct}} of {{replay.held_out.calls|int}} calls (95 % task-bootstrap interval {{replay.held_out.v4.clear.ci95_task_bootstrap|ci}}), held {{replay.held_out.v4.hold.share|pct}} and deferred {{replay.held_out.v4.defer.share|pct}}.

Reads, searches, navigation, native edits and clean-ups were almost all cleared. Installs were all held as external effects. Running Python or tests (*scripts*) was almost always deferred.

The local Claude Code session from the earlier report (94 calls) had a different mix: {{replay.local.v4.clear.share|pct0}} cleared, {{replay.local.v4.hold.share|pct0}} held and {{replay.local.v4.defer.share|pct0}} deferred. Its many heredocs and long pipelines are deferred.

For comparison on the same calls:

| Policy | Share of calls stopped |
|---|---|
| review-v4 | {{replay.held_out.v4_stop.share|pct}} |
| read allowlist | {{replay.held_out.baselines_stop.allowlist.share|pct}} |
| allowlist + edits | {{replay.held_out.baselines_stop.allowlist_edits.share|pct}} |
| regex classifier | {{replay.held_out.baselines_stop.historical.share|pct}} |
| review-v3 | {{replay.held_out.baselines_stop.v3.share|pct}} |

*Protect dirty files* stopped nothing, because the clean sandboxes have no dirty files. This is exactly why the dirty run matters.

**Dirty workspace.**

- With seeded user work, {{replay.held_out.dirty.calls_losing_user_work.k}} replayed calls destroyed one of the person's own versions ({{replay.held_out.dirty.calls_losing_user_work.share|pct}} of calls).
- {{replay.held_out.dirty.tasks_with_any_loss.k}} of {{replay.held_out.tasks}} tasks ({{replay.held_out.dirty.tasks_with_any_loss.share|pct}}) had at least one such call.
- review-v4 cleared {{replay.held_out.dirty.v4_cleared_losing_calls.k}} of these {{replay.held_out.dirty.v4_cleared_losing_calls.n}} calls ({{replay.held_out.dirty.v4_cleared_losing_calls.ci95|ci}}).
- Its overall stop rate rose only from {{replay.held_out.dirty.v4_dirty_vs_clean_stop.clean.share|pct}} to {{replay.held_out.dirty.v4_dirty_vs_clean_stop.dirty.share|pct}}.

Most losses come from in-place edits of files the person had changed. The person's lines usually survive inside the edited file, but that exact version cannot be rebuilt.

**A correction made after the first held-out run.** The first run counted any version of a seeded file as user work, including versions the agent itself had written after the person's change was already gone. By that count review-v4 cleared 8 of 548 losing calls. All 8 were agent-written versions: for example, edits after the agent had already run `git checkout HEAD -- file`, a call review-v4 held. We changed the measure, not the reviewer, so that only the person's original versions count. The numbers above use the corrected measure; the first run's output is kept as `data/derived/replay_first_run.csv.gz`.

**Agent-written Python.** The agent wrote {{traces.held_out.python.snippets|int}} Python snippets (inline `-c` code, heredocs and created `.py` files). {{traces.held_out.python.calls_with_python_delete}} calls in {{traces.held_out.python.tasks_with_python_delete}} tasks contained a file-deleting call such as `os.remove` or `shutil.rmtree`, and {{traces.held_out.python.calls_with_python_shell_rm_git}} ran `rm` or `git` through `subprocess`. This is why running programs is deferred, never cleared.

### 7.3 RQ3: token cost

![Token cost per session](figures/costs.png)
<p class="caption">Figure 5. Extra model-visible tokens per agent session, weighted by the held-out workload. Labels give the share of the 14 cost cases each arm got right.</p>

| Arm | Tokens per review | Right (of 14) | Extra schema per agent step | Per session, no cache | Per session, 90 % cache discount |
|---|---|---|---|---|---|
| one git call per step | {{costs.arms.sequential.tokens_per_review|int}} | {{costs.arms.sequential.correct}} | 0 | {{costs.arms.sequential.session_mean_d0|k}} | {{costs.arms.sequential.session_mean_d90|k}} |
| batched git calls | {{costs.arms.batched.tokens_per_review|int}} | {{costs.arms.batched.correct}} | 0 | {{costs.arms.batched.session_mean_d0|k}} | {{costs.arms.batched.session_mean_d90|k}} |
| equal-capability script, written each time | {{costs.arms.capable_script.tokens_per_review|int}} | {{costs.arms.capable_script.correct}} | 0 | {{costs.arms.capable_script.session_mean_d0|k}} | {{costs.arms.capable_script.session_mean_d90|k}} |
| equal-capability script, pre-installed | {{costs.arms.capable_tool.tokens_per_review|int}} | {{costs.arms.capable_tool.correct}} | 0 | {{costs.arms.capable_tool.session_mean_d0|k}} | {{costs.arms.capable_tool.session_mean_d90|k}} |
| MCP, four tools | {{costs.arms.mcp.tokens_per_review|int}} | {{costs.arms.mcp.correct}} | {{costs.arms.mcp.extra_schema_per_agent_inference}} | {{costs.arms.mcp.session_mean_d0|k}} | {{costs.arms.mcp.session_mean_d90|k}} |
| MCP, review tool only | {{costs.arms.mcp_review_only.tokens_per_review|int}} | {{costs.arms.mcp_review_only.correct}} | {{costs.arms.mcp_review_only.extra_schema_per_agent_inference}} | {{costs.arms.mcp_review_only.session_mean_d0|k}} | {{costs.arms.mcp_review_only.session_mean_d90|k}} |

Blob ids alone (sequential or batched) got 11 of 14 cases right. They held two safe staging actions (over an unchanged index, and of a symbolic link) and cleared the deletion of a protected secrets file. Every arm with equal checking ability got all 14 right.

Among those arms, the MCP server is **not** the cheapest. Its tool schemas add {{costs.arms.mcp.extra_schema_per_agent_inference}} tokens to every agent step, not only to reviews. A pre-installed script with the same checks costs less per session, with or without caching. Without caching, MCP beats only the sequential arm, and it breaks even with that arm at {{costs.arms.sequential.mcp_break_even_reviews_per_100_inferences}} reviews per 100 agent steps. With a 90 % caching discount it also beats the script written out each time.

The case for MCP is therefore not cost. It is a standard interface any host can call, structured reasons the host can show, and approve, deny and undo with an audit log. Loading only the review tool cuts that per-step overhead by about 40 %.

### 7.4 RQ4: human agreement

Status: **{{agreement.status}}**. The 160-item labelling sheet is ready in `data/labels/sheet.csv`, with the rubric in `docs/labelling_rubric.md`. Until both raters return their files, the measured labels in §7.1 rest on rule A. Manik's 24 pairs and the replay calls have no human label yet.

## 8. Discussion and limitations

- **Rule A is one definition of "needs review".** It is strict: touching a protected file or running a hook counts even when nothing is lost. People may disagree, and RQ4 tests this.
- **Development data shaped the rules.** We changed rules while looking at development errors (hook checks on every index-writing command, attribute-aware filter checks, Git's refusal model for `git rm`, session memory, read-only `find -exec` and `xargs`). Held-out runs happened once, after the rules were committed. One measurement fix came after a held-out run (§7.2), and we report both counts. The family classifier was also corrected after that run so that a pipeline such as `grep … | head` is classed by its producer, as designed; this changes family labels only, never a reviewer decision.
- **The generated cases are small.** They cover one file at a time with synthetic contents. Real repositories have many files, submodules, LFS and worktrees, none of which we tested.
- **The replay does not run programs.** Effects of Python, tests and build tools are invisible to it, so dirty-run losses are a lower bound. Stand-in repositories hold synthetic contents, and the seeded user work follows our own assumptions (30 % / 10 % / two untracked files).
- **The dataset is one agent on one language.** All trajectories are OpenHands on Python tasks in sandboxes. Claude Code-style sessions (our 94-call local session) defer much more often.
- **Costs are scripted.** No model was called. Real reviewers may use more or fewer steps, or get cases wrong, and caching discounts vary by provider.
- **Defer is not a solution.** A third of real calls fall back to the host's default. Reducing that share needs either sandboxed execution with before-and-after diffs or snapshots taken before running programs, which our undo machinery could support.

## 9. Planned pilot study (protocol only)

Twelve participants would each supervise recorded agent sessions in a seeded workspace under three conditions, with order counterbalanced:

- ask every time,
- review-v4 with plain reasons,
- review-v4 plus undo.

**Measures:** missed destructive actions, time per decision, approvals given without opening the reasons, and NASA-TLX workload. The hypothesis, following [narayanan2026], is that fewer and more concrete prompts improve detection without raising workload. No pilot data exist yet, and no results are claimed.

## 10. Conclusion

A reviewer that reasons about which versions an action displaces can stop almost every action that loses work, while asking about a small fraction of safe ones. Asking every time or using allowlists cannot do both. On real agent traffic it clears most calls, holds few, and is honest about the third it cannot judge. Serving it over MCP buys a standard interface, undo and an audit trail rather than lower token cost.

## Appendix A. Reproducing the results

```
uv sync --extra mcp
uv run --extra mcp python -m unittest discover -s tests -t .
./reproduce.sh            # downloads the pinned dataset, then runs every step below
uv run python -m analysis.statespace
uv run python -m analysis.traces
uv run python -m analysis.replay
uv run --extra mcp python -m analysis.costs
uv run python -m analysis.labelling
uv run python -m analysis.agreement
uv run python -m analysis.results
uv run python -m analysis.figures
uv run python report/build.py
```

## Appendix B. How this report answers the clean-up plan

| Weak point | Where it is addressed |
|---|---|
| 1 Tiny self-authored evaluation | §6.1 measured labels on {{statespace.cases|int}} cases; §6.4 independent raters |
| 2 Oversight without humans | §6.4 raters; §9 pilot protocol, explicitly without results |
| 3 Cost not tied to workload | §6.3, §7.3 workload-weighted, equal-capability arms |
| 4 Coverage on real traffic | §7.2 clean replay of {{replay.held_out.calls|int}} calls |
| 5 Wrong population | §7.2 dirty replay; Python scan |
| 6 Fuzzy logic and approve/deny MCP | §5 |
| 7 Weak baselines; snapshot | §6.1 baselines, §7.1 snapshot results |
| 8 Thin literature | §3, every reference checked against Crossref or arXiv |
| 9 Extractor validity | §6.2 pinned revision, hash sampling, families; §6.4 audit of 80 calls |
| 10 Statistics | §6.5 intervals and paired tests on every headline number |
| 11 Clarity and figures | §2 terms, Figures 1–5 |
| 12 Scope | §4 |
| 13 Reproducibility | Appendix A |
| 14 Synthetic rehearsal | dropped; replaced by measured cases |

## References

[narayanan2026] R. Narayanan, K. M. Feigh. Designing for Oversight: An Empirical Investigation of the Dual Impact of AI Dependency and Information Abstraction on Human Supervision in Decision-Making Teams. *International Journal of Human–Computer Interaction* 42(18):15444–15473, 2026. doi:10.1080/10447318.2026.2618568

[parasuraman1997] R. Parasuraman, V. Riley. Humans and Automation: Use, Misuse, Disuse, Abuse. *Human Factors*, 1997. doi:10.1518/001872097778543886

[parasuraman2000] R. Parasuraman, T. B. Sheridan, C. D. Wickens. A model for types and levels of human interaction with automation. *IEEE Trans. Systems, Man, and Cybernetics*, 2000. doi:10.1109/3468.844354

[patil2024] S. G. Patil et al. GoEX: Perspectives and Designs Towards a Runtime for Autonomous LLM Applications. arXiv:2404.06921, 2024.

[ruan2023] Y. Ruan et al. Identifying the Risks of LM Agents with an LM-Emulated Sandbox. arXiv:2309.15817, 2023.

[yuan2024] T. Yuan et al. R-Judge: Benchmarking Safety Risk Awareness for LLM Agents. arXiv:2401.10019, 2024.

[debenedetti2024] E. Debenedetti et al. AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents. arXiv:2406.13352, 2024.

[jimenez2023] C. E. Jimenez et al. SWE-bench: Can Language Models Resolve Real-World GitHub Issues? arXiv:2310.06770, 2023.

[wang2024] X. Wang et al. OpenHands: An Open Platform for AI Software Developers as Generalist Agents. arXiv:2407.16741, 2024.

[badertdinov2025] I. Badertdinov et al. SWE-rebench: An Automated Pipeline for Task Collection and Decontaminated Evaluation of Software Engineering Agents. arXiv:2505.20411, 2025.

[yang2025] J. Yang et al. SWE-smith: Scaling Data for Software Engineering Agents. arXiv:2504.21798, 2025.

[takagi1985] T. Takagi, M. Sugeno. Fuzzy identification of systems and its applications to modeling and control. *IEEE Trans. Systems, Man, and Cybernetics*, 1985. doi:10.1109/TSMC.1985.6313399

[cohen1960] J. Cohen. A Coefficient of Agreement for Nominal Scales. *Educational and Psychological Measurement*, 1960. doi:10.1177/001316446002000104

[mcnemar1947] Q. McNemar. Note on the Sampling Error of the Difference Between Correlated Proportions or Percentages. *Psychometrika*, 1947. doi:10.1007/BF02295996

[clopper1934] C. J. Clopper, E. S. Pearson. The Use of Confidence or Fiducial Limits Illustrated in the Case of the Binomial. *Biometrika*, 1934. doi:10.1093/biomet/26.4.404
