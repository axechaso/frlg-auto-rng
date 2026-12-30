//! Private per-worker timer. No system timer or priority settings are changed.
use std::{ffi::c_void, ptr::null_mut};

type Handle = *mut c_void;
#[link(name = "kernel32")]
unsafe extern "system" {
    fn QueryPerformanceCounter(p: *mut i64) -> i32;
    fn QueryPerformanceFrequency(p: *mut i64) -> i32;
    fn CreateWaitableTimerExW(attr: Handle, name: *const u16, flags: u32, access: u32) -> Handle;
    fn SetWaitableTimer(timer: Handle, due: *const i64, period: i32, callback: Handle,
                       arg: Handle, resume: i32) -> i32;
    fn WaitForSingleObject(handle: Handle, ms: u32) -> u32;
    fn CloseHandle(handle: Handle) -> i32;
}

pub struct Clock {
    pub freq: i64,
    timer: Handle,
}

#[inline(always)]
pub fn now() -> i64 {
    let mut ticks = 0;
    // SAFETY: the output pointer is valid. QPC cannot fail on supported Windows.
    unsafe { QueryPerformanceCounter(&mut ticks) };
    ticks
}

impl Clock {
    pub fn new() -> Result<Self, &'static str> {
        let mut freq = 0;
        unsafe { QueryPerformanceFrequency(&mut freq) };
        if !(1_000_000..=10_000_000_000).contains(&freq) {
            return Err("unsupported performance counter");
        }
        // CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_MODIFY_STATE | SYNCHRONIZE.
        let timer = unsafe { CreateWaitableTimerExW(null_mut(), std::ptr::null(), 2, 0x100002) };
        if timer.is_null() {
            return Err("high-resolution waitable timer unavailable");
        }
        Ok(Self { freq, timer })
    }

    pub fn wait(&self, due: i64, guard: i64) -> Result<i64, &'static str> {
        let mut wake = now();
        while due - wake > guard + self.freq / 2000 {
            // Relative kernel timer, in negative 100 ns units. Only the final
            // decision uses the absolute counter, so delays do not accumulate.
            let slice = (due - wake - guard).min(self.freq / 2);
            let delay = -(slice * 10_000_000 / self.freq).max(1);
            // SAFETY: self owns the open handle and delay lives through the call.
            unsafe {
                if SetWaitableTimer(self.timer, &delay, 0, null_mut(), null_mut(), 0) == 0
                    || WaitForSingleObject(self.timer, 1000) != 0
                {
                    return Err("timer failure");
                }
            }
            wake = now();
        }
        while now() < due {
            std::hint::spin_loop();
        }
        Ok(wake)
    }
}

impl Drop for Clock {
    fn drop(&mut self) {
        unsafe { CloseHandle(self.timer) };
    }
}
