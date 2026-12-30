//! Rust implementation of the native Zsh editor module.

#[cfg(not(test))]
mod bridge;
mod configure;
mod spelling;
mod startup;
mod worker;
