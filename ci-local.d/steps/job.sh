#!/usr/bin/env bash
# The steps of one job of the shared workflow haskell-stack.yml, run inside the
# runner container by ci-local, from the root of the checkout. Read the workflow
# next to it: each block here names the step it replays.
#
#   job.sh os|nix|lines
#
# Settings come from the environment: PACKAGES, BENCH (true or false), DOCS
# (true or false), LIMIT, BASE, EXTRA_ENV (NAME=value a line).
set -euo pipefail

job=$1
export PATH="$HOME/.local/bin:$PATH"
tools=.jprupp-tools

step() { printf '\n##### %s\n' "$*"; }

# "Set the environment": the NAME=value lines of the workflow input
set_environment() {
  [ -n "${EXTRA_ENV:-}" ] || return 0
  step "Set the environment"
  while IFS= read -r line; do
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

# The flags of the build step, as the workflow composes them
bench_flags() {
  if [ "$BENCH" = true ]; then
    echo "--bench --no-run-benchmarks"
  fi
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
    sudo apt-get update
    # one package a word: the splitting is wanted
    # shellcheck disable=SC2086
    sudo apt-get install -y $PACKAGES
  fi
  set_environment
  setup_stack
  step "OS release"
  . /etc/os-release
  echo "OS release $ID-$VERSION_ID"
  # The cache is warm when ~/.stack and .stack-work came from an earlier run;
  # the step drops the packages from git only on a cold cache, which here is
  # when the stack folder holds no snapshot yet.
  if [ ! -d "$HOME/.stack/snapshots" ]; then
    step "Drop packages from git"
    "$tools/drop-git-deps" stack --no-nix
  fi
  step "Build, test and build the documentation"
  # shellcheck disable=SC2046
  stack --no-nix build --install-ghc --test $(bench_flags) --haddock --no-haddock-deps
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
    profile=$(dirname "$(dirname "$(ls -d /nix/store/*-nix-[0-9]*/bin/nix | head -1)")")
    mkdir -p "$HOME/.config/nix"
    printf 'sandbox = true\nexperimental-features = nix-command\n' > "$HOME/.config/nix/nix.conf"
  fi
  export PATH="$profile/bin:$PATH"
  export NIX_PATH=nixpkgs=channel:nixos-unstable
  nix --version
  set_environment
  step "Resolve the nixpkgs revision"
  version=$(nix-instantiate --eval --json -E '(import <nixpkgs> {}).lib.version' | jq -r .)
  echo "nixpkgs $version"
  setup_stack
  step "Drop cached Setup programs"
  rm -rf ~/.stack/setup-exe-cache
  if [ ! -d "$HOME/.stack/snapshots" ]; then
    step "Drop packages from git"
    "$tools/drop-git-deps" stack --nix
  fi
  step "Build, test and build the documentation"
  # shellcheck disable=SC2046
  stack --nix build --test $(bench_flags) --haddock --no-haddock-deps
}

case $job in
  lines) job_lines ;;
  os) job_os ;;
  nix) job_nix ;;
  *) echo "job.sh: unknown job $job" >&2; exit 2 ;;
esac
