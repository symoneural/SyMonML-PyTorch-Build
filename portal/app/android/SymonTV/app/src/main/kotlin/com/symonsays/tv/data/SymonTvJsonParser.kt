// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).
package com.symonsays.tv.data

import com.symonsays.tv.model.*
import org.json.JSONArray
import org.json.JSONObject

object SymonTvJsonParser {

    fun normalizeBaseUrl(rawHost: String): String {
        val trimmed = rawHost.trim().ifEmpty { "https://symoneural.com" }
        val withScheme = if (trimmed.startsWith("http://", ignoreCase = true) ||
            trimmed.startsWith("https://", ignoreCase = true)
        ) {
            trimmed
        } else if (trimmed.startsWith("127.") ||
            trimmed.startsWith("192.168.") ||
            trimmed.startsWith("10.") ||
            trimmed.startsWith("localhost", ignoreCase = true)
        ) {
            "http://$trimmed"
        } else {
            "https://$trimmed"
        }
        return withScheme.trimEnd('/')
    }

    fun parseAuthStatus(raw: String): AuthStatus {
        val obj = JSONObject(raw)
        val userObj = obj.optJSONObject("user")
        val user = if (userObj != null && userObj.optString("email").isNotBlank()) {
            AuthUser(
                id = userObj.optInt("id", 0),
                email = userObj.optString("email"),
                role = userObj.optString("role", "customer")
            )
        } else {
            null
        }
        val ok = obj.optBoolean("authorized", false) || obj.optBoolean("authenticated", false)
        return AuthStatus(authorized = ok && user != null, user = user)
    }

    fun parseMintedToken(raw: String): String {
        val obj = JSONObject(raw)
        return obj.optJSONObject("token")?.optString("token", "") ?: ""
    }

    fun parseOpsOverview(raw: String): OpsOverview {
        val obj = JSONObject(raw)
        val gpuObj = obj.optJSONObject("gpu")
        val gpu = gpuObj?.let {
            GpuSummary(
                available = it.optBoolean("available", false),
                name = it.optString("name", "GPU"),
                utilizationPct = it.optDouble("utilization_pct", 0.0),
                memoryUsedMb = it.optDouble("memory_used_mb", 0.0),
                memoryTotalMb = it.optDouble("memory_total_mb", 0.0),
                temperatureC = it.optDouble("temperature_c", 0.0),
                powerDrawW = it.optDouble("power_draw_w", 0.0)
            )
        }

        val hostObj = obj.optJSONObject("host")
        val host = hostObj?.let {
            HostSummary(
                ramUsedGb = it.optDouble("ram_used_gb", 0.0),
                ramTotalGb = it.optDouble("ram_total_gb", 0.0),
                ramAvailableGb = it.optDouble("ram_available_gb", 0.0),
                cpuPercent = it.optDouble("cpu_percent", 0.0)
            )
        }

        val modelObj = obj.optJSONObject("active_chat_model")
        val activeModel = modelObj?.let {
            ActiveChatModelSummary(
                backend = it.optString("active_backend", it.optString("backend", "cpp")),
                label = it.optString("active_model_label", it.optString("label", "Symon")),
                buildNote = it.optString("build_note", "")
            )
        }

        val wdObj = obj.optJSONObject("watchdog")
        val wd = wdObj?.let {
            WatchdogSummary(
                pipeline = it.optString("pipeline", ""),
                status = it.optString("status", "unknown"),
                currentStage = it.optString("current_stage", ""),
                latestStep = if (it.isNull("latest_step")) null else it.optInt("latest_step"),
                targetStep = if (it.isNull("target_step")) null else it.optInt("target_step"),
                latestLoss = if (it.isNull("latest_loss")) null else it.optDouble("latest_loss"),
                latestValLoss = if (it.isNull("latest_val_loss")) null else it.optDouble("latest_val_loss"),
                updatedUtc = it.optString("updated_utc", "")
            )
        }

        val drivesArr = obj.optJSONArray("drives") ?: JSONArray()
        val drives = buildList {
            for (i in 0 until drivesArr.length()) {
                val d = drivesArr.getJSONObject(i)
                add(
                    DriveSummary(
                        label = d.optString("label", ""),
                        totalGb = d.optDouble("total_gb", 0.0),
                        usedGb = d.optDouble("used_gb", 0.0),
                        freeGb = d.optDouble("free_gb", 0.0),
                        pctUsed = d.optDouble("pct_used", 0.0),
                        role = d.optString("role", "")
                    )
                )
            }
        }

        val storageObj = obj.optJSONObject("storage")
        val storage = storageObj?.let { st ->
            val minio = st.optJSONObject("minio_bucket")
            val stranded = minio?.optJSONObject("stranded_precutover_store")
            val weights = st.optJSONObject("unsynchronized_artifacts")?.optJSONObject("training_weights")
            val backups = st.optJSONObject("backups")
            val symoncloud = st.optJSONObject("symoncloud")?.optJSONObject("dev_storage")
            StorageBreakdownSummary(
                minioBucketOk = minio?.optBoolean("ok", false) ?: false,
                minioBucketName = minio?.optString("bucket", "symon-model-training") ?: "symon-model-training",
                minioLiveObjects = minio?.optInt("object_count", 0) ?: 0,
                minioLiveGib = minio?.optDouble("total_gib", 0.0) ?: 0.0,
                strandedExists = stranded?.optBoolean("exists", false) ?: false,
                strandedObjects = stranded?.optInt("xl_meta_objects", 0) ?: 0,
                strandedGib = stranded?.optDouble("total_gib", 0.0) ?: 0.0,
                unsyncedWeightCount = weights?.optInt("not_in_live_minio_count", 0) ?: 0,
                totalWeightCount = weights?.optInt("total_count", 0) ?: 0,
                unsyncedWeightGib = weights?.optDouble("not_in_live_minio_gib", 0.0) ?: 0.0,
                backupSnapshotCount = backups?.optInt("snapshot_count", 0) ?: 0,
                symoncloudCatalogCount = symoncloud?.optInt("catalog_count", 0) ?: 0
            )
        }

        val billObj = obj.optJSONObject("billing")
        val billing = billObj?.let {
            val stripe = it.optJSONObject("stripe")
            val goal = it.optJSONObject("hardware_goal")
            BillingSummary(
                stripeMode = stripe?.optString("mode", "test") ?: "test",
                revenueUsd = it.optDouble("revenue_usd", 0.0),
                tokensSold = it.optInt("tokens_sold", 0),
                tokensConsumed = it.optInt("tokens_consumed", 0),
                inquiriesCount = it.optInt("inquiries_count", 0),
                goalTargetUsd = goal?.optDouble("target_usd", 3000.0) ?: 3000.0,
                goalProgressPct = goal?.optDouble("progress_pct", 0.0) ?: 0.0
            )
        }

        val ideRcObj = obj.optJSONObject("ide")?.optJSONObject("remote_control")
        val rc = ideRcObj?.let {
            IdeRemoteControl(
                active = it.optBoolean("active", false),
                instance = it.optString("instance", ""),
                url = it.optString("url", "")
            )
        }

        return OpsOverview(
            customerChatEnabled = obj.optBoolean("customer_chat_enabled", false),
            gpu = gpu,
            host = host,
            activeChatModel = activeModel,
            watchdog = wd,
            drives = drives,
            storage = storage,
            billing = billing,
            remoteControl = rc
        )
    }

    fun parseDotOverview(raw: String): DotOverview {
        val obj = JSONObject(raw)
        val dotObj = obj.optJSONObject("dot") ?: JSONObject()
        val notesArr = obj.optJSONArray("notes") ?: JSONArray()
        val notes = buildList {
            for (i in 0 until notesArr.length()) {
                val n = notesArr.getJSONObject(i)
                add(
                    DotNote(
                        id = n.optInt("id", i),
                        title = n.optString("title", "Note"),
                        content = n.optString("content", ""),
                        createdUtc = n.optString("created_utc", "")
                    )
                )
            }
        }
        val appArr = obj.optJSONArray("approvals") ?: JSONArray()
        val approvals = buildList {
            for (i in 0 until appArr.length()) {
                val a = appArr.getJSONObject(i)
                add(
                    DotApproval(
                        id = a.optInt("id", i),
                        actionSummary = a.optString("action_summary", ""),
                        status = a.optString("status", "pending"),
                        createdUtc = a.optString("created_utc", "")
                    )
                )
            }
        }
        return DotOverview(
            name = dotObj.optString("name", "Symon Dot"),
            persona = dotObj.optString("persona", ""),
            proactiveEnabled = dotObj.optBoolean("proactive_enabled", true),
            intervalMinutes = dotObj.optInt("interval_minutes", 30),
            balanceTokens = obj.optInt("balance_tokens", 0),
            notes = notes,
            approvals = approvals
        )
    }

    fun parseIdeStatus(raw: String): IdeStatusOverview {
        val obj = JSONObject(raw)
        val rcObj = obj.optJSONObject("remote_control")
        val rc = rcObj?.let {
            IdeRemoteControl(
                active = it.optBoolean("active", false),
                instance = it.optString("instance", ""),
                url = it.optString("url", "")
            )
        }
        val convArr = obj.optJSONArray("conversations") ?: JSONArray()
        val convs = buildList {
            for (i in 0 until convArr.length()) {
                val c = convArr.getJSONObject(i)
                add(
                    IdeConversation(
                        id = c.optString("id"),
                        updatedUtc = c.optString("updated_utc", ""),
                        transcriptBytes = c.optInt("transcript_bytes", 0),
                        preview = c.optString("preview", "")
                    )
                )
            }
        }
        val jobsArr = obj.optJSONArray("jobs") ?: JSONArray()
        val jobs = buildList {
            for (i in 0 until jobsArr.length()) {
                add(parseIdeJobObject(jobsArr.getJSONObject(i)))
            }
        }
        return IdeStatusOverview(remoteControl = rc, conversations = convs, jobs = jobs)
    }

    fun parseIdeJob(raw: String): IdeJob {
        val obj = JSONObject(raw)
        return parseIdeJobObject(obj.optJSONObject("job") ?: obj)
    }

    private fun parseIdeJobObject(j: JSONObject): IdeJob = IdeJob(
        id = j.optString("id"),
        prompt = j.optString("prompt", ""),
        conversationId = j.optString("conversation_id", ""),
        status = j.optString("status", "unknown"),
        responseText = j.optString("response_text", ""),
        errorText = j.optString("error_text", "")
    )

    fun parseIdeMessages(raw: String): List<IdeMessage> {
        val arr = JSONObject(raw).optJSONArray("messages") ?: JSONArray()
        return buildList {
            for (i in 0 until arr.length()) {
                val m = arr.getJSONObject(i)
                add(
                    IdeMessage(
                        stepIndex = m.optInt("step_index", i),
                        role = m.optString("role", "assistant"),
                        text = m.optString("text", ""),
                        createdAt = m.optString("created_at", "")
                    )
                )
            }
        }
    }

    fun parseChatReply(raw: String): String {
        val obj = JSONObject(raw)
        val choices = obj.optJSONArray("choices") ?: return ""
        if (choices.length() == 0) return ""
        val first = choices.getJSONObject(0)
        val msgContent = first.optJSONObject("message")?.optString("content", "")?.takeIf { it.isNotEmpty() }
        return msgContent ?: first.optString("text", "")
    }
}
