fn main() {
    if let Some(arg) = std::env::args().nth(1) {
        match arg.as_str() {
            "--check-config" => match rzsh_core::config::Config::load() {
                Ok(_) => println!("Configuration valid (defaults apply to omitted settings)."),
                Err(error) => {
                    eprintln!("{error}");
                    std::process::exit(1);
                }
            },
            "--version" => println!(
                "rzsh-worker 0.1.0 protocol {}",
                rzsh_core::protocol::VERSION
            ),
            _ => {
                eprintln!("usage: rzsh-worker [--check-config|--version]");
                std::process::exit(2);
            }
        }
        return;
    }
    let stdin = std::io::stdin();
    let stdout = std::io::stdout();
    let mut input = stdin.lock();
    let mut output = stdout.lock();
    while let Ok(request) = rzsh_core::protocol::read_request(&mut input) {
        let result = match request {
            Ok(request) => rzsh_core::completion::handle(request, &mut output),
            Err(response) => rzsh_core::protocol::write(&mut output, &response),
        };
        if result.is_err() {
            break;
        }
    }
}
