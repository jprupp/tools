{
  description = "jprupp's shared tools; lib.haskellFlake makes the flake of a Haskell package";

  outputs = { self }: {
    lib.haskellFlake = import ./nix/haskell-flake.nix;
  };
}
