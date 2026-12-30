//! FireRed timing laboratory. The only output device is a preallocated RAM buffer.
//! Build on Windows with rustc --edition 2024 -O main.rs -o build/tid_clock.exe
mod qpc;
use std::io::{self, BufRead};

type Report = [u8; 8];
const NEUTRAL: Report = [0, 0, 1, 8, 4, 2, 1, 128];

#[derive(Debug, Copy, Clone)]
struct Edge {
    us: i64,
    data: Report,
}

fn read_plan(reader: impl BufRead) -> Result<Vec<Edge>, &'static str> {
    let mut out = Vec::new();
    let mut last = 0;
    for line in reader.lines() {
        let line = line.map_err(|_| "bad input")?;
        let (offset, data) = line.split_once('\t').ok_or("expected us and report")?;
        let us = offset.parse::<i64>().map_err(|_| "invalid time")?;
        if out.len() >= 8192 || !(1..=180_000_000).contains(&us) || us - last < 30_000 {
            return Err("invalid event count, duration or spacing");
        }
        if data.len() != 16 || !data.is_ascii() {
            return Err("expected 8 bytes");
        }
        let mut packet = [0; 8];
        for (i, b) in packet.iter_mut().enumerate() {
            *b = u8::from_str_radix(&data[2 * i..2 * i + 2], 16).map_err(|_| "bad report")?;
        }
        if packet[..7].iter().any(|b| b & 128 != 0) || packet[7] & 128 == 0
            || (packet == NEUTRAL) != (out.len() % 2 == 1)
        {
            return Err("packet framing or down/up mismatch");
        }
        out.push(Edge { us, data: packet });
        last = us;
    }
    if out.is_empty() || out.len() % 2 != 0 {
        return Err("missing release");
    }
    Ok(out)
}

// Round upward, never earlier than the requested host timestamp.
fn ticks(us: i64, freq: i64) -> i64 {
    (us * freq + 999_999) / 1_000_000
}

#[derive(Clone, Default)]
struct Receipt {
    due: i64,
    wake: i64,
    enter: i64,
    exit: i64,
    data: Report,
}

fn main() -> Result<(), &'static str> {
    let mut args = std::env::args().skip(1);
    let guard_us = args.next().unwrap_or_else(|| "3500".into()).parse::<i64>()
        .map_err(|_| "invalid guard in us")?;
    if !(0..=10_000).contains(&guard_us) || args.next().is_some() {
        return Err("expected a single 0..10000 us guard");
    }
    let edges = read_plan(io::stdin().lock())?;
    let timer = qpc::Clock::new()?;
    let guard = ticks(guard_us, timer.freq);
    let mut rows = vec![Receipt::default(); edges.len()];
    for (row, event) in rows.iter_mut().zip(&edges) {
        row.due = ticks(event.us, timer.freq);
    }
    // One origin and no per-event FFI to managed code, console output or I/O.
    let origin = qpc::now();
    for (row, event) in rows.iter_mut().zip(&edges) {
        row.due += origin;
        row.wake = timer.wait(row.due, guard)?;
        row.enter = qpc::now();
        *std::hint::black_box(&mut row.data) = event.data;
        std::hint::black_box(&row.data);
        row.exit = qpc::now();
    }
    // Keep all outliers. These are offline timings, including hypothetical
    // presses after any late edge. They must never be used to drive a port.
    println!("edge,freq,guard,due,wake,enter,exit,hex");
    for (i, row) in rows.iter().enumerate() {
        if row.data != edges[i].data || row.enter < row.due || row.exit < row.enter {
            return Err("replay invariant failed");
        }
        print!("{i},{},{guard_us},{},{},{},{},", timer.freq, row.due, row.wake, row.enter, row.exit);
        for b in row.data {
            print!("{b:02x}");
        }
        println!();
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    const GOOD: &[u8] = b"50000\t0001010804020180\n100000\t0000010804020180\n";
    #[test]
    fn parses_compiler_output() {
        let plan = read_plan(GOOD).unwrap();
        assert_eq!(plan.len(), 2);
        assert_eq!(plan[1].data, NEUTRAL);
    }
    #[test]
    fn rejects_bad_plans_before_waiting() {
        let text = std::str::from_utf8(GOOD).unwrap();
        for s in ["".to_owned(), text.lines().next().unwrap().to_owned(),
                  text.replace("100000", "50001"), text.replace("100000", "180000001"),
                  text.replace("0001", "8001"), text.replace("0180", "0100"),
                  text.replace("00010108", "00000108"), text.replace("00000108", "00010108")] {
            assert!(read_plan(s.as_bytes()).is_err(), "{s:?}");
        }
    }
    #[test]
    fn never_rounds_early() {
        for freq in [1_000_000, 3_579_545, 10_000_000, 10_000_000_000] {
            for us in [1, 167, 33_333, 101_666_667, 180_000_000] {
                assert!((0..1_000_000).contains(&(ticks(us, freq) * 1_000_000 - us * freq)));
            }
        }
    }
}
