//! Safe, synchronous interface to the shell. Snapshots own their bytes;
//! nothing here borrows a Zsh heap or requires UTF-8.
use crate::diagnostics::Inspection;

/// IDs shared with rzsh_host_value in native/editor.c.
#[derive(Clone, Copy)]
#[repr(i32)]
pub enum Value {
    Cwd = 0,
    Home = 1,
    History = 2,
    Duration = 3,
    ContextPrompt = 4,
    Commands = 5,
    Variables = 6,
    Path = 7,
    CdPath = 8,
    Jobs = 9,
}

pub trait Host {
    fn command_may_resolve(&self, name: &[u8]) -> bool;
    fn word_may_expand(&self, word: &[u8], command: bool) -> bool;
    fn refresh_history(&self) -> u64;
    fn inspect(&self, bytes: &[u8]) -> Inspection;
    fn line(&self, bytes: &[u8], cursor: usize);
    fn events(&self) -> i32;
    fn value(&self, key: Value, index: i32) -> Vec<u8>;
}
