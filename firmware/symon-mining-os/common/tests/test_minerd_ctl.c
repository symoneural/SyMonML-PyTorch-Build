/* Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance). */
#include "symon_minerd.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    /* 1. Thermal emergency cutoff >= 95C overrides all profiles */
    symon_miner_profile_t prof;
    symon_profile_init(&prof, SYMON_PROFILE_STOCK_CAP);

    symon_telemetry_t hot = {
        .chip_temp_c = 96.2f,
        .psu_pgood = true,
        .current_voltage_mv = 14400,
        .current_freq_mhz = 560,
        .power_watts = 2700.0f,
        .hashrate_ths = 115.0f,
    };
    symon_step_control_loop(&prof, &hot);
    assert(hot.emergency_tripped == true);
    assert(hot.fan_pwm_pct == 100);
    assert(hot.hashrate_ths == 0.0f);
    assert(strncmp(hot.fault_reason, "THERMAL_CUTOFF", 14) == 0);

    /* 2. PSU brownout (!psu_pgood) drops freq & voltage immediately */
    symon_telemetry_t brownout = {
        .chip_temp_c = 60.0f,
        .psu_pgood = false,
        .current_voltage_mv = 14000,
        .current_freq_mhz = 520,
        .power_watts = 2200.0f,
        .hashrate_ths = 100.0f,
    };
    symon_step_control_loop(&prof, &brownout);
    assert(brownout.emergency_tripped == true);
    assert(strcmp(brownout.fault_reason, "PSU_PGOOD_LOW") == 0);

    /* 3. Developer fee stays 0 unless ALL 3 gates + net-efficiency win pass */
    symon_devfee_policy_t df;
    symon_devfee_init(&df, 23.0f);
    symon_telemetry_t good = {
        .chip_temp_c = 67.0f,
        .psu_pgood = true,
        .current_voltage_mv = 12800,
        .current_freq_mhz = 460,
        .power_watts = 1800.0f,
        .hashrate_ths = 95.0f, /* 18.9 J/TH < 23.0 baseline */
    };
    assert(symon_devfee_effective_bps(&df, &good) == 0);

    df.enabled = true;
    df.customer_accepted = true;
    df.disclosed_fee_bps = 180;
    /* Without business_approved_live, fee stays 0 */
    assert(symon_devfee_effective_bps(&df, &good) == 0);

    df.business_approved_live = true;
    assert(symon_devfee_effective_bps(&df, &good) == 180);

    /* If miner degrades above stock baseline (e.g., 25 J/TH >= 23 J/TH), fee auto-waives to 0 */
    good.power_watts = 2500.0f;
    good.hashrate_ths = 100.0f;
    assert(symon_devfee_effective_bps(&df, &good) == 0);

    /* 4. A/B OTA failover switches slot after 3 unverified boot failures */
    symon_ab_boot_state_t boot = {.active_slot = 'A', .boot_attempts = 0, .boot_verified = false, .switched_fallback = false};
    symon_ab_boot_evaluate(&boot);
    assert(boot.active_slot == 'A' && !boot.switched_fallback);
    symon_ab_boot_evaluate(&boot);
    assert(boot.active_slot == 'A' && !boot.switched_fallback);
    symon_ab_boot_evaluate(&boot);
    assert(boot.active_slot == 'B' && boot.switched_fallback);

    char buf[1024];
    int n = symon_emit_status_json(&prof, &hot, &df, &boot, buf, sizeof(buf));
    assert(n > 50);
    assert(strstr(buf, "\"symon-minerd-ctl\"") != NULL);

    printf("ALL symon_minerd_ctl C TESTS PASSED (4/4 assertions groups).\n");
    return 0;
}
