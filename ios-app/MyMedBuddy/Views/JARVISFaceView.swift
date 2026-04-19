//
//  JARVISFaceView.swift
//  MyMedBuddy
//
//  3D Animated JARVIS Face with Lip Sync and Expressions
//  Owner-only feature for developer use
//

import SwiftUI
import SceneKit
import AVFoundation

// MARK: - JARVIS Expression States
enum JARVISExpression: String, CaseIterable {
    case neutral = "neutral"
    case speaking = "speaking"
    case thinking = "thinking"
    case happy = "happy"
    case concerned = "concerned"
    case alert = "alert"
    case listening = "listening"
}

// MARK: - JARVIS Face View Model
@MainActor
class JARVISFaceViewModel: ObservableObject {
    @Published var currentExpression: JARVISExpression = .neutral
    @Published var isSpeaking: Bool = false
    @Published var audioLevel: Float = 0.0
    @Published var mouthOpenAmount: Float = 0.0
    @Published var eyeGlow: Float = 0.8
    @Published var statusText: String = "Online"

    private var audioLevelTimer: Timer?
    private var expressionTimer: Timer?

    // Simulate audio levels for lip sync (replace with real audio analysis)
    func startSpeaking() {
        isSpeaking = true
        currentExpression = .speaking

        // Simulate varying audio levels for lip sync
        audioLevelTimer = Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { [weak self] _ in
            Task { @MainActor in
                guard let self = self, self.isSpeaking else { return }
                // Random audio level simulation - replace with actual audio amplitude
                self.audioLevel = Float.random(in: 0.1...1.0)
                self.mouthOpenAmount = self.audioLevel * 0.8
            }
        }
    }

    func stopSpeaking() {
        isSpeaking = false
        audioLevelTimer?.invalidate()
        audioLevelTimer = nil

        // Animate mouth closing
        withAnimation(.easeOut(duration: 0.2)) {
            audioLevel = 0
            mouthOpenAmount = 0
        }

        // Return to neutral after a moment
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
            self?.currentExpression = .neutral
        }
    }

    func setExpression(_ expression: JARVISExpression, duration: TimeInterval = 0) {
        withAnimation(.easeInOut(duration: 0.3)) {
            currentExpression = expression
        }

        if duration > 0 {
            DispatchQueue.main.asyncAfter(deadline: .now() + duration) { [weak self] in
                self?.currentExpression = .neutral
            }
        }
    }

    func updateWithAudioLevel(_ level: Float) {
        audioLevel = level
        mouthOpenAmount = min(level * 1.2, 1.0)
    }

    // Idle animations
    func startIdleAnimations() {
        expressionTimer = Timer.scheduledTimer(withTimeInterval: 3.0, repeats: true) { [weak self] _ in
            Task { @MainActor in
                guard let self = self, !self.isSpeaking else { return }
                // Subtle eye glow pulse
                withAnimation(.easeInOut(duration: 1.5)) {
                    self.eyeGlow = Float.random(in: 0.7...1.0)
                }
            }
        }
    }

    func stopIdleAnimations() {
        expressionTimer?.invalidate()
        expressionTimer = nil
    }
}

// MARK: - SceneKit JARVIS Face
struct JARVISSceneView: UIViewRepresentable {
    @ObservedObject var viewModel: JARVISFaceViewModel

    func makeUIView(context: Context) -> SCNView {
        let sceneView = SCNView()
        sceneView.backgroundColor = UIColor(red: 0.02, green: 0.02, blue: 0.05, alpha: 1.0)
        sceneView.antialiasingMode = .multisampling4X
        sceneView.autoenablesDefaultLighting = false
        sceneView.allowsCameraControl = false

        let scene = createJARVISScene()
        sceneView.scene = scene

        context.coordinator.sceneView = sceneView
        context.coordinator.setupNodes(scene: scene)

        return sceneView
    }

    func updateUIView(_ sceneView: SCNView, context: Context) {
        context.coordinator.updateFace(
            mouthOpen: viewModel.mouthOpenAmount,
            expression: viewModel.currentExpression,
            eyeGlow: viewModel.eyeGlow
        )
    }

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    private func createJARVISScene() -> SCNScene {
        let scene = SCNScene()

        // Camera
        let cameraNode = SCNNode()
        cameraNode.camera = SCNCamera()
        cameraNode.position = SCNVector3(0, 0, 5)
        scene.rootNode.addChildNode(cameraNode)

        // Ambient light
        let ambientLight = SCNNode()
        ambientLight.light = SCNLight()
        ambientLight.light?.type = .ambient
        ambientLight.light?.color = UIColor(red: 0, green: 0.4, blue: 0.6, alpha: 1)
        ambientLight.light?.intensity = 300
        scene.rootNode.addChildNode(ambientLight)

        // Key light (blue JARVIS glow)
        let keyLight = SCNNode()
        keyLight.light = SCNLight()
        keyLight.light?.type = .directional
        keyLight.light?.color = UIColor(red: 0, green: 0.8, blue: 1, alpha: 1)
        keyLight.light?.intensity = 800
        keyLight.position = SCNVector3(2, 2, 5)
        keyLight.eulerAngles = SCNVector3(-0.3, 0.3, 0)
        scene.rootNode.addChildNode(keyLight)

        // Create JARVIS face geometry
        let faceNode = createJARVISFace()
        faceNode.name = "jarvisFace"
        scene.rootNode.addChildNode(faceNode)

        // Add holographic ring effect
        let ringNode = createHolographicRings()
        ringNode.name = "holoRings"
        scene.rootNode.addChildNode(ringNode)

        // Add particle effects
        if let particles = createParticleSystem() {
            let particleNode = SCNNode()
            particleNode.addParticleSystem(particles)
            particleNode.position = SCNVector3(0, 0, -1)
            scene.rootNode.addChildNode(particleNode)
        }

        return scene
    }

    private func createJARVISFace() -> SCNNode {
        let faceContainer = SCNNode()

        // Head outline (wireframe sphere segments)
        let headGeometry = SCNSphere(radius: 1.5)
        headGeometry.segmentCount = 32

        let headMaterial = SCNMaterial()
        headMaterial.diffuse.contents = UIColor.clear
        headMaterial.emission.contents = UIColor(red: 0, green: 0.7, blue: 1, alpha: 0.3)
        headMaterial.fillMode = .lines
        headMaterial.isDoubleSided = true
        headGeometry.materials = [headMaterial]

        let headNode = SCNNode(geometry: headGeometry)
        headNode.name = "head"
        faceContainer.addChildNode(headNode)

        // Eyes (glowing orbs)
        let eyeGeometry = SCNSphere(radius: 0.15)
        let eyeMaterial = SCNMaterial()
        eyeMaterial.diffuse.contents = UIColor(red: 0, green: 0.9, blue: 1, alpha: 1)
        eyeMaterial.emission.contents = UIColor(red: 0, green: 0.9, blue: 1, alpha: 1)
        eyeMaterial.emission.intensity = 1.5
        eyeGeometry.materials = [eyeMaterial]

        let leftEye = SCNNode(geometry: eyeGeometry)
        leftEye.name = "leftEye"
        leftEye.position = SCNVector3(-0.4, 0.3, 1.2)
        faceContainer.addChildNode(leftEye)

        let rightEye = SCNNode(geometry: eyeGeometry)
        rightEye.name = "rightEye"
        rightEye.position = SCNVector3(0.4, 0.3, 1.2)
        faceContainer.addChildNode(rightEye)

        // Eye glow rings
        let eyeRingGeometry = SCNTorus(ringRadius: 0.2, pipeRadius: 0.02)
        let eyeRingMaterial = SCNMaterial()
        eyeRingMaterial.diffuse.contents = UIColor(red: 0, green: 0.8, blue: 1, alpha: 0.5)
        eyeRingMaterial.emission.contents = UIColor(red: 0, green: 0.8, blue: 1, alpha: 1)
        eyeRingGeometry.materials = [eyeRingMaterial]

        let leftEyeRing = SCNNode(geometry: eyeRingGeometry)
        leftEyeRing.position = SCNVector3(-0.4, 0.3, 1.1)
        leftEyeRing.eulerAngles = SCNVector3(Float.pi / 2, 0, 0)
        faceContainer.addChildNode(leftEyeRing)

        let rightEyeRing = SCNNode(geometry: eyeRingGeometry)
        rightEyeRing.position = SCNVector3(0.4, 0.3, 1.1)
        rightEyeRing.eulerAngles = SCNVector3(Float.pi / 2, 0, 0)
        faceContainer.addChildNode(rightEyeRing)

        // Mouth (animated bar for lip sync)
        let mouthGeometry = SCNBox(width: 0.6, height: 0.08, length: 0.05, chamferRadius: 0.02)
        let mouthMaterial = SCNMaterial()
        mouthMaterial.diffuse.contents = UIColor(red: 0, green: 0.9, blue: 1, alpha: 1)
        mouthMaterial.emission.contents = UIColor(red: 0, green: 0.9, blue: 1, alpha: 1)
        mouthGeometry.materials = [mouthMaterial]

        let mouthNode = SCNNode(geometry: mouthGeometry)
        mouthNode.name = "mouth"
        mouthNode.position = SCNVector3(0, -0.3, 1.3)
        faceContainer.addChildNode(mouthNode)

        // Mouth opening (animated)
        let mouthOpenGeometry = SCNBox(width: 0.5, height: 0.01, length: 0.05, chamferRadius: 0.01)
        let mouthOpenMaterial = SCNMaterial()
        mouthOpenMaterial.diffuse.contents = UIColor(red: 0, green: 0.5, blue: 0.8, alpha: 0.8)
        mouthOpenMaterial.emission.contents = UIColor(red: 0, green: 0.5, blue: 0.8, alpha: 1)
        mouthOpenGeometry.materials = [mouthOpenMaterial]

        let mouthOpenNode = SCNNode(geometry: mouthOpenGeometry)
        mouthOpenNode.name = "mouthOpen"
        mouthOpenNode.position = SCNVector3(0, -0.35, 1.3)
        faceContainer.addChildNode(mouthOpenNode)

        // Facial structure lines (holographic effect)
        let faceLines = createFaceStructureLines()
        faceContainer.addChildNode(faceLines)

        return faceContainer
    }

    private func createFaceStructureLines() -> SCNNode {
        let container = SCNNode()

        // Cheekbone lines
        let linePositions: [(start: SCNVector3, end: SCNVector3)] = [
            // Left cheek
            (SCNVector3(-0.8, 0, 1.0), SCNVector3(-0.4, -0.4, 1.2)),
            (SCNVector3(-0.9, 0.2, 0.8), SCNVector3(-0.5, 0.1, 1.1)),
            // Right cheek
            (SCNVector3(0.8, 0, 1.0), SCNVector3(0.4, -0.4, 1.2)),
            (SCNVector3(0.9, 0.2, 0.8), SCNVector3(0.5, 0.1, 1.1)),
            // Brow
            (SCNVector3(-0.6, 0.5, 1.1), SCNVector3(-0.2, 0.6, 1.2)),
            (SCNVector3(0.6, 0.5, 1.1), SCNVector3(0.2, 0.6, 1.2)),
            // Nose bridge
            (SCNVector3(0, 0.4, 1.3), SCNVector3(0, 0, 1.4)),
            // Jaw
            (SCNVector3(-0.6, -0.5, 1.0), SCNVector3(0, -0.7, 1.1)),
            (SCNVector3(0.6, -0.5, 1.0), SCNVector3(0, -0.7, 1.1)),
        ]

        for (start, end) in linePositions {
            let line = createLine(from: start, to: end)
            container.addChildNode(line)
        }

        return container
    }

    private func createLine(from start: SCNVector3, to end: SCNVector3) -> SCNNode {
        let vector = SCNVector3(end.x - start.x, end.y - start.y, end.z - start.z)
        let distance = sqrt(vector.x * vector.x + vector.y * vector.y + vector.z * vector.z)

        let cylinder = SCNCylinder(radius: 0.01, height: CGFloat(distance))
        let material = SCNMaterial()
        material.diffuse.contents = UIColor(red: 0, green: 0.7, blue: 1, alpha: 0.6)
        material.emission.contents = UIColor(red: 0, green: 0.7, blue: 1, alpha: 0.8)
        cylinder.materials = [material]

        let node = SCNNode(geometry: cylinder)
        node.position = SCNVector3(
            (start.x + end.x) / 2,
            (start.y + end.y) / 2,
            (start.z + end.z) / 2
        )

        // Calculate rotation
        let up = SCNVector3(0, 1, 0)
        let cross = SCNVector3(
            up.y * vector.z - up.z * vector.y,
            up.z * vector.x - up.x * vector.z,
            up.x * vector.y - up.y * vector.x
        )
        let dot = up.x * vector.x + up.y * vector.y + up.z * vector.z
        let angle = atan2(sqrt(cross.x * cross.x + cross.y * cross.y + cross.z * cross.z), dot)

        if angle != 0 {
            let normalizedCross = SCNVector3(
                cross.x / sqrt(cross.x * cross.x + cross.y * cross.y + cross.z * cross.z),
                cross.y / sqrt(cross.x * cross.x + cross.y * cross.y + cross.z * cross.z),
                cross.z / sqrt(cross.x * cross.x + cross.y * cross.y + cross.z * cross.z)
            )
            node.rotation = SCNVector4(normalizedCross.x, normalizedCross.y, normalizedCross.z, angle)
        }

        return node
    }

    private func createHolographicRings() -> SCNNode {
        let container = SCNNode()

        // Multiple rotating rings
        for i in 0..<3 {
            let ringGeometry = SCNTorus(ringRadius: CGFloat(2.0 + Double(i) * 0.3), pipeRadius: 0.01)
            let ringMaterial = SCNMaterial()
            ringMaterial.diffuse.contents = UIColor(red: 0, green: 0.7, blue: 1, alpha: CGFloat(0.3 - Double(i) * 0.08))
            ringMaterial.emission.contents = UIColor(red: 0, green: 0.7, blue: 1, alpha: 0.5)
            ringGeometry.materials = [ringMaterial]

            let ringNode = SCNNode(geometry: ringGeometry)
            ringNode.name = "ring\(i)"
            ringNode.eulerAngles = SCNVector3(
                Float.pi / 2 + Float(i) * 0.2,
                Float(i) * 0.3,
                0
            )

            // Add rotation animation
            let rotation = CABasicAnimation(keyPath: "rotation")
            rotation.toValue = NSValue(scnVector4: SCNVector4(0, 1, 0, Float.pi * 2))
            rotation.duration = Double(8 + i * 2)
            rotation.repeatCount = .infinity
            ringNode.addAnimation(rotation, forKey: "rotation\(i)")

            container.addChildNode(ringNode)
        }

        return container
    }

    private func createParticleSystem() -> SCNParticleSystem? {
        let particles = SCNParticleSystem()
        particles.particleSize = 0.02
        particles.particleColor = UIColor(red: 0, green: 0.8, blue: 1, alpha: 0.6)
        particles.particleColorVariation = SCNVector4(0, 0.1, 0.1, 0.2)
        particles.birthRate = 20
        particles.particleLifeSpan = 3
        particles.spreadingAngle = 180
        particles.emitterShape = SCNSphere(radius: 2)
        particles.particleVelocity = 0.1
        particles.particleVelocityVariation = 0.05
        particles.blendMode = .additive

        return particles
    }

    class Coordinator {
        var sceneView: SCNView?
        var mouthNode: SCNNode?
        var mouthOpenNode: SCNNode?
        var leftEyeNode: SCNNode?
        var rightEyeNode: SCNNode?
        var headNode: SCNNode?

        func setupNodes(scene: SCNScene) {
            mouthNode = scene.rootNode.childNode(withName: "mouth", recursively: true)
            mouthOpenNode = scene.rootNode.childNode(withName: "mouthOpen", recursively: true)
            leftEyeNode = scene.rootNode.childNode(withName: "leftEye", recursively: true)
            rightEyeNode = scene.rootNode.childNode(withName: "rightEye", recursively: true)
            headNode = scene.rootNode.childNode(withName: "head", recursively: true)
        }

        func updateFace(mouthOpen: Float, expression: JARVISExpression, eyeGlow: Float) {
            // Animate mouth opening for lip sync
            SCNTransaction.begin()
            SCNTransaction.animationDuration = 0.05

            if let mouthOpenNode = mouthOpenNode {
                // Scale and position mouth opening based on audio level
                let openAmount = CGFloat(mouthOpen * 0.3)
                mouthOpenNode.scale = SCNVector3(1, 1 + Float(openAmount * 3), 1)
                mouthOpenNode.position.y = -0.35 - Float(openAmount * 0.15)
            }

            // Update eye glow
            if let leftEye = leftEyeNode, let rightEye = rightEyeNode {
                let glowIntensity = CGFloat(eyeGlow)
                if let leftMaterial = leftEye.geometry?.firstMaterial {
                    leftMaterial.emission.intensity = glowIntensity
                }
                if let rightMaterial = rightEye.geometry?.firstMaterial {
                    rightMaterial.emission.intensity = glowIntensity
                }
            }

            // Expression-based modifications
            switch expression {
            case .thinking:
                // Slight head tilt
                headNode?.eulerAngles.z = 0.1
            case .concerned:
                // Furrow effect (eyes closer)
                leftEyeNode?.position.x = -0.35
                rightEyeNode?.position.x = 0.35
            case .alert:
                // Eyes wider (scale up)
                leftEyeNode?.scale = SCNVector3(1.2, 1.2, 1.2)
                rightEyeNode?.scale = SCNVector3(1.2, 1.2, 1.2)
            case .happy:
                // Slight upward eye curve effect
                leftEyeNode?.position.y = 0.35
                rightEyeNode?.position.y = 0.35
            default:
                // Reset to neutral
                headNode?.eulerAngles.z = 0
                leftEyeNode?.position = SCNVector3(-0.4, 0.3, 1.2)
                rightEyeNode?.position = SCNVector3(0.4, 0.3, 1.2)
                leftEyeNode?.scale = SCNVector3(1, 1, 1)
                rightEyeNode?.scale = SCNVector3(1, 1, 1)
            }

            SCNTransaction.commit()
        }
    }
}

// MARK: - Main JARVIS Face View (SwiftUI)
struct JARVISFaceView: View {
    @StateObject private var viewModel = JARVISFaceViewModel()
    @State private var showControls = false

    var body: some View {
        ZStack {
            // Background
            Color(red: 0.02, green: 0.02, blue: 0.05)
                .ignoresSafeArea()

            VStack(spacing: 0) {
                // Status bar
                HStack {
                    Circle()
                        .fill(Color.cyan)
                        .frame(width: 8, height: 8)
                    Text("J.A.R.V.I.S.")
                        .font(.system(size: 14, weight: .medium, design: .monospaced))
                        .foregroundColor(.cyan)
                    Spacer()
                    Text(viewModel.statusText)
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundColor(.cyan.opacity(0.7))
                }
                .padding(.horizontal)
                .padding(.top, 8)

                // 3D Face
                JARVISSceneView(viewModel: viewModel)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)

                // Control buttons (for testing)
                if showControls {
                    HStack(spacing: 20) {
                        Button("Speak") {
                            viewModel.startSpeaking()
                            DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
                                viewModel.stopSpeaking()
                            }
                        }
                        .buttonStyle(JARVISFaceButtonStyle())

                        Button("Think") {
                            viewModel.setExpression(.thinking, duration: 2)
                        }
                        .buttonStyle(JARVISFaceButtonStyle())

                        Button("Alert") {
                            viewModel.setExpression(.alert, duration: 2)
                        }
                        .buttonStyle(JARVISFaceButtonStyle())
                    }
                    .padding()
                }
            }
        }
        .onAppear {
            viewModel.startIdleAnimations()
        }
        .onDisappear {
            viewModel.stopIdleAnimations()
        }
        .onTapGesture(count: 2) {
            showControls.toggle()
        }
    }

    // Public methods to control from parent
    func startSpeaking() {
        viewModel.startSpeaking()
    }

    func stopSpeaking() {
        viewModel.stopSpeaking()
    }

    func updateAudioLevel(_ level: Float) {
        viewModel.updateWithAudioLevel(level)
    }

    func setExpression(_ expression: JARVISExpression) {
        viewModel.setExpression(expression)
    }
}

// MARK: - Button Style
struct JARVISFaceButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12, weight: .medium, design: .monospaced))
            .foregroundColor(.cyan)
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
            .background(
                RoundedRectangle(cornerRadius: 4)
                    .stroke(Color.cyan.opacity(0.5), lineWidth: 1)
                    .background(
                        RoundedRectangle(cornerRadius: 4)
                            .fill(Color.cyan.opacity(configuration.isPressed ? 0.2 : 0.1))
                    )
            )
            .scaleEffect(configuration.isPressed ? 0.95 : 1)
    }
}

// MARK: - Preview
struct JARVISFaceView_Previews: PreviewProvider {
    static var previews: some View {
        JARVISFaceView()
    }
}
