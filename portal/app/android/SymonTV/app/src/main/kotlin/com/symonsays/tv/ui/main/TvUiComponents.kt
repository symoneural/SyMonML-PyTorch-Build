// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).
package com.symonsays.tv.ui.main

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.symonsays.tv.ui.theme.*

@Composable
fun TvCard(
    modifier: Modifier = Modifier,
    title: String? = null,
    accent: Color = TvEmerald,
    onClick: (() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit
) {
    var focused by remember { mutableStateOf(false) }
    val borderColor = if (focused) TvEmerald else TvBorder
    val bgColor = if (focused) TvFocusedBg else TvSurface
    val baseMod = modifier
        .clip(RoundedCornerShape(14.dp))
        .background(bgColor)
        .border(BorderStroke(if (focused) 2.5.dp else 1.dp, borderColor), RoundedCornerShape(14.dp))
        .let { m ->
            if (onClick != null) {
                m.onFocusChanged { focused = it.isFocused }
                    .focusable()
                    .clickable(onClick = onClick)
            } else {
                m
            }
        }
        .padding(16.dp)

    Column(modifier = baseMod, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (!title.isNullOrBlank()) {
            Text(
                text = title.uppercase(),
                color = accent,
                fontSize = 12.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = 1.1.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
        content()
    }
}

@Composable
fun TvActionButton(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    active: Boolean = false,
    accent: Color = TvEmerald
) {
    var focused by remember { mutableStateOf(false) }
    val bg = when {
        !enabled -> Color(0xFF1A2228)
        focused -> accent
        active -> Color(0xFF154731)
        else -> TvSurfaceAlt
    }
    val fg = when {
        !enabled -> TvMuted
        focused -> Color(0xFF06150E)
        else -> TvText
    }
    val border = if (focused) TvText else if (active) accent else TvBorder

    Button(
        onClick = onClick,
        enabled = enabled,
        modifier = modifier
            .onFocusChanged { focused = it.isFocused }
            .heightIn(min = 42.dp),
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(if (focused) 2.dp else 1.dp, border),
        colors = ButtonDefaults.buttonColors(
            containerColor = bg,
            contentColor = fg,
            disabledContainerColor = bg,
            disabledContentColor = fg
        ),
        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 10.dp)
    ) {
        Text(
            text = label,
            fontSize = 14.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
    }
}

@Composable
fun TvBadge(text: String, color: Color = TvEmerald) {
    Surface(
        shape = RoundedCornerShape(99.dp),
        color = color.copy(alpha = 0.16f),
        border = BorderStroke(1.dp, color.copy(alpha = 0.55f))
    ) {
        Text(
            text = text,
            color = color,
            fontSize = 12.sp,
            fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
            maxLines = 1
        )
    }
}

@Composable
fun TvProgressRow(label: String, rightText: String, fraction: Float, color: Color = TvEmerald) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(label, color = TvText, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(rightText, color = TvMuted, fontSize = 13.sp, maxLines = 1)
        }
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(8.dp)
                .clip(RoundedCornerShape(4.dp))
                .background(Color(0xFF1D2932))
        ) {
            Box(
                modifier = Modifier
                    .fillMaxWidth(fraction.coerceIn(0.02f, 1.0f))
                    .fillMaxHeight()
                    .background(color)
            )
        }
    }
}
