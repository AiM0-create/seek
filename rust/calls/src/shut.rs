//! What comes in is from strangers, so before the first of it this process gives up
//! all it doesn't need: opening files, starting programs, touching other processes,
//! and any connection but UDP. The kernel answers those with "not allowed".

use libc::{sock_filter, sock_fprog, BPF_ABS, BPF_ALU, BPF_AND, BPF_JEQ, BPF_JMP, BPF_K, BPF_LD, BPF_RET, BPF_W};
use std::io::Error;

const NEVER: &[i64] = &[
    #[cfg(target_arch = "x86_64")]
    libc::SYS_open,
    #[cfg(target_arch = "x86_64")]
    libc::SYS_creat,
    #[cfg(target_arch = "x86_64")]
    libc::SYS_fork,
    #[cfg(target_arch = "x86_64")]
    libc::SYS_vfork,
    libc::SYS_openat, libc::SYS_openat2, libc::SYS_open_by_handle_at, libc::SYS_execve, libc::SYS_execveat, libc::SYS_ptrace,
    libc::SYS_process_vm_readv, libc::SYS_process_vm_writev, libc::SYS_pidfd_open, libc::SYS_pidfd_getfd, libc::SYS_kill,
    libc::SYS_unlinkat, libc::SYS_renameat2, libc::SYS_linkat, libc::SYS_symlinkat, libc::SYS_mkdirat, libc::SYS_fchmodat, libc::SYS_fchownat,
    libc::SYS_truncate, libc::SYS_mount, libc::SYS_unshare, libc::SYS_setns, libc::SYS_bpf, libc::SYS_perf_event_open,
    libc::SYS_io_uring_setup, libc::SYS_keyctl, libc::SYS_add_key, libc::SYS_request_key, libc::SYS_userfaultfd,
    libc::SYS_shmget, libc::SYS_memfd_create,
];

#[cfg(target_arch = "x86_64")]
const MACHINE: u32 = 0xC000_003E;
#[cfg(target_arch = "aarch64")]
const MACHINE: u32 = 0xC000_00B7;

fn step(code: u32, k: u32, yes: u8, no: u8) -> sock_filter {
    sock_filter { code: code as u16, jt: yes, jf: no, k }
}

pub fn shut() -> Result<(), Error> {
    let (load, is, end) = (BPF_LD | BPF_W | BPF_ABS, BPF_JMP | BPF_JEQ | BPF_K, BPF_RET | BPF_K);
    let no = libc::SECCOMP_RET_ERRNO | libc::EPERM as u32;
    let mut rules = vec![
        step(load, 4, 0, 0), // which machine's calls
        step(is, MACHINE, 1, 0),
        step(end, libc::SECCOMP_RET_KILL_PROCESS, 0, 0),
        step(load, 0, 0, 0), // which call
    ];
    for &call in NEVER {
        rules.push(step(is, call as u32, 0, 1));
        rules.push(step(end, no, 0, 0));
    }
    rules.extend([
        step(is, libc::SYS_socket as u32, 0, 6),
        step(load, 16, 0, 0), // its family
        step(is, libc::AF_INET as u32, 1, 0),
        step(is, libc::AF_INET6 as u32, 0, 4),
        step(load, 24, 0, 0), // its kind, without its flags
        step(BPF_ALU | BPF_AND | BPF_K, 0xf, 0, 0),
        step(is, libc::SOCK_DGRAM as u32, 0, 1),
        step(end, libc::SECCOMP_RET_ALLOW, 0, 0),
        step(end, no, 0, 0),
    ]);
    // Any other call than socket jumps to "allowed", second from the end.
    let program = sock_fprog { len: rules.len() as u16, filter: rules.as_mut_ptr() };
    unsafe {
        if libc::prctl(libc::PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0 || libc::prctl(libc::PR_SET_SECCOMP, libc::SECCOMP_MODE_FILTER, &program) != 0 {
            return Err(Error::last_os_error());
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    #[test]
    fn only_what_a_call_needs() {
        super::shut().unwrap();
        assert!(std::fs::read("/etc/hostname").is_err());
        assert!(std::process::Command::new("/bin/true").spawn().is_err());
        assert!(std::net::TcpListener::bind("127.0.0.1:0").is_err());
        assert!(std::os::unix::net::UnixDatagram::unbound().is_err());
        assert!(std::net::UdpSocket::bind("127.0.0.1:0").is_ok());
        assert_eq!(std::thread::spawn(|| 7).join().unwrap(), 7);
    }
}
