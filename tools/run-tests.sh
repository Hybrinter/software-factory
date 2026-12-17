# Runs every integration test target whose file name starts with one of the given
# prefixes: `unit`, `acc` (acceptance checks) or `prop` (property tests).
found=0
for prefix in "$@"; do
  for file in tests/"$prefix"_*.rs; do
    [ -e "$file" ] || continue
    found=1
    cargo test --quiet --test "$(basename "$file" .rs)" || exit 1
  done
done
[ "$found" = 1 ] || { echo "no test targets for: $*"; exit 5; }
