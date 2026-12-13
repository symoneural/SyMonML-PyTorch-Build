/* Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance). */
#ifndef SYMON_MINERD_H
#define SYMON_MINERD_H

#include <stdbool.h>
#include <stdint.h>

#define SYMON_MINERD_VERSION "1.0.0"

/* Non-overridable hardware thermal & electrical safety limits */
#define SYMON_HARD_MAX_CHIP_TEMP_C     85.0f
#define SYMON_HARD_EMERGENCY_TEMP_C    95.0f
#define SYMON_HARD_MAX_FEE_BPS         200    /* 2.00% hard ceiling */
#define SYMON_MAX_FAILED_BOOTS         3

typedef enum {
    SYMON_PROFILE_LOW_POWER = 0,
    SYMON_PROFILE_BALANCED  = 1,
    SYMON_PROFILE_STOCK_CAP = 2
} symon_profile_mode_t;

typedef struct {
    char model_id[64];
    float target_temp_c;
    float max_chip_temp_c;
    float emergency_cutoff_c;
    uint32_t min_voltage_mv;
    uint32_t max_voltage_mv;
    uint32_t min_freq_mhz;
    uint32_t max_freq_mhz;
    float power_limit_watts;
    uint32_t fan_min_pct;
    uint32_t fan_max_pct;
} symon_miner_profile_t;

typedef struct {
    float chip_temp_c;
    float board_temp_c;
    bool psu_pgood;
    uint32_t fan_rpm[4];
    uint32_t fan_pwm_pct;
    uint32_t current_voltage_mv;
    uint32_t current_freq_mhz;
    float power_watts;
    float hashrate_ths;
    bool emergency_tripped;
    char fault_reason[96];
} symon_telemetry_t;

typedef struct {
    bool enabled;                /* Must default false */
    bool customer_accepted;      /* Must require explicit acceptance */
    bool business_approved_live; /* Must require formal corporate unlock */
    uint32_t disclosed_fee_bps;  /* 0..200 bps */
    float stock_baseline_j_per_th;
    uint64_t customer_shares;
    uint64_t fee_shares;
} symon_devfee_policy_t;

typedef struct {
    char active_slot;            /* 'A' or 'B' */
    uint32_t boot_attempts;
    bool boot_verified;
    bool switched_fallback;
} symon_ab_boot_state_t;

void symon_profile_init(symon_miner_profile_t *p, symon_profile_mode_t mode);
void symon_devfee_init(symon_devfee_policy_t *df, float stock_j_per_th);
uint32_t symon_devfee_effective_bps(const symon_devfee_policy_t *df, const symon_telemetry_t *tel);
void symon_step_control_loop(const symon_miner_profile_t *prof, symon_telemetry_t *tel);
void symon_ab_boot_evaluate(symon_ab_boot_state_t *boot);
int symon_emit_status_json(const symon_miner_profile_t *prof,
                           const symon_telemetry_t *tel,
                           const symon_devfee_policy_t *df,
                           const symon_ab_boot_state_t *boot,
                           char *out_buf,
                           uint32_t out_cap);

#endif
