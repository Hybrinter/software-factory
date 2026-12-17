use rootlab::{bisect, RootError};

#[test]
fn finds_the_square_root_of_two() {
    let root = bisect(|x| x * x - 2.0, 0.0, 2.0, 1e-12).unwrap();
    assert!((root - 2f64.sqrt()).abs() <= 1e-12);
}

#[test]
fn accepts_a_reversed_interval() {
    let root = bisect(|x| x - 0.25, 1.0, 0.0, 1e-12).unwrap();
    assert!((root - 0.25).abs() <= 1e-12);
}

#[test]
fn returns_an_endpoint_that_is_a_root() {
    assert_eq!(bisect(|x| x, 0.0, 1.0, 1e-12), Ok(0.0));
}

#[test]
fn rejects_an_interval_with_no_sign_change() {
    assert_eq!(
        bisect(|x| x * x + 1.0, -1.0, 1.0, 1e-12),
        Err(RootError::NoSignChange)
    );
}
