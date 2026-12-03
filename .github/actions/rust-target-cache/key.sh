set -euo pipefail

case "$MODE" in
	restore | save) ;;
	*) echo "::error::Unknown target cache mode $MODE; use restore or save" >&2; exit 2 ;;
esac

digest() { sha256sum | cut -c1-16; }
version=$(rustc -V)
toolchain=$({ printf '%s\n' "$version"; cat rust-toolchain.toml rust-toolchain 2>/dev/null || true; } | digest)
lock=$({ cat Cargo.lock 2>/dev/null || true; } | digest)
family="$PREFIX-$RUNNER_OS-$toolchain-"
printf 'family=%s\nkey=%s%s\n' "$family" "$family" "$lock" >>"$GITHUB_OUTPUT"
