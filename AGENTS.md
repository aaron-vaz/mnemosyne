# AGENTS.md (mnemosyne)

For agents working IN this repo. The instructions every session loads are `global/AGENTS.md`, not this file.

## Project

Home of the AI agent setup: harness-neutral instructions (`global/`), a knowledge base (`kb/`), skills (`skills/`) and adapters for Claude Code, OpenCode and Codex (`adapters/`). The repo is cloned next to the dotfiles repo, `~/Code/shell/mnemosyne` by default, on every machine (never in `~/.agents`; [docs/runbooks.md#where-mnemosyne-lives-and-how-to-move-it](docs/runbooks.md#where-mnemosyne-lives-and-how-to-move-it)), and `install.sh` links the harness configs to it and keeps `~/.config/mnemosyne/home` pointing at it. Layout: [README.md](README.md). <!-- legacy ~/.agents -->

## Routing

| I want to... | Read / run |
|--------------|------------|
| Set up a new machine | [docs/runbooks.md#set-up-a-new-machine](docs/runbooks.md#set-up-a-new-machine) |
| Move mnemosyne to another path, or switch clones | [docs/runbooks.md#where-mnemosyne-lives-and-how-to-move-it](docs/runbooks.md#where-mnemosyne-lives-and-how-to-move-it) |
| Migrate a machine that has a clone at `~/.agents` (`install.sh --adopt`) | [docs/runbooks.md#move-an-existing-agents-install-to-the-new-location](docs/runbooks.md#move-an-existing-agents-install-to-the-new-location) | <!-- legacy ~/.agents -->
| Update a machine | [docs/runbooks.md#update-a-machine](docs/runbooks.md#update-a-machine) |
| Keep KB entries in sync across machines (session-start sync, `kb/mnemosyne sync`) | [docs/runbooks.md#keep-the-kb-in-sync-across-machines](docs/runbooks.md#keep-the-kb-in-sync-across-machines) |
| Move a machine from the dotfiles layout | [docs/runbooks.md#move-a-machine-from-the-dotfiles-layout](docs/runbooks.md#move-a-machine-from-the-dotfiles-layout) |
| Set up the private KB store | [docs/runbooks.md#set-up-the-private-kb-store](docs/runbooks.md#set-up-the-private-kb-store) |
| Add a skill | [docs/runbooks.md#add-a-skill](docs/runbooks.md#add-a-skill) |
| Add a KB entry | [docs/runbooks.md#add-a-kb-entry](docs/runbooks.md#add-a-kb-entry) |
| Read a KB entry in parts, resume ticket work, write a resume point | [docs/runbooks.md#read-and-resume-kb-entries](docs/runbooks.md#read-and-resume-kb-entries) |
| Audit, expire, prune or reindex the KB | [docs/runbooks.md#audit-and-prune-the-kb](docs/runbooks.md#audit-and-prune-the-kb) |
| Add a KB action route | [docs/runbooks.md#add-a-kb-action-route](docs/runbooks.md#add-a-kb-action-route) |
| Set up semantic search | [docs/runbooks.md#set-up-semantic-search](docs/runbooks.md#set-up-semantic-search) |
| Know where a KB entry goes, or how search works | [kb/AGENTS.md](kb/AGENTS.md) |
| Change global instructions | [docs/runbooks.md#edit-global-instructions](docs/runbooks.md#edit-global-instructions) |
| Add a workspace root to the repo index (`~/.claude/_index/`, per machine) | [docs/runbooks.md#add-a-workspace-root-to-the-repo-index](docs/runbooks.md#add-a-workspace-root-to-the-repo-index) |
| Add a private overlay (extra skills, rules, settings, excludes) | [docs/runbooks.md#add-a-private-overlay](docs/runbooks.md#add-a-private-overlay) |
| Add a Codex overlay delta | [docs/runbooks.md#add-a-codex-overlay-delta](docs/runbooks.md#add-a-codex-overlay-delta) |
| Install or update the Codex config | [docs/runbooks.md#install-or-update-the-codex-config](docs/runbooks.md#install-or-update-the-codex-config) |
| Check the Codex setup | [docs/runbooks.md#check-the-codex-setup](docs/runbooks.md#check-the-codex-setup) |
| Switch from an old generated Codex install, and back | [docs/runbooks.md#switch-from-an-old-generated-install](docs/runbooks.md#switch-from-an-old-generated-install) |
| Add an agent | [docs/runbooks.md#add-an-agent](docs/runbooks.md#add-an-agent) |
| Add or change a Claude Code hook | [docs/runbooks.md#add-or-change-a-claude-code-hook](docs/runbooks.md#add-or-change-a-claude-code-hook) |
| Change Claude Code config, agents or rules | [adapters/claude/AGENTS.md](adapters/claude/AGENTS.md) |
| Change a Claude Code mod (subagent rows, the health row and `/mnemosyne` pane) | [docs/runbooks.md#change-a-claude-code-mod](docs/runbooks.md#change-a-claude-code-mod) |
| Change OpenCode config | [adapters/opencode/README.md](adapters/opencode/README.md) |
| Change Codex config | [adapters/codex/README.md](adapters/codex/README.md) |
| Guard a public repo against leaks | [docs/runbooks.md#add-a-public-repo-to-the-leak-guard](docs/runbooks.md#add-a-public-repo-to-the-leak-guard) |
| Understand a leak check block | [docs/runbooks.md#read-a-leak-check-block](docs/runbooks.md#read-a-leak-check-block) |
| Add a built-in or a private leak pattern | [docs/runbooks.md#add-a-leak-pattern](docs/runbooks.md#add-a-leak-pattern) |
| Allow an e-mail address in the leak check | [docs/runbooks.md#allow-an-e-mail-address](docs/runbooks.md#allow-an-e-mail-address) |
| Allow a file that quotes the session-URL rule | [docs/runbooks.md#allow-rule-text-in-a-file](docs/runbooks.md#allow-rule-text-in-a-file) |
| Add a leak check harness adapter | [docs/runbooks.md#add-a-leak-check-harness-adapter](docs/runbooks.md#add-a-leak-check-harness-adapter) |
| Change the leak check itself | [kb/leakcheck/AGENTS.md](kb/leakcheck/AGENTS.md) |
| Add an eval case | [docs/runbooks.md#add-an-eval-case](docs/runbooks.md#add-an-eval-case) |
| Run the evals (they cost money) | [docs/runbooks.md#run-the-evals](docs/runbooks.md#run-the-evals) |
| Add an eval harness adapter | [docs/runbooks.md#add-an-eval-harness-adapter](docs/runbooks.md#add-an-eval-harness-adapter) |
| Change the eval runner or its sandbox | [kb/evals/AGENTS.md](kb/evals/AGENTS.md) |
| Search past sessions | [docs/runbooks.md#search-past-sessions](docs/runbooks.md#search-past-sessions) |
| Review a session and read KB entry proposals | [docs/runbooks.md#review-a-session-and-read-proposals](docs/runbooks.md#review-a-session-and-read-proposals) |
| Review KB upkeep proposals (curate, review list/show/accept, pane marks) | [docs/runbooks.md#review-kb-upkeep-proposals](docs/runbooks.md#review-kb-upkeep-proposals) |
| Run the reviewer unattended (poke it, read its log, clear the auth marker) | [docs/runbooks.md#run-the-reviewer-unattended](docs/runbooks.md#run-the-reviewer-unattended) |
| Schedule the reviewer (launchd agent or systemd user timer; check it, turn it off on one machine) | [docs/runbooks.md#schedule-the-reviewer](docs/runbooks.md#schedule-the-reviewer) |
| Rotate the reviewer token, adopt an existing one, set up expiry notifications | [docs/runbooks.md#rotate-the-reviewer-token](docs/runbooks.md#rotate-the-reviewer-token), [docs/runbooks.md#set-up-notifications](docs/runbooks.md#set-up-notifications) |
| Measure or tune the reviewer prompt (recall eval, costs money) | [docs/runbooks.md#measure-and-tune-the-reviewer](docs/runbooks.md#measure-and-tune-the-reviewer) |
| Measure or tune the judge prompt (judge eval, costs money) | [docs/runbooks.md#measure-and-tune-the-judge](docs/runbooks.md#measure-and-tune-the-judge) |
| Change kb-learn or add a transcript reader | [kb/learn/AGENTS.md](kb/learn/AGENTS.md) |
| Check Mnemosyne health (`kb/mnemosyne status`, `report`) | [docs/runbooks.md#check-mnemosyne-health](docs/runbooks.md#check-mnemosyne-health) |
| Set the review route used by self-review and the pre-commit reminder | [docs/runbooks.md#set-the-review-route](docs/runbooks.md#set-the-review-route) |
| Extend the code review rules for a machine or a repo | [docs/runbooks.md#extend-the-review-rules](docs/runbooks.md#extend-the-review-rules) |
| Review a local diff in sandboxed passes (pr-review: setup, run, add a pass or a lens) | [docs/runbooks.md#review-a-diff-with-pr-review](docs/runbooks.md#review-a-diff-with-pr-review) |
| Record or read review finding outcomes (`kb/mnemosyne outcome`) | [docs/runbooks.md#record-and-read-review-outcomes](docs/runbooks.md#record-and-read-review-outcomes) |
| Read or reset the events log | [docs/runbooks.md#read-or-reset-the-events-log](docs/runbooks.md#read-or-reset-the-events-log) |
| Change the monitor | [kb/health/AGENTS.md](kb/health/AGENTS.md) |
| Run tests | [docs/runbooks.md#run-tests](docs/runbooks.md#run-tests) |

## Conventions

- Bash: `set -euo pipefail`, `[[ ]]`. BSD and GNU tools both work (macOS and Linux).
- KB scripts in Python use the standard library only. The optional semantic search extra is pinned in `kb/requirements-semantic.txt`.
- Comments only for what the code cannot say.
- Public repo: no employer, internal host, personal email, private product name or Claude session URL anywhere. Private material goes in `kb/private`. The leak check guards the push.
- Never commit `kb/private`, index files, `kb/usage.log`, `kb/audit-log.txt` or `*.local.json` (all in `.gitignore`).
- No plans, specs or decision records here. A rule's reason is one sentence beside the rule. A change that alters behaviour updates its docs in the same commit.
- Commits: `<type>(<scope>): <description>`. Run the suites in the Run tests runbook first.
