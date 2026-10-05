import AVFoundation
import AppKit
import SwiftUI

/// Mirror: the front camera, flipped like a mirror, to check yourself before a call. The camera
/// runs only while this tab is on screen (its light goes off when you leave it). Nothing is recorded.
struct MirrorWidget: View {
    @State private var camera = CameraMirror()

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 16).fill(.black)
            switch camera.status {
            case .running:
                CameraPreview(session: camera.session)
                    .clipShape(RoundedRectangle(cornerRadius: 16))
            case .denied:
                message("Allow the camera for Autm in System Settings › Privacy & Security › Camera",
                        button: "Open Settings") {
                    NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Camera")!)
                }
            case .noCamera:
                message("No camera found", button: nil) {}
            case .starting:
                ProgressView().controlSize(.small)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .onAppear { camera.start() }
        .onDisappear { camera.stop() }
    }

    private func message(_ text: String, button: String?, action: @escaping () -> Void) -> some View {
        VStack(spacing: 10) {
            Image(systemName: "video.slash").font(.system(size: 22)).foregroundStyle(Glass.muted)
            Text(text).font(.system(size: 12.5, weight: .medium)).foregroundStyle(Glass.muted).multilineTextAlignment(.center)
            if let button { Button(button, action: action).buttonStyle(.rich(.zinc, size: .small)) }
        }
        .padding(20)
    }
}

@Observable
final class CameraMirror {
    enum Status { case starting, running, denied, noCamera }
    var status: Status = .starting
    @ObservationIgnored let session = AVCaptureSession()
    @ObservationIgnored private var configured = false
    @ObservationIgnored private let queue = DispatchQueue(label: "autm.mirror")

    func start() {
        // rendering snapshots: never ask for (or turn on) the camera
        if UserDefaults.standard.string(forKey: "AUTMHubSnapshot") != nil { return status = .noCamera }
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized: run()
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .video) { ok in
                Task { @MainActor in ok ? self.run() : (self.status = .denied) }
            }
        default: status = .denied
        }
    }

    func stop() {
        let session = session
        queue.async { if session.isRunning { session.stopRunning() } }
    }

    private func run() {
        if !configured {
            let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .front)
                ?? AVCaptureDevice.default(for: .video)
            guard let device, let input = try? AVCaptureDeviceInput(device: device) else {
                status = .noCamera
                return
            }
            session.beginConfiguration()
            session.sessionPreset = .high
            if session.canAddInput(input) { session.addInput(input) }
            session.commitConfiguration()
            configured = true
        }
        let session = session
        queue.async {
            session.startRunning()
            Task { @MainActor in self.status = .running }
        }
    }
}

/// The live preview layer, mirrored and filling the frame.
private struct CameraPreview: NSViewRepresentable {
    let session: AVCaptureSession

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        view.wantsLayer = true
        let layer = AVCaptureVideoPreviewLayer(session: session)
        layer.videoGravity = .resizeAspectFill
        layer.autoresizingMask = [.layerWidthSizable, .layerHeightSizable]
        if let c = layer.connection, c.isVideoMirroringSupported {
            c.automaticallyAdjustsVideoMirroring = false
            c.isVideoMirrored = true
        }
        view.layer = layer
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {}
}
