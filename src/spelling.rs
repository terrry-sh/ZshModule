//! Zsh spdist semantics, including the original greedy edit order. Keep the
//! keyboard tables and DVORAK option in Zsh. No recursion or UTF-8 conversion.
use std::ffi::{CStr, c_char};

unsafe extern "C" {
    fn tolower(byte: i32) -> i32;
}

#[unsafe(no_mangle)]
unsafe extern "C" fn rzsh_distance(
    a: *const c_char,
    b: *const c_char,
    limit: i32,
    map: *const c_char,
) -> i32 {
    // spdist supplies three live NUL-terminated strings for this call only.
    unsafe {
        distance(
            CStr::from_ptr(a).to_bytes(),
            CStr::from_ptr(b).to_bytes(),
            limit,
            CStr::from_ptr(map).to_bytes(),
        )
    }
}

fn distance(mut a: &[u8], mut b: &[u8], mut limit: i32, map: &[u8]) -> i32 {
    let mut cost = 0;
    loop {
        let prefix = a.iter().zip(b).take_while(|(x, y)| x == y).count();
        a = &a[prefix..];
        b = &b[prefix..];
        if a.is_empty() && b.is_empty() {
            return cost;
        }
        if a.len() == b.len()
            && a.iter()
                .zip(b)
                .all(|(&x, &y)| unsafe { tolower(x.into()) == tolower(y.into()) })
        {
            return cost + 1;
        }
        if limit == 0 {
            return cost + 200;
        }
        limit -= 1;
        let ([x, ..], [y, ..]) = (a, b) else {
            return cost + if a.len() + b.len() == 1 { 2 } else { 200 };
        };
        let (left, right, penalty) = match (a.get(1) == Some(y), b.get(1) == Some(x)) {
            (true, true) => (2, 2, 1),
            (true, false) => (1, 0, 2),
            (false, true) => (0, 1, 2),
            _ if a.get(1) != b.get(1) => return cost + 200,
            _ => match map
                .iter()
                .position(|k| k == x && !matches!(k, b'\t' | b'\n'))
            {
                None => (1, 1, 1),
                Some(i)
                    if [-15, -14, -13, -1, 1, 13, 14, 15]
                        .iter()
                        .any(|&d| map.get(i.wrapping_add_signed(d)) == Some(y)) =>
                {
                    (1, 1, 2)
                }
                _ => return cost + 200,
            },
        };
        cost += penalty;
        a = &a[left..];
        b = &b[right..];
    }
}
