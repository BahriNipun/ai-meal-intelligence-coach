#!/usr/bin/env bash
# Exercise branch creation and retries with a local bare remote and a fake GitHub CLI.
set -euo pipefail
script="$PWD/pipelines/open-promotion.sh"
export AGENT_TEMPDIRECTORY="$(mktemp -d)"
cd "$AGENT_TEMPDIRECTORY"
export ARTIFACT="$PWD" APP=meal-api REPO=example/platform BASE=main TARGET_ENV=dev
export BUILD_BUILDID=123 BUILD_SOURCEVERSION=test SYSTEM_COLLECTIONURI=https://example.invalid/ SYSTEM_TEAMPROJECTID=test
export GH_TOKEN=test GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_ALLOW_PROTOCOL=file
git init -q --bare -b main remote.git
git init -q -b main platform
cd platform
git remote add origin "https://github.com/$REPO.git"
git remote set-url --push origin "$ARTIFACT/remote.git"
mkdir "$APP"
echo original > "$APP/deployment.yaml"
git add "$APP"
git -c user.name=test -c user.email=test@example.invalid commit -qm initial
git push -q origin main
echo 'MEAL_API_IMAGE=verified' > "$ARTIFACT/images.env"

# Redirect fetch and ls-remote locally while keeping the configured origin URL.
git() {
  if [[ "$1" == -c ]]; then
    command git -c "url.$ARTIFACT/remote.git.insteadOf=https://github.com/$REPO.git" "$@"
  else
    command git "$@"
  fi
}
gh() {
  case "$1 $2" in
    "pr list") if [[ -f "$ARTIFACT/pr" ]]; then echo existing; fi ;;
    "pr create") [[ "$*" == *"promote/meal-api-123"* && "$*" == *verified* ]]
                 echo created >> "$ARTIFACT/pr" ;;
    *) exit 1 ;;
  esac
}

(source "$script")
[[ ! -e "$ARTIFACT/pr" ]]
echo updated > "$APP/deployment.yaml"
(source "$script")
[[ "$(git --git-dir="$ARTIFACT/remote.git" show promote/meal-api-123:meal-api/deployment.yaml)" == updated ]]
git switch -q main
echo updated > "$APP/deployment.yaml"
(source "$script")
[[ "$(cat "$ARTIFACT/pr")" == created ]]
# Simulate a previous push whose PR creation failed.
mv "$ARTIFACT/pr" "$ARTIFACT/previous"
(source "$script")
[[ "$(cat "$ARTIFACT/pr")" == created ]]
echo "Local promotion checks passed"
