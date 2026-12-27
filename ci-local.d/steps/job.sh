#!/usr/bin/env bash
# The steps of one job of the shared workflow haskell-stack.yml, run inside the
# runner container by ci-local, from the folder of the package in the checkout of
# the workspace, two levels down. Read the workflow
# next to it: each block here names the step it replays (the job of a package's
# own workflow, "script", excepted).
#
#   job.sh os|lines|script
#
# Settings come from the environment: PACKAGES, BENCH and WERROR (true or false),
# DOCS (true or false), LIMIT, BASE, EXTRA_ENV (NAME=value a line), SCRIPTS (a
# command a line, for the job script).
set -euo pipefail

job=$1
export PATH="$HOME/.local/bin:$PATH"
workspace=$(cd ../.. && pwd)
tools=$workspace/.jprupp-tools
export HASKELL_DEV_WORKSPACE=$workspace

# Each step prints its start with the time of day, and the job ends with a
# line of the seconds of each step, failed or not
step_names=()
step_seconds=()
step_name=""
step_began=0
end_step() {
  if [ -n "$step_name" ]; then
    step_names+=("$step_name")
    step_seconds+=($((SECONDS - step_began)))
  fi
  step_name=""
}
step() {
  end_step
  step_name="$*"
  step_began=$SECONDS
  printf '\n##### %s %s\n' "$(date +%T)" "$*"
}
seconds_per_step() {
  local code=$? i line=""
  end_step
  for i in "${!step_names[@]}"; do
    line+="${line:+, }${step_names[$i]} ${step_seconds[$i]}"
  done
  printf '\n##### %s job %s, seconds per step: %s\n' "$(date +%T)" "$job" "$line"
  exit "$code"
}
trap seconds_per_step EXIT

# The commands of the build and test steps, shared with the workflow
ci() { "$tools/stack-ci" "$@"; }

# "Set the environment": the NAME=value lines of the workflow input
set_environment() {
  [ -n "${EXTRA_ENV:-}" ] || return 0
  step "Set the environment"
  while IFS= read -r line; do
    # shellcheck disable=SC2163 # $line is the whole assignment, NAME=value
    [ -n "$line" ] && export "$line"
  done <<< "$EXTRA_ENV"
}

# "Set up Stack" (haskell-actions/setup, latest Stack, no global GHC): the
# release binary of Stack, which then installs its own GHC
setup_stack() {
  step "Set up Stack"
  if ! command -v stack > /dev/null; then
    mkdir -p "$HOME/.local/bin"
    curl -sSfL https://get.haskellstack.org/ | sh -s -- -f -d "$HOME/.local/bin"
  fi
  stack --version
}

# The build and test steps of the os job, as the workflow has them
build_and_test() {
  step "Build the dependencies"
  ci "$1" dependencies
  step "Record the git pins"
  "$tools/drop-git-deps" --record
  step "Build the package"
  ci "$1" package
  step "Build the documentation"
  ci "$1" haddock
  step "Run the tests"
  ci "$1" tests
}

reject_local_paths() {
  step "Reject local path dependencies"
  "$tools/check-stack-paths"
}

job_lines() {
  step "Check the added lines"
  "$tools/check-long-lines" "$BASE" "$LIMIT"
}

job_os() {
  reject_local_paths
  if [ -n "$PACKAGES" ]; then
    step "Install system libraries"
    ci --no-nix apt
  fi
  set_environment
  setup_stack
  step "OS release"
  # shellcheck source=/dev/null
  . /etc/os-release
  echo "OS release $ID-$VERSION_ID"
  # The cache is ~/.stack and the .stack-work folders of an earlier run; the packages
  # from git are dropped only when a pin changed since the last build
  step "Drop packages from git"
  "$tools/drop-git-deps" --if-changed stack --no-nix
  build_and_test --no-nix
  if [ "$DOCS" = true ]; then
    step "Check the documentation"
    python3 "$tools/haskell-dev" docs --stack --no-build --stack-option=--no-nix
  fi
}

# A job of the package's own workflow, which calls its own scripts: each
# command of SCRIPTS is a step, run from the root of the checkout. The job
# stops at the first that fails, as a workflow's steps do.
job_script() {
  local command
  while IFS= read -r command; do
    [ -n "$command" ] || continue
    step "Run $command"
    bash -c "$command"
  done <<< "${SCRIPTS:-}"
}

case $job in
  lines) job_lines ;;
  script) job_script ;;
  os) job_os ;;
  *) echo "job.sh: unknown job $job" >&2; exit 2 ;;
esac
