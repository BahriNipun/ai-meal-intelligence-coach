#!/usr/bin/env bash
set -euo pipefail

cd "$AGENT_TEMPDIRECTORY/platform"
file="$APP/deployment.yaml"
if git diff --quiet -- "$file"; then
  echo "Platform already references this release."
  exit 0
fi
if [[ -z "${GH_TOKEN:-}" || "$GH_TOKEN" == '$('* ]]; then
  echo "Configure GITOPS_GITHUB_TOKEN as a secret pipeline variable." >&2
  exit 1
fi
[[ "$(git remote get-url origin)" == "https://github.com/$REPO.git" ]]
[[ "$BUILD_BUILDID" =~ ^[0-9]+$ ]]
branch="promote/meal-api-$BUILD_BUILDID"
title="Promote Meal API build $BUILD_BUILDID to $TARGET_ENV"
export GIT_TERMINAL_PROMPT=0 GH_PROMPT_DISABLED=1
remote_git=(git -c credential.helper= -c 'credential.helper=!gh auth git-credential' -c http.extraHeader=)

# A retry must reuse the original proposal, never force-push over a reviewer's edits.
existing=$(gh pr list --repo "$REPO" --head "$branch" --base "$BASE" --state all --json url --jq '.[0].url // empty')
if [[ -n "$existing" ]]; then
  echo "Existing pull request $existing"
  exit 0
fi
ref=$("${remote_git[@]}" ls-remote --heads origin "refs/heads/$branch")
if [[ -n "$ref" ]]; then
  "${remote_git[@]}" fetch --depth 1 origin "refs/heads/$branch"
  git diff --exit-code FETCH_HEAD -- .
else
  git switch -c "$branch"
  git -c user.name="Azure Pipelines" -c user.email="azure-pipelines@users.noreply.github.com" commit -m "$title" -- "$file"
  "${remote_git[@]}" push origin "HEAD:refs/heads/$branch"
fi
image=$(sed -n 's/^MEAL_API_IMAGE=//p' "$ARTIFACT/images.env")
build="$SYSTEM_COLLECTIONURI$SYSTEM_TEAMPROJECTID/_build/results?buildId=$BUILD_BUILDID"
gh pr create --repo "$REPO" --base "$BASE" --head "$branch" --title "$title" \
  --body "Source commit $BUILD_SOURCEVERSION. [Verified build]($build).

Image: \`$image\`

Only the image reference changes. The replica count is preserved."
