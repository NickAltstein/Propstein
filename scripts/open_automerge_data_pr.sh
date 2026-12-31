#!/usr/bin/env bash
# Commit staged changes to a stable data/<workflow> branch, push using a
# one-shot Authorization header (never persisted in .git/config), open or
# update a labeled `data-bot` PR via GH_TOKEN (DATA_BOT_TOKEN), and enable
# auto-merge (squash).
#
# Usage:
#   GH_TOKEN="$DATA_BOT_TOKEN" bash scripts/open_automerge_data_pr.sh \
#     <workflow-slug> <commit-message> [pr-body]
#
# Guarantees:
# - Never prints, echoes, or persists GH_TOKEN. Never runs with `set -x`.
# - Fails loudly (exit 1) if FORCE_FAIL_PR_STEP=true or GH_TOKEN is missing.
# - Exits 0 cleanly if no staged changes exist (idempotent).
# - Reuses one open PR per workflow slug instead of opening a new branch
#   every scheduled tick.
# - Strips [skip ci] from commit messages so ci.yml runs required checks.
# - Enables GitHub auto-merge (--auto --squash --delete-branch).
set -euo pipefail

WORKFLOW_SLUG="${1:?workflow slug required}"
RAW_MSG="${2:?commit message required}"
PR_BODY="${3:-Automated scheduled data update (${WORKFLOW_SLUG}). Auto-merge enabled; merges once required CI checks pass.}"

if [ "${FORCE_FAIL_PR_STEP:-false}" = "true" ]; then
  echo "::error::Forced PR step failure (force_fail_pr_step=true)." >&2
  exit 1
fi

if [ -z "${GH_TOKEN:-}" ]; then
  echo "::error::DATA_BOT_TOKEN (GH_TOKEN) is not configured — cannot open auto-merge data PR." >&2
  exit 1
fi

if git diff --cached --quiet; then
  echo "No staged changes for ${WORKFLOW_SLUG} — skipping PR."
  exit 0
fi

# Strip [skip ci] so ci.yml runs and reports the 5 required status checks.
COMMIT_MSG="$(printf '%s' "$RAW_MSG" | sed -E 's/\[skip ci\]//g; s/[[:space:]]+/ /g; s/^ //; s/ $//')"

UTC_DAY="$(date -u +%F)"
BRANCH="data/${WORKFLOW_SLUG}"
PR_TITLE="data(${WORKFLOW_SLUG}): ${UTC_DAY}"

git config user.name "github-actions[bot]"
git config user.email "github-actions[bot]@users.noreply.github.com"

# Keep the staged snapshot, then rebuild the bot branch from the current HEAD
# (main) so the PR stays a single data commit on top of the latest base.
STAGED_TREE="$(git write-tree)"
BASE_SHA="$(git rev-parse HEAD)"

REMOTE_SHA=""
if git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null 2>&1; then
  git fetch origin "$BRANCH"
  REMOTE_SHA="$(git rev-parse "refs/remotes/origin/${BRANCH}")"
  REMOTE_TREE="$(git rev-parse "refs/remotes/origin/${BRANCH}^{tree}")"
  if [ "$REMOTE_TREE" = "$STAGED_TREE" ]; then
    echo "Open ${WORKFLOW_SLUG} branch already has this snapshot — skipping PR update."
    exit 0
  fi
fi

COMMIT_SHA="$(git commit-tree "$STAGED_TREE" -p "$BASE_SHA" -m "$COMMIT_MSG")"
git checkout -B "$BRANCH" "$COMMIT_SHA"

# Scoped one-shot auth header for this single git push — never written to .git/config.
AUTH_B64="$(printf 'x-access-token:%s' "$GH_TOKEN" | base64 | tr -d '\n')"
if [ -n "$REMOTE_SHA" ]; then
  git -c "http.https://github.com/.extraheader=AUTHORIZATION: basic ${AUTH_B64}" \
    push --force-with-lease="refs/heads/${BRANCH}:${REMOTE_SHA}" origin "HEAD:refs/heads/${BRANCH}"
else
  git -c "http.https://github.com/.extraheader=AUTHORIZATION: basic ${AUTH_B64}" \
    push origin "HEAD:refs/heads/${BRANCH}"
fi
unset AUTH_B64

EXISTING_PR="$(gh pr list --head "$BRANCH" --base main --state open --json number --jq '.[0].number // empty')"
if [ -n "$EXISTING_PR" ]; then
  gh pr edit "$EXISTING_PR" --title "$PR_TITLE" --body "$PR_BODY" >/dev/null
  echo "Updated data-bot PR: https://github.com/${GITHUB_REPOSITORY:-}/pull/${EXISTING_PR}"
  PR_URL="https://github.com/${GITHUB_REPOSITORY}/pull/${EXISTING_PR}"
else
  PR_URL="$(gh pr create \
    --base main \
    --head "$BRANCH" \
    --title "$PR_TITLE" \
    --body "$PR_BODY" \
    --label "data-bot")"
  echo "Opened data-bot PR: ${PR_URL}"
fi

gh pr merge "$PR_URL" --auto --squash --delete-branch
echo "Auto-merge enabled on ${PR_URL}"
