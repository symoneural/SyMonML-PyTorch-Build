// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import Foundation
import SwiftUI
import FieldSnapCore
#if canImport(UIKit)
import UIKit
#endif

struct CropLabTabView: View {
    @Bindable var store: FieldSnapStore
    @State private var categoryFilter: CropCategory? = nil
    @State private var exportStatus: String?

    private var visiblePresets: [CropPreset] {
        guard let cat = categoryFilter else {
            return AspectCropEngine.standardPresets
        }
        return AspectCropEngine.standardPresets.filter { $0.category == cat }
    }

    var body: some View {
        NavigationStack {
            List {
                Section("Source Canvas") {
                    HStack {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(store.activePhotoName)
                                .font(.subheadline.weight(.semibold))
                            Text("\(store.sourceWidth) × \(store.sourceHeight) px")
                                .font(.caption.monospaced())
                                .foregroundStyle(.secondary)
                        }
                        Spacer()
                        Text("\(store.selectedPresetIDs.count) selected")
                            .font(.caption.bold())
                            .padding(.horizontal, 8)
                            .padding(.vertical, 4)
                            .background(FieldTheme.amber.opacity(0.2))
                            .foregroundStyle(FieldTheme.amber)
                            .clipShape(Capsule())
                    }

                    cropPreviewDiagram
                        .frame(height: 150)
                        .padding(.vertical, 6)

                    Picker("Anchor", selection: $store.cropAnchor) {
                        ForEach(CropAnchor.allCases) { anchor in
                            Text(anchor.displayName).tag(anchor)
                        }
                    }
                    .pickerStyle(.segmented)

                    VStack(alignment: .leading, spacing: 4) {
                        HStack {
                            Text("Safety Inset")
                                .font(.subheadline)
                            Spacer()
                            Text("\(Int(store.cropInsetPercent.rounded()))%")
                                .font(.caption.monospaced())
                                .foregroundStyle(.secondary)
                        }
                        Slider(value: $store.cropInsetPercent, in: 0...30, step: 2)
                            .accessibilityLabel("Crop safety inset percentage")
                    }
                }

                Section("Batch Aspect Presets") {
                    Picker("Category", selection: $categoryFilter) {
                        Text("All").tag(Optional<CropCategory>.none)
                        ForEach(CropCategory.allCases) { cat in
                            Text(cat.displayName).tag(Optional(cat))
                        }
                    }
                    .pickerStyle(.segmented)

                    ForEach(visiblePresets) { preset in
                        let selected = store.selectedPresetIDs.contains(preset.id)
                        Button {
                            store.togglePreset(preset.id)
                        } label: {
                            HStack {
                                Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                                    .foregroundStyle(selected ? FieldTheme.green : .secondary)
                                VStack(alignment: .leading, spacing: 2) {
                                    HStack(spacing: 6) {
                                        Text(preset.name)
                                            .font(.subheadline.weight(.medium))
                                            .foregroundStyle(.primary)
                                        Text(preset.ratioLabel)
                                            .font(.caption2.monospaced())
                                            .padding(.horizontal, 5)
                                            .padding(.vertical, 1)
                                            .background(.quaternary)
                                            .clipShape(RoundedRectangle(cornerRadius: 4))
                                    }
                                    Text(preset.platformHint)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                            }
                        }
                        .accessibilityLabel("\(preset.name), \(preset.platformHint), \(selected ? "selected" : "not selected")")
                    }
                }

                Section("Batch Output Plan (\(store.currentBatchSpecs.count))") {
                    ForEach(store.currentBatchSpecs) { spec in
                        VStack(alignment: .leading, spacing: 4) {
                            HStack {
                                Text(spec.preset.name)
                                    .font(.subheadline.bold())
                                Spacer()
                                Text("\(spec.pixelRect.width) × \(spec.pixelRect.height) px")
                                    .font(.caption.monospaced())
                            }
                            HStack(spacing: 12) {
                                Text("Origin (\(spec.pixelRect.x), \(spec.pixelRect.y))")
                                    .font(.caption2.monospaced())
                                    .foregroundStyle(.secondary)
                                Text(String(format: "%.0f%% area", spec.retainedAreaPercent))
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                                if let dpi = spec.effectiveDPI {
                                    Text("\(Int(dpi.rounded())) DPI")
                                        .font(.caption2.bold())
                                        .foregroundStyle(dpi >= 300 ? FieldTheme.green : FieldTheme.amber)
                                }
                            }
                            if let warning = spec.qualityWarning {
                                Label(warning, systemImage: "exclamationmark.triangle.fill")
                                    .font(.caption2)
                                    .foregroundStyle(FieldTheme.amber)
                            }
                        }
                        .padding(.vertical, 2)
                    }

                    #if canImport(UIKit)
                    Button {
                        runBatchCropSave()
                    } label: {
                        HStack {
                            Spacer()
                            Label("Save \(store.currentBatchSpecs.count) Clean Crops to Photos", systemImage: "square.stack.3d.down.right.fill")
                                .font(.headline)
                            Spacer()
                        }
                        .padding(.vertical, 4)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(FieldTheme.amber)

                    if let msg = exportStatus {
                        Text(msg)
                            .font(.caption)
                            .foregroundStyle(FieldTheme.green)
                    }
                    #endif
                }
            }
            .navigationTitle("Batch Aspect Crops")
        }
    }

    private var cropPreviewDiagram: some View {
        GeometryReader { geo in
            let maxW = geo.size.width
            let maxH = geo.size.height
            let srcAspect = Double(max(1, store.sourceWidth)) / Double(max(1, store.sourceHeight))
            let fitW = min(maxW, maxH * srcAspect)
            let fitH = fitW / srcAspect
            let originX = (maxW - fitW) / 2
            let originY = (maxH - fitH) / 2

            ZStack(alignment: .topLeading) {
                RoundedRectangle(cornerRadius: 8)
                    .fill(.quaternary)
                    .frame(width: fitW, height: fitH)
                    .overlay(
                        RoundedRectangle(cornerRadius: 8)
                            .strokeBorder(.secondary.opacity(0.4), lineWidth: 1)
                    )
                    .offset(x: originX, y: originY)

                if let first = store.currentBatchSpecs.first {
                    let r = first.normalizedRect
                    Rectangle()
                        .fill(FieldTheme.amber.opacity(0.18))
                        .overlay(
                            Rectangle()
                                .strokeBorder(FieldTheme.amber, style: StrokeStyle(lineWidth: 2, dash: [5, 3]))
                        )
                        .frame(width: fitW * r.width, height: fitH * r.height)
                        .offset(x: originX + fitW * r.x, y: originY + fitH * r.y)
                }
            }
        }
        .accessibilityLabel("Visual preview of selected aspect ratio crop frame")
    }

    #if canImport(UIKit)
    private func runBatchCropSave() {
        guard let image = FieldImageBridge.normalizedImage(from: store.activeJPEGData) else {
            exportStatus = "Pick a photo from your library to render pixel crops."
            return
        }
        var saved = 0
        for spec in store.currentBatchSpecs {
            if let cropped = FieldImageBridge.cropImage(image, pixelRect: spec.pixelRect),
               let cleanJPEG = FieldImageBridge.jpegData(from: cropped) {
                if FieldImageBridge.saveToPhotoLibrary(cleanJPEG) {
                    saved += 1
                }
            }
        }
        exportStatus = "Saved \(saved) EXIF-free aspect crop(s) to Photo Library."
    }
    #endif
}
#endif
