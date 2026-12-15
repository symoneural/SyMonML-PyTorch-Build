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
        assertEquals("http://192.168.1.10:8000", SymonTvJsonParser.normalizeBaseUrl("192.168.1.10:8000/"))
        assertEquals("http://10.0.0.2:8000", SymonTvJsonParser.normalizeBaseUrl("http://10.0.0.2:8000"))
    }

    @Test
    fun parseOpsOverviewExtractsGpuTrainingDrivesAndBilling() {
        val sample = """
        {
          "ok": true,
          "customer_chat_enabled": false,
          "gpu": {"available": true, "name": "RTX 5070 Ti", "utilization_pct": 100, "memory_used_mb": 14356, "memory_total_mb": 16303, "temperature_c": 77, "power_draw_w": 295.0},
          "host": {"ram_used_gb": 76.0, "ram_total_gb": 94.0, "ram_available_gb": 17.5, "cpu_percent": 31.2},
          "active_chat_model": {"active_backend": "cpp", "active_model_label": "Symon 27B", "build_note": "Apache-2.0 GPU"},
          "watchdog": {"pipeline": "coder_ladder_local_v1", "status": "running", "current_stage": "symon_coder_e_2960m", "latest_step": 340, "target_step": 30000, "latest_loss": 3.3838, "latest_val_loss": 6.5772, "updated_utc": "2026-12-11T20:00:00Z"},
          "drives": [{"label": "/MinIO", "role": "minio_s3_nvme_store", "total_gb": 670.0, "used_gb": 0.1, "free_gb": 663.0, "pct_used": 0.1}],
          "storage": {
            "minio_bucket": {
              "ok": true,
              "bucket": "symon-model-training",
              "object_count": 0,
              "total_gib": 0.0,
              "stranded_precutover_store": {"exists": true, "xl_meta_objects": 55, "total_gib": 67.4}
            },
            "unsynchronized_artifacts": {"training_weights": {"total_count": 23, "not_in_live_minio_count": 23, "not_in_live_minio_gib": 0.6}},
            "backups": {"snapshot_count": 4},
            "symoncloud": {"dev_storage": {"catalog_count": 12}}
          },
          "billing": {"stripe": {"mode": "test"}, "revenue_usd": 250.0, "tokens_sold": 10000, "tokens_consumed": 1200, "inquiries_count": 2, "hardware_goal": {"target_usd": 3000.0, "progress_pct": 8.3}},
          "ide": {"remote_control": {"active": true, "instance": "symon-fiery-sky", "url": "https://antigravity.google.com"}}
        }
        """.trimIndent()
        val parsed = SymonTvJsonParser.parseOpsOverview(sample)
        assertFalse(parsed.customerChatEnabled)
        assertEquals("RTX 5070 Ti", parsed.gpu?.name)
        assertEquals(340, parsed.watchdog?.latestStep)
        assertEquals("Symon 27B", parsed.activeChatModel?.label)
        assertEquals(1, parsed.drives.size)
        assertEquals("minio_s3_nvme_store", parsed.drives.first().role)
        assertEquals(0, parsed.storage?.minioLiveObjects)
        assertEquals(55, parsed.storage?.strandedObjects)
        assertEquals(23, parsed.storage?.unsyncedWeightCount)
        assertEquals(4, parsed.storage?.backupSnapshotCount)
        assertEquals(12, parsed.storage?.symoncloudCatalogCount)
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

    @Test
    fun parseChatReplyAndAuthStatusHandleFallbackAndCaseInsensitiveLocalhost() {
        assertEquals("http://LOCALHOST:9100", SymonTvJsonParser.normalizeBaseUrl("LOCALHOST:9100/"))
        assertEquals(
            "Hello from message",
            SymonTvJsonParser.parseChatReply("""{"choices":[{"message":{"content":"Hello from message"}}]}""")
        )
        assertEquals(
            "Legacy text fallback",
            SymonTvJsonParser.parseChatReply("""{"choices":[{"message":{},"text":"Legacy text fallback"}]}""")
        )
        assertEquals("", SymonTvJsonParser.parseChatReply("""{"choices":[]}"""))

        val auth = SymonTvJsonParser.parseAuthStatus("""{"authenticated":true,"user":{"id":1,"email":"owner@symoneural.com","role":"owner"}}""")
        assertTrue(auth.authorized)
        assertEquals("owner@symoneural.com", auth.user?.email)

        assertEquals("tok_abc", SymonTvJsonParser.parseMintedToken("""{"token":{"token":"tok_abc"}}"""))
        val msgs = SymonTvJsonParser.parseIdeMessages("""{"messages":[{"step_index":0,"role":"user","text":"hi","created_at":"now"}]}""")
        assertEquals(1, msgs.size)
        assertEquals("hi", msgs.first().text)
        val job = SymonTvJsonParser.parseIdeJob("""{"job":{"id":"j2","prompt":"check","conversation_id":"c1","status":"done","response_text":"ok","error_text":""}}""")
        assertEquals("j2", job.id)
    }
}
