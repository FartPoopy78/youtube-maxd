/* ProsperoTube - sandbox promotion via the resident jailbreak enabler.
 * Copyright (C) 2026 BlackBearReloaded. SPDX-License-Identifier: GPL-3.0-or-later
 *
 * ElNino ships no ShadowMount+ and no bundled Lapy daemon; its homebrew enabler
 * (nexHEN, or etaHEN) exposes the file-drop jailbreak-on-demand API instead. We
 * ask that resident enabler exactly as EVO Player's own evo_jailbreak.c does:
 * write {"PID":"<pid>"} to /download0/etahen_jailbreak, the daemon polls the
 * sandbox copy of that file, reads the pid, escalates the caller's creds and
 * points fd_rdir/fd_jdir at the real root, then unlink()s the file as its
 * "done" signal. namei re-reads fd_rdir/fd_jdir per lookup, so one drop at boot
 * is enough and every later "/data" open just resolves. No bundled ELF payload
 * and no socket handshake - the enabler already running on the console does the
 * kernel work, so the app needs no firmware-specific offsets of its own.
 */
#include "evo_jailbreak.h"
#include "evo_boot_trace.h"   /* evo_bt() - notification + klog */

#include <cstdint>
#include <cstdio>
#include <cerrno>
#include <ctime>
#include <unistd.h>
#include <fcntl.h>

#ifdef EVO_APP_MODULE

#define JB_FILE "/download0/etahen_jailbreak"

/* A jailed module's root is remapped, so /data (INTERNAL source) is ENOENT
 * until the enabler lifts the sandbox. /data is the reliable promotion probe. */
extern "C" int evo_jailbreak_is_open(void)
{
    int fd = open("/data", O_RDONLY | O_DIRECTORY);
    if (fd >= 0) { close(fd); return 1; }
    return 0;
}

static int drop_request(void)
{
    int fd = open(JB_FILE, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) {
        evo_bt("jailbreak: open(%s) failed errno=%d", JB_FILE, errno);
        return 0;
    }
    char body[48];
    int n = std::snprintf(body, sizeof body, "{\"PID\":\"%d\"}", (int)getpid());
    ssize_t w = write(fd, body, (size_t)n);
    close(fd);
    if (w != n) {
        evo_bt("jailbreak: write(%s) short w=%zd errno=%d", JB_FILE, w, errno);
        return 0;
    }
    return 1;
}

static int s_daemon_absent = 0;

/* One promote attempt: drop the file, wait for the enabler to unlink it and the
 * sandbox to open. A running daemon polls every 250 ms; if after 400 ms the
 * request has not been unlinked, none is running, so stop sleeping to avoid a
 * UI hang. Returns 1 if the sandbox opened. */
static int attempt(int tenths)
{
    if (!drop_request())
        return 0;

    int consumed = 0, opened = 0;
    for (int i = 0; i < tenths; i++) {
        usleep(100 * 1000);
        if (!consumed && access(JB_FILE, F_OK) != 0) consumed = 1;
        if (evo_jailbreak_is_open()) { opened = 1; break; }
        if (!consumed && i >= 4) break;
    }
    evo_bt("jailbreak: pid=%d file=%s daemon_saw=%s sandbox=%s (/data errno=%d)",
           (int)getpid(), JB_FILE, consumed ? "yes" : "NO",
           opened ? "OPEN" : "closed", opened ? 0 : errno);
    if (!consumed)
        s_daemon_absent = 1;
    return opened;
}

extern "C" int evo_jailbreak_self(void)
{
    if (evo_jailbreak_is_open()) {
        evo_bt("jailbreak: sandbox already open");
        return 1;
    }
    /* At boot the enabler may not be polling yet; a short first try. The render
     * loop (evo_jailbreak_poll) keeps retrying, so losing this race is not
     * terminal. */
    int ok = attempt(6);
    if (!ok && access(JB_FILE, F_OK) == 0)
        s_daemon_absent = 1;
    return ok;
}

extern "C" int evo_jailbreak_ensure(void)
{
    if (evo_jailbreak_is_open())
        return 1;
    if (s_daemon_absent)
        return 0;
    if (attempt(6))
        return 1;
    s_daemon_absent = 1;
    return 0;
}

static uint64_t jb_now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000u + (uint64_t)(ts.tv_nsec / 1000000);
}

/* Render-loop retry. evo_jailbreak_self() waits ~1.2 s at boot, a coin flip on
 * a console that just came up (the enabler may still be patching shellui). A
 * closed sandbox makes the media browser unreachable, so the only recovery path
 * is here: keep dropping the request until the enabler finally lands it. Probing
 * is one open("/data") every 250 ms and stops once promoted; a fresh request is
 * dropped at most once per JB_RETRY_MS. Returns 1 on the single call that sees
 * the sandbox open, so the caller can rebind persistence and force a repaint. */
#define JB_PROBE_MS   250u
#define JB_RETRY_MS  3000u

extern "C" int evo_jailbreak_poll(void)
{
    static int      settled = 0;
    static int      seen_closed = 0;
    static uint64_t next_probe_ms = 0;
    static uint64_t last_drop_ms = 0;

    if (settled)
        return 0;

    uint64_t now = jb_now_ms();
    if (now < next_probe_ms)
        return 0;
    next_probe_ms = now + JB_PROBE_MS;

    if (evo_jailbreak_is_open()) {
        settled = 1;
        s_daemon_absent = 0;
        /* Only a real closed->open transition is worth reporting. */
        if (!seen_closed)
            return 0;
        evo_bt("jailbreak: sandbox opened on a render-loop retry (pid=%d)",
               (int)getpid());
        return 1;
    }
    seen_closed = 1;
    if (!last_drop_ms || (now - last_drop_ms) >= JB_RETRY_MS) {
        last_drop_ms = now;
        drop_request();
    }
    return 0;
}

#endif /* EVO_APP_MODULE */
