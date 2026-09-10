//! Rust implementation of the `rust-add` Zsh builtin.
//!
//! The C adapter owns Zsh objects; this boundary passes only fixed-width values.

#[cfg(not(test))]
mod bridge;

/// Add two integers, reporting overflow without unwinding into Zsh.
pub fn add(left: i64, right: i64) -> Option<i64> {
    left.checked_add(right)
}

/// Called by the C adapter. Returns 0 on success, 1 on overflow, 2 on panic.
///
/// # Safety
/// `output` must point to a writable, aligned `i64` for the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn zsh_rust_add(left: i64, right: i64, output: *mut i64) -> i32 {
    match std::panic::catch_unwind(|| add(left, right)) {
        Ok(Some(value)) => {
            // SAFETY: the adapter supplies a pointer to its local int64_t.
            unsafe { output.write(value) };
            0
        }
        Ok(None) => 1,
        Err(_) => 2,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn signed_values_and_overflow() {
        assert_eq!(add(-7, 12), Some(5));
        assert_eq!(add(i64::MAX, 1), None);
        assert_eq!(add(i64::MIN, -1), None);
        assert_eq!(add(i64::MIN, i64::MAX), Some(-1));
    }
}
