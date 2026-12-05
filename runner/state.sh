#!/usr/bin/env bash
# Store the self-contained history in one snapshot commit on the data branch.
# The lease sits beside STATE_DIR, never inside the history or Pages artifact.
set -euo pipefail
STATE="${STATE_DIR:-state}"
URL="${STATE_REPO_URL:-https://x-access-token:${GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY}.git}"
mkdir -p -- "$(dirname -- "$STATE")"
STATE="$(cd -- "$(dirname -- "$STATE")" && pwd -P)/$(basename -- "$STATE")"
LEASE="${STATE}.data-lease"

case "${1:-}" in
  restore)
    # Fail closed if an earlier successful restore was followed by a failure.
    rm -f -- "$LEASE"
    STAGE="$(mktemp -d "${STATE}.restore.XXXXXX")"
    trap 'rm -rf -- "$STAGE"' EXIT
    if git ls-remote --exit-code --heads "$URL" refs/heads/data >/dev/null; then
      git clone --quiet --depth 1 --branch data -- "$URL" "$STAGE"
      expected="$(git -C "$STAGE" rev-parse --verify HEAD)"
      rm -rf -- "$STAGE/.git"
      echo "Restored history from the data branch."
    else
      status=$?
      if [[ "$status" != 2 ]]; then
        echo "Could not check the data branch (git exit $status); refusing empty history." >&2
        exit "$status"
      fi
      expected=absent
      echo "Confirmed the data branch is absent; starting with empty history."
    fi
    rm -rf -- "$STATE"
    mv -- "$STAGE" "$STATE"
    printf '%s\n' "$expected" > "$LEASE"
    ;;
  save)
    if [[ ! -f "$LEASE" ]]; then
      echo "Missing validated data-branch restore; refusing to save." >&2
      exit 1
    fi
    expected="$(cat -- "$LEASE")"
    if [[ "$expected" == absent ]]; then
      expected=""
    elif [[ ! "$expected" =~ ^([[:xdigit:]]{40}|[[:xdigit:]]{64})$ ]]; then
      echo "Invalid data-branch restore lease; refusing to save." >&2
      exit 1
    fi
    cd -- "$STATE"
    rm -rf -- .git
    trap 'rm -rf -- "$STATE/.git"' EXIT
    git init --quiet -b data
    git config user.name "github-actions[bot]"
    git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
    git add -A
    git commit --quiet -m "${2:-update}: $(TZ=America/New_York date '+%Y-%m-%d %H:%M') ET"
    git -c push.negotiate=false push --quiet "--force-with-lease=refs/heads/data:$expected" "$URL" HEAD:refs/heads/data
    git rev-parse HEAD > "$LEASE"
    echo "Saved history to the data branch."
    ;;
  *)
    echo "usage: state.sh restore|save [message]" >&2
    exit 2
    ;;
esac
