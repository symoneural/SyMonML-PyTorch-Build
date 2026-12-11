// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).
package com.symonsays.tv

import com.symonsays.tv.data.SymonTvJsonParser
import org.junit.Assert.*
import org.junit.Test

class SymonTvParserTest {

    @Test
    fun normalizeBaseUrlAppliesTlsAndLoopbackRules() {
        assertEquals("https://symoneural.com", SymonTvJsonParser.normalizeBaseUrl(""))
        assertEquals("https://symoneural.com", SymonTvJsonParser.normalizeBaseUrl("symoneural.com/"))
        assertEquals("http://192.168.0.151:8000", SymonTvJsonParser.normalizeBaseUrl("192.168.0.151:8000/"))
        assertEquals("http://10.5.5.2:8000", SymonTvJsonParser.normalizeBaseUrl("http://10.5.5.2:8000"))
    }

    @Test
    fun parseOpsOverviewExtractsGpuTrainingDrivesAndBilling() {
        val sample = """
        {
          "ok": true,
          "customer_chat_enabled": false,
          "gpu": {"available": true, "name": "RTX 5070 Ti", "utilization_pct": 100, "memory_used_mb": 14356, "memory_total_mb": 16303, "temperature_c": 77, "power_draw_w": 295.0},
          "host": {"ram_used_gb": 76.0, "ram_total_gb": 94.0, "ram_available_gb": 17.5, "cpu_percent": 31.2},
          "active_chat_model": {"active_backend": "cpp", "active_model_label": "Symon Pro 20B", "build_note": "Apache-2.0 CPU"},
          "watchdog": {"pipeline": "coder_ladder_local_v1", "status": "running", "current_stage": "symon_coder_e_2960m", "latest_step": 340, "target_step": 30000, "latest_loss": 3.3838, "latest_val_loss": 6.5772, "updated_utc": "2026-12-11T20:00:00Z"},
          "drives": [{"label": "/MinIO", "total_gb": 670.0, "used_gb": 96.0, "free_gb": 568.0, "pct_used": 15.0}],
          "billing": {"stripe": {"mode": "test"}, "revenue_usd": 250.0, "tokens_sold": 10000, "tokens_consumed": 1200, "inquiries_count": 2, "hardware_goal": {"target_usd": 3000.0, "progress_pct": 8.3}},
          "ide": {"remote_control": {"active": true, "instance": "symon-fiery-sky", "url": "https://antigravity.google.com"}}
        }
        """.trimIndent()
        val parsed = SymonTvJsonParser.parseOpsOverview(sample)
        assertFalse(parsed.customerChatEnabled)
        assertEquals("RTX 5070 Ti", parsed.gpu?.name)
        assertEquals(340, parsed.watchdog?.latestStep)
        assertEquals("Symon Pro 20B", parsed.activeChatModel?.label)
        assertEquals(1, parsed.drives.size)
        assertEquals(250.0, parsed.billing?.revenueUsd ?: 0.0, 0.01)
        assertEquals("symon-fiery-sky", parsed.remoteControl?.instance)
    }

    @Test
    fun parseDotAndIdeStatusSucceed() {
        val dotJson = """{"ok":true,"balance_tokens":4200,"dot":{"name":"Atlas Dot","persona":"Ops","proactive_enabled":true,"interval_minutes":30},"notes":[{"id":1,"title":"Disk OK","content":"568G free","created_utc":"now"}],"approvals":[{"id":7,"action_summary":"Send digest","status":"pending","created_utc":"now"}]}"""
        val dot = SymonTvJsonParser.parseDotOverview(dotJson)
        assertEquals("Atlas Dot", dot.name)
        assertEquals(4200, dot.balanceTokens)
        assertEquals(1, dot.approvals.size)

        val ideJson = """{"ok":true,"remote_control":{"active":true,"instance":"symon-fiery-sky","url":"https://antigravity.google.com"},"conversations":[{"id":"abc","updated_utc":"now","transcript_bytes":1200,"preview":"Build TV"}],"jobs":[{"id":"j1","prompt":"Status","conversation_id":"abc","status":"done","response_text":"All up","error_text":""}]}"""
        val ide = SymonTvJsonParser.parseIdeStatus(ideJson)
        assertEquals(1, ide.conversations.size)
        assertEquals("All up", ide.jobs.first().responseText)
    }
}
