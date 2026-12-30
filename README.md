# tools

Scripts for the Haskell packages of [jprupp](https://github.com/jprupp) on
GitHub, such as haskoin-core and haskoin-store. Each works on the git
repository of the directory it is run from, so one copy serves every package.
Their readers are the maintainers of those packages. The daily tool is
[`haskell-dev`](#haskell-dev); the release tool is
[`haskell-release`](#haskell-release).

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
| `haskell-release` | bash, Python 3.11 or later (`tomllib`) | `stack`, `curl`, `tar` |
| `haskell-format` | bash | `ormolu`, `hpack` |
| `check-long-lines`, `check-test-timing` | Python | `git` |
| `check-stack-paths`, `drop-git-deps`, `stack-ci` | bash | `stack` |
| `workspace-siblings` | bash | `git` |
| `stack-deps-fingerprint` | bash | `find`, `sha256sum` |
| `prune-caches` | Python 3, standard library only | `gh`, logged in |
| `ci-local` | bash, Python | `podman` (or `qemu` and `genisoimage` with `--vm`), `rsync`, `flock` |

## The packages they expect

One package at the root of its repository, described by `package.yaml`
(hpack) and released with [Stack](https://haskellstack.org) from the branch
`master`, which is on GitHub as `origin`. Its `CHANGELOG.md` has a heading for
each version, `## [1.2.3]` or `## 1.2.3`, followed by anything.

The build files are not in the package. The packages of Haskoin are built
together, by the one `stack.yaml` and the one Nix flake of their workspace,
[jprupp/haskoin](https://github.com/jprupp/haskoin), which has each of them as a
submodule in `repos/`. Work on a package in its folder there: Stack finds the
`stack.yaml` above it, and these scripts name the package to Stack, so that it
does not build them all. A package with a `stack.yaml` or a flake of its own is
built with that.

`haskell-dev` expects more: the library in `src`, the programs in `app`, and
the tests in one [hspec](https://hspec.github.io/) suite named `spec`.

## Scripts

### `haskell-dev`

The loop of work on the code between two commits: build, test and check the
documentation, each much faster than the plain Stack command. Build in the Nix
development shell (`builder = "nix"`, or `--nix`) and run one pass of
`haskell-dev test` there. The suites of Stack, of plain Cabal and of `nix build`
run only before a release. `haskell-dev` changes nothing in what is released:
`stack build`, `stack test` and `stack bench` still build with optimisation.

The packages have no CI on GitHub: a change is ready when `haskell-dev test` and
`haskell-dev docs` pass on one's own computer.

```sh
haskell-dev build                   # build the package and its tests
haskell-dev test                    # build, then run every test
haskell-dev test --nix              # build with Cabal in the flake's shell (see below)
haskell-dev test Psbt Block         # the specs whose module name has a word
haskell-dev test --match "/Haskoin.Block/asert/"
haskell-dev test --release          # the same tests on the build that is released
haskell-dev test --no-build --stack-option=--no-nix   # the suite as built, no build
haskell-dev docs                    # build the documentation and check it
```

- **`build`** compiles without optimisation, eight modules at a time, much
  faster than `stack build --test`. Do not mix it with a plain `stack build` in
  one folder. Stack does not see the change of flags: if no source changed
  since the other kind of build, it builds nothing and keeps the objects of
  the other flags, so a `stack build --test` right after `haskell-dev build`
  gives code without optimisation. That matters only to what runs from that
  folder, such as the tests; a package that depends on this one builds its own
  copy. After the next change to a source, GHC sees the flags differ and
  compiles everything again. Never time code with `haskell-dev`: a benchmark
  needs `stack bench`, which compiles with optimisation.
- **`test`** runs the test binary as several processes at once, each on its
  share of the specs, and reports them as one run. It starts first the shares
  that took longest last time. Each process has a temporary folder of its own
  (`TMPDIR`). A test that cannot get the program it needs from
  [testbed](https://github.com/jprupp/testbed) fails (`TESTBED_NO_SKIP=1`; set it
  empty to let such tests be pending). `--seed` runs a failure again, `--jobs` sets how many processes
  run (without it: 8, or the package's `test-jobs`, never more than the
  processors), and `--match` runs the tests of a path in one process, with the
  usual output of hspec.
  - `--release` runs the same shares on the build that is released (that of
    `stack test`, with optimisation), in a work folder of its own,
    `.stack-work-release`, so that the development build stays valid. Add that
    folder to `.gitignore`. Use it before a release or a deployment: some faults
    show only with optimisation, and the times of that build are the real ones.
    It takes minutes to build where the other takes seconds.
  - `--no-build` builds nothing and runs the suite as it was built last, found
    with `stack path --dist-dir` in the work folder (that of `--release` with
    it). CI runs it after its own `stack build --test --no-run-tests`.
  - Each `--stack-option` goes to every call of Stack, before its command, as in
    `--stack-option=--no-nix` for a build made as CI does.
- **`docs`** builds the Haddock documentation in a work folder of its own,
  `.stack-work-docs`, so that the build of `haskell-dev build` stays valid, and
  checks it, failing when the check finds something. Add the folder to
  `.gitignore`.
  - `--no-build` builds nothing: it checks the documentation of the build in
    the usual work folder, `.stack-work`, reading what Haddock printed from
    `.stack-work/haddock-output.txt` (which `stack-ci haddock` writes) and the
    pages from that folder. It stops with an error that names the file when it
    is missing. CI runs it after its one documentation build. Only with the
    builder Stack: Nix and Cabal refuse it. `--stack-option` is as for `test`.

**With Cabal.** With `builder = "cabal"` in `haskell-dev.toml`, or `--cabal`,
`cabal build`, `cabal list-bin` and `cabal haddock` do the work, in the folders
`dist-haskell-dev` (`-release` for `test --release`, `-docs` for `docs`), which
git should ignore. It writes the `.cabal` file from `package.yaml` first with
the `hpack` of the `PATH`, as Stack would (git keeps the `.cabal` file too). The
tests and the documentation check are the same. Any value of `builder` other
than `stack`, `nix` or `cabal` is an error.

**With Nix.** With `builder = "nix"`, or `--nix`, the Cabal commands run in the
development shell of the package (`nix develop --command cabal ...`), in the
folders `dist-haskell-dev-nix` (`-nix-release`, `-nix-docs`), and the tests run
with that shell's environment (so variables and tools from `shellHook`, such as
`HASKOIN_TEST_*`, apply to every test process). Stack is
not used; `--stack` takes it back for one command. Cabal compiles only the
modules that changed. The flake is the package's own, or else that of the
workspace that has the package as a submodule; `HASKELL_DEV_WORKSPACE` names
the folder of another workspace, for a checkout of the package outside it. The
flake must have `devShells.<system>.default`, and that of a workspace
`devShells.<system>.NAME` for each package: GHC with the dependencies of the
package and of its tests from the flake's own package set (`shellFor`),
`cabal-install` and `hpack`, and a `CABAL_CONFIG` whose one repository is a
folder of the Nix store with the sources of the `build-tool-depends` tools
(hspec-discover), which Cabal builds itself. Every dependency comes from the
shell and the flake's binary caches, never from Hackage. If the flake has no
such shell, `haskell-dev` says what to add and stops. Before a build it writes
the `.cabal` file from `package.yaml` with the shell's hpack, as Stack would
(git keeps the `.cabal` file, see below), and it stops on a source file that git
does not know, since Nix sees only what git tracks (`git add -N FILE` is
enough). `nix build` of the flake stays the build of the whole package, with its
tests, in Nix's sandbox: a check before a release, not for every push.

**The documentation check.** Haddock prints hundreds of warnings about the
names of the dependencies, whose documentation is not built here, and a warning
about a comment of the package is lost among them. The check keeps only the
warnings about the package: a name that is out of scope or ambiguous, a link to
a name that its module does not export, a module exported without
documentation. A name of a dependency's module is left out even when its module
name starts like one of the package's. The check adds three mistakes that
Haddock does not report:

- a link that leads nowhere, such as a word in double quotes that is not the
  name of a module of the package or of one of its dependencies (Stack lists
  the dependencies and `ghc-pkg` their modules; the Cabal and Nix builders read
  `plan.json`);
- `t'Name'` or `v'Name'` written right after a character that is no space, as
  in `(t'Name')`: the page shows the letter;
- a path written with plain slashes, as `m/44'/0'`: the page shows the text
  between two slashes in italics. Write a slash as `\/` in a comment.

**Known problems.** A package with old problems can list them in
`known-doc-problems.txt`, at the root of its repository, one per line as the
check prints them (lines that start with `#` are comments). The check then
fails only on a problem the file does not list, and says which listed problems
are gone, so that the file loses them as they are fixed. Two problems are the
same when only their line number differs. To write the file, keep the lines
that the check prints after `Documentation check:`, without their indentation,
while there is no such file:

```sh
haskell-dev docs | sed -n '/^Documentation check/,$p' | tail -n +2 \
  | sed 's/^  //' > known-doc-problems.txt
```

Without the file, the check fails on any problem.

**Settings.** What sets a package apart is in `haskell-dev.toml`, at the root of
its repository. The file and each setting are optional. `slow-specs` and
`generated-modules` are lists of patterns for module names, where `*` stands
for any text:

```toml
# The spec modules that take most of the time of the tests
slow-specs = ["Haskoin.Block", "*.Regtest.*"]

# The modules whose declarations a tool generates
generated-modules = ["Haskoin.Wallet.Schema.V*"]

# The test processes run at once
test-jobs = 16

# The builder of the package, in place of Stack
builder = "nix"

# Warnings are errors in the build
werror = true
```

- **`slow-specs`**: each group of these spec modules is a share of its own, so
  that the processes share the slow modules evenly. Every other module is one
  share. Name a module only if its groups can run at the same time. Without
  `slow-specs` the run lasts as long as the slowest module.
- **`generated-modules`**: the documentation check leaves out the links without
  a destination in these modules. Haddock has no place in a page for some names
  that generated code refers to, as with a schema of persistent.
- **`builder`**: `stack`, `nix` or `cabal`. The flags `--stack`, `--nix` and
  `--cabal` override it.
- **`test-jobs`**: how many test processes run at once when `--jobs` is not
  given, in place of 8. The right count belongs to the package: tests that
  mostly wait (on nodes in containers, say) gain from more processes than the
  machine has cores, and tests that compute gain nothing past them. Measure the
  whole run with a few `--jobs` values and write down the best. It is never more
  than the processors, so that the same file serves a workstation and a small
  server; `--jobs` is taken as given.
- **`line-length`**: the number of characters that every added line must stay
  under, such as `120`; left out, there is no check. `haskell-dev docs`, and
  `haskell-dev test` when it runs every spec, first fail on a longer line that
  `origin/master` does not have ([`check-long-lines`](#check-long-lines)).
- **`test-timing`**: `true` to be warned, in the same runs, of a sleep or a clock
  read that the change adds to a test ([`check-test-timing`](#check-test-timing)).
- **`werror`**: `true` or `false` (default `false`; a text such as `"true"` is
  refused). When on, `build` and `test` (`--release` too) add
  `--ghc-options=-Werror` to every build call of the run, with each builder, so
  that a warning in the package fails the build. It reaches the package's own
  components only, never its dependencies, and `docs` is unchanged. Which
  warnings exist stays in `package.yaml`. Keep `-Werror` out of `package.yaml`
  itself: a newer GHC adds warnings, and the published package would stop
  building for its users. A build folder made without the option is not
  compiled again while no source changes (`.stack-work`, `dist-haskell-dev*`):
  delete it once after switching on, or the first build may pass on old objects.

### `haskell-release`

Releases the version in `package.yaml` to Hackage, with its documentation. Bump
the version, write its CHANGELOG entry, commit and push, then run it. It stops
at the first step that fails, and tags and uploads only after everything else
has worked:

1. checks that the branch is `master`, that nothing is uncommitted (untracked
   files included), that `master` is the same commit here and on `origin`, that
   this commit is signed, that `CHANGELOG.md` has an entry for the version, and
   that no tag `v<version>` is on another commit or unsigned, here or on
   `origin`;
2. builds the package and runs its tests;
3. builds the source archive, which runs Cabal's check;
4. builds the documentation archive for Hackage, without the documentation of
   internal libraries;
5. runs the repository's hooks of `release.d/before-tag`, if it has any;
6. tags the commit `v<version>`, signed, and pushes the tag;
7. uploads the package to Hackage, then its documentation;
8. runs the repository's hooks of `release.d/after-upload`.

**A release that stopped halfway** is run again and goes on from where it
stopped. A tag `v<version>` already on this commit, here or on `origin`, is kept;
a version that Hackage already has is not uploaded again, only its
documentation; a hook that ended well for this commit is not run again. Hackage
checks the password at the upload, after the tag exists, so a wrong password
costs a second run and nothing else. A tag `v<version>` on another commit stops
the release: that version was released from other code, or the tag is a mistake
to remove by hand.

**Nothing unsigned is released.** Set git to sign (`user.signingkey`, and
`gpg.format` for an SSH key). The commit, and a tag of an earlier run, must pass
`git verify-commit` and `git verify-tag`, so the public key of whoever made them
must be on this computer. For a commit that a button of GitHub made, that is the
key at <https://github.com/web-flow.gpg>.

**Options.**

- `--branch=NAME` releases from that branch where the steps say `master`: a
  branch that keeps an older line of versions alive, for a fix to a version
  that `master` has left behind. The branch must be on `origin`.
- `--dry-run` stops after step 5 and says where the two archives are. It runs
  the hooks of `release.d/before-tag` and no other. The checks of git still stop
  it; those of the version only warn, so that it can be tried before the
  version is bumped.
- `--again` forgets which hooks ended well and runs every hook again.
- `--account=FILE` names the Hackage account file (see below).

**Hooks.** A release may be more than Hackage: tests too long for every commit,
packages of other kinds to build, sign and publish. That work belongs to the
repository, as programs that also run without this script; the script runs
them in their place, so that one command does the whole release. A repository
without a folder `release.d` releases as before.

- `release.d/before-tag/*` run after the archives are built and before the tag
  exists. They hold what must be true for the release to happen: long tests,
  the builds of what is published later, a check that the keys to sign with are
  there. They publish nothing, and do the same in a dry run. One that fails
  stops the release with nothing published.
- `release.d/after-upload/*` run after Hackage has the package and its
  documentation. They publish elsewhere.

Every file of those two folders is a hook and must be executable; notes go in
`release.d` itself. A file that cannot run stops the release before anything is
built. The hooks of a folder run one at a time, in the order of their names
(`10-tests` before `20-packages`), from the root of the repository, with
nothing on their standard input and without the Hackage account in their
environment. Each gets:

| Variable | What it holds |
| --- | --- |
| `RELEASE_NAME`, `RELEASE_VERSION` | the package and its version |
| `RELEASE_TAG` | the tag, `v<version>` |
| `RELEASE_COMMIT` | the commit released, in full |
| `RELEASE_SDIST` | the source archive that goes to Hackage |
| `RELEASE_WORK` | a folder that stays between the runs of one release |

`RELEASE_WORK` is where hooks hand files to each other: a before-tag hook builds
a package there, and an after-upload hook signs and publishes it.

A hook that ended well is noted for this package, version and commit, under
`~/.local/state/haskell-release` (or `$XDG_STATE_HOME`), and the next run skips
it. So a release whose third after-upload hook failed starts again from that
hook, without the hours of tests before it, and a dry run on the commit that is
then released has done the before-tag hooks already. A hook must therefore
stand being run twice, which happens after it failed, and must leave the
working tree as it found it: what it writes goes to `RELEASE_WORK`, or where
git ignores it. A hook that leaves a file in the tree, or moves the branch,
stops the release before the tag.

**Internal libraries.** Cabal names the Hoogle file of an internal library
`<package>:<library>.txt`, and Hackage refuses a documentation archive with a
colon in a file name, so `stack upload --documentation` fails for such a
package. The script leaves those directories out and uploads the archive
itself. A package without internal libraries is uploaded unchanged.

**Hackage account.** At the start, before it builds anything, the script asks
at the terminal for the username and the password (without echo), so that a
release with hours of hooks then runs unattended. It asks nothing in a dry run,
nor when `HACKAGE_USERNAME` and `HACKAGE_PASSWORD` are set, or `HACKAGE_KEY` (an
API token of Hackage); it stops when they are not set and there is no terminal.

If the file `~/.config/haskell-release/hackage.toml` exists (under
`XDG_CONFIG_HOME` when that is set; it may be a link to a file kept elsewhere),
or `--account=FILE` names another, the script reads the account from it and asks
nothing. The file is strict TOML with a table `["hackage.haskell.org"]` holding
`token`, or `username` and `password` (the token wins when both are there), and
must be mode 600 or 400, or the release stops before it builds anything. The
script never reads Stack's saved account
(`~/.stack/upload/credentials.json`) and does not save the password: set
`save-hackage-creds: false` in `~/.stack/config.yaml` so that Stack does not
either. The password goes to curl on its standard input, never on a command
line.

**Jobs.** `JOBS` sets how many packages Stack builds at once, 2 by default.

### The `.cabal` file is generated and committed

`package.yaml` is the one source; the `.cabal` file is written from it by hpack
and committed, so that Stack does not warn about git dependencies without a
`.cabal` file. A committed one can go stale (haskoin-core #519: Stack, which
reads `package.yaml`, stayed green while the Nix build, which read the old
`.cabal`, broke), so the shared CI workflow has a check, "Cabal file matches
package.yaml": after Stack's build it fails when a `.cabal` file differs from
what hpack wrote or is missing beside a `package.yaml`. Stack runs hpack before
each build; `haskell-dev --nix` and `--cabal` run `hpack` first; `haskell-release`
goes through `stack sdist` and `stack upload`. Commit the `.cabal` file that
hpack writes with every change of `package.yaml`.

### `haskell-format`

Formats every Haskell file that git tracks with
[ormolu](https://github.com/tweag/ormolu), in place. Arguments go to ormolu:
`haskell-format --mode check` checks without changing anything. It writes the
`.cabal` file with `hpack` first, since ormolu reads the default extensions from it.

### `check-long-lines`

Fails if the files checked out add a line that is too long, committed or not,
compared with a base commit. `haskell-dev` runs it for a package that sets
`line-length`. By hand: `check-long-lines origin/master`, or
`check-long-lines BASE 100 '*.hs'` for another limit and other files. The
default limit is 120 characters, applied to `*.hs`, `*.yaml` and
`*.md`. Only added lines count, so a package with long lines from before can
take the check. A line with a URL, or a row of a Markdown table (in a Markdown
file, or in the Markdown of a YAML file such as an OpenAPI description), is left
out: neither can be split. A file that hpack writes from `package.yaml`, such as
the `.cabal` file of a package, is left out too: `package.yaml` is checked. Inside GitHub Actions each long line is an error
annotation on its file.

### `check-test-timing`

Warns if the files checked out add a sleep or a clock read to a test, committed or
not, compared with a base commit. `haskell-dev` runs it for a package that sets
`test-timing`. By hand: `check-test-timing origin/master`. It looks at the `.hs`
files under a directory named `test`, `tests`, `spec` or `test-suite` (other
git pathspecs can follow the base) for `threadDelay`, `registerDelay`,
`getCurrentTime`, `getMonotonicTime`, `getMonotonicTimeNSec`, `getPOSIXTime`,
`getSystemTime` and `diffUTCTime`. A test takes its verdict from events; where
no event can be hooked it polls with a backoff of tens to hundreds of
milliseconds, in the one module per package whose file name ends in
`Backoff.hs`, which is left out. `timeout` is allowed, as a backstop. Only added
lines count; comments on one line and strings do not. Inside GitHub Actions each
line is a warning annotation. It never fails: sleeps are to be avoided, not
forbidden.

### `check-stack-paths`

Fails if `stack.yaml` names a package by a path outside the repository, such as
an extra-dep pointing at a sibling checkout, `../haskoin-core`. Such a path
builds on the author's machine and nowhere else: CI checks out the repository
alone, and so does anyone who clones it. Pin a released version or a git
commit instead. The shared workflow runs it first; run it before pushing to
catch the mistake sooner.

### `drop-git-deps`

Takes the packages that `stack.yaml` pins from git out of Stack's snapshot
databases, so that the next build compiles them again:
`drop-git-deps stack --no-nix`. Stack names a package built from git by its
version, flags and dependencies, not by its commit, so the build of a new pin
has the name of the old one, and a package built against the old one is taken as
built: its library then asks for code that is gone, and the link fails on an
undefined symbol. Run it by hand when a build fails so after a new pin.

`drop-git-deps --if-changed stack --no-nix` drops them only when a pin changed.
`~/.stack/jprupp-git-pins` records the name and commit of each git pin, from
`stack.yaml` and `stack.yaml.lock` together; with the same pins as the record
nothing is dropped, with other pins or no record every package from git is
(all or nothing: they depend on each other). `drop-git-deps --record` writes
the record, after a build of the dependencies has passed, so that a run that
fails first does not hide a pin change from the next one. The shared workflow
runs both on every run.

### `stack-deps-fingerprint`

Prints one hash of what the dependency cache holds: the package entries of the
snapshot databases of `~/.stack` (`stack-deps-fingerprint [STACK-ROOT]`), the
compilers that Stack installed, and the record of `drop-git-deps`. The shared
workflow takes it before and after the build of the dependencies, and saves the
dependency cache only when the two differ.

### `prune-caches`

Deletes the old caches of the shared workflow, from your own computer: a
reusable workflow cannot raise the permissions of its caller, and deleting a
cache needs `actions: write`, which would stop the CI of every package that sets
`permissions: contents: read`. It uses your `gh` login.

```sh
prune-caches --dry-run    # the plan, nothing deleted
prune-caches              # the same, deleting
```

The repositories are the line `REPOS=jprupp/haskoin-store jprupp/haskoin-core ...`
of `~/.config/prune-caches.conf` (`--repo OWNER/NAME` instead of it). Add a
repository when its CI first calls the shared workflow. For each one it deletes,
by cache id, all but the newest of each ref and each name prefix
(`stack-deps-OS-SNAPSHOT-`, `stack-work-plain-OS-SNAPSHOT-`,
`stack-work-werror-OS-SNAPSHOT-`); every cache of a pull request that is closed
or merged; and the one-archive caches of the earlier workflow (`stack-os-...`,
`stack-werror-os-...`) once a `stack-deps-` cache exists on the default branch.
Any other key is left alone.

To run it every week, install the user timer from `systemd/` (change the path in
`ExecStart` if the repository is not in `~/Source/tools`):

```sh
mkdir -p ~/.config/systemd/user
cp systemd/prune-caches.service systemd/prune-caches.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now prune-caches.timer
```

### `stack-ci`

The commands of the build and test steps of the [shared workflow](#shared-ci-workflow),
one for each step, so that the workflow and `ci-local` run the same ones:

```sh
stack-ci --no-nix dependencies   # then: package, haddock, tests (and apt, the step before)
```

The first argument is `--nix` or `--no-nix`, for Stack. `BENCH=true` adds the
benchmarks to each build, `WERROR=true` adds `--ghc-options=-Werror` to each
build (the same in every step, or Stack configures the package again), and
`PACKAGES` names the Ubuntu packages of `apt`.
Together the three builds are the build of
`stack build --test --haddock --no-haddock-deps`, cut so that each shows its
time. The `haddock` step runs Haddock every time (`--force-dirty`), because
after a build without `--haddock` Stack can take the documentation of an earlier
build as current and skip it. It also writes what Stack and Haddock print to
`.stack-work/haddock-output.txt` (still showing it), after deleting that file and
the pages of the package, which Haddock never removes: the documentation check
reads them (`haskell-dev docs --no-build`), so a job builds the documentation
once. `prune-work` is the step before the work folder is saved: it deletes the
install folders of other builds from the `.stack-work/install` next to the
`stack.yaml` and prints the sizes
of what stays. `tests` is `haskell-dev test --no-build`: the
built suite in several processes (8, or the package's `test-jobs`, never more
than the processors), with the failures printed at the end. A package whose
suite is not an hspec suite named `spec` runs it in one process instead, as
`stack build --test` does.

### `workspace-siblings`

Fetches the packages that a package is built with, for a job that has checked
out the workspace and, in `repos/NAME`, the package:

```sh
workspace-siblings haskoin-store   # from the root of the workspace
```

They are the other packages on the list of the workspace's `stack.yaml`, each
at the newest commit of its default branch and not at the commit that the
workspace has. A change across packages is merged from the leaves up, so each
package is tested with what was merged before it; the workspace moves last, and
its own CI builds the commits that it has. A package with a `stack.yaml` of its
own gets nothing.

### `ci-local`

Runs the jobs of the [shared CI workflow](#shared-ci-workflow) on this machine,
to see a branch pass or fail as CI would before any pull request exists (the
workflow runs only on `master` and on pull requests):

```sh
ci-local --apt "libsecp256k1-dev pkg-config" --bench --docs \
  --line-length 120 --base origin/master ~/Source/haskoin-core
```

The options repeat the workflow's inputs (`--apt`, `--bench`, `--werror`, `--docs`,
`--line-length`, `--env`); `--job os` or `lines` runs one job, and `--commit`
tests a commit other than `HEAD`. The package is built in a checkout of the
workspace, as the workflow does; `--workspace` names another than the public
one, to try a change of its `stack.yaml`. `ci-local --help` lists them all. A package's
own workflow may call scripts of the package next to the shared one; `--job
script` runs them in the same place, one step for each `--script`, from the
root of the package, so that the logic stays in the package and is written
once:

```sh
ci-local --vm --job script --script scripts/pod-test \
  --script 'scripts/pod-test --system' ~/Source/haskoin-store
```

A script that needs systemd or `sudo`, as that one does, needs `--vm`: the
container has neither systemd nor root's Podman.

`ci-local` prints `PASS` or `FAIL` for each job, with its log, and exits with 0
only if every job passed. Each step in a log starts with the time of day, and a
job ends with a line of the seconds of each step, such as
`Build the dependencies 410, Build the package 220, Run the tests 95`. A job's
output goes to its log and not to the terminal, so a run of several jobs stays
readable. `--follow` prints it on the terminal as well, while it runs: with
several jobs at once each line starts with the name of its job. With `--vm` it
also shows the progress of the first download of the Ubuntu image, which is
otherwise silent.

Each job runs on Ubuntu 26.04, as the workflow's runners do, in one of two
places:

- **A rootless Podman container** (the default), built from
  `ci-local.d/Containerfile`. Tests that start containers of their own then run
  Podman inside Podman, which needs `/dev/fuse`, `/dev/net/tun`, and the
  container's user namespace mapped to yours: the script passes those flags.
- **A QEMU/KVM machine** with `--vm`, from Ubuntu's cloud image checked against
  its published checksums. A GitHub runner is a virtual machine, so this is the
  closer replica: Podman is not nested. It needs `/dev/kvm` for your user,
  `qemu-system-x86_64`, `qemu-img` and `genisoimage`, and no root. One machine
  per job kind is kept, so its caches persist.

The `os` and `lines` jobs run at the same time, each in its own container or
machine; `--serial` runs them one after the other, for a machine short of
memory (two machines take `--vm-memory` each). Caches, machines, checkouts and
logs live in `~/.cache/ci-local` (or `--home DIR`). Whole runs of `ci-local`
wait for each other: a lock serialises them.

What it cannot replicate: the processor is this machine's, so code that picks an
implementation by processor features runs only the paths this processor has; and
a GitHub runner has more preinstalled than the workflow names, which the image
and the machine approximate with a list of packages.

## Shared CI workflow

Our own packages do not use it: they are checked with `haskell-dev`, on one's own
computer. `.github/workflows/haskell-stack.yml` stays for the packages of others
that call it, with the scripts that serve it alone (`stack-ci`,
`workspace-siblings`, `drop-git-deps`, `stack-deps-fingerprint`, `ci-local` and
`prune-caches`). A package calls it from its own `.github/workflows/ci.yml`:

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

It checks out the workspace, jprupp/haskoin, puts the package in its folder
`repos/NAME`, fetches the packages next to it (`workspace-siblings`) and works in
that folder, so that the one `stack.yaml` builds the package. A package that has a
`stack.yaml` is built with its own.

It builds and tests the package once with Stack, against the C libraries that
Ubuntu packages, with `--no-nix`. It is the only test run of this workflow: what
is heavier, or repeats it in another setting (a build with Nix, an install of
containers), is run on one's own machine before a release. The job runs
`check-stack-paths` first, then builds the dependencies, the package and its
documentation in steps of their own (so broken markup fails CI), then runs the
test suite in several processes (`stack-ci`, as `haskell-dev test` does).

**Two caches**, each named by the release of Ubuntu and the snapshot of
`stack.yaml` (a new snapshot starts both from nothing):

- The dependencies, `~/.stack` (GHC, the index of Hackage, the built
  dependencies, packages from git too): `stack-deps-OS-SNAPSHOT-RUN-ATTEMPT`.
  The newest is restored, and a new one is saved right after the build of the
  dependencies, only when that build changed what the cache holds
  (`stack-deps-fingerprint`), by a pull request too. A later failure of the job
  does not lose it. The size of each folder is printed before the save.
- The build of the package and of those next to it, their `.stack-work` and that of the
  workspace (with the Haddock output and the
  times of the last test run): `stack-work-plain-OS-SNAPSHOT-COMMIT`, or
  `stack-work-werror-...` with `werror`. The one of the commit, or else the
  newest, is restored; one is saved at the end of every run that is not a pull
  request, when the package was built, even if a later step failed, unless the
  cache of this very commit was restored. The install folders of other builds are
  deleted first (`stack-ci prune-work`).

The packages from git are dropped only when a pin changed
(`drop-git-deps --if-changed`): a cache restored from another pin can hold them
built at another commit, under the names of the new ones. The old caches are not
deleted by the workflow, which has no permission for that: run
[`prune-caches`](#prune-caches). The caches are per release of Ubuntu: the GHC
that Stack installs is set up for the linker it finds, and one set up on 24.04
asks for `ld.gold`, which 26.04 does not install, so that Cabal then reports
every C library as missing. The first run of a repository after this change
starts with no cache.

| Input | Default | What it is |
| --- | --- | --- |
| `apt-packages` | none | Ubuntu packages that the build with the OS libraries needs, separated by spaces |
| `bench` | `false` | Compile the benchmarks too, without running them |
| `werror` | `false` | Build with `-Werror`, so that a warning in the package fails the build; its build cache is named `stack-work-werror-...` |
| `env` | none | Environment of the build and the tests, one `NAME=value` per line |
| `timeout-minutes` | `120` | Longest run of the job |
| `line-length` | `0` | Fail on an added line of this many characters or more (`check-long-lines`); `0`: no check |
| `test-timing` | `false` | Warn on a sleep or clock read added to the tests (`check-test-timing`) |
| `docs-check` | `false` | Run the documentation check of `haskell-dev` after the tests |
| `tools-ref` | `master` | Branch or commit of jprupp/tools whose scripts the jobs use. To try a branch of this repository, name it twice: in `uses: ...@BRANCH` and here |
| `workspace-ref` | `master` | Branch or commit of jprupp/haskoin whose `stack.yaml` builds the package |

`werror` is for a package that builds without warnings: it passes
`--ghc-options=-Werror` to the builds of `stack-ci`, to the package's own
components only. With it the build cache of the package has its own name, so that
its first run is a clean build and the cache never holds objects compiled
without the option; the dependency cache is the same with or without it. Set `werror = true` in `haskell-dev.toml` too,
so that the development build agrees. `-Werror` is not put in the package, so
the package published on Hackage is unchanged.

The checks are for a package that keeps those rules. `line-length` runs as a
job of its own, `No long line added`, which compares a pull request with its
base and a push with the commit before it; a push that makes a branch has
nothing to compare with and passes. `docs-check` fails on a problem that
`known-doc-problems.txt` does not list. It builds nothing: it reads the one
documentation build of the job, that of the step before the tests.

The checks appear on GitHub as the name of the caller's job (`stack`), then the
name of the job: `stack / Stack with OS libraries` and, with `line-length`,
`stack / No long line added` and, with `test-timing`, `stack / No sleep added to tests`.

The workflow asks for a token that can only read the repository. Actions of
parties other than GitHub are pinned by commit, with their tag in a comment: a
tag can be moved to other code, a commit cannot. Move a pin by hand to take a
new release of such an action.

A change here reaches every package at its next run, since they call the
workflow at `master`: run a package's CI by hand (`workflow_dispatch`) after
changing it.

## Tests

The scripts are checked on one's own computer, before a push:

```sh
python3 -m unittest discover -s tests
nix run nixpkgs#shellcheck -- haskell-release haskell-format check-stack-paths stack-ci workspace-siblings \
  drop-git-deps stack-deps-fingerprint ci-local ci-local.d/steps/job.sh
nix run nixpkgs#actionlint       # after a change of the shared workflow
```

## License

[MIT](LICENSE)
