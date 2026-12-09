mod decisions;
mod modules;

use std::env;
use std::ffi::OsStr;
use std::io::{self, Write as _};
use std::path::Path;
use std::process::ExitCode;

fn main() -> ExitCode {
    let text =
        if env::args_os().nth(1).as_deref() == Some(OsStr::new("--version")) {
            Ok(format!("rust-decisions {}\n", env!("CARGO_PKG_VERSION")))
        } else {
            records()
        };
    let written = text
        .map_err(io::Error::from)
        .and_then(|lines| io::stdout().lock().write_all(lines.as_bytes()));
    ExitCode::from(u8::from(written.is_err()))
}

fn records() -> Result<String, serde_json::Error> {
    env::args_os()
        .skip(1)
        .flat_map(|root| modules::measure(Path::new(&root)))
        .map(|record| serde_json::to_string(&record).map(|line| line + "\n"))
        .collect()
}
