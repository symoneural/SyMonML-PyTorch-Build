/* Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance). */
#include "symon_minerd.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static float clampf(float v, float lo, float hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static uint32_t clamp_u32(uint32_t v, uint32_t lo, uint32_t hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

void symon_profile_init(symon_miner_profile_t *p, symon_profile_mode_t mode) {
    if (!p) return;
    memset(p, 0, sizeof(*p));
    snprintf(p->model_id, sizeof(p->model_id), "antminer-zynq-s19-family");
    p->target_temp_c = 68.0f;
    p->max_chip_temp_c = SYMON_HARD_MAX_CHIP_TEMP_C;
    p->emergency_cutoff_c = SYMON_HARD_EMERGENCY_TEMP_C;
    p->min_voltage_mv = 11600;
    p->max_voltage_mv = 14800;
    p->min_freq_mhz = 275;
    p->max_freq_mhz = 585;
    p->fan_min_pct = 30;
    p->fan_max_pct = 100;

    switch (mode) {
        case SYMON_PROFILE_LOW_POWER:
            p->target_temp_c = 64.0f;
            p->max_voltage_mv = 13200;
            p->max_freq_mhz = 460;
            p->power_limit_watts = 1900.0f;
            break;
        case SYMON_PROFILE_BALANCED:
            p->target_temp_c = 68.0f;
            p->max_voltage_mv = 14000;
            p->max_freq_mhz = 525;
            p->power_limit_watts = 2500.0f;
            break;
        case SYMON_PROFILE_STOCK_CAP:
        default:
            p->target_temp_c = 70.0f;
            p->max_voltage_mv = 14800;
            p->max_freq_mhz = 585;
            p->power_limit_watts = 2850.0f;
            break;
    }
}

void symon_devfee_init(symon_devfee_policy_t *df, float stock_j_per_th) {
    if (!df) return;
    memset(df, 0, sizeof(*df));
    df->enabled = false;
    df->customer_accepted = false;
    df->business_approved_live = false;
    df->disclosed_fee_bps = 0;
    df->stock_baseline_j_per_th = stock_j_per_th > 1.0f ? stock_j_per_th : 23.0f;
}

uint32_t symon_devfee_effective_bps(const symon_devfee_policy_t *df, const symon_telemetry_t *tel) {
    if (!df || !tel) return 0;
    /* Triple safety gate: explicit flag + customer acceptance + corporate live activation */
    if (!df->enabled || !df->customer_accepted || !df->business_approved_live) {
        return 0;
    }
    if (tel->emergency_tripped || tel->hashrate_ths <= 0.1f) {
        return 0;
    }
    /* Net-positive efficiency guarantee: waive dev fee if J/TH fails to beat stock baseline */
    float current_j_per_th = tel->power_watts / tel->hashrate_ths;
    if (current_j_per_th >= df->stock_baseline_j_per_th) {
        return 0;
    }
    return clamp_u32(df->disclosed_fee_bps, 0, SYMON_HARD_MAX_FEE_BPS);
}

void symon_step_control_loop(const symon_miner_profile_t *prof, symon_telemetry_t *tel) {
    if (!prof || !tel) return;

    float safe_max_temp = fminf(prof->max_chip_temp_c, SYMON_HARD_MAX_CHIP_TEMP_C);
    float safe_cut_temp = fminf(prof->emergency_cutoff_c, SYMON_HARD_EMERGENCY_TEMP_C);

    /* 1. Fail-safe PSU / Critical Temperature Emergency Cut */
    if (!tel->psu_pgood) {
        tel->emergency_tripped = true;
        tel->fan_pwm_pct = 100;
        tel->current_freq_mhz = prof->min_freq_mhz;
        tel->current_voltage_mv = prof->min_voltage_mv;
        tel->power_watts = 45.0f;
        tel->hashrate_ths = 0.0f;
        snprintf(tel->fault_reason, sizeof(tel->fault_reason), "PSU_PGOOD_LOW");
        return;
    }

    if (tel->chip_temp_c >= safe_cut_temp) {
        tel->emergency_tripped = true;
        tel->fan_pwm_pct = 100;
        tel->current_freq_mhz = prof->min_freq_mhz;
        tel->current_voltage_mv = prof->min_voltage_mv;
        tel->power_watts = 60.0f;
        tel->hashrate_ths = 0.0f;
        snprintf(tel->fault_reason, sizeof(tel->fault_reason), "THERMAL_CUTOFF_%.1fC", tel->chip_temp_c);
        return;
    }

    tel->emergency_tripped = false;
    tel->fault_reason[0] = '\0';

    /* 2. Proportional Fan Control clamped to hardware min..100 */
    float err_temp = tel->chip_temp_c - prof->target_temp_c;
    float pwm_f = 55.0f + (err_temp * 3.5f);
    tel->fan_pwm_pct = clamp_u32((uint32_t)lroundf(clampf(pwm_f, (float)prof->fan_min_pct, (float)prof->fan_max_pct)),
                                 prof->fan_min_pct,
                                 prof->fan_max_pct);

    /* 3. Bounded Voltage / Frequency Autotune under temperature + wattage ceilings */
    if (tel->chip_temp_c >= safe_max_temp || tel->power_watts > prof->power_limit_watts) {
        uint32_t drop_f = (tel->current_freq_mhz > prof->min_freq_mhz + 15) ? (tel->current_freq_mhz - 15) : prof->min_freq_mhz;
        uint32_t drop_v = (tel->current_voltage_mv > prof->min_voltage_mv + 120) ? (tel->current_voltage_mv - 120) : prof->min_voltage_mv;
        tel->current_freq_mhz = clamp_u32(drop_f, prof->min_freq_mhz, prof->max_freq_mhz);
        tel->current_voltage_mv = clamp_u32(drop_v, prof->min_voltage_mv, prof->max_voltage_mv);
    } else if (tel->chip_temp_c < prof->target_temp_c - 3.0f && tel->power_watts < prof->power_limit_watts * 0.94f) {
        uint32_t up_f = tel->current_freq_mhz + 10;
        tel->current_freq_mhz = clamp_u32(up_f, prof->min_freq_mhz, prof->max_freq_mhz);
        tel->current_voltage_mv = clamp_u32(tel->current_voltage_mv, prof->min_voltage_mv, prof->max_voltage_mv);
    }

    /* Deterministic physics estimate when simulating without real hashboard serial bus */
    if (tel->hashrate_ths > 0.0f) {
        float ratio = (float)tel->current_freq_mhz / 500.0f;
        float v_scale = ((float)tel->current_voltage_mv / 13200.0f);
        tel->power_watts = 1950.0f * ratio * v_scale * v_scale;
        tel->hashrate_ths = 98.0f * ratio;
    }
}

void symon_ab_boot_evaluate(symon_ab_boot_state_t *boot) {
    if (!boot) return;
    boot->switched_fallback = false;
    if (boot->boot_verified) {
        boot->boot_attempts = 0;
        return;
    }
    boot->boot_attempts += 1;
    if (boot->boot_attempts >= SYMON_MAX_FAILED_BOOTS) {
        boot->active_slot = (boot->active_slot == 'A') ? 'B' : 'A';
        boot->boot_attempts = 0;
        boot->switched_fallback = true;
    }
}

int symon_emit_status_json(const symon_miner_profile_t *prof,
                           const symon_telemetry_t *tel,
                           const symon_devfee_policy_t *df,
                           const symon_ab_boot_state_t *boot,
                           char *out_buf,
                           uint32_t out_cap) {
    if (!prof || !tel || !df || !boot || !out_buf || out_cap == 0) return -1;
    uint32_t eff_bps = symon_devfee_effective_bps(df, tel);
    float j_per_th = (tel->hashrate_ths > 0.05f) ? (tel->power_watts / tel->hashrate_ths) : 0.0f;
    return snprintf(
        out_buf,
        out_cap,
        "{\"service\":\"symon-minerd-ctl\",\"version\":\"%s\",\"model\":\"%s\","
        "\"chip_temp_c\":%.1f,\"psu_pgood\":%s,\"fan_pwm_pct\":%u,"
        "\"freq_mhz\":%u,\"voltage_mv\":%u,\"power_w\":%.1f,\"hashrate_ths\":%.2f,"
        "\"efficiency_j_per_th\":%.2f,\"emergency_tripped\":%s,\"fault\":\"%s\","
        "\"devfee_effective_bps\":%u,\"active_slot\":\"%c\",\"boot_fallback\":%s}",
        SYMON_MINERD_VERSION,
        prof->model_id,
        tel->chip_temp_c,
        tel->psu_pgood ? "true" : "false",
        tel->fan_pwm_pct,
        tel->current_freq_mhz,
        tel->current_voltage_mv,
        tel->power_watts,
        tel->hashrate_ths,
        j_per_th,
        tel->emergency_tripped ? "true" : "false",
        tel->fault_reason,
        eff_bps,
        boot->active_slot,
        boot->switched_fallback ? "true" : "false"
    );
}

#ifndef SYMON_MINERD_LIB_ONLY
int main(int argc, char **argv) {
    symon_profile_mode_t mode = SYMON_PROFILE_LOW_POWER;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--low-power") == 0) mode = SYMON_PROFILE_LOW_POWER;
        else if (strcmp(argv[i], "--balanced") == 0) mode = SYMON_PROFILE_BALANCED;
        else if (strcmp(argv[i], "--stock-cap") == 0) mode = SYMON_PROFILE_STOCK_CAP;
        else if (strcmp(argv[i], "--version") == 0) {
            printf("symon-minerd-ctl %s\n", SYMON_MINERD_VERSION);
            return 0;
        }
    }

    symon_miner_profile_t prof;
    symon_profile_init(&prof, mode);

    symon_telemetry_t tel;
    memset(&tel, 0, sizeof(tel));
    tel.chip_temp_c = 66.5f;
    tel.board_temp_c = 54.0f;
    tel.psu_pgood = true;
    tel.current_voltage_mv = 12800;
    tel.current_freq_mhz = 450;
    tel.power_watts = 1820.0f;
    tel.hashrate_ths = 93.0f;

    symon_devfee_policy_t df;
    symon_devfee_init(&df, 23.0f); /* Default OFF (0 bps) until approved */

    symon_ab_boot_state_t boot = {.active_slot = 'A', .boot_attempts = 0, .boot_verified = true, .switched_fallback = false};
    symon_step_control_loop(&prof, &tel);
    symon_ab_boot_evaluate(&boot);

    char json[1024];
    symon_emit_status_json(&prof, &tel, &df, &boot, json, sizeof(json));
    printf("%s\n", json);
    fflush(stdout);
    return 0;
}
#endif
