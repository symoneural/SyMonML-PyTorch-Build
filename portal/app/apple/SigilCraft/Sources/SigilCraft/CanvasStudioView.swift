// Copyright © SymonSaysLLC. Proprietary Software (100% First-Party Provenance).

#if canImport(SwiftUI)
import SwiftUI
import SigilCraftCore

#if canImport(UIKit)
import UIKit
#endif

struct CheckerboardBackdrop: View {
    var body: some View {
        Canvas { ctx, size in
            let step: CGFloat = 14
            for row in 0...Int(size.height / step) {
                for col in 0...Int(size.width / step) {
                    let dark = (row + col).isMultiple(of: 2)
                    let rect = CGRect(x: CGFloat(col) * step, y: CGFloat(row) * step, width: step, height: step)
                    ctx.fill(Path(rect), with: .color(dark ? Color(white: 0.16) : Color(white: 0.21)))
                }
            }
        }
    }
}

struct SigilVectorPreview: View {
    let design: SigilDesign

    var body: some View {
        Canvas { ctx, size in
            let side = min(size.width, size.height)
            let ox = (size.width - side) / 2.0
            let oy = (size.height - side) / 2.0
            let center = CGPoint(x: size.width / 2.0, y: size.height / 2.0)

            if design.dieCutBorderWidth > 0 || design.includeBackingDisc {
                let rad = side * 0.44
                let discRect = CGRect(x: center.x - rad, y: center.y - rad, width: rad * 2, height: rad * 2)
                ctx.fill(Path(ellipseIn: discRect), with: .color(SigilCraftTheme.color(fromHex: design.palette.backingHex)))
                if design.dieCutBorderWidth > 0 {
                    ctx.stroke(
                        Path(ellipseIn: discRect),
                        with: .color(SigilCraftTheme.fg),
                        lineWidth: design.dieCutBorderWidth * 2.0 * (side / 512.0)
                    )
                }
            }

            let paths = SigilGeometryEngine.strokePaths(for: design, canvasSize: Double(side))
            for stroke in paths where !stroke.points.isEmpty {
                var path = Path()
                path.move(to: CGPoint(x: ox + stroke.points[0].x, y: oy + stroke.points[0].y))
                for pt in stroke.points.dropFirst() {
                    path.addLine(to: CGPoint(x: ox + pt.x, y: oy + pt.y))
                }
                if stroke.closed {
                    path.closeSubpath()
                }
                let colHex = stroke.useAccentColor ? design.palette.accentHex : design.palette.primaryHex
                ctx.stroke(
                    path,
                    with: .color(SigilCraftTheme.color(fromHex: colHex)),
                    style: StrokeStyle(
                        lineWidth: stroke.lineWidth * (side / 512.0),
                        lineCap: .round,
                        lineJoin: .round
                    )
                )
            }
        }
    }
}

struct CanvasStudioView: View {
    @Bindable var store: SigilCraftStore
    @State private var exportedFileURL: URL?
    @Environment(\.horizontalSizeClass) private var sizeClass

    var body: some View {
        NavigationStack {
            ScrollView {
                Group {
                    if sizeClass == .regular {
                        HStack(alignment: .top, spacing: 20) {
                            previewCard.frame(maxWidth: 420)
                            controlsForm.frame(maxWidth: .infinity)
                        }
                    } else {
                        VStack(spacing: 16) {
                            previewCard
                            controlsForm
                        }
                    }
                }
                .padding(16)
            }
            .background(SigilCraftTheme.bg.ignoresSafeArea())
            .navigationTitle("SigilCraft Studio")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        store.saveCurrentDesignToVault()
                    } label: {
                        Label("Save", systemImage: "tray.and.arrow.down")
                    }
                    .accessibilityLabel("Save sigil to offline Vault")
                }
            }
        }
    }

    private var previewCard: some View {
        VStack(spacing: 12) {
            ZStack {
                CheckerboardBackdrop()
                    .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
                SigilVectorPreview(design: store.design)
                    .padding(16)
            }
            .frame(height: 280)
            .overlay(
                RoundedRectangle(cornerRadius: 20, style: .continuous)
                    .stroke(Color.white.opacity(0.08), lineWidth: 1)
            )
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Live sigil preview for \(store.design.title)")

            HStack(spacing: 10) {
                Button {
                    store.saveCurrentDesignToVault()
                } label: {
                    Label("Save Offline", systemImage: "checkmark.seal")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .tint(SigilCraftTheme.green)

                Button {
                    copySVGMarkup()
                } label: {
                    Label("Copy SVG", systemImage: "doc.on.doc")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
                .accessibilityHint("Copies crisp scalable vector SVG to clipboard")

                #if canImport(UIKit)
                Button {
                    if let pngData = SigilImageBridge.renderDesignToPNGData(store.design, size: 1024) {
                        exportedFileURL = SigilImageBridge.writeTemporaryPNG(pngData, stem: "sigilcraft")
                        if let img = UIImage(data: pngData) {
                            UIImageWriteToSavedPhotosAlbum(img, nil, nil, nil)
                            store.statusBanner = "Saved 1024px transparent PNG to Photos & ready to share"
                        }
                    }
                } label: {
                    Label("PNG", systemImage: "photo")
                }
                .buttonStyle(.bordered)
                #endif
            }

            if let url = exportedFileURL {
                ShareLink(item: url) {
                    Label("Share 1024px Transparent PNG", systemImage: "square.and.arrow.up")
                        .font(.subheadline.weight(.medium))
                }
            }

            if let banner = store.statusBanner {
                Text(banner)
                    .font(.caption)
                    .foregroundStyle(SigilCraftTheme.amber)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    private var controlsForm: some View {
        VStack(alignment: .leading, spacing: 14) {
            TextField("Sigil Title", text: $store.design.title)
                .textFieldStyle(.roundedBorder)

            Picker("Geometry", selection: $store.design.shape) {
                ForEach(SigilPresetShape.allCases) { s in
                    Text(s.displayName).tag(s)
                }
            }
            .pickerStyle(.menu)

            Picker("Palette", selection: $store.design.palette) {
                ForEach(SigilPalettePreset.allCases) { p in
                    Text(p.displayName).tag(p)
                }
            }
            .pickerStyle(.menu)

            Stepper("Sides / Frequency: \(store.design.sides)", value: $store.design.sides, in: 3...12)
            Stepper("Rings / Layers: \(store.design.rings)", value: $store.design.rings, in: 1...4)

            VStack(alignment: .leading, spacing: 4) {
                Text("Rotation: \(Int(store.design.rotationDegrees))°").font(.caption)
                Slider(value: $store.design.rotationDegrees, in: 0...360, step: 5)
            }
            VStack(alignment: .leading, spacing: 4) {
                Text("Stroke Weight: \(Int(store.design.strokeWidth)) px").font(.caption)
                Slider(value: $store.design.strokeWidth, in: 4...30, step: 1)
            }
            VStack(alignment: .leading, spacing: 4) {
                Text("Die-Cut Sticker Border: \(Int(store.design.dieCutBorderWidth)) px").font(.caption)
                Slider(value: $store.design.dieCutBorderWidth, in: 0...24, step: 1)
            }
            Toggle("Dark Disc Backdrop", isOn: $store.design.includeBackingDisc)
        }
        .padding(16)
        .background(SigilCraftTheme.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private func copySVGMarkup() {
        let svg = SigilGeometryEngine.exportSVG(for: store.design, size: 512)
        #if canImport(UIKit)
        UIPasteboard.general.string = svg
        #endif
        store.statusBanner = "Copied crisp 512px SVG (\(svg.count) chars)"
    }
}
#endif
