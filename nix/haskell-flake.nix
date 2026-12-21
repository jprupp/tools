# The flake of one Haskell package of jprupp's, built with nixpkgs' own
# Haskell set: the package (whose build runs its tests, as nixpkgs does), a
# check that builds it, and the development shell of `haskell-dev --nix`.
#
# A package's flake.nix calls it (README, "Nix flakes"):
#
#   outputs = { self, nixpkgs, tools }: tools.lib.haskellFlake {
#     inherit nixpkgs;
#     name = "nqe";
#     root = ./.;
#     library = [ ./src ];
#     tests = [ ./test ];
#   };
#
# Arguments:
#   nixpkgs    the nixpkgs flake of the package
#   name       the name of the package, and of its .cabal file in root
#              (or package.yaml there, when the .cabal file is missing)
#   root       the folder of the package (./.)
#   library    what the library reads besides the .cabal file and LICENSE
#   tests      what the tests read besides that
#   systems    the systems of the outputs
#   perSystem  pkgs -> what sets the package apart, all of it optional:
#     cabalArgs   what cabal2nix cannot name, such as a C library
#     overlay     final: prev: Haskell packages that nixpkgs lacks or has too old
#     cabalTools  hs -> the tools of build-tool-depends (hspec-discover)
#     shellTools  more programs for the development shell
#     shellLibraries  C libraries for the development shell (buildInputs)
#     testEnv     environment variables of the tests, set in their check
#                 phase and in the development shell
#     checkEnv    more of them, for the check phase only
#     packages    more outputs of `packages`
{ nixpkgs
, name
, root
, library ? [ ]
, tests ? [ ]
, systems ? [ "x86_64-linux" "aarch64-linux" ]
, perSystem ? (pkgs: { })
}:
let
  inherit (nixpkgs) lib;
  outputs = lib.genAttrs systems (system:
    let
      pkgs = nixpkgs.legacyPackages.${system};
      hl = pkgs.haskell.lib.compose;
      extra = {
        cabalArgs = { };
        overlay = final: prev: { };
        cabalTools = hs: [ ];
        shellTools = [ ];
        shellLibraries = [ ];
        testEnv = { };
        checkEnv = { };
        packages = { };
      } // perSystem pkgs;

      # Only what the build and the tests read, so that a change of the
      # README builds nothing
      cabalFile = root + "/${name}.cabal";
      packageFile = if builtins.pathExists cabalFile then cabalFile else root + "/package.yaml";
      librarySource = lib.fileset.unions ([ packageFile (root + "/LICENSE") ] ++ library);
      testSource = lib.fileset.toSource {
        inherit root;
        fileset = lib.fileset.unions ([ librarySource ] ++ tests);
      };

      exports = env: lib.concatStrings
        (lib.mapAttrsToList (var: value: "export ${var}=${value}\n") env);
      testEnvExport = exports extra.testEnv;

      # The test variables go into the check phase only when there are any,
      # so that a package without them builds as plain nixpkgs would
      own = final: prev: {
        ${name} = (if extra.testEnv == { } && extra.checkEnv == { } then lib.id else hl.overrideCabal (old: {
          preCheck = (old.preCheck or "") + testEnvExport + exports extra.checkEnv;
        })) (final.callCabal2nix name testSource extra.cabalArgs);
      };
      hs = pkgs.haskellPackages.extend (lib.composeExtensions extra.overlay own);

      # Cabal's configuration in the shell names no Hackage, so Cabal
      # downloads nothing: its one repository is a folder of the Nix store
      # with the source of each tool of build-tool-depends, which Cabal
      # builds itself.
      cabalRepository = pkgs.runCommand "cabal-repository" { nativeBuildInputs = [ pkgs.cabal-install ]; } ''
        mkdir "$out"
        ${lib.concatMapStrings (tool: ''
          cp ${tool.src} "$out/${tool.pname}-${tool.version}.tar.gz"
        '') (extra.cabalTools hs)}
        # Cabal writes the cache of the folder at its first use: here, while it can
        export HOME="$TMPDIR"
        printf 'repository nix-store\n  url: file+noindex://%s\n' "$out" > "$HOME/config"
        cabal --config-file="$HOME/config" list --simple-output > /dev/null
        test -e "$out/noindex.cache"
      '';
      shell = hs.shellFor {
        packages = p: [ p.${name} ];
        nativeBuildInputs = [ pkgs.cabal-install pkgs.hpack ] ++ extra.shellTools;
        buildInputs = extra.shellLibraries;
        shellHook = testEnvExport + ''
          export CABAL_CONFIG=${pkgs.writeText "cabal.config" ''
            repository nix-store
              url: file+noindex://${cabalRepository}
          ''}
        '';
      };
    in {
      packages = { ${name} = hs.${name}; default = hs.${name}; } // extra.packages;
      # `nix flake check` builds the package, so it runs the tests
      checks.default = hs.${name};
      devShells.default = shell;
    });
in {
  packages = lib.mapAttrs (_: s: s.packages) outputs;
  checks = lib.mapAttrs (_: s: s.checks) outputs;
  devShells = lib.mapAttrs (_: s: s.devShells) outputs;
}
