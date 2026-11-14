// SPDX-License-Identifier: GPL-3.0-or-later
// Connect once using the Linux ABI, then pass the socket to managed Python.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <unistd.h>
#include <bluetooth/bluetooth.h>
#include <bluetooth/rfcomm.h>

#define CONNECT_TIMEOUT_MS 20000
#define HANDOFF_TIMEOUT_MS 2000

static int integer(const char *text, int low, int high) {
    char *end = NULL;
    errno = 0;
    long value = strtol(text, &end, 10);
    if (errno || !*text || *end || value < low || value > high) return -1;
    return (int)value;
}

static bool parse_address(const char *text, bdaddr_t *address) {
    unsigned int bytes[6];
    char extra;
    if (strlen(text) != 17 || sscanf(text, "%2x:%2x:%2x:%2x:%2x:%2x%c",
        &bytes[5], &bytes[4], &bytes[3], &bytes[2], &bytes[1], &bytes[0], &extra) != 6)
        return false;
    for (int i = 0; i < 6; ++i) address->b[i] = (uint8_t)bytes[i];
    return true;
}

static int handoff(int control, int link) {
    char marker = 'R';
    struct iovec vector = {.iov_base = &marker, .iov_len = 1};
    union { struct cmsghdr alignment; char bytes[CMSG_SPACE(sizeof(int))]; } buffer;
    memset(&buffer, 0, sizeof(buffer));
    struct msghdr message = {
        .msg_iov = &vector, .msg_iovlen = 1,
        .msg_control = buffer.bytes, .msg_controllen = sizeof(buffer.bytes)
    };
    struct cmsghdr *header = CMSG_FIRSTHDR(&message);
    header->cmsg_level = SOL_SOCKET;
    header->cmsg_type = SCM_RIGHTS;
    header->cmsg_len = CMSG_LEN(sizeof(int));
    memcpy(CMSG_DATA(header), &link, sizeof(link));
    if (sendmsg(control, &message, MSG_NOSIGNAL) != 1) return -1;
    // Keep the original descriptor alive until the receiver owns its copy.
    // This also avoids Darwin's known SCM_RIGHTS sender-close race in tests.
    struct pollfd pending = {.fd = control, .events = POLLIN};
    char acknowledgement = 0;
    if (poll(&pending, 1, HANDOFF_TIMEOUT_MS) > 0
        && recv(control, &acknowledgement, 1, 0) == 1
        && acknowledgement == 'A') return 0;
    errno = EPROTO;
    return -1;
}

static int connect_once(int link, struct sockaddr_rc *remote) {
    if (connect(link, (struct sockaddr *)remote, sizeof(*remote)) == 0) return 0;
    if (errno != EINPROGRESS) return -1;
    struct pollfd pending = {.fd = link, .events = POLLOUT};
    int result = poll(&pending, 1, CONNECT_TIMEOUT_MS);
    if (result <= 0) {
        if (result == 0) errno = ETIMEDOUT;
        return -1;
    }
    int error = 0;
    socklen_t length = sizeof(error);
    if (getsockopt(link, SOL_SOCKET, SO_ERROR, &error, &length) < 0) return -1;
    if (error) { errno = error; return -1; }
    return 0;
}

int main(int argc, char **argv) {
    // A killed JSONL bridge must not leave an orphan connecting in the radio.
    if (prctl(PR_SET_PDEATHSIG, SIGTERM) < 0 || getppid() == 1) return 1;
    // Keep the same death signal across exec: a SIGKILL of the scanner must
    // also release its bluetoothctl client's D-Bus discovery session.
    if (argc == 2 && strcmp(argv[1], "--inquiry") == 0) {
        execlp("bluetoothctl", "bluetoothctl", (char *)NULL);
        perror("BlueZ inquiry client");
        return 1;
    }
    int link = -1, peer = -1, control = -1;
    bool self_test = argc == 3 && strcmp(argv[1], "--self-test") == 0;
    bool probe = argc == 3 && strcmp(argv[1], "--probe") == 0;
    if (self_test || probe) {
        control = integer(argv[2], 0, INT_MAX);
        if (control < 0) return 2;
        if (self_test) {
            int pair[2];
            if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, pair) < 0) goto fail;
            link = pair[0]; peer = pair[1];
            if (send(peer, "synthetic", 9, MSG_NOSIGNAL) != 9) goto fail;
        } else {
            // Creating a socket performs no inquiry, connection or device write.
            link = socket(AF_BLUETOOTH, SOCK_STREAM | SOCK_CLOEXEC, BTPROTO_RFCOMM);
            if (link < 0) goto fail;
        }
    } else {
        if (argc != 5) return 2;
        struct sockaddr_rc local = {.rc_family = AF_BLUETOOTH};
        struct sockaddr_rc remote = {.rc_family = AF_BLUETOOTH};
        int channel = integer(argv[3], 1, 30);
        control = integer(argv[4], 0, INT_MAX);
        if (channel < 0 || control < 0 || !parse_address(argv[1], &local.rc_bdaddr)
            || !parse_address(argv[2], &remote.rc_bdaddr)) return 2;
        remote.rc_channel = (uint8_t)channel;
        link = socket(AF_BLUETOOTH, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK,
                      BTPROTO_RFCOMM);
        if (link < 0 || bind(link, (struct sockaddr *)&local, sizeof(local)) < 0
            || connect_once(link, &remote) < 0) goto fail;
    }
    if (handoff(control, link) < 0) goto fail;
    close(link);
    if (peer >= 0) close(peer);
    return 0;
fail:
    perror("RFCOMM helper");
    if (link >= 0) close(link);
    if (peer >= 0) close(peer);
    return 1;
}
