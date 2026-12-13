/* Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance). */
#include <stdio.h>
#include <stdlib.h>
#include <sys/reboot.h>
#include <sys/wait.h>
#include <unistd.h>

/* Minimal QEMU init harness: runs symon-minerd-ctl and emits clean verification marker */
int main(void) {
    printf("\n=== SYMON-MINING-OS QEMU-INIT START ===\n");
    fflush(stdout);

    pid_t pid = fork();
    if (pid == 0) {
        char *args[] = {"/symon-minerd-ctl", "--low-power", NULL};
        execv("/symon-minerd-ctl", args);
        perror("execv symon-minerd-ctl");
        _exit(127);
    }
    int status = 0;
    if (pid > 0) {
        waitpid(pid, &status, 0);
        printf("SYMON-QEMU-VERIFIED: exit_code=%d\n", WIFEXITED(status) ? WEXITSTATUS(status) : -1);
    } else {
        printf("SYMON-QEMU-ERROR: fork failed\n");
    }
    fflush(stdout);
    sync();
    reboot(0x4321fedc); /* LINUX_REBOOT_CMD_POWER_OFF cleanly */
    sleep(2);
    return 0;
}
