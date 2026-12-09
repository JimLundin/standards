mod decisions;
mod modules;

use std::env;
use std::ffi::OsStr;
use std::io::{self, Write};
use std::path::Path;
use std::process::ExitCode;

fn main() -> ExitCode {
    let mut out = io::stdout().lock();
    let written =
        if env::args_os().nth(1).as_deref() == Some(OsStr::new("--version")) {
            writeln!(out, "rust-decisions {}", env!("CARGO_PKG_VERSION"))
                .map_err(serde_json::Error::io)
        } else {
            records(&mut out)
        };
    match written {
        Ok(()) => ExitCode::SUCCESS,
        Err(_) => ExitCode::FAILURE,
    }
}

fn records(out: &mut impl Write) -> Result<(), serde_json::Error> {
    for record in env::args_os()
        .skip(1)
        .flat_map(|root| modules::measure(Path::new(&root)))
    {
        serde_json::to_writer(&mut *out, &record)?;
        writeln!(out).map_err(serde_json::Error::io)?;
    }
    Ok(())
}
