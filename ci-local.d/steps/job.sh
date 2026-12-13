#!/usr/bin/env bash
# The steps of one job of the shared workflow haskell-stack.yml, run inside the
# runner container by ci-local, from the root of the checkout. Read the workflow
# next to it: each block here names the step it replays.
#
#   job.sh os|nix|lines|script
#
# Settings come from the environment: PACKAGES, BENCH (true or false), DOCS
# (true or false), LIMIT, BASE, EXTRA_ENV (NAME=value a line), SCRIPTS (a
# command a line, for the job script).
set -euo pipefail

job=$1
export PATH="$HOME/.local/bin:$PATH"
tools=.jprupp-tools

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

# The build and test steps of both jobs, as the workflow has them
build_and_test() {
  step "Build the dependencies"
  ci "$1" dependencies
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
  # The cache is warm when ~/.stack and .stack-work came from an earlier run;
  # the step drops the packages from git only on a cold cache, which here is
  # when the stack folder holds no snapshot yet.
  if [ ! -d "$HOME/.stack/snapshots" ]; then
    step "Drop packages from git"
    "$tools/drop-git-deps" stack --no-nix
  fi
  build_and_test --no-nix
  if [ "$DOCS" = true ]; then
    step "Check the documentation"
    python3 "$tools/haskell-dev" docs
  fi
}

job_nix() {
  reject_local_paths
  step "Install Nix"
  if [ -d /run/systemd/system ]; then
    # a machine with systemd, as a runner: the multi-user install of
    # cachix/install-nix-action, with the daemon
    profile=/nix/var/nix/profiles/default
    if [ ! -x "$profile/bin/nix" ]; then
      curl -sSfL https://nixos.org/nix/install -o "$HOME/nix-install.sh"
      sh "$HOME/nix-install.sh" --daemon --yes
    fi
  else
    # a container has no systemd: the single-user installer, into the mounted /nix
    # (the profile of the installer lives in the home folder, which is not kept: use Nix from the store)
    if ! ls -d /nix/store/*-nix-[0-9]*/bin/nix > /dev/null 2>&1; then
      curl -sSfL https://nixos.org/nix/install -o "$HOME/nix-install.sh"
      sh "$HOME/nix-install.sh" --no-daemon --no-modify-profile
    fi
    nixes=(/nix/store/*-nix-[0-9]*/bin/nix)
    profile=$(dirname "$(dirname "${nixes[0]}")")
    mkdir -p "$HOME/.config/nix"
    printf 'sandbox = true\nexperimental-features = nix-command\n' > "$HOME/.config/nix/nix.conf"
  fi
  export PATH="$profile/bin:$PATH"
  export NIX_PATH=nixpkgs=channel:nixos-unstable
  nix --version
  set_environment
  step "Resolve the nixpkgs revision"
  version=$(ci --nix nixpkgs)
  echo "nixpkgs $version"
  setup_stack
  step "Drop cached Setup programs"
  rm -rf ~/.stack/setup-exe-cache
  if [ ! -d "$HOME/.stack/snapshots" ]; then
    step "Drop packages from git"
    "$tools/drop-git-deps" stack --nix
  fi
  build_and_test --nix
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
  nix) job_nix ;;
  *) echo "job.sh: unknown job $job" >&2; exit 2 ;;
esac
