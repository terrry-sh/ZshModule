//! All unsafe operations are isolated at the explicit, version-pinned Zsh ABI.
use rzsh_core::editor::{Host, ReadResult};
use std::{
    cell::RefCell,
    ffi::{CStr, c_char, c_int},
    panic::{AssertUnwindSafe, catch_unwind},
};
thread_local! {static RESULT:RefCell<Vec<u8>>=const{RefCell::new(Vec::new())};}
unsafe extern "C" {
    fn rzsh_host_line(bytes: *const u8, len: usize, cursor: usize);
    fn rzsh_host_probe(bytes: *const u8, len: usize) -> c_int;
    fn rzsh_host_events() -> c_int;
    fn rzsh_host_history() -> u64;
    fn rzsh_host_diagnostic(start: *mut usize, end: *mut usize, out: *mut u8, cap: usize) -> usize;
    fn rzsh_host_value(key: c_int, index: c_int, out: *mut u8, cap: usize) -> usize;
    fn rzsh_host_command_may_resolve(bytes: *const u8, len: usize) -> c_int;
    fn rzsh_host_word_may_expand(bytes: *const u8, len: usize, command: c_int) -> c_int;
}
struct Zsh;

#[unsafe(no_mangle)]
pub unsafe extern "C" fn rzsh_complete_query(
    line: *const u8,
    len: usize,
    cursor: *const c_char,
) -> c_int {
    catch_unwind(AssertUnwindSafe(|| {
        let cursor = if cursor.is_null() {
            len
        } else {
            let raw = unsafe { CStr::from_ptr(cursor) }.to_bytes();
            let offset = std::str::from_utf8(raw)
                .ok()
                .filter(|value| value.bytes().all(|byte| byte.is_ascii_digit()))
                .and_then(|value| value.parse::<usize>().ok());
            let Some(offset) = offset else {
                eprintln!("rzsh-complete: cursor must be a nonnegative byte offset");
                return 2;
            };
            offset
        };
        let line = unsafe { std::slice::from_raw_parts(line, len) };
        match rzsh_core::editor::inspect_completion(&Zsh, line, cursor) {
            Ok(report) => {
                println!("{report}");
                0
            }
            Err(error) => {
                eprintln!("rzsh-complete: {error}");
                1
            }
        }
    }))
    .unwrap_or(1)
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rzsh_report_probe(
    status: c_int,
    start: usize,
    end: usize,
    message: *const u8,
    len: usize,
) -> c_int {
    catch_unwind(AssertUnwindSafe(|| {
        let message = unsafe { std::slice::from_raw_parts(message, len) };
        println!(
            "{}",
            rzsh_core::diagnostics::probe_json(status, start, end, message)
        );
        0
    }))
    .unwrap_or(1)
}
impl Host for Zsh {
    fn word_may_expand(&self, word: &[u8], command: bool) -> bool {
        unsafe { rzsh_host_word_may_expand(word.as_ptr(), word.len(), c_int::from(command)) != 0 }
    }
    fn command_may_resolve(&self, name: &[u8]) -> bool {
        unsafe { rzsh_host_command_may_resolve(name.as_ptr(), name.len()) != 0 }
    }
    fn inspect(&self, bytes: &[u8]) -> rzsh_core::diagnostics::Inspection {
        let status = self.probe(bytes);
        let (mut start, mut end) = (0, 0);
        let message = unsafe {
            let n = rzsh_host_diagnostic(&mut start, &mut end, std::ptr::null_mut(), 0);
            let mut message = vec![0; n];
            rzsh_host_diagnostic(&mut start, &mut end, message.as_mut_ptr(), n);
            message
        };
        rzsh_core::diagnostics::Inspection {
            status,
            range: start.min(bytes.len())..end.min(bytes.len()),
            message,
        }
    }
    fn refresh_history(&self) -> u64 {
        unsafe { rzsh_host_history() }
    }
    fn line(&self, b: &[u8], c: usize) {
        unsafe { rzsh_host_line(b.as_ptr(), b.len(), c) }
    }
    fn probe(&self, b: &[u8]) -> i32 {
        unsafe { rzsh_host_probe(b.as_ptr(), b.len()) }
    }
    fn events(&self) -> i32 {
        unsafe { rzsh_host_events() }
    }
    fn value(&self, key: i32, index: i32) -> Vec<u8> {
        unsafe {
            let n = rzsh_host_value(key, index, std::ptr::null_mut(), 0);
            let mut b = vec![0; n];
            rzsh_host_value(key, index, b.as_mut_ptr(), n);
            b
        }
    }
}
#[unsafe(no_mangle)]
pub extern "C" fn rzsh_read(fd: c_int, context: c_int, flags: c_int, status: c_int) -> c_int {
    catch_unwind(AssertUnwindSafe(|| {
        match rzsh_core::editor::read(&Zsh, fd, context, flags, status) {
            ReadResult::Accepted(bytes) => {
                RESULT.with(|r| *r.borrow_mut() = bytes);
                0
            }
            ReadResult::Cancel => 1,
            ReadResult::Eof => 2,
        }
    }))
    .unwrap_or(1)
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rzsh_result(out: *mut u8, cap: usize) -> usize {
    RESULT.with(|r| {
        let r = r.borrow();
        if !out.is_null() && cap >= r.len() {
            unsafe { std::ptr::copy_nonoverlapping(r.as_ptr(), out, r.len()) }
        }
        r.len()
    })
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rzsh_command(kind: c_int, args: *mut *mut c_char) -> c_int {
    catch_unwind(AssertUnwindSafe(|| {
        let mut values = Vec::new();
        let mut i = 0;
        unsafe {
            while !(*args.add(i)).is_null() {
                values.push(
                    std::ffi::CStr::from_ptr(*args.add(i))
                        .to_string_lossy()
                        .into_owned(),
                );
                i += 1;
            }
        }
        match rzsh_core::config::command(kind, &values) {
            Ok(text) => {
                if !text.is_empty() {
                    println!("{text}")
                }
                0
            }
            Err(error) => {
                eprintln!("rzsh: {error}");
                1
            }
        }
    }))
    .unwrap_or(1)
}
