//! Windows x64 bounded timing engine. The caller owns a handshaken, exclusive
//! overlapped port. This DLL cannot open devices, flash firmware or send HOME.
mod qpc;
use std::{ffi::c_void, ptr::null_mut, slice};
use qpc::{Clock,now};
use std::sync::atomic::{AtomicU32, Ordering};
type Handle = *mut c_void;
type Report = [u8;8];
const REST: Report = [0,0,1,8,4,2,1,128];
const UP: Report = [0,0,0,8,4,2,1,128];
const ALLOWED: [Report;10] = [
    UP, [0,0,0,72,4,2,1,128], [0,1,1,8,4,2,1,128], [0,0,65,8,4,2,1,128],
    [1,0,1,8,4,2,1,128], [0,64,1,8,4,2,1,128], [0,0,1,8,0,2,1,128],
    [0,0,1,8,7,126,1,128], [0,0,1,0,4,2,1,128], [0,0,1,15,124,2,1,128],
];

#[repr(C)]
#[derive(Clone,Copy,Default)]
pub struct Edge {
    us:i64, data:Report,
}
#[repr(C)]
#[derive(Default,Clone,Copy)]
pub struct Stamp {
    freq:i64, due:i64, enter:i64, exit:i64,
}
#[repr(C)]
struct Overlapped {
    internal:usize, transferred:usize, offset:u64, event:Handle,
}

#[link(name="kernel32")]
unsafe extern "system" {
    fn CreateEventW(attrs:Handle, manual:i32, initial:i32, name:*const u16)->Handle;
    fn WaitForSingleObject(handle:Handle, ms:u32)->u32;
    fn CloseHandle(handle:Handle)->i32;
    fn WriteFile(port:Handle, data:*const u8, size:u32, done:*mut u32, job:*mut Overlapped)->i32;
    fn GetLastError()->u32;
    fn GetOverlappedResult(port:Handle, job:*mut Overlapped, done:*mut u32, wait:i32)->i32;
    fn CancelIoEx(port:Handle, job:*mut Overlapped)->i32;
}

struct Event(Handle);
impl Drop for Event {
    fn drop(&mut self) {unsafe {CloseHandle(self.0);}}
}

fn valid(plan:&[Edge],probe:bool) -> bool {
    let mut last=0;
    !plan.is_empty() && plan.len()<=512 && plan.len()%2==0 &&
    plan.iter().enumerate().all(|(i,e)|{
        let ok=(30_000..=180_000_000).contains(&e.us) && e.us-last>=30_000
            && if i%2==1 {e.data==REST && e.us-last<=3_000_000}
            else if probe {e.data==UP} else {ALLOWED.contains(&e.data)};
        last=e.us;
        ok
    })
}

struct Writer {
    port:Handle,
    ready:Event,
}
impl Writer {
    fn put(&self, data:&Report) -> bool {
        if self.port.is_null() {std::hint::black_box(data);return true;}
        let mut io=Overlapped{internal:0,transferred:0,offset:0,event:self.ready.0};
        let mut n=0;
        // SAFETY: the caller keeps the port open until completion. The event
        // and OVERLAPPED are never reused with a pending send. Drain on timeout.
        unsafe {
            if WriteFile(self.port,data.as_ptr(),8,&mut n,&mut io)==0 {
                if GetLastError()!=997 {return false;}
                if WaitForSingleObject(self.ready.0,30)!=0 {
                    CancelIoEx(self.port,&mut io);
                    GetOverlappedResult(self.port,&mut io,&mut n,1);
                    return false;
                }
            }
            GetOverlappedResult(self.port,&mut io,&mut n,0)!=0 && n==8
        }
    }
}

fn play(clock:&Clock,plan:&[Edge],out:&mut[Stamp],stop:&AtomicU32,writer:&Writer,
        lead_us:i64,anchor:i64) -> i32 {
    let freq=clock.freq;
    let ticks=|us:i64|(us*freq+999_999)/1_000_000;
    let lead=ticks(lead_us);
    let origin=if anchor==0 {now()} else {anchor};
    for (e,r) in plan.iter().zip(out.iter_mut()) {
        *r=Stamp{freq,due:origin+ticks(e.us),enter:0,exit:0};
    }
    let stopped=||stop.load(Ordering::Acquire)!=0;
    for (e,r) in plan.iter().zip(out.iter_mut()) {
        // Re-check cancellation during long waits. Final spin is bounded.
        loop {
            if stopped(){return 2;}
            let remaining=r.due-now();
            if remaining<=freq/25 {break;}
            if clock.wait(r.due-remaining+freq/50,0).is_err(){return 3;}
        }
        if clock.wait(r.due,lead).is_err(){return 3;}
        if stopped(){return 2;}
        r.enter=now();
        let late=r.enter-r.due>ticks(6000);
        if late && e.data!=REST {return 4;}
        let ok=writer.put(&e.data);
        r.exit=now();
        if !ok {return 5;}
        if late || r.exit-r.due>ticks(6000) {return 4;}
    }
    0
}

/// # Safety
/// Flag must remain a live, aligned atomic word throughout the call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn tid_cancel(flag:*const AtomicU32) {
    if let Some(stop)=unsafe{flag.as_ref()} {stop.store(1,Ordering::Release);}
}

/// # Safety
/// Windows x64. The input/output buffers must be disjoint and remain valid for
/// count records. The caller owns stop and a private overlapped COM handle,
/// or supplies a null port for dry runs. Mode 1 allows only D-pad up/release.
/// No asynchronous command survives this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn tid_batch(port:Handle, stop:*const AtomicU32, data:*const Edge, out:*mut Stamp,
                                     count:u32, mode:u32, lead_us:i64, anchor:i64) -> i32 {
    if count==0 || count>512 || stop.is_null() || data.is_null() || out.is_null()
        || mode>2 || port.is_null()!=(mode==0) || !(1000..=8000).contains(&lead_us) {return 1;}
    let plan=unsafe {slice::from_raw_parts(data,count as usize)};
    if !valid(plan,mode==1){return 1;}
    let traces=unsafe {slice::from_raw_parts_mut(out,count as usize)};
    let Ok(clock)=Clock::new() else {return 3;};
    let at=now();
    if anchor!=0 && !(at-180*clock.freq..=at).contains(&anchor){return 1;}
    let event=unsafe{CreateEventW(null_mut(),1,0,std::ptr::null())};
    if event.is_null(){return 3;}
    let writer=Writer{port,ready:Event(event)};
    let code=play(&clock,plan,traces,unsafe{&*stop},&writer,lead_us,anchor);
    if code!=0 && !writer.put(&REST){return 6;}
    code
}

#[cfg(test)]
mod tests {
    use super::*;
    fn edge(us:i64,data:Report)->Edge{Edge{us,data}}
    #[test]
    fn scope_and_limits(){
        let plan=[edge(30000,UP),edge(60000,REST)];
        assert!(valid(&plan,true));
        for p in ALLOWED {assert!(valid(&[edge(30000,p),plan[1]],false));}
        assert!(!valid(&[edge(30000,ALLOWED[2]),plan[1]],true));
        for p in [[0;8],[255;8],REST] {assert!(!valid(&[edge(30000,p),plan[1]],false));}
        assert!(!valid(&[plan[0]],false));
        assert!(!valid(&[plan[0],edge(59999,REST)],false));
        assert!(!valid(&[plan[0],edge(3_030_001,REST)],false));
        assert_eq!(std::mem::size_of::<Overlapped>(),32);
    }
    #[test]
    fn cancellation_and_lateness(){
        let plan=[edge(30000,UP),edge(80000,REST)];
        let mut out=[Stamp::default();2];
        for (signaled,want) in [(1,2),(0,4)] {
            let stop=AtomicU32::new(signaled);
            let anchor=now()-Clock::new().unwrap().freq;
            let rc=unsafe{tid_batch(null_mut(),&stop,plan.as_ptr(),out.as_mut_ptr(),2,0,3000,anchor)};
            assert_eq!(rc,want);
            assert_eq!(out[0].exit,0);
            assert_eq!(out[1].enter,0);
        }
    }
}
