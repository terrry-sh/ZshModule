#!/usr/bin/env zsh
emulate -LR zsh
setopt ERR_EXIT NO_UNSET
module_path=("$1")

fail() { print -u2 -r -- "FAIL: $*"; exit 1 }
expect_failure() {
    if "$@" >/dev/null 2>&1; then
        fail "unexpected success: $*"
    fi
}

# Repeat in the same shell to exercise actual unload/reload behavior.
for round in 1 2; do
    zmodload rustdemo
    [[ $(whence -w rust-add) == 'rust-add: builtin' ]] || fail registration
    [[ $(rust-add 20 22) == 42 ]] || fail addition
    [[ $(rust-add -7 12) == 5 ]] || fail signed-input
    [[ $(rust-add -9223372036854775808 9223372036854775807) == -1 ]] || fail boundaries
    expect_failure rust-add 9223372036854775807 1
    expect_failure rust-add -9223372036854775808 -1
    expect_failure rust-add 9223372036854775808 0
    expect_failure rust-add nope 1
    expect_failure rust-add ' 1' 2
    expect_failure rust-add 1
    expect_failure rust-add 1 2 3
    zmodload -F rustdemo -b:rust-add
    [[ $(whence -w rust-add) != 'rust-add: builtin' ]] || fail disable
    zmodload -F rustdemo +b:rust-add
    [[ $(rust-add 1 2) == 3 ]] || fail reenable
    zmodload -u rustdemo
    [[ $(whence -w rust-add) != 'rust-add: builtin' ]] || fail unload
    if zmodload -e rustdemo; then
        fail module-still-loaded
    fi
done
print 'Module integration tests passed.'
