//! HTTP/1.1 keepalive, one outstanding GET per socket. Verify the whole body every time.
use std::{
    env, fs,
    io::{BufRead, BufReader, Read, Write},
    net::TcpStream,
    sync::{Arc, Barrier, OnceLock},
    thread,
    time::{Duration, Instant},
};
fn main() {
    std::panic::set_hook(Box::new(|p| {
        eprintln!("{p}");
        std::process::exit(1);
    }));
    let args: Vec<_> = env::args().collect();
    let addr = format!("127.0.0.1:{}", args[1]);
    let request = format!("GET {} HTTP/1.1\r\nHost: {addr}\r\n\r\n", args[2]);
    let expected = fs::read(&args[3]).unwrap();
    let n: usize = args[4].parse().unwrap();
    let duration = Duration::from_secs_f64(args[5].parse().unwrap());
    let rate: usize = args[6].parse().unwrap();
    let barrier = Arc::new(Barrier::new(n));
    let clock = OnceLock::new();
    let mut samples = thread::scope(|scope| {
        let threads: Vec<_> = (0..n)
            .map(|i| {
                scope.spawn({
                    let (addr, request, expected, barrier, clock) =
                        (&addr, &request, &expected, &barrier, &clock);
                    move || {
                        let sock = TcpStream::connect(addr).unwrap();
                        sock.set_nodelay(true).unwrap();
                        sock.set_read_timeout(Some(Duration::from_secs(10)))
                            .unwrap();
                        let mut stream = BufReader::new(sock);
                        let mut buf = vec![0; expected.len()];
                        let mut line = String::with_capacity(256);
                        let mut get = || {
                            stream.get_mut().write_all(request.as_bytes()).unwrap();
                            line.clear();
                            stream.read_line(&mut line).unwrap();
                            assert!(line.starts_with("HTTP/1.1 200 "), "{line}");
                            let mut size = None;
                            loop {
                                line.clear();
                                assert_ne!(stream.read_line(&mut line).unwrap(), 0);
                                if line == "\r\n" {
                                    break;
                                }
                                if let Some((name, value)) = line.split_once(':')
                                    && name.eq_ignore_ascii_case("content-length")
                                {
                                    size = Some(value.trim().parse::<usize>().unwrap());
                                }
                            }
                            assert_eq!(size, Some(buf.len()));
                            stream.read_exact(&mut buf).unwrap();
                            assert!(buf == *expected, "body changed");
                        };
                        let mut samples = Vec::new();
                        // A failure before the barrier must terminate the trial.
                        get();
                        barrier.wait();
                        let start = *clock.get_or_init(Instant::now);
                        loop {
                            let due = if rate > 0 {
                                let scheduled = start
                                    + Duration::from_secs_f64(
                                        (i + n * samples.len()) as f64 / rate as f64,
                                    );
                                if scheduled >= start + duration {
                                    break;
                                }
                                thread::sleep(scheduled.saturating_duration_since(Instant::now()));
                                scheduled
                            } else {
                                let now = Instant::now();
                                if now >= start + duration {
                                    break;
                                }
                                now
                            };
                            get();
                            samples.push(due.elapsed().as_nanos() as u64);
                        }
                        samples
                    }
                })
            })
            .collect();
        threads
            .into_iter()
            .flat_map(|t| t.join().unwrap())
            .collect::<Vec<_>>()
    });
    let seconds = clock.get().unwrap().elapsed().as_secs_f64();
    samples.sort_unstable();
    let p = |q: usize| samples[(samples.len() - 1) * q / 100] as f64 / 1e6;
    println!(
        r#"{{"n":{},"rps":{:.1},"p50_ms":{:.4},"p95_ms":{:.4},"p99_ms":{:.4},"seconds":{:.4}}}"#,
        samples.len(),
        samples.len() as f64 / seconds,
        p(50),
        p(95),
        p(99),
        seconds
    );
}
