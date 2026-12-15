// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import Foundation
import SwiftUI
import FieldSnapCore
#if canImport(PhotosUI)
import PhotosUI
#endif
#if canImport(UniformTypeIdentifiers)
import UniformTypeIdentifiers
#endif
#if canImport(UIKit)
import UIKit
#endif

#if canImport(PhotosUI) && canImport(UIKit)
private struct FieldPhotoPicker: UIViewControllerRepresentable {
    let onPicked: @MainActor @Sendable (Data) -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(onPicked: onPicked)
    }

    func makeUIViewController(context: Context) -> PHPickerViewController {
        var config = PHPickerConfiguration(photoLibrary: .shared())
        config.selectionLimit = 1
        config.filter = .images
        config.preferredAssetRepresentationMode = .current
        let picker = PHPickerViewController(configuration: config)
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ uiViewController: PHPickerViewController, context: Context) {}

    final class Coordinator: NSObject, PHPickerViewControllerDelegate, @unchecked Sendable {
        private let onPicked: @MainActor @Sendable (Data) -> Void

        init(onPicked: @escaping @MainActor @Sendable (Data) -> Void) {
            self.onPicked = onPicked
        }

        func picker(_ picker: PHPickerViewController, didFinishPicking results: [PHPickerResult]) {
            DispatchQueue.main.async {
                picker.dismiss(animated: true)
            }
            guard let provider = results.first?.itemProvider else { return }
            let typeId: String
            #if canImport(UniformTypeIdentifiers)
            typeId = provider.registeredContentTypes.first?.identifier ?? UTType.image.identifier
            #else
            typeId = "public.image"
            #endif
            let callback = self.onPicked
            provider.loadDataRepresentation(forTypeIdentifier: typeId) { data, _ in
                guard let data, !data.isEmpty else { return }
                Task { @MainActor in
                    callback(data)
                }
            }
        }
    }
}
#endif

struct ScrubberTabView: View {
    @Bindable var store: FieldSnapStore
    #if canImport(PhotosUI) && canImport(UIKit)
    @State private var showingPhotoPicker = false
    #endif
    @State private var exportedFileURL: URL?

    var body: some View {
        NavigationStack {
            List {
                Section {
                    riskHeaderCard
                }
                .listRowInsets(EdgeInsets(top: 8, leading: 16, bottom: 8, trailing: 16))

                Section("Photo Source") {
                    HStack(spacing: 12) {
                        #if canImport(PhotosUI) && canImport(UIKit)
                        Button {
                            showingPhotoPicker = true
                        } label: {
                            Label("Pick Photo", systemImage: "photo.on.rectangle")
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(FieldTheme.amber)
                        .accessibilityLabel("Pick a photo from your library to inspect EXIF metadata")
                        #endif

                        Button {
                            store.loadSampleGPSPhoto()
                            exportedFileURL = nil
                        } label: {
                            Label("Sample GPS", systemImage: "location.viewfinder")
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.bordered)
                        .accessibilityLabel("Load built-in sample photo with GPS coordinates")
                    }
                    .padding(.vertical, 4)

                    LabeledContent("File", value: store.activePhotoName)
                    LabeledContent("Size", value: ByteCountFormatter.string(fromByteCount: Int64(store.inspectionReport.fileSizeBytes), countStyle: .file))
                }

                Section("One-Tap Action") {
                    Button {
                        store.runOneTapScrub()
                        #if canImport(UIKit)
                        let stem = store.activePhotoName.replacingOccurrences(of: ".jpg", with: "")
                        exportedFileURL = FieldImageBridge.writeTemporaryFile(
                            store.activeJPEGData,
                            filename: "\(stem)_scrubbed.jpg"
                        )
                        #endif
                    } label: {
                        HStack {
                            Spacer()
                            Label(
                                store.inspectionReport.risk == .clean ? "Already Clean — Re-Verify" : "Scrub EXIF & GPS Now",
                                systemImage: store.inspectionReport.risk == .clean ? "checkmark.shield.fill" : "shield.slash.fill"
                            )
                            .font(.headline)
                            Spacer()
                        }
                        .padding(.vertical, 6)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(store.inspectionReport.risk == .clean ? FieldTheme.green : FieldTheme.amber)
                    .accessibilityLabel("Scrub EXIF and GPS metadata from the selected photo")

                    if let result = store.lastScrubResult {
                        VStack(alignment: .leading, spacing: 6) {
                            Text("Scrub Complete")
                                .font(.subheadline.bold())
                                .foregroundStyle(FieldTheme.green)
                            Text("Removed \(result.bytesRemoved) bytes across \(result.removedSegments.isEmpty ? "0 segments" : result.removedSegments.joined(separator: ", ")).")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }

                        #if canImport(UIKit)
                        HStack(spacing: 12) {
                            if let url = exportedFileURL {
                                ShareLink(item: url) {
                                    Label("Share Clean JPEG", systemImage: "square.and.arrow.up")
                                        .frame(maxWidth: .infinity)
                                }
                                .buttonStyle(.bordered)
                            }

                            Button {
                                if FieldImageBridge.saveToPhotoLibrary(store.activeJPEGData) {
                                    store.statusMessage = "Saved clean JPEG to Photo Library."
                                }
                            } label: {
                                Label("Save to Photos", systemImage: "square.and.arrow.down")
                                    .frame(maxWidth: .infinity)
                            }
                            .buttonStyle(.bordered)
                        }
                        #endif
                    }
                }

                Section("Detected Metadata (\(store.inspectionReport.tags.count))") {
                    if store.inspectionReport.tags.isEmpty {
                        Label("No EXIF, GPS, XMP, IPTC, or comment tags present.", systemImage: "checkmark.seal.fill")
                            .foregroundStyle(FieldTheme.green)
                    } else {
                        ForEach(store.inspectionReport.tags) { tag in
                            HStack(alignment: .top) {
                                VStack(alignment: .leading, spacing: 2) {
                                    HStack(spacing: 6) {
                                        Text(tag.group)
                                            .font(.caption2.bold())
                                            .padding(.horizontal, 6)
                                            .padding(.vertical, 2)
                                            .background(tag.isSensitive ? FieldTheme.danger.opacity(0.2) : FieldTheme.green.opacity(0.2))
                                            .foregroundStyle(tag.isSensitive ? FieldTheme.danger : FieldTheme.green)
                                            .clipShape(Capsule())
                                        Text(tag.name)
                                            .font(.subheadline.weight(.medium))
                                    }
                                    Text(tag.value)
                                        .font(.caption.monospaced())
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                if tag.isSensitive {
                                    Image(systemName: "exclamationmark.triangle.fill")
                                        .foregroundStyle(FieldTheme.amber)
                                        .accessibilityLabel("Sensitive metadata tag")
                                }
                            }
                            .padding(.vertical, 2)
                        }
                    }
                }

                if let msg = store.statusMessage {
                    Section("Status") {
                        Text(msg)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .navigationTitle("FieldSnap EXIF")
            #if canImport(PhotosUI) && canImport(UIKit)
            .sheet(isPresented: $showingPhotoPicker) {
                FieldPhotoPicker { raw in
                    var width: Int?
                    var height: Int?
                    var jpegData = raw
                    if let img = UIImage(data: raw), let cg = img.cgImage {
                        width = cg.width
                        height = cg.height
                        if ExifScrubberEngine.inspect(jpegData: raw).isValidJPEG == false,
                           let converted = img.jpegData(compressionQuality: 0.94) {
                            jpegData = converted
                        }
                    }
                    store.loadPhotoData(jpegData, filename: "library_photo.jpg", pixelWidth: width, pixelHeight: height)
                    exportedFileURL = nil
                }
            }
            #endif
        }
    }

    private var riskHeaderCard: some View {
        let risk = store.inspectionReport.risk
        let accent: Color = switch risk {
        case .clean: FieldTheme.green
        case .moderate: FieldTheme.amber
        case .high: FieldTheme.danger
        }
        let icon: String = switch risk {
        case .clean: "checkmark.shield.fill"
        case .moderate: "exclamationmark.shield.fill"
        case .high: "location.slash.fill"
        }

        return HStack(spacing: 14) {
            Image(systemName: icon)
                .font(.system(size: 32))
                .foregroundStyle(accent)
                .accessibilityHidden(true)

            VStack(alignment: .leading, spacing: 4) {
                Text(risk.label)
                    .font(.headline)
                    .foregroundStyle(accent)
                Text(store.inspectionReport.summary)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                if let gps = store.inspectionReport.gps {
                    Text("GPS: \(gps.formattedString)")
                        .font(.caption2.monospaced())
                        .foregroundStyle(FieldTheme.danger)
                }
            }
            Spacer()
        }
        .padding(.vertical, 6)
        .accessibilityElement(children: .combine)
    }
}
#endif
