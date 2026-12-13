# tools

Scripts for the Haskell packages of [jprupp](https://github.com/jprupp) on
GitHub, such as haskoin-core and haskoin-store. Each works on
the git repository of the directory that it is run from, so one copy serves
every package.

## Install

Clone the repository and put it on your `PATH`:

```sh
git clone https://github.com/jprupp/tools.git ~/Source/tools
export PATH="$HOME/Source/tools:$PATH"   # in ~/.bashrc
```

What each script needs on the machine:

| Script | Language | Programs it needs |
| --- | --- | --- |
| `haskell-dev` | Python 3.11 or later, standard library only | `stack`; `cabal` and `nix` for those builders |
| `haskell-release` | Python 3.11 or later (`tomllib`) | `stack`, `curl`, `tar` |
| `haskell-format` | bash | `ormolu` |
| `check-long-lines` | Python | `git` |
| `check-stack-paths`, `drop-git-deps`, `stack-ci` | bash | `stack` |
| `ci-local` | bash, Python | `podman` (or `qemu` and `genisoimage` with `--vm`), `rsync`, `flock` |

## The packages they expect

One package at the root of its repository, described by `package.yaml`
(hpack) and released with [Stack](https://haskellstack.org), from the
branch `master`, which is on GitHub as `origin`. Its `CHANGELOG.md` has a
heading for each version, `## [1.2.3]` or `## 1.2.3`, followed by anything.

`haskell-dev` expects more of the layout: the library in `src`, the programs
in `app`, and the tests in one [hspec](https://hspec.github.io/) suite named
`spec`.

## Scripts

### `haskell-dev`

The loop of work on the code: build, test, and check the documentation, each
much faster than the plain Stack command. It is for the time between two
commits: build in the Nix development shell (`builder = "nix"`, or `--nix`)
and run one pass of `haskell-dev test` there. The suites of Stack, of plain
Cabal and of `nix build` run only before a release. It changes nothing in
what is released: `stack build`, `stack test` and `stack bench` still build
with optimisation, and CI builds with them.
CI runs two parts of `haskell-dev`: the tests of its own build, in several
processes (`test --no-build`), and the documentation check, for a package
that asks for it (`docs-check`).

```sh
haskell-dev build                   # build the package and its tests
haskell-dev test                    # build, then run every test
haskell-dev test --nix              # the suite built by Cabal in the flake's shell (below): day to day
haskell-dev test Psbt Block         # the specs whose module name has a word
haskell-dev test --match "/Haskoin.Block/asert/"
haskell-dev test --release           # the same tests on the build that is released
haskell-dev test --no-build --stack-option=--no-nix   # the suite as built, no build
haskell-dev docs                    # build the documentation and check it
```

- **`build`** compiles without optimisation, eight modules at a time, much
  faster than `stack build --test`. Do not mix it with a plain `stack build` in one
  folder. Stack does not see the change of flags: when no source has changed
  since the other kind of build, it builds nothing and keeps the objects of
  the other flags, so a plain `stack build --test` right after
  `haskell-dev build` gives code without optimisation. That matters only to
  what runs from that folder, such as the tests: a package that depends on
  this one builds its own copy. After the next change to a source, GHC sees
  the flags differ and compiles everything again.
  Never time code with `haskell-dev`: a benchmark needs `stack bench`, which
  configures the package again and so compiles it with optimisation.
- **`test`** runs the test binary as several processes at once, each on its
  share of the specs, and reports them as one run, sooner than one process
  that runs the tests one at a time. It starts the shares that took
  longest last time first. Each process has a temporary folder of its own
  (`TMPDIR`). `--seed` runs a failure again, `--jobs` sets how many processes
  run, and `--match` runs the tests of a path in one process, with the usual
  output of hspec. Without `--jobs` there are 8 processes, or the `test-jobs`
  of the package (below), and never more than the machine has processors.
  `--release` runs the same shares on the build that is released: the one
  of `stack test`, with optimisation, built in a work folder of its own,
  `.stack-work-release`, so that the development build stays valid. Add that
  folder to `.gitignore`. Use it before a release or a deployment: some
  faults show with optimisation only, such as a value that the optimised
  code keeps alive and the other frees, and the times of that build are the
  real ones. It takes minutes to build where the other takes seconds.
  `--no-build` builds nothing and runs the suite as it was built last, found
  with `stack path --dist-dir` in the work folder (that of `--release` with
  it): CI runs it after its own `stack build --test --no-run-tests`. Each
  `--stack-option` goes to every call of Stack, before its command, as
  `--stack-option=--no-nix` for a build made as CI does.
- **`docs`** builds the Haddock documentation in a work folder of its own,
  `.stack-work-docs`, so that the build of `haskell-dev build` stays valid.
  Add that folder to `.gitignore`. Then it checks the documentation, and
  fails when the check finds something.

**With Cabal.** With `builder = "cabal"` in `haskell-dev.toml`, or `--cabal`
on the command line, `cabal build`, `cabal list-bin` and `cabal haddock` do
the work, in the folders `dist-haskell-dev` (and `-release` for
`test --release`, `-docs` for `docs`), which git should ignore. The package
needs its `.cabal` file in the repository. The tests and the check of the
documentation are the same. A value of `builder` other than `stack`, `nix`
and `cabal` is an error.

**With Nix.** With `builder = "nix"` in `haskell-dev.toml`, or `--nix`
on the command line, the commands of Cabal above run in the development
shell of the package's flake, `nix develop --command cabal ...`, in the
folders `dist-haskell-dev-nix` (`-nix-release`, `-nix-docs`), and Stack is
not used (`--stack` takes Stack back for one command). Cabal compiles only
the modules that changed, and test selection works as with Stack. The flake
must have `devShells.<system>.default`: GHC with the dependencies of the
package and of its tests from the flake's own package set (`shellFor`),
`cabal-install` and `hpack`, and a `CABAL_CONFIG` whose one repository is
a folder of the Nix store with the sources of the tools of
`build-tool-depends` (hspec-discover), which Cabal builds itself; murmur3's
flake has the smallest. Every dependency comes from the shell, and the
binary caches of the flake, never from Hackage. When the flake has no such shell
`haskell-dev` says what to add and stops. Before a build it writes the
`.cabal` file from `package.yaml` with the shell's hpack, as Stack would,
and it stops on a source file that git does not know: Nix sees only what
git tracks, and a new spec module left out would just not run (`git add -N
FILE` is enough). `nix build` of the flake stays the build of the whole
package in Nix's sandbox, with its tests: a check for before a release, not
for every push.

**The documentation check.** Haddock prints hundreds of warnings about the
names of the dependencies, whose documentation is not built here, and a
warning about a comment of the package is lost among them. The check keeps
only the warnings about the package: a name that is out of scope or
ambiguous, a link to a name that its module does not export, a module that
is exported without documentation. A name of a module of a dependency is
left out even when its module name starts as one of the package's, as when
the package re-exports a module of a dependency and Haddock warns about the
links in its comments. It adds three mistakes that Haddock says
nothing of:

- a link that leads nowhere, such as a word in double quotes that is not the
  name of a module of the package or of one of its dependencies (with the Stack builder, Stack lists
  the dependencies and `ghc-pkg` their modules; the Cabal and Nix builders
  read `plan.json`);
- `t'Name'` or `v'Name'` written right after a character that is no space,
  as in `(t'Name')`: the page shows the letter;
- a path written with plain slashes, as `m/44'/0'`: the page shows the text
  between two slashes in italics. A slash is written `\/` in a comment.

**Known problems.** A package that has problems from before can list them in
`known-doc-problems.txt`, at the root of its repository, one a line as the
check prints them. Lines that start with `#` are comments. The check then
fails only on a problem that the file does not list, and says which listed
problems are gone, so that the file loses them as they are fixed. Two
problems are the same when only their line number differs, since an edit
above a line moves it. To write the file, keep the lines that the check
prints after `Documentation check:` while there is no such file, without
their indentation:

```sh
haskell-dev docs | sed -n '/^Documentation check/,$p' | tail -n +2 \
  | sed 's/^  //' > known-doc-problems.txt
```

Without the file, the check fails on any problem, as a package without old
problems wants.

**Settings.** What sets a package apart is in `haskell-dev.toml`, at the root
of its repository. The file is optional, and so is each setting. Most are
a list of patterns for names of modules, where `*` stands for any text, and
`test-jobs` is a number; `builder` names the builder:

```toml
# The spec modules that take most of the time of the tests
slow-specs = ["Haskoin.Block", "*.Regtest.*"]

# The modules whose declarations a tool generates
generated-modules = ["Haskoin.Wallet.Schema.V*"]

# The test processes run at once
test-jobs = 16

# The builder of the package, in place of Stack
builder = "nix"
```

- **`slow-specs`**: each group of these spec modules is a share of its own,
  so that the processes share the slow modules evenly. Every other module is
  one share. Name a module only if its groups can run at the same time.
- **`generated-modules`**: the documentation check leaves out the links
  without a destination in these modules. Haddock has no place in a page for
  some of the names that generated code refers to, as with a schema of
  persistent, and nothing in the sources can change that.
- **`builder`**: `stack`, `nix` or `cabal`. The flags `--stack`, `--nix` and
  `--cabal` override it.
- **`test-jobs`**: how many test processes run at once when `--jobs` is not
  given, in place of 8. The right count belongs to the package and not to
  the tool: tests that mostly wait, on nodes in containers for one, gain
  from more processes than the machine has cores, and tests that compute
  gain nothing past them. Only a measure of the whole run tells, so try a
  few counts with `--jobs` and write down the best. It is never more than
  the processors of the machine, so that the same file serves a workstation
  and a small server. `--jobs` is taken as given, past the processors too.

Without `slow-specs` the tests still run in several processes, one spec
module each: the run then lasts as long as the slowest module.

### `haskell-release`

Releases the version in `package.yaml` to Hackage, with its documentation.
Bump the version, write its CHANGELOG entry, commit and push, then run it.
It stops at the first step that fails, and tags and uploads only after
everything else has worked:

1. checks that the branch is `master`, that nothing is uncommitted (untracked
   files included), that `master` is the same commit here and on `origin`,
   that `CHANGELOG.md` has an entry for the version, and that no tag
   `v<version>` is on another commit, here or on `origin`;
2. builds the package and runs its tests;
3. builds the source archive, which runs Cabal's check;
4. builds the documentation archive for Hackage, without the documentation
   of internal libraries;
5. runs the repository's hooks of `release.d/before-tag`, if it has any;
6. tags the commit `v<version>` and pushes the tag;
7. uploads the package to Hackage, then its documentation;
8. runs the repository's hooks of `release.d/after-upload`.

**A release that stopped half way** is run again, and goes on from where it
stopped. A tag `v<version>` that is already on this commit, here or on
`origin`, is kept and not made again; a version that Hackage already has is
not uploaded again, only its documentation; a hook that ended well for this
commit is not run again. Hackage checks the password at
the upload, after the tag exists, so a wrong password costs a second run and
nothing else. A tag `v<version>` on another commit stops the release: that
version was released from other code, or the tag is a mistake to remove by
hand.

`haskell-release --branch=NAME` releases from that branch where the steps
say `master`: a branch that keeps an older line of versions alive, for a fix
to a version that `master` has left behind. The branch must be on `origin`.

`haskell-release --dry-run` stops after step 5 and says where the two
archives are: it runs the hooks of `release.d/before-tag` and no other. The
checks of git still stop it; those of the version only warn, so that it can
be tried before the version is bumped.

**Hooks.** A release of a package may be more than Hackage: tests too long
for every commit, packages of other kinds to build, sign and publish. That
work belongs to the repository, as programs that also run without this
script; the script runs them in their place, so that one command does the
whole release. A repository without a folder `release.d` releases as before.

- `release.d/before-tag/*` run after the archives are built and before the
  tag exists. They hold what must be true for the release to happen: long
  tests, the builds of what is published later, a check that the keys to
  sign with are there. They publish nothing, and do the same in a dry run.
  One that fails stops the release with nothing published.
- `release.d/after-upload/*` run after Hackage has the package and its
  documentation. They publish elsewhere.

Every file of those two folders is a hook and must be executable; notes go
in `release.d` itself. A file that cannot run stops the release before
anything is built. The hooks of a folder run one at a time, in the order of
their names (`10-tests` before `20-packages`), from the root of the
repository, with nothing on their standard input and without the Hackage
account in their environment. Each gets:

| Variable | What it holds |
| --- | --- |
| `RELEASE_NAME`, `RELEASE_VERSION` | the package and its version |
| `RELEASE_TAG` | the tag, `v<version>` |
| `RELEASE_COMMIT` | the commit released, in full |
| `RELEASE_SDIST` | the source archive that goes to Hackage |
| `RELEASE_WORK` | a folder that stays between the runs of one release |

`RELEASE_WORK` is where hooks hand files to each other: a before-tag hook
builds a package there, and an after-upload hook signs and publishes it.

A hook that ended well is noted for this package, version and commit, under
`~/.local/state/haskell-release` (or `$XDG_STATE_HOME`), and the next run
skips it. So a release whose third after-upload hook failed is run again
and starts from that hook, without the hours of tests before it; and a dry
run on the commit that is then released has done the before-tag hooks
already. A hook must therefore stand being run twice, which happens after
it failed. `haskell-release --again` forgets what is noted and runs every
hook again, for a hook whose result depends on something outside the
commit. A hook must leave the working tree as it found it: what it writes
goes to `RELEASE_WORK`, or where git ignores it. A hook that leaves a file
in the tree, or moves the branch, stops the release before the tag.

**Internal libraries.** Cabal names the Hoogle file of an internal library
`<package>:<library>.txt`, and Hackage refuses a documentation archive with
a colon in a file name, so `stack upload --documentation` fails for such a
package. The script leaves those directories out and uploads the archive
itself. A package without internal libraries is uploaded unchanged.

**Hackage account.** The script asks for the username and the password at
the terminal, the password without echo, at the start, before it builds anything: a
release with hours of hooks then runs unattended. It asks nothing in a dry run, nor when
`HACKAGE_USERNAME` and `HACKAGE_PASSWORD` are set, or `HACKAGE_KEY` (an API
token of Hackage), and stops when they are
not and there is no terminal. When the file
`~/.config/haskell-release/hackage.toml` exists (under `XDG_CONFIG_HOME` when
that is set; it may be a link to a file kept elsewhere), or `--account=FILE`
names another, it reads the account from the file instead and asks nothing:
strict TOML, a table
`["hackage.haskell.org"]` with `token`, or `username` and `password` (the
token wins when both are there). The file must be mode 600 or 400, or the
release stops before it builds anything. It never reads Stack's saved account
(`~/.stack/upload/credentials.json`), and the password is not saved: set
`save-hackage-creds: false` in `~/.stack/config.yaml` so that Stack does
not save it either. The password goes to curl on its standard input, never
on a command line.

**Jobs.** `JOBS` sets how many packages Stack builds at once, 2 by default.

### `haskell-format`

Formats every Haskell file that git tracks with
[ormolu](https://github.com/tweag/ormolu), in place. Arguments go to ormolu:
`haskell-format --mode check` checks without changing anything.

### `check-long-lines`

Fails if the commit checked out adds a line that is too long to a commit
given as the base: `check-long-lines origin/master`, or
`check-long-lines BASE 100 '*.hs'` for another limit and other files. By
default the limit is 120 characters, which a line must stay under, in
`*.hs`, `*.yaml`, `*.cabal` and `*.md`. Only the lines that the change adds
count, so a package with long lines from before can take the check. A line
with a URL, or a row of a Markdown table (in a Markdown file, or in the
Markdown of a YAML file such as an OpenAPI description), is left out:
neither can be split. Inside GitHub Actions each long line is an error annotation on its
file.

### `check-stack-paths`

Fails if `stack.yaml` names a package by a path outside the repository, such
as an extra-dep pointing at a sibling checkout, `../haskoin-core`. Such a
path builds on the author's machine and nowhere else: CI checks out the
repository alone, and so does anyone who clones it. Pin a released version,
or a git commit, instead. The shared workflow runs it first; run it before
pushing to catch the mistake sooner.

### `drop-git-deps`

Takes the packages that `stack.yaml` pins from git out of Stack's snapshot
databases, so that the next build compiles them again:
`drop-git-deps stack --no-nix`. Stack names a package built from git by its
version, flags and dependencies, not by its commit, so the build of a new
pin has the name of the old one, and a package built against the old one is
taken as built: its library then asks for code that is gone, and the link
fails on an undefined symbol. The shared workflow runs it when it restores
a cache of another `stack.yaml.lock`; run it by hand when a build fails so
after a new pin.

### `stack-ci`

The commands of the build and test steps of the shared workflow (below),
one a step, so that the workflow and `ci-local` run the same ones:
`stack-ci --no-nix dependencies`, then `package`, `haddock` and `tests`
(and `apt`, of the step before). The first of the pair is
`--nix` or `--no-nix`, for Stack; `BENCH=true` adds the benchmarks to each
build, and `PACKAGES` names the Ubuntu packages of `apt`. Together the three
builds are the build of `stack build --test --haddock --no-haddock-deps`,
cut so that each shows its time. The `haddock` step runs Haddock every
time (`--force-dirty`): after a build without `--haddock`, Stack can take
the documentation of an earlier build as current and skip it. It configures
the package again, and GHC finds every module up to date. `tests` is
`haskell-dev test --no-build`: the built suite in several processes (8, or
the package's `test-jobs`, never more than the processors), and the failures
printed at the end. A package whose suite is not an hspec
suite named `spec` runs it in one process instead, as `stack build --test`
does.

### `ci-local`

Runs the jobs of the shared CI workflow (below) on this machine, to see a
branch pass or fail as CI would before any pull request exists, since the
workflow runs only on `master` and on pull requests:

```sh
ci-local --apt "libsecp256k1-dev pkg-config" --bench --docs \
  --line-length 120 --base origin/master ~/Source/haskoin-core
```

The options repeat the workflow's inputs (`--apt`, `--bench`, `--docs`,
`--line-length`, `--env`); `--job os` or `lines` runs one job, and
`--commit` tests a commit other than `HEAD`. `ci-local --help` lists them
all. A job of a package's own workflow, next to the call of the shared
one, calls scripts of the package; `--job script` runs them in the same
place, one step for each `--script`, from the root of the checkout, so
that the logic stays in the package and is written once:

```sh
ci-local --vm --job script --script scripts/pod-test \
  --script 'scripts/pod-test --system' ~/Source/haskoin-store
```

A script that needs systemd or `sudo`, as that one does, needs `--vm`:
the container has neither systemd nor root's Podman.

`ci-local` prints `PASS` or `FAIL` for each job, with its log, and exits
with 0 only if every job passed. Each step in a log starts with the time of day,
and a job ends with a line of the seconds of each step, such as
`Build the dependencies 410, Build the package 220, Run the tests 95`.

A job's output goes to its log and not to the terminal, so a run of
several jobs stays readable. `--follow` prints it on the terminal as well,
while it runs: with one job (`--job os`) it reads as the job's log on
GitHub does, and with several at once each line starts with the name of
its job. With `--vm` it also shows the progress of the first download of
the Ubuntu image, which is otherwise silent.

Each job runs on Ubuntu 26.04, as the workflow's runners do, in one of two
places:

- **A rootless Podman container** (the default), built from
  `ci-local.d/Containerfile`. Tests that start containers of their own then
  run Podman inside Podman, which needs `/dev/fuse`, `/dev/net/tun`, and the
  container's user namespace mapped to yours: the script passes those flags.
- **A QEMU/KVM machine** with `--vm`, from Ubuntu's cloud image checked
  against its published checksums. A GitHub runner is a virtual machine, so
  this is the closer replica: Podman is not nested. It needs `/dev/kvm`
  for your user, `qemu-system-x86_64`, `qemu-img` and `genisoimage`, and no
  root. One machine per job kind is kept, so its caches persist.

The `os` and `lines` jobs run at the same time, each in its
own container or machine; `--serial` runs them one after the other, for a
machine short of memory (two machines take `--vm-memory` each). Caches,
machines, checkouts and logs live in `~/.cache/ci-local` (or `--home DIR`).
Whole runs of `ci-local` wait for each other: a lock serialises them.

What it cannot replicate: the processor is this machine's, so code that
picks an implementation by processor features runs only the paths this
processor has; and a GitHub runner has more preinstalled than the workflow
names, which the image and the machine approximate with a list of packages.

## Shared CI workflow

`.github/workflows/haskell-stack.yml` is the CI of every package. A package
calls it from its own `.github/workflows/ci.yml`:

```yaml
name: CI

on:
  push:
    branches: [master]
  pull_request:
  workflow_dispatch:

jobs:
  stack:
    uses: jprupp/tools/.github/workflows/haskell-stack.yml@master
    with:
      apt-packages: libsecp256k1-dev pkg-config
```

It builds and tests the package once with Stack, against the C libraries
that Ubuntu packages, with `--no-nix`. It is the only battery
of this workflow: what is heavier, or repeats it in another setting (a
build with Nix, an install of containers), is run on one's own machine
before a release. The job builds the dependencies, the package and its
documentation in steps of their own, then runs the test suite in several
processes (`stack-ci`, as `haskell-dev test` does). It
builds the Haddock documentation, so broken markup fails CI, and runs
`check-stack-paths` first. A cache restored from another `stack.yaml.lock`
loses its packages from git first
(`drop-git-deps`). The cache of the build is kept per release of Ubuntu:
the GHC that Stack installs is set up for the linker it finds, and one set
up on 24.04 asks for `ld.gold`, which 26.04 does not install, so that Cabal
then reports every C library as missing.

| Input | Default | What it is |
| --- | --- | --- |
| `apt-packages` | none | Ubuntu packages that the build with the OS libraries needs, separated by spaces |
| `bench` | `false` | Compile the benchmarks too, without running them |
| `env` | none | Environment of the build and the tests, one `NAME=value` a line |
| `timeout-minutes` | `120` | Longest run of the job |
| `line-length` | `0` | Fail on an added line of this many characters or more (`check-long-lines`); `0`: no check |
| `docs-check` | `false` | Run the documentation check of `haskell-dev` after the tests |

The two checks are for a package that keeps those rules. `line-length` runs
as a job of its own, `No long line added`, which compares a pull request
with its base and a push with the commit before it; a push that makes a
branch has nothing to compare with and passes. `docs-check` fails on a
problem that `known-doc-problems.txt` does not list. It builds the library
once more, in the work folder of the documentation, which takes some
minutes.

The checks of the workflow appear on GitHub as the name of the caller's job
(`stack`), then the name of the job: `stack / Stack with OS libraries` and,
with `line-length`, `stack / No long line added`.

The workflow asks for a token that can only read the repository. The
actions of other parties than GitHub are pinned by commit, with their tag
in a comment: a tag can be moved to other code, a commit cannot. Move a pin
by hand to take a new release of such an action.

A change here reaches every package at its next run, since they call the
workflow at `master`: run a package's CI by hand (`workflow_dispatch`) after
changing it.

## License

[MIT](LICENSE)
