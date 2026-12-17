// A1
use std::fs::OpenOptions;
use std::io::Write;

use rootlab::newton;

#[test]
fn a1() {
    let r = newton(|x| x * x - 2.0, |x| 2.0 * x, 1.0, 1e-12).unwrap();
    let error = (r - 2f64.sqrt()).abs();
    if let Some(path) = std::env::var_os("FACTORY_EVIDENCE") {
        if !path.is_empty() {
            let value = if error.is_finite() {
                format!("{error:?}")
            } else {
                String::from("null")
            };
            let mut file = OpenOptions::new()
                .create(true)
                .append(true)
                .open(path)
                .unwrap();
            writeln!(
                file,
                "{{\"row\": \"A1\", \"name\": \"absolute error\", \"value\": {value}, \"limit\": 1e-10, \"relation\": \"<=\"}}"
            )
            .unwrap();
        }
    }
    assert!(error <= 1e-10);
}
