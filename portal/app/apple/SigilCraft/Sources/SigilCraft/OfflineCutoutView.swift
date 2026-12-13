// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import SigilCraftCore

#if canImport(PhotosUI) && canImport(UIKit)
import PhotosUI
import UIKit
import UniformTypeIdentifiers

private struct OfflinePhotoPicker: UIViewControllerRepresentable {
    let onPicked: @MainActor @Sendable (UIImage) -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(onPicked: onPicked)
    }

    func makeUIViewController(context: Context) -> PHPickerViewController {
        var config = PHPickerConfiguration(photoLibrary: .shared())
        config.selectionLimit = 1
        config.filter = .images
        let picker = PHPickerViewController(configuration: config)
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ uiViewController: PHPickerViewController, context: Context) {}

    final class Coordinator: NSObject, PHPickerViewControllerDelegate, @unchecked Sendable {
        private let onPicked: @MainActor @Sendable (UIImage) -> Void

        init(onPicked: @escaping @MainActor @Sendable (UIImage) -> Void) {
            self.onPicked = onPicked
        }

        func picker(_ picker: PHPickerViewController, didFinishPicking results: [PHPickerResult]) {
            DispatchQueue.main.async {
                picker.dismiss(animated: true)
            }
            guard let provider = results.first?.itemProvider else { return }
            let typeId = provider.registeredContentTypes.first?.identifier ?? UTType.image.identifier
            let callback = self.onPicked
            provider.loadDataRepresentation(forTypeIdentifier: typeId) { data, _ in
                guard let data, let image = UIImage(data: data) else { return }
                Task { @MainActor in
                    callback(image)
                }
            }
        }
    }
}
#endif

struct OfflineCutoutView: View {
    @Bindable var store: SigilCraftStore
    @State private var showPicker = false
    @State private var keyMode: SigilKeyColorMode = .autoCorners
    @State private var tolerance: Double = 72
    @State private var featherRadius: Double = 1
    @State private var despillStrength: Double = 0.85
    @State private var dieCutPixels: Double = 4
    @State private var stickerTitle: String = "Cutout Sticker"

    @State private var sourceRGBA: (rgba: [UInt8], width: Int, height: Int)?
    @State private var matteResult: SigilMatteResult?
    @State private var sharePNGURL: URL?

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 16) {
                    previewStage
                    actionsRow
                    tuningControls
                }
                .padding(16)
            }
            .background(SigilCraftTheme.bg.ignoresSafeArea())
            .navigationTitle("Offline Matte Cutout")
            .onAppear {
                if sourceRGBA == nil {
                    loadSampleCalibrationSprite()
                }
            }
            #if canImport(PhotosUI) && canImport(UIKit)
            .sheet(isPresented: $showPicker) {
                OfflinePhotoPicker { uiImage in
                    if let converted = SigilImageBridge.rgbaBytes(from: uiImage, maxDimension: 420) {
                        sourceRGBA = converted
                        stickerTitle = "Photo Sticker"
                        runMatte()
                    }
                }
            }
            #endif
        }
    }

    private var previewStage: some View {
        VStack(spacing: 8) {
            ZStack {
                CheckerboardBackdrop()
                    .clipShape(RoundedRectangle(cornerRadius: 18, style: .continuous))
                #if canImport(UIKit)
                if let res = matteResult, let img = SigilImageBridge.uiImage(fromRGBA: res.rgbaBytes, width: res.width, height: res.height) {
                    Image(uiImage: img)
                        .resizable()
                        .scaledToFit()
                        .padding(18)
                } else {
                    Text("Pick a photo or tap Sample Cutout")
                        .font(.subheadline)
                        .foregroundStyle(SigilCraftTheme.fgSecondary)
                }
                #endif
            }
            .frame(height: 260)

            if let res = matteResult {
                HStack {
                    Text(String(format: "Subject Coverage: %.1f%%", res.subjectFraction * 100.0))
                    Spacer()
                    Text("\(res.width)x\(res.height)")
                    if res.isDegenerate {
                        Text("Adjust Key")
                            .foregroundStyle(SigilCraftTheme.amber)
                    } else {
                        Text("Zero-Cloud Local")
                            .foregroundStyle(SigilCraftTheme.green)
                    }
                }
                .font(.caption.monospaced())
                .foregroundStyle(SigilCraftTheme.fgSecondary)
            }
        }
    }

    private var actionsRow: some View {
        VStack(spacing: 10) {
            HStack(spacing: 10) {
                #if canImport(PhotosUI) && canImport(UIKit)
                Button {
                    showPicker = true
                } label: {
                    Label("Pick Photo", systemImage: "photo.on.rectangle")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .tint(SigilCraftTheme.green)
                #endif

                Button {
                    loadSampleCalibrationSprite()
                } label: {
                    Label("Sample Sprite", systemImage: "sparkles")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
            }

            HStack(spacing: 10) {
                Button {
                    if let res = matteResult {
                        store.saveCutoutToVault(title: stickerTitle, matte: res)
                    }
                } label: {
                    Label("Save Cutout", systemImage: "tray.and.arrow.down")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
                .disabled(matteResult == nil)

                #if canImport(UIKit)
                Button {
                    if let res = matteResult,
                       let img = SigilImageBridge.uiImage(fromRGBA: res.rgbaBytes, width: res.width, height: res.height),
                       let data = img.pngData() {
                        sharePNGURL = SigilImageBridge.writeTemporaryPNG(data, stem: "cutout")
                        UIImageWriteToSavedPhotosAlbum(img, nil, nil, nil)
                        store.statusBanner = "Saved transparent PNG cutout to Photos"
                    }
                } label: {
                    Label("Export PNG", systemImage: "square.and.arrow.up")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
                .disabled(matteResult == nil)
                #endif
            }

            if let shareURL = sharePNGURL {
                ShareLink(item: shareURL) {
                    Label("Share Cutout Sticker PNG", systemImage: "paperplane")
                        .font(.subheadline.weight(.medium))
                }
            }
        }
    }

    private var tuningControls: some View {
        VStack(alignment: .leading, spacing: 12) {
            TextField("Sticker Name", text: $stickerTitle)
                .textFieldStyle(.roundedBorder)

            Picker("Key Backdrop", selection: $keyMode) {
                ForEach(SigilKeyColorMode.allCases) { m in
                    Text(m.displayName).tag(m)
                }
            }
            .onChange(of: keyMode) { _, _ in runMatte() }

            VStack(alignment: .leading, spacing: 4) {
                Text("Key Tolerance: \(Int(tolerance))").font(.caption)
                Slider(value: $tolerance, in: 16...160, step: 2)
                    .onChange(of: tolerance) { _, _ in runMatte() }
            }

            VStack(alignment: .leading, spacing: 4) {
                Text("Edge Despill: \(Int(despillStrength * 100))%").font(.caption)
                Slider(value: $despillStrength, in: 0...1, step: 0.05)
                    .onChange(of: despillStrength) { _, _ in runMatte() }
            }

            VStack(alignment: .leading, spacing: 4) {
                Text("Die-Cut Vinyl Outline: \(Int(dieCutPixels)) px").font(.caption)
                Slider(value: $dieCutPixels, in: 0...14, step: 1)
                    .onChange(of: dieCutPixels) { _, _ in runMatte() }
            }

            Stepper("Edge Feather: \(Int(featherRadius)) px", value: $featherRadius, in: 0...3)
                .onChange(of: featherRadius) { _, _ in runMatte() }
        }
        .padding(16)
        .background(SigilCraftTheme.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private func loadSampleCalibrationSprite() {
        sourceRGBA = SigilMatteEngine.makeCalibrationSpriteRGBA(size: 160)
        stickerTitle = "Calibration Badge"
        runMatte()
    }

    private func runMatte() {
        guard let src = sourceRGBA else { return }
        let opts = SigilMatteOptions(
            keyMode: keyMode,
            tolerance: Int(tolerance),
            featherRadius: Int(featherRadius),
            despillStrength: despillStrength,
            dieCutBorderPixels: Int(dieCutPixels)
        )
        matteResult = SigilMatteEngine.process(rgba: src.rgba, width: src.width, height: src.height, options: opts)
    }
}
#endif
